"""Offline T-01 integration: real orchestrators, adapters and bus, isolated controllers."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app.adapters.gree.ac import GreeACAdapter
from app.adapters.platform import register_platform_adapters
from app.automation.device_hub import execute_device_action, read_device_state
from app.automation.engine import AutomationEngine
from app.automation.models import ActionSpec, AutomationRuleCreate, TriggerSpec
from app.automation.store import AutomationStore
from app.core.container import AppContainer
from app.timers import TimerCenter, TimerCreateRequest
from app.timer_workflow import execute_workflow_nodes


class ExecutorPathTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.plug = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "on": True, "electric_power": 7}),
            command=AsyncMock(return_value={"online": True, "on": False}),
        )
        self.tv = SimpleNamespace(
            status=AsyncMock(return_value={"reachable": True, "power": True}),
            command=AsyncMock(return_value={"online": True}),
        )
        self.ac = {"id": "living", "online": True, "mode": "Cool", "capabilities": {"mode_constraints": True}}
        registry = SimpleNamespace(cached=lambda: [self.ac], command=AsyncMock(), devices={})
        self.services = AppContainer(plug=self.plug, sony_tv=self.tv, registry=registry)
        register_platform_adapters(self.services)
        self.services.adapter_registry.register(GreeACAdapter(registry), prefixes=("ac:",))
        self.events = []
        self.services.event_bus.subscribe("action_executed", self.events.append)
        self.engine = AutomationEngine(AutomationStore(root / "rules.db"))
        self.engine.bind_main(self.services)
        self.center = TimerCenter(root / "timers.db")

    async def action(self, device, kind, prop=None, value=None, **kwargs):
        return await execute_device_action(
            main_module=self.services, device_id=device, action_type=kind,
            prop=prop, value=value, params=kwargs.pop("params", {}), **kwargs,
        )

    async def run_rule(self, device, kind, **fields):
        rule = self.engine.store.create_rule(AutomationRuleCreate(
            name="隔离验证", trigger_type="device_state",
            triggers=[TriggerSpec(type="device_state", device_id="plug", property="power", operator="EQ", value=True)],
            actions=[ActionSpec(device_id=device, type=kind, **fields)],
            execution_policy={"max_retries": 0},
        ))
        return await self.engine.trigger_rule(rule)

    async def test_automation_timer_and_workflow_share_injected_executor(self):
        action = {"device_id": "plug", "action_type": "device_off"}
        timer = self.center.create_timer(TimerCreateRequest(
            name="插座关闭", schedule_kind="daily", time_of_day="21:00", actions=[action],
        ), self.services)
        executor = self.services.device_executor
        with patch.object(executor, "execute", wraps=executor.execute) as dispatch:
            rule = await self.run_rule("plug", "device_off")
            run = await self.center.run_now(timer["id"], self.services)
            flow = await execute_workflow_nodes([{"type": "device_action", **action}], self.services)
        self.assertEqual(rule["status"], "completed")
        self.assertTrue(run["confirmed"] and flow["confirmed"])
        self.assertEqual(dispatch.await_count, 3)
        self.assertEqual(self.plug.command.await_count, 3)
        self.assertEqual(self.plug.status.await_count, 3)
        self.assertEqual([e.source for e in self.events], ["automation", "timer", "timer"])
        self.assertTrue(all(e.device_id == "plug" and e.payload["confirmed"] for e in self.events))

    async def test_zero_retries_really_means_one_attempt(self):
        self.plug.command.side_effect = OSError("transport unavailable")
        result = await self.run_rule("plug", "device_off")
        self.assertEqual(result["status"], "failed")
        self.plug.command.assert_awaited_once()
        self.assertEqual(len(self.events), 1)
        self.assertFalse(self.events[0].payload["ok"])

    async def test_retry_emits_only_final_result_and_reports_attempts(self):
        self.plug.command.side_effect = [OSError("transient"), {"online": True, "on": False}]
        result = await self.action("plug", "device_off", max_retries=1)
        self.assertTrue(result["confirmed"])
        self.assertEqual(self.plug.command.await_count, 2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(len(self.events), 1)
        self.assertTrue(self.events[0].payload["ok"])

    async def test_accepted_remote_button_is_not_logged_as_confirmed(self):
        result = await self.run_rule("tv", "device_set_mode", property="remote", value="home")
        self.assertEqual(result["status"], "completed")
        log = self.engine.store.query_logs(device_id="tv")[0]
        self.assertNotIn("回读已确认", log["summary"])
        self.assertTrue(self.events[0].payload["ok"])
        self.assertFalse(self.events[0].payload["confirmed"])

    async def test_offline_and_failed_read_block_writes(self):
        self.plug.status.side_effect = [{"online": False}, TimeoutError("no readback")]
        for _ in range(2):
            result = await self.action("plug", "device_off")
            self.assertTrue(result["offline"])
            self.assertFalse(result["confirmed"])
        self.plug.command.assert_not_awaited()
        self.assertEqual(len(self.events), 2)

    async def test_missing_executor_or_adapter_does_not_fall_back_to_controller(self):
        with patch.object(self.services, "device_executor", None):
            result = await self.action("plug", "device_off")
            self.assertFalse(result["ok"])
        self.services.adapter_registry.unregister("mijia_plug")
        result = await self.action("plug", "device_off")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "ADAPTER_NOT_FOUND")
        self.plug.command.assert_not_awaited()
        self.assertEqual(len(self.events), 1)

    async def test_ac_mode_includes_power_and_ignores_unvalidated_extra_params(self):
        write = self.services.registry.command
        write.return_value = {"power": True, "mode": "Heat"}
        result = await self.action("ac:living", "device_set_mode", "mode", "heat",
                                   params={"power": False, "target_temperature": 26})
        self.assertTrue(result["confirmed"])
        self.assertEqual(write.await_args.args[1].model_dump(exclude_none=True), {"power": True, "mode": "heat"})
        self.assertEqual(len(self.events), 1)

    async def test_ac_missing_or_mismatched_feedback_is_not_confirmed(self):
        self.services.registry.command.side_effect = [{}, {"target_temperature": 25.0}]
        for kind, prop, value in [("device_off", "power", False), ("device_set_value", "target_temperature", 24.5)]:
            result = await self.action("ac:living", kind, prop, value)
            self.assertFalse(result["confirmed"])
            self.assertFalse(result["ok"])
        self.assertEqual(self.services.registry.command.await_count, 2)
        self.assertEqual(len(self.events), 2)
        self.assertTrue(all(e.payload["code"] == "UNCONFIRMED" for e in self.events))

    async def test_unknown_ids_and_unsupported_properties_fail_closed(self):
        for device, prop, value in [("plug", "invalid", 1), ("ac:living", "invalid", True),
                                    ("tv", "volume", 200), ("unknown", "power", True)]:
            with self.subTest(device=device):
                result = await self.action(device, "device_set_value", prop, value)
                self.assertFalse(result["ok"])
        self.plug.command.assert_not_awaited()
        self.services.registry.command.assert_not_awaited()
        self.tv.command.assert_not_awaited()

    async def test_normalized_state_preserves_legacy_fields(self):
        plug = await read_device_state("plug", self.services)
        self.assertEqual(plug, {"online": True, "power": True, "on": True, "power_w": 7, "electric_power": 7})
        ac = await read_device_state("ac:living", self.services)
        self.assertEqual(ac["mode"], "cool")
        self.assertTrue(ac["mode_constraints"])
        self.assertEqual(self.events, [])

    async def test_timer_safety_is_checked_again_at_dispatch(self):
        oven = SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock())
        dryer = SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock())
        self.services.steam_oven = oven
        self.services.hotata = dryer
        register_platform_adapters(self.services)
        for device, value in (("oven", "resume"), ("hotata", "down")):
            res = await self.action(device, "device_set_mode", "action", value, source="timer")
            self.assertFalse(res["ok"])
            self.assertIn("定时", res["error"])
        oven.command.assert_not_awaited()
        dryer.command.assert_not_awaited()

    async def test_timer_cannot_bypass_motor_guard_by_omitting_property(self):
        dryer = SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock(return_value={}))
        self.services.hotata = dryer
        register_platform_adapters(self.services)
        result = await self.action("hotata", "device_set_value", None, "up", source="timer")
        self.assertFalse(result["ok"])
        dryer.command.assert_not_awaited()

    async def test_camera_privacy_stops_capture_and_preset_but_allows_privacy_switch(self):
        cam = SimpleNamespace(camera_id="a", protocol="onvif", name="卧室")
        cloud = SimpleNamespace(
            is_privacy_enabled=lambda _: True, sync=AsyncMock(), move_preset=AsyncMock(),
            camera_cloud_info=lambda *a, **kw: {"capabilities": {"ptz_presets": True, "privacy_mask": True}},
            set_privacy=AsyncMock(return_value={"ok": True, "privacy_mask": False}),
        )
        self.services.ezviz = SimpleNamespace(
            cameras=[cam], cloud=cloud, _get_camera=lambda _: cam, capture_and_save=AsyncMock(),
            status=AsyncMock(return_value={"cameras": [{"id": "a", "online": True, "privacy_mask": True}]}),
        )
        register_platform_adapters(self.services)
        for prop, value in (("capture", True), ("preset_index", 1)):
            res = await self.action("ezviz:a", "device_set_value", prop, value)
            self.assertEqual(res["code"], "PRIVACY_LOCKED")
        cloud.move_preset.assert_not_awaited()
        self.services.ezviz.capture_and_save.assert_not_awaited()
        switched = await self.action("ezviz:a", "device_set_value", "privacy_mask", False)
        self.assertTrue(switched["ok"])
        self.assertFalse(switched["confirmed"])  # A write echo is not a fresh cloud report.
        cloud.set_privacy.assert_awaited_once_with("a", cam.name, False)

    async def test_uncertain_nonrepeatable_actions_are_not_reissued(self):
        self.tv.command.side_effect = TimeoutError("no ACK")
        result = await self.action("tv", "device_set_mode", "remote", "up", max_retries=2)
        self.assertFalse(result["confirmed"])
        self.tv.command.assert_awaited_once()
        self.assertEqual(len(self.events), 1)

    async def test_delayed_purifier_readback_never_repeats_write_on_timeout(self):
        async def status(refresh=True, force=False):
            if force:
                raise TimeoutError("read failed")
            return {"online": True, "control": {"heating": False}}

        purifier = SimpleNamespace(status=status, set_heating=AsyncMock(return_value={"result": "unconfirmed"}))
        self.services.purifier = purifier
        register_platform_adapters(self.services)
        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await self.action("purifier", "device_on", max_retries=2)
        self.assertFalse(result["confirmed"])
        purifier.set_heating.assert_awaited_once_with(True)
        self.assertEqual(len(self.events), 1)

    async def test_launch_app_requires_matching_foreground_for_confirmation(self):
        self.tv.launch_app = AsyncMock(side_effect=[
            {"package": "app.a", "foreground": {"package": "app.b"}},
            {"package": "app.a", "foreground": {"package": "app.a"}},
        ])
        for expected in (False, True):
            result = await self.action("tv", "device_set_mode", "launch_app", "bilibili")
            self.assertTrue(result["ok"])
            self.assertIs(result["confirmed"], expected)

    async def test_unconfirmed_oven_and_missing_switch_readback_do_not_claim_success(self):
        self.services.steam_oven = SimpleNamespace(
            status=AsyncMock(return_value={"online": True}),
            command=AsyncMock(return_value={"online": True, "light": True}),
        )
        register_platform_adapters(self.services)
        res = await self.action("oven", "device_set_value", "action", "light_off", source="timer")
        self.assertFalse(res["confirmed"])
        self.plug.command.return_value = {"online": True}
        res = await self.action("plug", "device_off")
        self.assertFalse(res["confirmed"])
        self.plug.command.assert_awaited_once()

    async def test_ambiguous_boolean_does_not_turn_on_a_device(self):
        res = await self.action("plug", "device_set_value", "power", "false")
        self.assertFalse(res["ok"])
        self.plug.command.assert_not_awaited()

    async def test_camera_cold_start_rechecks_capabilities_without_guessing(self):
        cam = SimpleNamespace(camera_id="a", protocol="onvif", name="客厅")
        caps = {}

        async def warm_cache(cameras, force=False):
            caps.update(privacy_mask=True, defence=True)

        cloud = SimpleNamespace(
            camera_cloud_info=lambda *a, **kw: {"capabilities": caps},
            sync=AsyncMock(side_effect=warm_cache),
            set_privacy=AsyncMock(return_value={"ok": True, "privacy_mask": True}),
            set_defence=AsyncMock(return_value={"ok": True, "defence": True}),
            set_indicator_light=AsyncMock(),
        )
        self.services.ezviz = SimpleNamespace(
            cameras=[cam], cloud=cloud, _get_camera=lambda _: cam,
            status=AsyncMock(return_value={"cameras": [{"id": "a", "online": True}]}),
        )
        register_platform_adapters(self.services)
        for field in ("privacy_mask", "defence"):
            result = await self.action("ezviz:a", "device_set_value", field, True)
            self.assertTrue(result["ok"])
        result = await self.action("ezviz:a", "device_set_value", "indicator_light", True)
        self.assertFalse(result["ok"])
        cloud.set_privacy.assert_awaited_once()
        cloud.set_defence.assert_awaited_once()
        cloud.set_indicator_light.assert_not_awaited()

    async def test_legacy_ac_off_with_no_property_and_failed_mode_readback(self):
        self.services.registry.command.side_effect = [{"power": False}, {"power": False, "mode": "Heat"}]
        self.assertTrue((await self.action("ac:living", "device_off"))["confirmed"])
        res = await self.action("ac:living", "device_set_mode", "mode", "heat")
        self.assertFalse(res["confirmed"])
        self.assertEqual(len(self.events), 2)


    async def test_cloud_status_alone_can_block_camera_actions(self):
        cam = SimpleNamespace(camera_id="a", protocol="onvif", name="客厅")
        cloud = SimpleNamespace(
            is_privacy_enabled=lambda _: False, sync=AsyncMock(), move_preset=AsyncMock(),
            camera_cloud_info=lambda *a, **kw: {"privacy_mask": True, "capabilities": {"ptz_presets": True}},
        )
        self.services.ezviz = SimpleNamespace(
            cameras=[cam], cloud=cloud, _get_camera=lambda _: cam, capture_and_save=AsyncMock(),
            status=AsyncMock(return_value={"cameras": [{"id": "a", "online": True}]}),
        )
        register_platform_adapters(self.services)
        for prop, value in (("capture", True), ("preset_index", 1)):
            res = await self.action("ezviz:a", "device_set_value", prop, value)
            self.assertEqual(res["code"], "PRIVACY_LOCKED")
        cloud.move_preset.assert_not_awaited()
        self.services.ezviz.capture_and_save.assert_not_awaited()

    async def test_motor_target_requires_matching_feedback(self):
        dryer = SimpleNamespace(
            status=AsyncMock(return_value={"online": True}),
            command=AsyncMock(side_effect=[{"motor_mode": 2}, {"motor_mode": 1}]),
        )
        self.services.hotata = dryer
        register_platform_adapters(self.services)
        for confirmed in (False, True):
            res = await self.action("hotata", "device_set_mode", "action", "up")
            self.assertEqual(res["confirmed"], confirmed)
            self.assertEqual(self.events[-1].payload["confirmed"], confirmed)
        self.assertEqual(dryer.command.await_count, 2)

    async def test_vacuum_ack_is_not_a_state_change(self):
        self.services.dreame = SimpleNamespace(
            status=AsyncMock(return_value={"online": True}),
            command=AsyncMock(side_effect=[{"ok": True}, {"state": 1}, {"ok": False}]),
        )
        register_platform_adapters(self.services)
        for ok, confirmed in ((True, False), (True, True), (False, False)):
            res = await self.action("dreame", "device_set_mode", "action", "start")
            self.assertEqual((res["ok"], res["confirmed"]), (ok, confirmed))
        self.assertEqual(self.services.dreame.command.await_count, 3)
