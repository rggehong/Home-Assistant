"""Isolated contract tests for the DR1600HF2 heater switch."""

import asyncio
import json
import tempfile
from pathlib import Path
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.purifier import AuthorizationExpired, PurifierCommand, PurifierControlError, PurifierController
from app.purifier_data import CHINA


HOME = "/appDevice/getHomepageV2"
DETAIL = "/appDevice/getDeviceCurrInfo"
WRITE = "/device/invokeMethod"
MODEL = "DR1600HF2"


class PurifierControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ctrl = PurifierController()
        self.ctrl.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "purifier.json"
        self.cloud = self.ctrl._request = AsyncMock()
        self.auth = {"user_id": "mock-user", "family_id": "mock-family", "token": "mock-auth"}
        self.config = self.enterContext(patch.object(self.ctrl, "_load_config", return_value=self.auth))
        self.enterContext(patch.object(self.ctrl, "_save_config"))
        self.t = datetime.now(CHINA).replace(microsecond=0)

    def detail(self, heater=0, *, age=5, dev_id="fixture-device", model=MODEL, role=1,
               category=21, online=1, **extra):
        report = {
            "profile": {
                "deviceId": dev_id, "deviceType": model, "productType": category,
                "eventTime": (self.t - timedelta(seconds=age)).strftime("%Y-%m-%d %H:%M:%S"),
            },
            "events": [{
                "identifier": "post", "outputData": {
                    "heating": heater, "powerStatus": 1, "childLockStatus": 0,
                    "errorCode": 0, "hotWaterTemp": 42, **extra,
                },
            }],
        }
        return {"status": 200, "info": {
            "deviceId": dev_id, "productModel": model, "productMajorClassCode": category,
            "roleType": role, "devState": online,
            "appDeviceStatusInfoEntity": {"statusInfo": json.dumps(report)},
        }}, ""

    def home(self, *devices):
        devices = devices or ("fixture-device",)
        return {"status": 200, "info": {"devInfoItemInfoList": [
            {"deviceId": dev, "productModel": MODEL, "deviceCategory": 21, "devState": 1}
            for dev in devices
        ]}}, ""

    def paths(self):
        return [call.args[0] for call in self.cloud.await_args_list]

    async def perform(self, enabled):
        with patch("app.purifier.asyncio.sleep", new_callable=AsyncMock):
            return await self.ctrl.set_heating(enabled)

    def test_payload_must_be_a_strict_boolean_and_cannot_select_device(self):
        self.assertIs(PurifierCommand.model_validate({"heating": False}).heating, False)
        for bad in ({}, {"heating": "true"}, {"heating": 1}, {"heating": False, "deviceId": "d2"}):
            with self.subTest(payload=bad), self.assertRaises(ValidationError):
                PurifierCommand.model_validate(bad)

    def test_extra_settings_have_closed_fixed_ranges(self):
        for bad in ({"keep_warm": 95}, {"keep_warm": "98"}, {"refill": "dispense"},
                    {"heating": None}, {"keep_warm": 80, "refill": "smart"},
                    {"heating": True, "keep_warm": None}):
            with self.subTest(payload=bad), self.assertRaises(ValidationError):
                PurifierCommand.model_validate(bad)
        self.assertEqual(PurifierCommand(keep_warm=90).target(), ("keep_warm", 90))
        self.assertEqual(PurifierCommand(refill="empty_tank").target(), ("refill", "empty_tank"))

    async def test_keep_warm_uses_model_specific_code_and_actual_readback(self):
        self.cloud.side_effect = [self.home(), self.detail(1, warmModel=1),
                                  ({"status": 200}, ""), self.detail(1, warmModel=4, age=0)]
        with patch("app.purifier.asyncio.sleep", new_callable=AsyncMock):
            result = await self.ctrl.set_control(PurifierCommand(keep_warm=90))
        self.assertEqual(result["result"], "confirmed")
        self.assertEqual(result["status"]["control"]["keep_warm"]["value"], 90)
        payload = json.loads(self.cloud.await_args_list[2].args[1]["payLoad"])
        self.assertEqual(payload["service"], {"identifier": "KeepWarmModeSet",
                                               "inputData": {"CommandValue": "4"}})

    async def test_refill_setting_not_water_dispensing(self):
        self.cloud.side_effect = [self.home(), self.detail(1, addWaterMode=3),
                                  ({"status": 200}, ""), self.detail(1, addWaterMode=1, age=0)]
        with patch("app.purifier.asyncio.sleep", new_callable=AsyncMock):
            result = await self.ctrl.set_control(PurifierCommand(refill="empty_tank"))
        self.assertEqual(result["result"], "confirmed")
        self.assertEqual(result["status"]["control"]["refill"]["value"], "empty_tank")
        payload = json.loads(self.cloud.await_args_list[2].args[1]["payLoad"])
        self.assertEqual(payload["service"], {"identifier": "AddWaterModeSet",
                                               "inputData": {"CommandValue": "1"}})

    async def test_keep_warm_and_refill_require_heating_enabled_and_supported_readings(self):
        for command in (PurifierCommand(keep_warm=98), PurifierCommand(refill="smart")):
            for current in (self.detail(0, warmModel=1, addWaterMode=1),
                            self.detail(1, warmModel=255, addWaterMode=255)):
                with self.subTest(command=command, current=current):
                    self.cloud.reset_mock()
                    self.cloud.side_effect = [self.home(), current]
                    with self.assertRaises(PurifierControlError):
                        await self.ctrl.set_control(command)
                    self.assertEqual(self.paths(), [HOME, DETAIL])

    async def test_no_family_or_ambiguous_devices_blocks_before_vendor_write(self):
        with patch.object(self.ctrl, "_load_config", return_value={"token": "fixture"}):
            with self.assertRaises(PurifierControlError):
                await self.perform(True)
        self.cloud.assert_not_awaited()
        self.cloud.return_value = self.home("fixture-device", "other-device")
        with self.assertRaises(PurifierControlError):
            await self.perform(True)
        self.assertEqual(self.paths(), [HOME])

    async def test_identity_account_and_device_state_must_allow_control(self):
        for options in (
            {"model": "DR1800HF2"}, {"dev_id": "different-device"}, {"category": 18},
            {"role": 2}, {"online": 0}, {"online": None}, {"powerStatus": 0},
            {"childLockStatus": 1}, {"errorCode": 5}, {"alarm2": 1}, {"age": 86401},
            {"heater": None},
        ):
            with self.subTest(options=options):
                self.cloud.reset_mock()
                self.cloud.side_effect = [self.home(), self.detail(**options)]
                with self.assertRaises(PurifierControlError):
                    await self.perform(True)
                self.assertEqual(self.paths(), [HOME, DETAIL])

    async def test_expired_authorization_never_attempts_a_write(self):
        self.cloud.side_effect = [self.home(), AuthorizationExpired("private fixture error")]
        with self.assertRaises(PurifierControlError) as failure:
            await self.perform(True)
        self.assertNotIn("private fixture", str(failure.exception))
        self.assertEqual(self.paths(), [HOME, DETAIL])

    async def test_confirmed_only_with_new_report_from_same_device(self):
        self.cloud.side_effect = [self.home(), self.detail(), ({"status": 200}, ""), self.detail(1, age=0)]
        result = await self.perform(True)
        self.assertEqual(result["result"], "confirmed")
        self.assertIs(result["status"]["control"]["heating"], True)
        self.assertEqual(self.paths(), [HOME, DETAIL, WRITE, DETAIL])
        command = self.cloud.await_args_list[2].args[1]
        self.assertEqual(command["familyId"], self.auth["family_id"])
        self.assertEqual(command["userId"], self.auth["user_id"])
        packet = json.loads(command["payLoad"])
        self.assertEqual(packet["profile"], {"deviceId": "fixture-device", "productType": 21, "deviceType": MODEL})
        self.assertEqual(packet["service"]["inputData"]["CommandValue"], "1")

    async def test_redundant_target_does_not_write(self):
        self.cloud.side_effect = [self.home(), self.detail(1)]
        result = await self.perform(True)
        self.assertEqual(result["result"], "unchanged")
        self.assertEqual(self.paths(), [HOME, DETAIL])

    async def test_same_timestamp_even_at_target_does_not_confirm(self):
        self.cloud.side_effect = [
            self.home(), self.detail(1), ({"status": 200}, ""), *[self.detail(0)] * 3,
        ]
        result = await self.perform(False)
        self.assertEqual(result["result"], "unconfirmed")
        self.assertIs(result["status"]["control"]["can_write"], False)
        self.assertEqual(self.paths().count(WRITE), 1)
        with self.assertRaises(PurifierControlError):
            await self.perform(False)
        self.assertEqual(self.paths().count(WRITE), 1)

    async def test_timed_out_write_reads_back_instead_of_resending(self):
        self.cloud.side_effect = [
            self.home(), self.detail(1), TimeoutError(), self.detail(0, age=0),
        ]
        result = await self.perform(False)
        self.assertEqual(result["result"], "confirmed")
        self.assertEqual(self.paths(), [HOME, DETAIL, WRITE, DETAIL])
        self.assertIs(result["status"]["control"]["heating"], False)

    async def test_readback_from_another_device_cannot_confirm(self):
        self.cloud.side_effect = [
            self.home(), self.detail(), ({"status": 200}, ""),
            self.detail(1, age=0, dev_id="different-device"),
        ]
        result = await self.perform(True)
        self.assertEqual(result["result"], "unconfirmed")
        self.assertEqual(self.paths().count(WRITE), 1)

    async def test_simultaneous_operation_stops_before_duplicate_write(self):
        polling = asyncio.Event()
        released = asyncio.Event()

        async def responses(path, *args):
            if path == HOME:
                polling.set()
                await released.wait()
                return self.home()
            return self.detail(1)

        self.cloud.side_effect = responses
        first = asyncio.create_task(self.ctrl.set_heating(True))
        try:
            await asyncio.wait_for(polling.wait(), timeout=1)
            with self.assertRaises(PurifierControlError):
                await self.ctrl.set_heating(False)
        finally:
            released.set()
            result = await first
        self.assertEqual(result["result"], "unchanged")
        self.assertEqual(self.paths(), [HOME, DETAIL])

    async def test_event_driven_report_over_30_min_still_allows_control(self):
        self.cloud.side_effect = [
            self.home(), self.detail(0, age=4000),
            ({"status": 200}, ""), self.detail(1, age=0),
        ]
        result = await self.perform(True)
        self.assertEqual(result["result"], "confirmed")
        self.assertIs(result["status"]["control"]["heating"], True)

    async def test_explicit_rejection_does_not_lock_controls_for_30s(self):
        self.cloud.side_effect = [
            self.home(), self.detail(0),
            ({"status": 500, "msg": "busy"}, ""),
        ]
        result = await self.perform(True)
        self.assertEqual(result["result"], "rejected")
        self.assertIs(result["status"]["control"]["can_write"], True)
        self.assertEqual(self.ctrl._control_wait_until, 0)
