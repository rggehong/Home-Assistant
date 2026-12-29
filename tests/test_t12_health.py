"""Read-only, cache-only diagnostics contracts."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app.adapters.platform import register_platform_adapters
from app.alerts import AlertMonitor
from app.automation.store import AutomationStore
from app.core.container import AppContainer
from app.routers import web_auth
from tests.test_scenes_alerts import _fake_main_module


class HealthContracts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = AutomationStore(Path(self.enterContext(TemporaryDirectory())) / "auto.db")
        self.monitor = AlertMonitor()
        self.services = AppContainer(
            registry=SimpleNamespace(devices={"a": SimpleNamespace(recently_online=True)},
                                     _offline={}, cached=lambda: [{"id": "a", "online": True}]),
            automation_engine=SimpleNamespace(store=self.store),
            timer_center=SimpleNamespace(summary=lambda: {}), schedules=SimpleNamespace(items=[]),
            alert_monitor=self.monitor, sony_tv=SimpleNamespace(status=AsyncMock()),
            plug=SimpleNamespace(status=AsyncMock()), xiaomi_scale=SimpleNamespace(),
            ezviz=SimpleNamespace(cameras=[SimpleNamespace(camera_id="one"), SimpleNamespace(camera_id="two")]),
        )
        register_platform_adapters(self.services)
        self.enterContext(patch.object(web_auth, "container", self.services))

    async def test_diagnostics_counts_real_rules_including_disabled(self):
        rules = self.store.list_rules()
        self.assertGreater(len(rules), 0)
        result = (await web_auth.system_diagnostics())["schedulers"]
        self.assertEqual(result["automation_rules"], len(rules))
        self.assertEqual(result["automation_enabled"], sum(bool(r["enabled"]) for r in rules))

    async def test_empty_database_is_distinct_from_an_unavailable_store(self):
        with self.store._connect() as conn:
            conn.execute("DELETE FROM automations")
        schedulers = (await web_auth.system_diagnostics())["schedulers"]
        self.assertEqual((schedulers["automation_rules"], schedulers["automation_enabled"]), (0, 0))

    async def test_missing_store_is_not_created_or_reported_as_zero(self):
        self.assertFalse(self.store.db_path.exists())
        self.assertIsNone((await web_auth.system_diagnostics())["schedulers"]["automation_rules"])
        self.assertFalse(self.store.db_path.exists())

    async def test_health_uses_no_active_probes_or_duplicate_aggregate_camera(self):
        result = await web_auth.health()
        self.assertEqual(result["device_count_scope"], "ac_registry")
        self.assertEqual(result["device_count"], 1)
        stats = result["platform"]
        self.assertEqual((stats["device_count"], stats["online_count"], stats["unknown_count"]), (6, 1, 5))
        self.assertEqual(stats, (await web_auth.system_diagnostics())["platform"])
        self.services.sony_tv.status.assert_not_awaited()
        self.services.plug.status.assert_not_awaited()
        self.assertNotIn("one", str(stats))

    async def test_standby_offline_stale_and_invalid_observations(self):
        mock = _fake_main_module()
        mock.sony_tv.status.return_value = {"online": True, "power": False}
        mock.plug.status.return_value = {"online": False}
        await self.monitor.collect_overview(mock, now_mono=100)
        with patch("app.alerts.time.monotonic", return_value=101):
            stats = (await web_auth.health())["platform"]
            self.assertEqual((stats["online_count"], stats["offline_count"], stats["unknown_count"]), (2, 1, 3))
        mock.plug.status.side_effect = TimeoutError()
        mock.sony_tv.status.return_value = {"online": "false"}
        await self.monitor.collect_overview(mock, now_mono=102)
        with patch("app.alerts.time.monotonic", return_value=103):
            self.assertEqual((await web_auth.health())["platform"]["unknown_count"], 5)
        self.monitor.observe_connectivity("plug", {"online": True}, now_mono=104)
        with patch("app.alerts.time.monotonic", return_value=1000):
            self.assertEqual((await web_auth.health())["platform"]["unknown_count"], 5)
