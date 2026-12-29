"""Offline Dreame MIoT and Xiaomi BLE contracts through the actual ASGI handlers."""
from __future__ import annotations

import csv
import io
import json
import secrets
from unittest.mock import AsyncMock, patch

from tests._t05_asgi import RouteCase
from app.core.container import container
from app.dreame import DreameController, DreameError
from app.xiaomi_scale import XiaomiScale, XiaomiScaleError


class DreameRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.robot = self.enterContext(patch.object(container, "dreame", DreameController()))
        self.config = {"did": "fixture", "refresh_token": secrets.token_urlsafe()}
        self.load = self.enterContext(patch.object(self.robot, "_load", return_value=self.config))
        self.send = self.enterContext(patch.object(self.robot, "_send", side_effect=AssertionError("unexpected I/O")))

    async def test_unconfigured_and_transport_failure_do_not_report_online(self):
        self.load.return_value = {}
        status = await self.api("GET", "/api/dreame")
        self.assertFalse(status["configured"])
        self.assertFalse(status["online"])
        await self.api("POST", "/api/dreame/command", {"action": "charge"}, status=502)
        self.send.assert_not_called()
        self.load.return_value = self.config
        self.send.side_effect = DreameError("offline")
        status = await self.api("GET", "/api/dreame")
        self.assertTrue(status["configured"])
        self.assertFalse(status["online"])
        self.assertEqual(status["error"], "offline")
        self.assertNotIn("refresh_token", status)

    async def test_cleaning_mode_preserves_upper_bits_and_reads_back(self):
        # Grouped MIoT property 4/23: only the two low bits select cleaning mode.
        current = {"siid": 4, "piid": 23, "code": 0, "value": 165}
        state = {"siid": 2, "piid": 1, "code": 0, "value": 6}
        writes = []

        def transport(config, method, params):
            if method == "set_properties":
                writes.append(params)
                return [{"code": 0}]
            self.assertEqual(method, "get_properties")
            mode = dict(current, value=166) if writes else current
            # Readback can be split into batches; only return requested properties.
            requested = {(p["siid"], p["piid"]) for p in params}
            return [p for p in (mode, state) if (p["siid"], p["piid"]) in requested]

        self.send.side_effect = transport
        with patch("app.dreame.time.sleep"):
            result = await self.api("POST", "/api/dreame/setting", {"setting": "cleaning_mode", "value": 2})
        self.assertEqual(writes, [[{"did": "fixture", "siid": 4, "piid": 23, "value": 166}]])
        self.assertEqual(result["cleaning_mode"], 166)
        self.assertEqual(result["cleaning_mode_value"], 2)
        self.assertIn("cleaning_mode", result["capabilities"])

    async def test_busy_or_unsupported_robot_never_receives_setting(self):
        self.send.side_effect = None
        for state, code in ((1, 0), (6, -1)):
            with self.subTest(state=state, code=code):
                self.send.reset_mock()
                self.send.return_value = [
                    {"siid": 2, "piid": 1, "code": 0, "value": state},
                    {"siid": 4, "piid": 23, "code": code, "value": 165},
                ]
                await self.api("POST", "/api/dreame/setting", {"setting": "cleaning_mode", "value": 2}, status=502)
                self.send.assert_called_once()
                self.assertEqual(self.send.call_args.args[1], "get_properties")

    async def test_rejected_action_is_not_success(self):
        self.send.side_effect = [[{"code": -1}]]
        await self.api("POST", "/api/dreame/command", {"action": "charge"}, status=502)
        self.send.assert_called_once_with(self.config, "action", {"did": "fixture", "siid": 3, "aiid": 1, "in": []})

    async def test_invalid_setting_and_cross_site_command_do_not_use_transport(self):
        await self.api("POST", "/api/dreame/setting", {"setting": "volume", "value": 101}, status=502)
        await self.api("POST", "/api/dreame/command", {"action": "charge"}, headers=self.session("cross-site"), status=403)
        await self.api("POST", "/api/dreame/command", {"action": "unknown"}, status=422)
        self.send.assert_not_called()


class ScaleRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.scale = self.enterContext(patch.object(container, "xiaomi_scale", XiaomiScale()))
        self.scale.mac = "00:00:00:00:00:00"
        self.scale.history_path = self.root / "weights.jsonl"
        self.scale.preferences_path = self.root / "preferences.json"
        self.ble = self.enterContext(patch.object(self.scale, "_run_async", new_callable=AsyncMock))
        self.ble.side_effect = AssertionError("unexpected Bluetooth scan")

    async def test_stable_advertisement_utc_rollover_deduplication_and_cache(self):
        info = "RSSI: -63\nServiceData.0000181d\n  22 c8 32 ea 07 0c 1f 11 02 03  .........."
        self.ble.side_effect = ["", info, "", info]
        path = "/api/xiaomi-scale?scan_seconds=3"
        status = await self.api("GET", path)
        self.assertFalse(status["control_supported"])
        self.assertEqual(status["advertisement"]["measured_at"], "2027-01-01T01:02:03+08:00")
        self.assertEqual(status["advertisement"]["weight"], 65.0)
        self.assertEqual((await self.api("GET", path))["history_count"], 1)
        cached = await self.api("GET", "/api/xiaomi-scale")
        self.assertEqual(cached["latest"]["weight"], 65.0)
        self.assertEqual(self.ble.await_count, 4)
        rows = await self.api("GET", "/api/xiaomi-scale/history?limit=1")
        self.assertEqual(rows, [cached["latest"]])

    async def test_malformed_unstable_and_empty_frames_are_not_recorded(self):
        for raw in ("22 c8", "02 c8 32", "a2 c8 32"):
            with self.subTest(frame=raw):
                self.ble.side_effect = ["", f"ServiceData.0000181d\n  {raw}  ..."]
                status = await self.api("GET", "/api/xiaomi-scale?scan_seconds=3")
                self.assertEqual(status["history_count"], 0)
        self.assertFalse(self.scale.history_path.exists())

    async def test_failed_scan_never_invents_reading(self):
        self.ble.side_effect = XiaomiScaleError("no BLE")
        status = await self.api("GET", "/api/xiaomi-scale?scan_seconds=3")
        self.assertFalse(status["online"])
        cached = await self.api("GET", "/api/xiaomi-scale")
        self.assertIsNone(cached["latest"])
        self.assertEqual(cached["error"], "no BLE")
        self.ble.assert_awaited_once()

    async def test_preferences_survive_invalid_updates_and_clear_target(self):
        path = "/api/xiaomi-scale/preferences"
        values = {"display_unit": "jin", "target_enabled": True, "target_weight_kg": 60}
        saved = await self.api("PUT", path, values)
        self.assertTrue(saved["target_enabled"])
        await self.api("PUT", path, {"target_weight_kg": 501}, status=422)
        await self.api("PUT", path, {"display_unit": "oz"}, status=422)
        self.assertEqual(await self.api("GET", path), saved)
        self.assertFalse((await self.api("PUT", path, {"target_weight_kg": None}))["target_enabled"])
        self.ble.assert_not_awaited()

    async def test_summary_and_exports_use_kg_without_starting_scan(self):
        self.assertTrue(self.scale._record_measurement(self.scale._decode(bytes.fromhex("30 c8 32")), "-61"))
        summary = await self.api("GET", "/api/xiaomi-scale/summary?days=7")
        self.assertEqual((summary["count"], summary["latest_kg"]), (1, 65.0))
        path = "/api/xiaomi-scale/export?format="
        await self.api("GET", path + "csv", headers={}, status=401)
        await self.api("GET", path + "xml", status=422)
        headers, data = await self.request("GET", path + "csv")
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn("attachment; filename=xiaomi-scale-history.csv", headers["content-disposition"])
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        row, = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        self.assertEqual((row["unit"], float(row["weight"]), float(row["weight_kg"])), ("jin", 130, 65))
        headers, data = await self.request("GET", path + "json")
        self.assertIn("attachment; filename=xiaomi-scale-history.json", headers["content-disposition"])
        self.assertEqual(json.loads(data)[0]["weight_kg"], 65.0)
        self.ble.assert_not_awaited()
