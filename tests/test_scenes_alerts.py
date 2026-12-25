"""Unit tests for whole-home scene automation and Feishu alert monitor."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

import tests._env  # noqa: F401
from app import main
from app.alerts import AlertConfigUpdate, AlertMonitor, build_feishu_sign
from app.scenes import SceneManager


def _fake_main_module():
    mod = MagicMock()
    mod.Command = main.Command
    mod.AupuCommand = main.AupuCommand
    mod.OppleCommand = main.OppleCommand
    mod.registry = MagicMock()
    mod.registry.cached.return_value = [
        {"id": "living", "room": "客厅", "online": True, "power": True, "mode": "cool", "target_temperature": 26},
        {"id": "bedroom", "room": "主卧", "online": True, "power": True, "mode": "cool", "target_temperature": 25},
        {"id": "study", "room": "次卧", "online": False, "power": False, "mode": "cool", "target_temperature": 26},
    ]
    mod.registry.command = AsyncMock(return_value={})
    mod.sony_tv = MagicMock()
    mod.sony_tv.configured = True
    mod.sony_tv.status = AsyncMock(return_value={"online": True, "power": True})
    mod.sony_tv.set_power_verified = AsyncMock(return_value={})
    mod.aupu = MagicMock()
    mod.aupu.status = AsyncMock(return_value={"configured": True, "online": True, "mode": 2})
    mod._change_aupu = AsyncMock(return_value={})
    mod.opple_light = MagicMock()
    mod.opple_light.status = AsyncMock(return_value={"online": True, "power": True})
    mod.opple_light.command = AsyncMock(return_value={})
    mod.plug = MagicMock()
    mod.plug.status = AsyncMock(return_value={"configured": True, "online": True, "on": True})
    mod.plug.command = AsyncMock(return_value={})
    mod.purifier = MagicMock()
    mod.purifier.status = AsyncMock(return_value={
        "configured": True,
        "online": True,
        "state": "ok",
        "control": {"heating": True, "can_write": True},
        "metrics": [
            {"key": "composite_filter", "label": "复合滤芯", "value": 8, "unit": "%"},
            {"key": "ro_filter", "label": "RO膜滤芯", "value": 65, "unit": "%"},
        ],
    })
    mod.purifier.set_heating = AsyncMock(return_value={"result": "confirmed"})
    mod.water_heater = MagicMock()
    mod.water_heater.status = AsyncMock(return_value={
        "control_ready": True,
        "online": True,
        "power": True,
        "preheat": True,
    })
    mod.water_heater.command = AsyncMock(return_value={"online": True, "preheat": False})
    mod.dreame = MagicMock()
    mod.dreame.status = AsyncMock(return_value={"configured": True, "online": True, "status_text": "清扫中"})
    mod.dreame.command = AsyncMock(return_value={"online": True})
    mod.DreameCommand = main.DreameCommand
    mod.range_hood = MagicMock()
    mod.range_hood.status = AsyncMock(return_value={"configured": True, "online": True, "can_write": True, "power": True, "wind_speed": 2, "light": True})
    mod.range_hood.command = AsyncMock(return_value={"online": True})
    mod.steam_oven = MagicMock()
    mod.steam_oven.status = AsyncMock(return_value={"configured": True, "online": True, "can_write": True, "power": True, "device_status": 0, "light": True, "descaling_needed": False})
    mod.steam_oven.command = AsyncMock(return_value={"online": True})
    return mod


class SceneManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder}))
        self.manager = SceneManager()

    async def test_away_scene_turns_off_online_devices_and_isolates_failures(self):
        mod = _fake_main_module()
        mod.opple_light.command.side_effect = RuntimeError("light timeout")

        res = await self.manager.run_scene("away", mod)
        self.assertEqual(res["id"], "away")
        self.assertEqual(res["ok_count"], 8)       # living AC, bedroom AC, TV, Aupu, water heater, purifier, hood, oven
        self.assertEqual(res["skipped_count"], 1)  # offline study AC
        self.assertEqual(res["failed_count"], 1)   # opple light error isolated
        # Smart plug must NOT be cut by away scene
        mod.plug.command.assert_not_awaited()
        # State persisted with 0600 permissions
        state_file = Path(self.folder) / "scenes_state.json"
        self.assertTrue(state_file.is_file())
        self.assertEqual(state_file.stat().st_mode & 0o777, 0o600)

    async def test_sleep_scene_preserves_bedroom_ac(self):
        mod = _fake_main_module()
        res = await self.manager.run_scene("sleep", mod)
        self.assertEqual(res["failed_count"], 0)
        called_ids = [call.args[0] for call in mod.registry.command.await_args_list]
        self.assertEqual(called_ids, ["living"])

    async def test_home_cool_turns_on_living_ac_and_light(self):
        mod = _fake_main_module()
        mod.opple_light.status = AsyncMock(return_value={"online": True, "power": False})
        mod.purifier.status = AsyncMock(return_value={"configured": True, "online": True, "control": {"heating": False, "can_write": True}})
        res = await self.manager.run_scene("home_cool", mod)
        self.assertEqual(res["ok_count"], 3)
        mod.registry.command.assert_awaited_once_with(
            "living", main.Command(power=True, mode="cool", target_temperature=26.0, fan_speed="auto")
        )
        mod.opple_light.command.assert_awaited_once_with(main.OppleCommand(power=True))
        mod.purifier.set_heating.assert_awaited_once_with(True)

    async def test_bath_prep_and_cinema_scenes(self):
        mod = _fake_main_module()
        mod.water_heater.status = AsyncMock(return_value={"control_ready": True, "online": True, "power": True, "preheat": False})
        mod.aupu.status = AsyncMock(return_value={"configured": True, "online": True, "mode": 0, "light": False})
        bath = await self.manager.run_scene("bath_prep", mod)
        self.assertEqual(bath["ok_count"], 2)
        mod.water_heater.command.assert_awaited_once()
        mod._change_aupu.assert_awaited_once_with(main.AupuCommand(mode=2, light=True))

        mod.sony_tv.status = AsyncMock(return_value={"online": True, "power": False})
        mod.opple_light.status = AsyncMock(return_value={"online": True, "power": False})
        cinema = await self.manager.run_scene("cinema", mod)
        self.assertEqual(cinema["ok_count"], 3)
        mod.sony_tv.set_power_verified.assert_awaited_once_with(True)
        mod.opple_light.command.assert_awaited_once_with(main.OppleCommand(power=True, brightness=20, color_temperature=3000))
        mod.dreame.command.assert_awaited_once_with(main.DreameCommand(action="charge"))

    async def test_cooking_and_kitchen_clear_scenes(self):
        mod = _fake_main_module()
        mod.range_hood.status = AsyncMock(return_value={"configured": True, "online": True, "can_write": True, "power": False, "wind_speed": 0, "light": False})
        mod.water_heater.status = AsyncMock(return_value={"control_ready": True, "online": True, "power": True, "preheat": False})
        mod.purifier.status = AsyncMock(return_value={"configured": True, "online": True, "control": {"heating": False, "can_write": True}})
        cook = await self.manager.run_scene("cooking", mod)
        self.assertEqual(cook["ok_count"], 4)
        self.assertEqual(mod.range_hood.command.await_count, 2)
        mod.steam_oven.status = AsyncMock(return_value={"configured": True, "online": True, "can_write": True, "power": True, "device_status": 1, "light": True})
        mod.range_hood.status = AsyncMock(return_value={"configured": True, "online": True, "can_write": True, "power": True, "wind_speed": 3, "light": True})
        clear = await self.manager.run_scene("kitchen_clear", mod)
        self.assertEqual(clear["ok_count"], 3)
        self.assertEqual(clear["skipped_count"], 1)  # oven cooking -> safely skipped

    async def test_unknown_scene_raises_key_error(self):
        with self.assertRaises(KeyError):
            await self.manager.run_scene("nonexistent", _fake_main_module())


class AlertMonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder, "FEISHU_WEBHOOK_URL": "", "FEISHU_WEBHOOK_SECRET": ""}))
        self.monitor = AlertMonitor()

    def test_webhook_validation_blocks_http_and_lan(self):
        for bad in ("http://open.feishu.cn/hook/abc", "https://127.0.0.1/hook", "https://192.168.0.143/hook"):
            with self.assertRaises(ValidationError):
                AlertConfigUpdate(webhook_url=bad)

    def test_config_persists_masked_and_0600(self):
        cfg = self.monitor.update_config(AlertConfigUpdate(
            webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/secret-token-123456",
            webhook_secret="my-secret",
            ac_max_hours=6.0,
        ))
        self.assertTrue(cfg["webhook_configured"])
        self.assertTrue(cfg["secret_configured"])
        self.assertNotIn("secret-token-123456", cfg["webhook_preview"])
        self.assertEqual(cfg["ac_max_hours"], 6.0)
        cfg_file = Path(self.folder) / "alerts_config.json"
        self.assertEqual(cfg_file.stat().st_mode & 0o777, 0o600)

    def test_feishu_sign_deterministic(self):
        sig = build_feishu_sign("1700000000", "demo-secret")
        self.assertEqual(sig, build_feishu_sign("1700000000", "demo-secret"))
        self.assertEqual(len(sig), 44)

    async def test_alert_rules_cooldown_and_recovery(self):
        self.monitor.update_config(AlertConfigUpdate(
            webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-12345678",
            cooldown_minutes=60,
            ac_max_hours=8.0,
            aupu_max_minutes=45,
            purifier_filter_min_pct=10,
        ))
        mod = _fake_main_module()

        with patch("app.alerts._post_feishu_sync") as post_mock:
            # First check at t=1000: offline AC strike 1 (no offline alert yet), purifier filter 8% triggers alert
            ov1 = await self.monitor.evaluate_and_notify(mod, now_mono=1000.0)
            ids1 = {a["id"] for a in ov1["alerts"]}
            self.assertEqual(ids1, {"purifier_filter:composite_filter"})
            self.assertEqual(post_mock.call_count, 1)

            # Second check at t=1000 + 9h: offline AC strike 2 + AC long-on + Aupu long-on; filter still in cooldown? No, 9h > 60m
            ov2 = await self.monitor.evaluate_and_notify(mod, now_mono=1000.0 + 9 * 3600.0)
            ids2 = {a["id"] for a in ov2["alerts"]}
            self.assertIn("ac_offline:study", ids2)
            self.assertIn("ac_long_on:living", ids2)
            self.assertIn("aupu_long_on", ids2)
            self.assertEqual(post_mock.call_count, 2)

            # Third check 5 minutes later (within 60m cooldown): should NOT push again
            await self.monitor.evaluate_and_notify(mod, now_mono=1000.0 + 9 * 3600.0 + 300.0)
            self.assertEqual(post_mock.call_count, 2)

            # Fourth check: all issues resolved -> should send 1 recovery notification
            mod.registry.cached.return_value = [
                {"id": "living", "room": "客厅", "online": True, "power": False},
                {"id": "bedroom", "room": "主卧", "online": True, "power": False},
                {"id": "study", "room": "次卧", "online": True, "power": False},
            ]
            mod.aupu.status = AsyncMock(return_value={"configured": True, "online": True, "mode": 0})
            mod.purifier.status = AsyncMock(return_value={
                "configured": True, "online": True, "state": "ok",
                "metrics": [{"key": "composite_filter", "label": "复合滤芯", "value": 95, "unit": "%"}],
            })
            ov4 = await self.monitor.evaluate_and_notify(mod, now_mono=1000.0 + 9 * 3600.0 + 600.0)
            self.assertEqual(ov4["alerts"], [])
            self.assertEqual(post_mock.call_count, 3)
            self.assertIn("恢复通知", post_mock.call_args.args[1])
