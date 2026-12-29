"""P9-Fix regression tests: real device payload contracts + FastAPI TestClient integration."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app import main
from app.adapters.platform import AOSmithPurifierAdapter, MijiaPlugAdapter
from app.automation import device_hub
from app.domain.models import ActionCommand
from app.plug import PlugCommand


async def _asgi_request(
    app,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    """Zero-dependency ASGI integration client exercising real FastAPI routing & dependencies."""
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path.split("?", 1)[0],
        "raw_path": path.split("?", 1)[0].encode("latin-1"),
        "query_string": (path.split("?", 1)[1] if "?" in path else "").encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
    }
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    status_code = 500
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


REAL_PURIFIER_PAYLOAD = {
    "id": "aosmith-water-purifier",
    "name": "A.O.史密斯净水机",
    "model": "DR1600HF2",
    "online": True,
    "metrics": [
        {"key": "clean_tds", "label": "净水 TDS", "value": 20, "unit": ""},
        {"key": "raw_tds", "label": "原水 TDS", "value": 253, "unit": ""},
        {"key": "hot_water_temperature", "label": "热水温度", "value": 100, "unit": "℃"},
    ],
    "control": {
        "heating": True,
        "can_write": True,
        "keep_warm": {"value": 80, "can_write": True},
        "refill": {"value": "smart", "can_write": True},
    },
}

REAL_PLUG_PAYLOAD_ON = {
    "configured": True,
    "online": True,
    "ip": "192.168.0.145",
    "name": "米家智能插座 3",
    "on": True,
    "electric_power": 197,
    "energy_kwh": 0.42,
}

REAL_PLUG_PAYLOAD_OFF = {
    **REAL_PLUG_PAYLOAD_ON,
    "on": False,
    "electric_power": 0,
}


class TestP9FixesRealPayloadContracts(unittest.IsolatedAsyncioTestCase):
    async def test_bug_p9_01_purifier_list_metrics_in_device_hub_and_adapter(self):
        fake_main = SimpleNamespace(
            purifier=SimpleNamespace(status=AsyncMock(return_value=REAL_PURIFIER_PAYLOAD))
        )
        state = await device_hub.read_device_state("purifier", fake_main)
        self.assertTrue(state["online"])
        self.assertIs(state["heating"], True)
        self.assertEqual(state["tds"], 20)
        self.assertEqual(state["hot_water_temperature"], 100)
        self.assertEqual(state["keep_warm"], 80)
        self.assertEqual(state["refill"], "smart")

        adapter = AOSmithPurifierAdapter(fake_main.purifier)
        snap = await adapter.read_state("purifier", force=False)
        self.assertTrue(snap.online)
        self.assertEqual(snap.cached["tds"], 20)
        self.assertEqual(snap.cached["hot_water_temperature"], 100)

    async def test_bug_p9_02_plug_uses_real_on_field_and_electric_power(self):
        captured: list[PlugCommand] = []

        async def fake_cmd(cmd: PlugCommand):
            captured.append(cmd)
            self.assertIsNotNone(cmd.on, "PlugCommand.on must not be None (regression of PlugCommand(power=...) bug)")
            return REAL_PLUG_PAYLOAD_OFF if cmd.on is False else REAL_PLUG_PAYLOAD_ON

        fake_plug = SimpleNamespace(
            status=AsyncMock(return_value=REAL_PLUG_PAYLOAD_ON),
            command=fake_cmd,
        )
        fake_main = SimpleNamespace(plug=fake_plug)

        st = await device_hub.read_device_state("plug", fake_main)
        self.assertTrue(st["online"])
        self.assertIs(st["on"], True)
        self.assertIs(st["power"], True)
        self.assertEqual(st["power_w"], 197)
        self.assertEqual(st["electric_power"], 197)

        res = await device_hub.execute_device_action(
            device_id="plug",
            action_type="device_off",
            prop="power",
            value=False,
            params={},
            main_module=fake_main,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["confirmed"])
        self.assertEqual(captured[-1], PlugCommand(on=False))

        adapter = MijiaPlugAdapter(fake_plug)
        ares = await adapter.execute(ActionCommand(device_id="plug", action_type="device_on"))
        self.assertTrue(ares.ok)
        self.assertTrue(ares.confirmed)
        self.assertEqual(captured[-1], PlugCommand(on=True))

    async def test_bug_p9_05_xiaomi_scale_non_blocking_cached_status(self):
        # scan_seconds=0 must never invoke bluetoothctl
        with patch.object(main.xiaomi_scale, "_run_async", AsyncMock(side_effect=AssertionError("must not scan"))):
            res = await main.xiaomi_scale.status(scan_seconds=0)
            self.assertTrue(res["configured"])
            self.assertIn("mac", res)

    def test_bug_p9_03_smarthome_env_prefix_honored_in_modules(self):
        from app.plug import PlugController

        with patch.dict(os.environ, {"SMARTHOME_DATA_DIR": "/tmp/sh_test_data", "GREE_DATA_DIR": "/tmp/legacy_data"}, clear=False):
            ctrl = PlugController()
            self.assertEqual(str(ctrl.path), "/tmp/sh_test_data/plug.json")


class TestP9FastAPIHttpIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_http_health_auth_and_nonblocking_scale_via_asgi(self):
        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "test-p9-token"}, clear=False):
            status, _, raw = await _asgi_request(main.app, "GET", "/health")
            self.assertEqual(status, 200)
            body = json.loads(raw)
            self.assertTrue(body["ok"])
            self.assertGreaterEqual(body["adapter_count"], 12)

            # Unauthenticated protected API must return 401
            status_unauth, _, _ = await _asgi_request(main.app, "GET", "/api/xiaomi-scale")
            self.assertEqual(status_unauth, 401)

            # Authenticated GET /api/xiaomi-scale must return 200 immediately without scanning
            with patch.object(main.xiaomi_scale, "_run_async", AsyncMock(side_effect=AssertionError("must not scan"))):
                st_scale, _, raw_scale = await _asgi_request(
                    main.app, "GET", "/api/xiaomi-scale", headers={"X-Api-Token": "test-p9-token"}
                )
                self.assertEqual(st_scale, 200)
                self.assertTrue(json.loads(raw_scale)["configured"])

            # Cross-site browser write without API token must be blocked with 401/403
            st_csrf, _, _ = await _asgi_request(
                main.app,
                "POST",
                "/api/devices/fake/command",
                headers={
                    "Content-Type": "application/json",
                    "Sec-Fetch-Site": "cross-site",
                    "Origin": "https://evil.example",
                },
                body=b'{"power": true}',
            )
            self.assertIn(st_csrf, (401, 403))


if __name__ == "__main__":
    unittest.main()
