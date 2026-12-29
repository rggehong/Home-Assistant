"""Tests for A.O. Smith AI-LiNK Range Hood and Steam Oven controllers."""
from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.ailink_kitchen import (
    HOOD_MODEL,
    OVEN_MODEL,
    KitchenApplianceError,
    RangeHoodCommand,
    RangeHoodController,
    SteamOvenCommand,
    SteamOvenController,
)


def _hood_detail(dev_state=1, power=0, wind=0, light=0, delay=0, error_code=0):
    status_info = json.dumps({
        "profile": {
            "deviceType": HOOD_MODEL,
            "deviceId": "849DC2910B6C",
            "eventTime": "2026-12-25 20:00:00",
        },
        "events": [{
            "identifier": "post",
            "outputData": {
                "powerStatus": power,
                "windSpeed": wind,
                "windMax": 4,
                "light": light,
                "delayTime": delay,
                "linkStatus": 1,
                "changeAirOnOff": 0,
                "lockScreen": 0,
                "runTime": 187,
                "windVolume": 18,
                "errorCode": error_code,
            },
        }],
    })
    return {
        "deviceId": "849DC2910B6C",
        "productModel": HOOD_MODEL,
        "deviceCategory": "18",
        "devState": dev_state,
        "appDeviceStatusInfoEntity": {"statusInfo": status_info},
        "appSpaceDeviceMappingEntity": {"deviceName": "油烟机", "roomName": "厨房"},
    }


def _oven_detail(dev_state=1, power=0, status=0, work_model=0, temp=180, rem=20, door=0, descaling=0, error="0"):
    status_info = json.dumps({
        "profile": {
            "deviceType": OVEN_MODEL,
            "deviceId": "v_849DC2CBD6A2",
            "eventTime": "2026-12-25 20:00:00",
        },
        "events": [{
            "identifier": "post",
            "outputData": {
                "powerStatus": power,
                "deviceStatus": status,
                "workModel": work_model,
                "temperature": temp,
                "remainingTime": rem,
                "lightStatus": 0,
                "doorStatus": door,
                "waterTankOnOff": 0,
                "hotStatus": 0,
                "descalingStatus": descaling,
                "errorCode": error,
                "errorStatus": 0,
                "humidifyStatus": 0,
                "linkStatus": 0,
                "subscribeEndTime": 0,
                "menuNumber": "0",
                "waterAutoStatus": 0,
            },
        }],
    })
    return {
        "deviceId": "v_849DC2CBD6A2",
        "productModel": OVEN_MODEL,
        "deviceCategory": "39",
        "devState": dev_state,
        "appDeviceStatusInfoEntity": {"statusInfo": status_info},
        "appSpaceDeviceMappingEntity": {"deviceName": "蒸烤箱", "roomName": "厨房"},
    }


class AiLinkKitchenTests(unittest.IsolatedAsyncioTestCase):
    def test_command_validation(self):
        with self.assertRaises(ValidationError):
            RangeHoodCommand()
        with self.assertRaises(ValidationError):
            RangeHoodCommand(power=True, light=True)
        with self.assertRaises(ValidationError):
            SteamOvenCommand(action="start", work_model=4, temperature=200)  # 纯蒸 max 100℃
        cmd = SteamOvenCommand(action="start", work_model=4)
        self.assertEqual(cmd.temperature, 100)
        self.assertEqual(cmd.minutes, 20)

    async def test_hood_status_and_wind_command(self):
        ctrl = RangeHoodController()
        cfg = {"user_id": "u1", "family_id": "f1", "token": "tok"}
        d_idle = _hood_detail(wind=0)
        d_mid = _hood_detail(power=1, wind=2)

        with patch("app.ailink_kitchen.purifier._load_config", return_value=cfg), \
             patch("app.ailink_kitchen._find_ailink_device", AsyncMock(return_value=(d_idle, d_idle))), \
             patch("app.ailink_kitchen._invoke_ailink", AsyncMock()) as invoke_mock, \
             patch("app.ailink_kitchen.purifier._read_cloud", AsyncMock(return_value=d_mid)), \
             patch("app.ailink_kitchen.asyncio.sleep", AsyncMock()):
            st = await ctrl.status()
            self.assertTrue(st["online"])
            self.assertEqual(st["wind_label"], "关闭")
            self.assertEqual(st["run_hours"], 187)

            updated = await ctrl.command(RangeHoodCommand(wind_speed=2))
            self.assertTrue(updated["power"])
            self.assertEqual(updated["wind_speed"], 2)
            self.assertEqual(updated["wind_label"], "中速")
            invoke_mock.assert_awaited_once()
            args = invoke_mock.await_args.args
            self.assertEqual(args[3], "WindSpeedSet")
            self.assertEqual(args[4], {"CommandValue": "2"})

    async def test_oven_unknown_door_cannot_resume(self):
        for value in (None, "?", 2, -1, 0.5):
            detail = _oven_detail(door=value)
            oven = SteamOvenController()
            self.assertIsNone(oven._snapshot(detail, detail)["door_open"])
            with patch("app.ailink_kitchen.purifier._load_config", return_value=dict.fromkeys(
                    ("user_id", "family_id", "token"), True)), patch(
                    "app.ailink_kitchen._find_ailink_device", AsyncMock(return_value=(detail, detail))), patch(
                    "app.ailink_kitchen._invoke_ailink", AsyncMock()) as invoke:
                with self.assertRaisesRegex(KitchenApplianceError, "炉门"):
                    await oven.command(SteamOvenCommand(action="resume"))
                invoke.assert_not_awaited()

    async def test_oven_blocks_start_when_door_open_and_sends_set_payload_when_closed(self):
        ctrl = SteamOvenController()
        cfg = {"user_id": "u1", "family_id": "f1", "token": "tok"}
        d_open = _oven_detail(door=1, descaling=1)

        with patch("app.ailink_kitchen.purifier._load_config", return_value=cfg), \
             patch("app.ailink_kitchen._find_ailink_device", AsyncMock(return_value=(d_open, d_open))):
            st = await ctrl.status()
            self.assertTrue(st["door_open"])
            self.assertTrue(st["descaling_needed"])
            with self.assertRaises(KitchenApplianceError):
                await ctrl.command(SteamOvenCommand(action="start", work_model=4, temperature=100, minutes=15))

        d_closed = _oven_detail(door=0)
        d_running = _oven_detail(power=1, status=1, work_model=4, temp=100, rem=15, door=0)
        with patch("app.ailink_kitchen.purifier._load_config", return_value=cfg), \
             patch("app.ailink_kitchen._find_ailink_device", AsyncMock(return_value=(d_closed, d_closed))), \
             patch("app.ailink_kitchen._invoke_ailink", AsyncMock()) as invoke_mock, \
             patch("app.ailink_kitchen.purifier._read_cloud", AsyncMock(return_value=d_running)), \
             patch("app.ailink_kitchen.asyncio.sleep", AsyncMock()):
            res = await ctrl.command(SteamOvenCommand(action="start", work_model=4, temperature=100, minutes=15))
            self.assertEqual(res["device_status"], 1)
            self.assertEqual(res["work_model_name"], "纯蒸")
            args = invoke_mock.await_args.args
            self.assertEqual(args[3], "SetSteamOven")
            self.assertEqual(args[4]["workModel"], "4")
            self.assertEqual(args[4]["temperature"], "100")
            self.assertEqual(args[4]["remainingTime"], "15")


if __name__ == "__main__":
    unittest.main()
