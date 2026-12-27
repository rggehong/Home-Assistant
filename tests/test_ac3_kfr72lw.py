"""AC-3 unit tests: KFR-72LW mode constraints, verified AssHt tri-state, and diagnostics."""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from fastapi import HTTPException

import tests._env  # noqa: F401
from app import main
from app.automation import capabilities, device_hub


class AC3Kfr72lwTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.living_room = main.ROOMS["192.168.0.112"]
        self.bedroom_room = main.ROOMS["192.168.0.114"]

    def test_ass_heat_tri_state_mapping_living_only(self):
        # Living room KFR-72LW supports AssHt 0/1/2 in heat mode
        self.assertEqual(
            main._desired_properties(self.living_room, main.Command(auxiliary_heat_mode="off"), current_mode="Heat")["AssHt"],
            0,
        )
        self.assertEqual(
            main._desired_properties(self.living_room, main.Command(auxiliary_heat_mode="on"), current_mode="Heat")["AssHt"],
            1,
        )
        self.assertEqual(
            main._desired_properties(self.living_room, main.Command(auxiliary_heat_mode="auto"), current_mode="Heat")["AssHt"],
            2,
        )
        self.assertEqual(
            main._desired_properties(self.living_room, main.Command(auxiliary_heat=True), current_mode="Heat")["AssHt"],
            1,
        )
        self.assertEqual(
            main._desired_properties(self.living_room, main.Command(auxiliary_heat=False), current_mode="Heat")["AssHt"],
            0,
        )
        # Bedroom KFR-35GW MUST remain protected with HTTP 422
        for cmd in (main.Command(auxiliary_heat=True), main.Command(auxiliary_heat_mode="auto")):
            with self.assertRaises(HTTPException) as ctx:
                main._desired_properties(self.bedroom_room, cmd, current_mode="Heat")
            self.assertEqual(ctx.exception.status_code, 422)

    def test_kfr72lw_mode_constraints_enforced(self):
        illegal_cases = [
            ("auto", main.Command(target_temperature=24)),
            ("auto", main.Command(sleep=True)),
            ("auto", main.Command(quiet=True)),
            ("auto", main.Command(turbo=True)),
            ("auto", main.Command(auxiliary_heat_mode="on")),
            ("dry", main.Command(fan_speed="high")),
            ("dry", main.Command(fan_speed="auto")),
            ("dry", main.Command(sleep=True)),
            ("dry", main.Command(quiet=True)),
            ("dry", main.Command(turbo=True)),
            ("dry", main.Command(auxiliary_heat_mode="auto")),
            ("fan", main.Command(sleep=True)),
            ("fan", main.Command(quiet=True)),
            ("fan", main.Command(turbo=True)),
            ("fan", main.Command(auxiliary_heat_mode="on")),
            ("cool", main.Command(auxiliary_heat_mode="on")),
            ("heat", main.Command(quiet=True, turbo=True)),
        ]
        for cur_mode, cmd in illegal_cases:
            with self.assertRaises(HTTPException, msg=f"expected 422 for {cur_mode} + {cmd}") as ctx:
                main._desired_properties(self.living_room, cmd, current_mode=cur_mode)
            self.assertEqual(ctx.exception.status_code, 422)

        # Dry mode permits low fan speed explicitly
        ok_dry = main._desired_properties(self.living_room, main.Command(fan_speed="low"), current_mode="dry")
        self.assertEqual(ok_dry["WdSpd"], 1)

        # Quiet clears Turbo and Turbo clears Quiet on KFR-72LW
        q_res = main._desired_properties(self.living_room, main.Command(quiet=True), current_mode="cool")
        self.assertEqual(q_res["Quiet"], 2)
        self.assertEqual(q_res["Tur"], 0)
        t_res = main._desired_properties(self.living_room, main.Command(turbo=True), current_mode="heat")
        self.assertEqual(t_res["Tur"], 1)
        self.assertEqual(t_res["Quiet"], 0)

        # Bedroom KFR-35GW is NOT restricted by KFR-72LW profile
        b_res = main._desired_properties(self.bedroom_room, main.Command(target_temperature=25), current_mode="auto")
        self.assertEqual(b_res["SetTem"], 25)

    def test_extra_status_keys_isolated_to_living_room(self):
        living_keys = main._extra_status(self.living_room)
        self.assertIsInstance(living_keys, tuple)
        for k in ("UDFanPort", "AssHt", "Defrost", "AutoClean", "TmrOn", "TmrOff"):
            self.assertIn(k, living_keys)
        self.assertEqual(main._extra_status(self.bedroom_room), "AntiDirectBlow")

    def test_capabilities_expose_assht_and_diagnostics_for_living_only(self):
        fake = SimpleNamespace(
            registry=SimpleNamespace(
                cached=lambda: [
                    {
                        "id": "living",
                        "room": "客厅",
                        "capabilities": {
                            "xfan": True,
                            "turbo": True,
                            "quiet": True,
                            "sleep": True,
                            "auxiliary_heat_tri_state": True,
                            "defrost_status": True,
                            "auto_clean_status": True,
                            "mode_constraints": True,
                        },
                    },
                    {
                        "id": "bedroom",
                        "room": "主卧",
                        "capabilities": {"turbo": True, "quiet": True, "sleep": True},
                    },
                ]
            )
        )
        living_spec = capabilities.get_device_spec("ac:living", fake)
        bedroom_spec = capabilities.get_device_spec("ac:bedroom", fake)
        assert living_spec is not None and bedroom_spec is not None
        l_props = {c.property for c in living_spec.capabilities}
        b_props = {c.property for c in bedroom_spec.capabilities}
        for k in ("auxiliary_heat_mode", "defrost", "auto_clean", "steady_heat", "xfan"):
            self.assertIn(k, l_props)
            self.assertNotIn(k, b_props)

    async def test_device_hub_blocks_illegal_kfr72lw_mode_action(self):
        fake_cmd = AsyncMock(return_value={"auxiliary_heat_mode": "auto"})
        fake_main = SimpleNamespace(
            Command=main.Command,
            registry=SimpleNamespace(
                cached=lambda: [
                    {
                        "id": "living",
                        "room": "客厅",
                        "online": True,
                        "mode": "Dry",
                        "capabilities": {"mode_constraints": True, "auxiliary_heat_tri_state": True},
                    }
                ],
                command=fake_cmd,
            ),
        )
        res_bad = await device_hub.execute_device_action(
            device_id="ac:living",
            action_type="device_set_value",
            prop="fan_speed",
            value="high",
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res_bad["ok"])
        self.assertIn("除湿", res_bad["error"])
        fake_cmd.assert_not_awaited()

        res_aux_bad = await device_hub.execute_device_action(
            device_id="ac:living",
            action_type="device_set_mode",
            prop="auxiliary_heat_mode",
            value="auto",
            params={},
            main_module=fake_main,
            max_retries=0,
        )
        self.assertFalse(res_aux_bad["ok"])
        self.assertIn("制热", res_aux_bad["error"])
        fake_cmd.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
