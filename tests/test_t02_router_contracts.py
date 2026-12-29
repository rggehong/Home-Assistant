"""T-02: requests and workers must share services without importing the entrypoint."""
import asyncio
import os
import secrets
from unittest.mock import AsyncMock, Mock, patch

from tests._t05_asgi import RouteCase, main
from app import legacy_schedules
from app.core import auth
from app.core.container import container
from app.routers import ac_schedules, aligenie, appliances


class RouterWiringTests(RouteCase):
    def test_legacy_entrypoints_and_services_keep_their_identity(self):
        for module, names in [
            (ac_schedules, ("create_schedule", "delete_schedule", "list_schedules")),
            (appliances, ("aupu_command", "aupu_timed_mode")),
            (aligenie, ("_run_personal_command",)),
            (legacy_schedules, ("ScheduleCreate", "AupuTimedMode", "_standby_command")),
            (auth, ("require_token", "require_same_origin", "login_failures")),
            (container, ("aupu_mode_lock", "schedules", "timer_center", "automation_engine",
                         "scene_manager", "alert_monitor", "aligenie_oauth", "tmall_status")),
        ]:
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(main, name), getattr(module, name))
        self.assertIs(main._change_aupu, container.change_aupu)
        self.assertEqual(main.app.version, container.app_version)
        self.assertEqual(main.STATIC_DIR, container.static_dir)

    async def test_login_session_and_logout_use_the_same_auth_state(self):
        password = secrets.token_urlsafe()
        with patch.dict(os.environ, SMARTHOME_WEB_PASSWORD=password), patch.dict(auth.login_failures, clear=True):
            headers, _ = await self.request("POST", "/api/auth/login", {"password": password}, headers={})
        self.assertIn("no-store", headers["cache-control"])
        cookie = headers["set-cookie"]
        self.assertIn("httponly", cookie.lower())
        self.assertIn("samesite=strict", cookie.lower())
        session = {"Cookie": cookie.split(";", 1)[0]}
        self.assertTrue((await self.api("GET", "/api/auth/status", headers=session))["authenticated"])
        await self.request("POST", "/api/auth/logout", headers={**session, "Sec-Fetch-Site": "cross-site"}, status=403)
        headers, _ = await self.request("POST", "/api/auth/logout", headers=session)
        self.assertIn("max-age=0", headers["set-cookie"].lower())

    async def test_session_alone_cannot_reveal_skill_secrets(self):
        for path in ("/api/aligenie/setup", "/api/aligenie/personal/setup"):
            with self.subTest(path=path):
                await self.request("GET", path + "?reveal=true", headers=self.session(), status=403)

    async def test_scene_origin_check_is_retained_even_with_api_token(self):
        with patch.object(container.scene_manager, "run_scene") as run:
            headers = {**self.api_headers, "Sec-Fetch-Site": "cross-site"}
            await self.request("POST", "/api/scenes/away/run", headers=headers, status=403)
            run.assert_not_awaited()

    async def test_manual_and_simulated_runs_use_injected_engine(self):
        engine = Mock()
        rule = {"id": "test"}
        engine.store.get_rule.return_value = rule
        with patch.object(container, "automation_engine", engine):
            for action, method in (("run", "trigger_rule"), ("simulate", "simulate_rule")):
                handler = AsyncMock(return_value={"ok": True})
                setattr(engine, method, handler)
                engine.reset_mock()
                result = await self.api("POST", f"/api/automations/test/{action}")
                self.assertTrue(result["ok"])
                engine.store.get_rule.assert_called_once_with("test")
                engine.bind_main.assert_called_once_with(container)
                handler.assert_awaited_once()
                self.assertIs(handler.await_args.args[0], rule)

    async def test_background_workers_receive_same_container_without_device_io(self):
        for owner, method in [
            (main.registry, "discover"), (main.schedules, "run"), (main, "maintain_discovery"),
            (main.xiaomi_scale, "run_collector"), (main.water_heater, "start_mqtt_if_authorized"),
            (main.water_heater, "stop_mqtt"), (main.ezviz, "start"), (main.ezviz, "stop"),
            (main.zero_cold_schedules, "run_loop"), (main.purifier_schedules, "run_loop"),
            (main.oven_schedules, "run_loop"),
        ]:
            self.enterContext(patch.object(owner, method, new_callable=AsyncMock))
        self.enterContext(patch.object(main.registry, "close"))
        self.enterContext(patch.object(main.water_heater, "cancel_auto_off"))
        workers = [
            self.enterContext(patch.object(container.alert_monitor, "run_monitor")),
            self.enterContext(patch.object(container.automation_engine, "run_loop")),
            self.enterContext(patch.object(container.timer_center, "run_loop")),
        ]
        async with main.lifespan(main.app):
            await asyncio.sleep(0)
            for worker in workers:
                worker.assert_awaited_once_with(container)
