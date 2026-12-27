"""A6-3 unit tests: unified Device Capability Registry."""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import tests._env  # noqa: F401
from app.automation import capabilities, device_hub
from app.routers import automations


def _fake_main_with_acs() -> SimpleNamespace:
    return SimpleNamespace(
        registry=SimpleNamespace(
            cached=lambda: [
                {
                    "id": "living",
                    "room": "客厅",
                    "capabilities": {
                        "vertical_swing": ["full", "middle"],
                        "horizontal_swing": ["full", "center"],
                        "sleep": True,
                        "light": True,
                        "quiet": True,
                        "lower_outlet": True,
                        "anti_direct": False,
                        "turbo": True,
                        "health": False,
                    },
                },
                {
                    "id": "bedroom",
                    "room": "主卧",
                    "capabilities": {
                        "vertical_swing": ["full"],
                        "sleep": True,
                        "light": True,
                        "quiet": True,
                        "lower_outlet": False,
                        "anti_direct": True,
                        "turbo": False,
                        "health": True,
                    },
                },
            ]
        )
    )


class DeviceCapabilityRegistryA63Tests(unittest.IsolatedAsyncioTestCase):
    def test_flat_registry_contains_all_required_schema_fields(self):
        fake_main = _fake_main_with_acs()
        flat = capabilities.list_flat_capabilities(fake_main)
        self.assertGreaterEqual(len(flat), 35)
        required_keys = {
            "device_type",
            "device_id",
            "capability",
            "display_name",
            "property",
            "action",
            "event",
            "data_type",
            "allowed_values",
            "min",
            "max",
            "step",
            "unit",
            "readable",
            "writable",
            "trigger_supported",
            "condition_supported",
            "action_supported",
            "schedule_supported",
            "availability",
            "constraints",
            "confirmation_required",
            "safety_level",
            "verification_status",
        }
        for row in flat:
            self.assertTrue(required_keys.issubset(row.keys()), f"missing keys in {row}")

    def test_ac_dynamic_capabilities_never_fabricate_unsupported_flags(self):
        fake_main = _fake_main_with_acs()
        living = capabilities.get_device_spec("ac:living", fake_main)
        bedroom = capabilities.get_device_spec("ac:bedroom", fake_main)
        assert living is not None and bedroom is not None
        living_props = {c.property for c in living.capabilities}
        bedroom_props = {c.property for c in bedroom.capabilities}
        self.assertIn("lower_outlet", living_props)
        self.assertNotIn("anti_direct", living_props)
        self.assertIn("anti_direct", bedroom_props)
        self.assertNotIn("lower_outlet", bedroom_props)
        self.assertIn("health", bedroom_props)
        self.assertNotIn("health", living_props)

    def test_legacy_list_capabilities_backwards_compatible(self):
        fake_main = _fake_main_with_acs()
        devices = device_hub.list_capabilities(fake_main)
        by_id = {d["device_id"]: d for d in devices}
        for expected in ("aupu", "water-heater", "purifier", "opple", "plug", "tv", "hood", "oven", "dreame", "ac:living", "ac:bedroom"):
            self.assertIn(expected, by_id)
            self.assertIn("properties", by_id[expected])
            self.assertIn("actions", by_id[expected])
        # Oven safety metadata exposed accurately
        oven_action = next(p for p in by_id["oven"]["properties"] if p["key"] == "action")
        self.assertEqual(oven_action["safety_level"], "high")
        self.assertTrue(oven_action["confirmation_required"])
        self.assertIn("cooking_requires_door_closed", oven_action["constraints"])
        # Shared exports remain valid on device_hub
        self.assertEqual(device_hub.OVEN_ACTIONS, capabilities.OVEN_ACTIONS)
        self.assertEqual(device_hub.DREAME_ACTIONS, capabilities.DREAME_ACTIONS)

    async def test_execute_action_rejects_readonly_and_out_of_range_values(self):
        fake_main = _fake_main_with_acs()
        fake_main.water_heater = SimpleNamespace(status=AsyncMock(), command=AsyncMock())

        # Read-only property rejected before touching controller
        res_ro = await device_hub.execute_device_action(
            device_id="water-heater",
            action_type="device_set_value",
            prop="burning",
            value=True,
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res_ro["ok"])
        self.assertIn("只读", res_ro["error"])
        fake_main.water_heater.command.assert_not_awaited()

        # Out-of-range temperature rejected before touching controller
        res_hi = await device_hub.execute_device_action(
            device_id="water-heater",
            action_type="device_set_value",
            prop="target_temperature",
            value=99,
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res_hi["ok"])
        self.assertIn("不能高于", res_hi["error"])
        fake_main.water_heater.command.assert_not_awaited()

        # Unknown enum action rejected before touching controller
        fake_main.dreame = SimpleNamespace(status=AsyncMock(), command=AsyncMock())
        res_enum = await device_hub.execute_device_action(
            device_id="dreame",
            action_type="device_set_mode",
            prop="action",
            value="self_destruct",
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res_enum["ok"])
        self.assertIn("不支持取值", res_enum["error"])
        fake_main.dreame.command.assert_not_awaited()

    async def test_api_capabilities_endpoint_payload(self):
        payload = await automations.get_device_capability_registry()
        self.assertEqual(payload["version"], capabilities.REGISTRY_VERSION)
        self.assertIn("devices", payload)
        self.assertIn("capabilities", payload)
        self.assertIn("summary", payload)
        self.assertEqual(payload["summary"]["capability_count"], len(payload["capabilities"]))
        self.assertGreater(payload["summary"]["writable_count"], 0)
        self.assertGreater(payload["summary"]["schedulable_count"], 0)


if __name__ == "__main__":
    unittest.main()
