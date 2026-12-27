"""Unit tests for Phase R1/R2/R3 API audit fixes."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
from starlette.requests import Request

import tests._env  # noqa: F401
from app import main
from app.automation import device_hub
from app.water_heater import WaterHeaterController


def _make_request(method: str, path: str, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "scheme": "http",
        "server": ("127.0.0.1", 8765),
        "headers": raw_headers,
    }
    return Request(scope)


class DeviceHubAndAuditFixTests(unittest.IsolatedAsyncioTestCase):
    async def test_bug1_opple_uses_opple_light_and_honest_readback(self):
        fake_opple = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "power": False, "brightness": 50}),
            command=AsyncMock(return_value={"online": True, "power": True, "brightness": 50}),
        )
        fake_main = SimpleNamespace(opple_light=fake_opple)
        st = await device_hub.read_device_state("opple", fake_main)
        self.assertTrue(st["online"])
        self.assertFalse(st["power"])

        res = await device_hub.execute_device_action(
            device_id="opple",
            action_type="device_on",
            prop="power",
            value=True,
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["confirmed"])
        fake_opple.command.assert_awaited_once()

    async def test_bug2_ac_target_temperature_field_and_extended_props(self):
        captured = {}

        async def fake_cmd(ac_id, cmd):
            captured["id"] = ac_id
            captured["cmd"] = cmd.model_dump(exclude_none=True)
            return {"online": True, "power": True, "target_temperature": 23.5, "quiet": True}

        fake_main = SimpleNamespace(
            Command=main.Command,
            registry=SimpleNamespace(
                cached=lambda: [{"id": "ac1", "room": "客厅", "online": True, "power": True, "mode": "Heat", "target_temperature": 20, "capabilities": {"vertical_swing": ["full"], "horizontal_swing": [], "quiet": True, "lower_outlet": True}}],
                command=fake_cmd,
            ),
        )
        caps = {c["device_id"]: c for c in device_hub.list_capabilities(fake_main)}
        prop_keys = {p["key"] for p in caps["ac:ac1"]["properties"]}
        self.assertIn("quiet", prop_keys)
        self.assertIn("lower_outlet", prop_keys)
        self.assertNotIn("horizontal_swing", prop_keys)

        res = await device_hub.execute_device_action(
            device_id="ac:ac1",
            action_type="device_set_value",
            prop="target_temperature",
            value=23.5,
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertEqual(captured["cmd"], {"target_temperature": 23.5})
        self.assertTrue(res["confirmed"])

    async def test_bug3_water_heater_unconfirmed_not_masked(self):
        fake_wh = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "preheat": True}),
            command=AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": False}),
        )
        fake_main = SimpleNamespace(water_heater=fake_wh)
        res = await device_hub.execute_device_action(
            device_id="water-heater",
            action_type="device_set_value",
            prop="preheat",
            value=True,
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res["ok"])
        self.assertFalse(res["confirmed"])

    async def test_cap_oven_and_dreame_actions(self):
        fake_oven = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "power": True, "door_open": False}),
            command=AsyncMock(return_value={"online": True, "power": False}),
        )
        fake_dreame = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "state": "idle", "battery": 90}),
            command=AsyncMock(return_value={"online": True, "state": "cleaning"}),
        )
        fake_main = SimpleNamespace(steam_oven=fake_oven, dreame=fake_dreame, registry=SimpleNamespace(cached=lambda: []))
        caps = {c["device_id"] for c in device_hub.list_capabilities(fake_main)}
        self.assertIn("oven", caps)
        self.assertIn("dreame", caps)

        res_o = await device_hub.execute_device_action(
            device_id="oven", action_type="device_off", prop=None, value=None, params={}, main_module=fake_main, max_retries=0
        )
        self.assertTrue(res_o["confirmed"])

        res_d = await device_hub.execute_device_action(
            device_id="dreame", action_type="device_set_mode", prop="action", value="start", params={}, main_module=fake_main, max_retries=0
        )
        self.assertTrue(res_d["confirmed"])

    def test_sync1_mqtt_drops_out_of_order_stale_timestamp(self):
        ctrl = WaterHeaterController()
        ctrl._last_device = SimpleNamespace(dev_id="dev1", name="WH", model="JSQ")
        ctrl._last_services = {}
        ctrl._build_status = lambda dev, online, svcs, disc: {"online": online, "services": svcs}

        newer = json.dumps({"header": {"from": "/devices/dev1/services/preheat", "timestamp": 2000}, "body": {"data": {"enable": 1}}}).encode()
        older = json.dumps({"header": {"from": "/devices/dev1/services/preheat", "timestamp": 1000}, "body": {"data": {"enable": 0}}}).encode()

        ctrl._handle_mqtt_message("/t", newer)
        self.assertEqual(ctrl._last_services["preheat"]["enable"], 1)
        ctrl._handle_mqtt_message("/t", older)
        # Stale timestamp MUST be ignored
        self.assertEqual(ctrl._last_services["preheat"]["enable"], 1)

    def test_sec1_require_same_origin_blocks_cross_origin_allows_same_and_cli(self):
        # Cross-origin blocked
        req_bad = _make_request("POST", "/api/plug/command", {"host": "127.0.0.1:8765", "origin": "https://evil.example"})
        with self.assertRaises(HTTPException) as ctx:
            main.require_same_origin(req_bad)
        self.assertEqual(ctx.exception.status_code, 403)

        # Same-origin allowed
        req_ok = _make_request("POST", "/api/plug/command", {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765", "sec-fetch-site": "same-origin"})
        main.require_same_origin(req_ok)

        # CLI / token client without Origin allowed
        req_cli = _make_request("POST", "/api/plug/command", {"host": "127.0.0.1:8765"})
        main.require_same_origin(req_cli)

    async def test_sec2_aligenie_setup_masks_secrets_by_default(self):
        from app.routers import aligenie as ali_r
        orig_tok = ali_r._personal_webhook_token
        ali_r._personal_webhook_token = lambda: "abcdef1234567890"
        try:
            import os
            from fastapi import Response
            from unittest.mock import patch
            with patch.dict(os.environ, {"GREE_API_TOKEN": "unit-test-token-value"}):
                masked = await ali_r.aligenie_personal_setup(_make_request("GET", "/api/aligenie/personal/setup"), Response(), reveal=False)
                self.assertNotIn("abcdef1234567890", masked["header_value"])
                self.assertIn("***", masked["header_value"])
                revealed = await ali_r.aligenie_personal_setup(_make_request("GET", "/api/aligenie/personal/setup", {"x-api-token": "unit-test-token-value"}), Response(), reveal=True)
                self.assertEqual(revealed["header_value"], "abcdef1234567890")
        finally:
            ali_r._personal_webhook_token = orig_tok


if __name__ == "__main__":
    unittest.main()
