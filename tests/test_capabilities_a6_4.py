"""A6-4 unit tests: complete device capability coverage across all devices."""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import tests._env  # noqa: F401
from app.automation import capabilities, device_hub


class DeviceCapabilitiesA64Tests(unittest.IsolatedAsyncioTestCase):
    def _fake_main(self) -> SimpleNamespace:
        return SimpleNamespace(
            registry=SimpleNamespace(
                cached=lambda: [
                    {
                        "id": "living",
                        "room": "客厅",
                        "capabilities": {"xfan": True, "turbo": True},
                    }
                ]
            ),
            sony_tv=SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "power": True, "volume": 20, "mute": False}),
                command=AsyncMock(return_value={"online": True, "power": True, "volume": 35, "mute": True}),
                launch_app=AsyncMock(return_value={"ok": True, "app": "bilibili"}),
                set_power_verified=AsyncMock(return_value={"online": True, "power": True}),
            ),
            hotata=SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "light": False, "disinfection": False, "motor_mode": 0}),
                command=AsyncMock(return_value={"online": True, "light": True, "disinfection": False, "motor_mode": 0}),
            ),
            ezviz=SimpleNamespace(
                status=AsyncMock(return_value={"configured": True, "cameras": [{"online": True}, {"online": False}]}),
            ),
            xiaomi_scale=SimpleNamespace(
                summary=lambda: {"latest_kg": 68.5, "count": 12, "latest_at": "2026-12-27T08:00:00Z"},
            ),
        )

    def test_all_13_static_plus_dynamic_ac_devices_registered(self):
        fake = self._fake_main()
        by_id = {d["device_id"]: d for d in device_hub.list_capabilities(fake)}
        for dev_id in (
            "aupu", "water-heater", "purifier", "opple", "plug", "tv",
            "hood", "oven", "dreame", "hotata", "ezviz", "xiaomi-scale",
            "ais-light", "ac:living",
        ):
            self.assertIn(dev_id, by_id)

        # AC step is 0.5 and xfan dynamically included
        ac_props = {p["key"]: p for p in by_id["ac:living"]["properties"]}
        self.assertEqual(ac_props["target_temperature"]["step"], 0.5)
        self.assertIn("xfan", ac_props)

        # ais-light is honestly marked unverified & read-only
        ais = by_id["ais-light"]
        self.assertEqual(ais["verification_status"], "unverified")
        self.assertEqual(ais["actions"], [])
        self.assertFalse(ais["properties"][0]["writable"])
        self.assertEqual(ais["properties"][0]["availability"], "unverified")

    async def test_tv_extended_actions(self):
        fake = self._fake_main()
        r_vol = await device_hub.execute_device_action(
            device_id="tv", action_type="device_set_value", prop="volume", value=35,
            params={}, main_module=fake, max_retries=0,
        )
        self.assertTrue(r_vol["confirmed"])

        r_mute = await device_hub.execute_device_action(
            device_id="tv", action_type="device_set_value", prop="mute", value=True,
            params={}, main_module=fake, max_retries=0,
        )
        self.assertTrue(r_mute["confirmed"])

        # Remote key sends IR/IP command without claiming state confirmation
        r_rem = await device_hub.execute_device_action(
            device_id="tv", action_type="device_set_mode", prop="remote", value="home",
            params={}, main_module=fake, max_retries=0,
        )
        self.assertTrue(r_rem["ok"])
        self.assertFalse(r_rem["confirmed"])

        r_app = await device_hub.execute_device_action(
            device_id="tv", action_type="device_set_mode", prop="launch_app", value="bilibili",
            params={}, main_module=fake, max_retries=0,
        )
        self.assertTrue(r_app["ok"])

        # Out-of-range volume blocked by registry before calling TV
        r_bad = await device_hub.execute_device_action(
            device_id="tv", action_type="device_set_value", prop="volume", value=150,
            params={}, main_module=fake, max_retries=0,
        )
        self.assertFalse(r_bad["ok"])

    async def test_hotata_uses_force_false_and_dispatches_commands(self):
        fake = self._fake_main()
        st = await device_hub.read_device_state("hotata", fake)
        self.assertTrue(st["online"])
        fake.hotata.status.assert_awaited_once_with(force=False)

        r_light = await device_hub.execute_device_action(
            device_id="hotata", action_type="device_set_value", prop="light", value=True,
            params={}, main_module=fake, max_retries=0,
        )
        self.assertTrue(r_light["confirmed"])

        r_bad = await device_hub.execute_device_action(
            device_id="hotata", action_type="device_set_mode", prop="action", value="fly",
            params={}, main_module=fake, max_retries=0,
        )
        self.assertFalse(r_bad["ok"])

    async def test_readonly_and_unverified_devices_block_writes(self):
        fake = self._fake_main()
        ez_state = await device_hub.read_device_state("ezviz", fake)
        self.assertEqual(ez_state["online_count"], 1)
        self.assertEqual(ez_state["total_count"], 2)
        self.assertFalse(ez_state["all_online"])

        sc_state = await device_hub.read_device_state("xiaomi-scale", fake)
        self.assertEqual(sc_state["latest_kg"], 68.5)
        self.assertEqual(sc_state["count"], 12)

        for dev_id, prop in (("ezviz", "all_online"), ("xiaomi-scale", "latest_kg"), ("ais-light", "power")):
            res = await device_hub.execute_device_action(
                device_id=dev_id, action_type="device_set_value", prop=prop, value=True,
                params={}, main_module=fake, max_retries=0,
            )
            self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
