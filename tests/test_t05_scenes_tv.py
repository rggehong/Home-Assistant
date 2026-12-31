"""Scene persistence, alert delivery boundaries and Sony HTTP contracts."""
from __future__ import annotations

import json
import secrets
from unittest.mock import create_autospec, patch

from tests._t05_asgi import RouteCase
from app.core.container import container
from app.alerts import AlertMonitor
from app.scenes import SceneManager
from app.sony import SonyError, SonyTV, TVCommand, TV_APP_PACKAGES


class SceneAlertRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.scenes = self.enterContext(patch.object(container, "scene_manager", SceneManager()))
        self.alerts = self.enterContext(patch.object(container, "alert_monitor", AlertMonitor()))
        self.away = self.enterContext(patch.object(self.scenes, "_run_away"))
        self.post = self.enterContext(patch("app.alerts._post_feishu_sync"))

    async def test_scene_counts_and_last_run_survive_new_manager(self):
        self.away.return_value = [
            {"target": "空调", "status": "ok"}, {"target": "电视", "status": "skipped"},
            {"target": "插座", "status": "failed", "detail": "offline"},
        ]
        headers, raw = await self.request("POST", "/api/scenes/away/run", headers=self.session())
        self.assertIn("no-store", headers["cache-control"])
        record = json.loads(raw)
        self.assertEqual([record[k] for k in ("ok_count", "skipped_count", "failed_count")], [1, 1, 1])
        self.away.assert_awaited_once_with(container)
        with patch.object(container, "scene_manager", SceneManager()):
            scenes = await self.api("GET", "/api/scenes")
        self.assertEqual(next(s for s in scenes if s["id"] == "away")["last_run"], record)

    async def test_missing_scene_and_cross_site_requests_do_not_execute(self):
        await self.api("POST", "/api/scenes/unknown/run", status=404)
        await self.api("POST", "/api/scenes/away/run", headers=self.session("cross-site"), status=403)
        await self.api("POST", "/api/alerts/test", headers={}, status=401)
        self.away.assert_not_awaited()
        self.post.assert_not_called()

    async def test_config_persistence_redaction_and_invalid_update(self):
        path = "/api/alerts/config"
        secret = secrets.token_urlsafe()
        payload = {"cooldown_minutes": 15, "webhook_secret": secret, "enabled": False}
        headers, raw = await self.request("PUT", path, payload)
        self.assertIn("no-store", headers["cache-control"])
        self.assertNotIn(secret.encode(), raw)
        self.assertTrue(json.loads(raw)["secret_configured"])
        await self.api("PUT", path, {"cooldown_minutes": 4}, status=422)
        with patch.object(container, "alert_monitor", AlertMonitor()):
            public = await self.api("GET", path)
        self.assertEqual(public, json.loads(raw))
        self.assertFalse(public["enabled"])
        self.assertEqual(public["cooldown_minutes"], 15)
        self.assertFalse((await self.api("PUT", path, {"clear_secret": True}))["secret_configured"])
        with patch.object(self.alerts, "update_config", side_effect=OSError("test write failure")):
            await self.api("PUT", path, {"enabled": True}, status=500)
        self.post.assert_not_called()

    async def test_alert_push_missing_config_success_and_provider_failure(self):
        await self.api("POST", "/api/alerts/test", status=400)
        self.post.assert_not_called()
        url = "https://alerts.example.invalid/" + secrets.token_urlsafe()
        await self.api("PUT", "/api/alerts/config", {"webhook_url": url})
        result = await self.api("POST", "/api/alerts/test")
        self.assertTrue(result["sent"])
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[0], url)
        self.post.side_effect = TimeoutError("timeout")
        await self.api("POST", "/api/alerts/test", status=502)

    async def test_alerts_project_only_public_overview_fields(self):
        snapshot = {
            "checked_at": "2026-01-01T00:00:00Z",
            "alerts": [{"id": "test_alert:1", "severity": "warning", "title": "测试提醒", "detail": "详情"}],
            "devices": [],
        }
        with patch.object(self.alerts, "collect_overview", return_value=snapshot):
            overview = await self.api("GET", "/api/overview")
            alerts = await self.api("GET", "/api/alerts")
        self.assertEqual(overview["checked_at"], snapshot["checked_at"])
        self.assertEqual(overview["devices"], [])
        self.assertEqual(overview["alerts"][0]["id"], "test_alert:1")
        self.assertFalse(overview["alerts"][0]["read"])
        self.assertEqual(
            set(alerts),
            {"checked_at", "alerts", "resolved_alerts", "active_count", "unread_count", "unacknowledged_count", "config"},
        )
        self.assertEqual(alerts["active_count"], 1)
        self.assertEqual(alerts["unread_count"], 1)
        self.assertEqual(alerts["alerts"][0]["id"], "test_alert:1")
        self.assertNotIn("devices", alerts)
        self.assertNotIn("webhook_secret", alerts["config"])


class SonyRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.tv = create_autospec(SonyTV, instance=True, spec_set=True)
        self.enterContext(patch.object(container, "sony_tv", self.tv))

    async def test_standby_and_foreground_are_distinct_from_disconnection(self):
        self.tv.status.return_value = {"online": True, "power": False}
        self.tv.foreground_app.return_value = {"available": False, "name": "待机", "package": None}
        self.assertEqual(await self.api("GET", "/api/tv"), self.tv.status.return_value)
        self.assertEqual(await self.api("GET", "/api/tv/foreground"), self.tv.foreground_app.return_value)

    async def test_screenshot_is_authenticated_binary_and_not_cached(self):
        self.tv.screenshot.return_value = b"\x89PNG\r\n\x1a\n"
        await self.api("GET", "/api/tv/screenshot", headers={}, status=401)
        self.tv.screenshot.assert_not_awaited()
        headers, raw = await self.request("GET", "/api/tv/screenshot")
        self.assertEqual(headers["content-type"], "image/png")
        self.assertIn("no-store", headers["cache-control"])
        self.assertEqual(raw, self.tv.screenshot.return_value)

    async def test_commands_validate_before_dispatch_and_preserve_false_and_zero(self):
        path = "/api/tv/command"
        await self.api("POST", path, {"power": True}, headers=self.session("cross-site"), status=403)
        for volume in (-1, 101):
            await self.api("POST", path, {"volume": volume}, status=422)
        self.tv.command.assert_not_awaited()
        self.tv.command.return_value = {"volume": 0, "mute": False}
        await self.api("POST", path, {"volume": 0, "mute": False})
        self.tv.command.assert_awaited_once_with(TVCommand(volume=0, mute=False))
        app = TV_APP_PACKAGES["iptv"]
        self.tv.launch_app.return_value = {
            "id": "iptv", "name": app["name"], "package": app["package"],
            "foreground": {"available": True, "package": app["package"]}, "powered_on": True,
        }
        self.tv.cleanup_apps.return_value = {"ok": True, "stopped_package": app["package"]}
        launched = await self.api("POST", "/api/tv/apps/iptv")
        self.assertTrue(launched["powered_on"])
        self.assertEqual(launched["foreground"]["package"], app["package"])
        self.tv.launch_app.assert_awaited_once_with("iptv")
        self.assertTrue((await self.api("POST", "/api/tv/cleanup"))["ok"])
        self.tv.cleanup_apps.assert_awaited_once_with()

    async def test_sony_errors_distinguish_unavailable_reads_and_failed_commands(self):
        for method, path, operation, status in (
            ("GET", "screenshot", self.tv.screenshot, 503),
            ("GET", "foreground", self.tv.foreground_app, 503),
            ("POST", "command", self.tv.command, 502),
            ("POST", "apps/iptv", self.tv.launch_app, 502),
            ("POST", "cleanup", self.tv.cleanup_apps, 502),
        ):
            with self.subTest(path=path):
                operation.side_effect = SonyError("offline")
                body = {"mute": True} if path == "command" else None
                result = await self.api(method, "/api/tv/" + path, body, status=status)
                self.assertEqual(result["detail"], "offline")
