"""Unit tests for Phase P3: Gree AC adapter extraction, auth module, and DI container."""
from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app import main
from app.adapters.gree.ac import (
    Command,
    GreeACAdapter,
    MODE_NAMES,
    ROOMS,
    Registry,
    registry as gree_registry,
)
from app.core import auth
from app.core.container import container, get_container
from app.domain.adapter import BaseDeviceAdapter
from app.domain.models import ActionCommand


class TestP3GreeAdapterAndContainer(unittest.IsolatedAsyncioTestCase):
    def test_backward_compatible_reexports_identity(self):
        self.assertIs(main.Registry, Registry)
        self.assertIs(main.Command, Command)
        self.assertIs(main.MODE_NAMES, MODE_NAMES)
        self.assertIs(main.ROOMS, ROOMS)
        self.assertIs(main.registry, gree_registry)
        self.assertIs(main.require_token, auth.require_token)
        self.assertIs(main.require_same_origin, auth.require_same_origin)
        self.assertEqual(main.app.title, "SmartHome Platform")

    def test_container_wired_with_gree_adapter_and_services(self):
        c = get_container()
        self.assertIs(c, container)
        self.assertIs(c.registry, main.registry)
        self.assertIsInstance(c.gree_adapter, BaseDeviceAdapter)
        self.assertIs(c.adapter_registry.resolve("gree:living"), c.gree_adapter)
        summary = c.summary()
        self.assertIn("gree", summary["adapters"])
        for svc in ("registry", "aupu", "purifier", "water_heater", "ezviz", "automation_engine", "timer_center"):
            self.assertIn(svc, summary["services"])

    async def test_gree_adapter_list_state_and_execute(self):
        fake_reg = Registry()
        fake_snap = {
            "id": "aabbccddeeff",
            "ip": "192.168.0.112",
            "mac": "aa:bb:cc:dd:ee:ff",
            "room": "客厅",
            "model_name": "KFR-72LW",
            "online": True,
            "power": True,
            "mode": "Heat",
            "target_temperature": 22.0,
            "capabilities": {"turbo": True},
        }
        fake_reg.cached = lambda: [fake_snap]
        fake_reg.command = AsyncMock(return_value={**fake_snap, "target_temperature": 24.0})
        adapter = GreeACAdapter(fake_reg)

        devices = await adapter.list_devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].device_id, "aabbccddeeff")
        self.assertEqual(devices[0].brand, "gree")
        self.assertEqual(devices[0].room, "客厅")

        snap = await adapter.read_state("aabbccddeeff")
        self.assertTrue(snap.online)
        self.assertEqual(snap.cached["target_temperature"], 22.0)

        res = await adapter.execute(
            ActionCommand(
                device_id="aabbccddeeff",
                action_type="device_set_value",
                property="target_temperature",
                value=24.0,
            )
        )
        self.assertTrue(res.ok)
        self.assertTrue(res.confirmed)
        self.assertEqual(res.state["target_temperature"], 24.0)
        fake_reg.command.assert_awaited_once_with("aabbccddeeff", Command(target_temperature=24.0))

        health = await adapter.health()
        self.assertEqual(health["adapter"], "gree")
        self.assertEqual(health["online"], 1)

    def test_auth_supports_smarthome_and_legacy_env_vars(self):
        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "new-tok", "GREE_API_TOKEN": "old-tok"}, clear=False):
            self.assertEqual(auth._api_token(), "new-tok")

        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "", "GREE_API_TOKEN": "legacy-tok"}, clear=False):
            self.assertEqual(auth._api_token(), "legacy-tok")

        req_ok = SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            url=SimpleNamespace(scheme="http", netloc="home.local"),
            headers={"sec-fetch-site": "same-origin", "origin": "http://home.local"},
        )
        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "tok"}, clear=False):
            auth.require_same_origin(req_ok)

        req_bad = SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            url=SimpleNamespace(scheme="http", netloc="home.local"),
            headers={"sec-fetch-site": "cross-site", "origin": "https://evil.example"},
        )
        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "tok"}, clear=False):
            with self.assertRaises(HTTPException) as ctx:
                auth.require_same_origin(req_bad)
            self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
