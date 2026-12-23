import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

from greeclimate.device import DeviceInfo
from greeclimate.network import Response

import tests._env  # noqa: F401
from app import main
from app.gree_feedback import ConfirmedDevice


class GreeFeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seed = "192.168.0.114"
        self.mac = "021020304050"
        self.extra = main.ExtraProps.ANTI_DIRECT.value
        self.info = DeviceInfo("192.168.0.30", 7000, self.mac, "mock")
        self.device = ConfirmedDevice(self.info)
        self.device.room_ip = self.seed
        self.device.response_timeout = 0.04
        self.enterContext(patch.dict(os.environ, {"GREE_TARGET_IPS": self.seed}))
        self.enterContext(patch.object(main, "identities", return_value={self.seed: self.mac}))
        self.registry = main.Registry()
        self.registry.devices[self.mac] = self.device

    def reply(self, *, mac=None, ip=None, cols=None, kind=None, power=1):
        fields = cols or self.device._columns
        values = {"Pow": power, "Mod": 1, "SetTem": 23, "TemRec": 1, "hid": "mock"}
        payload = {"t": kind or Response.DATA.value, "cols": fields,
                   "dat": [values.get(field, 0) for field in fields]}
        self.device.packet_received({"cid": mac or self.mac, "pack": payload},
                                    (ip or self.info.ip, self.info.port))

    async def test_reject_wrong_identity_echo_and_stale_data(self):
        async def send(message):
            self.reply(mac="021020304051")
            self.reply(ip="192.168.0.32")
            self.reply(kind="res")
            self.reply(cols=self.device._columns[::-1])
            self.assertFalse(self.device._waiting.done())
            self.reply()
        self.device.send = send
        await self.device.read_status(self.extra)
        state = main._serialize(self.device)
        self.assertTrue(state["online"])
        self.assertEqual(state["room"], "主卧")
        self.assertEqual(state["target_temperature"], 23.5)
        self.assertFalse(state["capabilities"]["auxiliary_heat"])

    async def test_timeout_cannot_turn_cached_status_into_success(self):
        self.device.send = AsyncMock(side_effect=lambda _: self.reply())
        await self.device.read_status(self.extra)
        self.device.send = AsyncMock()
        state, = await self.registry.refresh()
        self.assertFalse(state["online"])
        self.assertIn(self.seed, self.registry.missing_target_ips())

    async def test_mismatch_reads_twice_but_writes_only_once(self):
        self.device.send = AsyncMock()
        self.device.read_status = AsyncMock(return_value={"Pow": 0})
        with patch("app.gree_feedback.asyncio.sleep", AsyncMock()), self.assertRaises(ValueError):
            await self.device.set_verified({"Pow": 1}, self.extra)
        self.device.send.assert_awaited_once()
        self.assertEqual(self.device.read_status.await_count, 2)

    async def test_no_reissue_after_missing_write_response(self):
        self.registry.discover = AsyncMock()
        self.device.read_status = AsyncMock()
        self.device.set_verified = AsyncMock(side_effect=TimeoutError())
        with self.assertRaises(main.HTTPException) as error:
            await self.registry.command(self.mac, main.Command(power=False))
        self.assertEqual(error.exception.status_code, 504)
        self.device.set_verified.assert_awaited_once()
        self.registry.discover.assert_not_awaited()

    async def test_preflight_can_recover_moved_device_before_scheduled_shutdown(self):
        old = self.device
        old.read_status = AsyncMock(side_effect=TimeoutError())
        old.set_verified = AsyncMock()
        new = ConfirmedDevice(DeviceInfo("192.168.0.34", 7000, self.mac, "mock"))
        new.room_ip = self.seed
        new.read_status = AsyncMock()
        new.set_verified = AsyncMock()

        async def rediscover():
            async with self.registry._lock(self.mac):
                self.registry.devices[self.mac] = new

        self.registry.discover = rediscover
        with patch.object(main, "_serialize", return_value={"room": "主卧"}):
            await asyncio.wait_for(self.registry.command(self.mac, main.Command(power=False)), 1)
        old.set_verified.assert_not_awaited()
        new.set_verified.assert_awaited_once_with({"Pow": 0}, self.extra)
        self.assertFalse(self.registry.missing_target_ips())

    async def test_swing_without_optional_anti_direct_field(self):
        self.device.read_status = AsyncMock()
        self.device.set_verified = AsyncMock()
        with patch.object(main, "_serialize", return_value={}):
            await self.registry.command(self.mac, main.Command(vertical_swing="full"))
            self.assertNotIn(self.extra, self.device.set_verified.await_args.args[0])
            with self.assertRaises(main.HTTPException):
                await self.registry.command(self.mac, main.Command(anti_direct=True))
        self.device.set_verified.assert_awaited_once()

    def test_discovery_uses_identity_and_lan_not_recycled_ip(self):
        self.assertTrue(self.registry._accept(self.info))
        self.assertFalse(self.registry._accept(DeviceInfo(self.seed, 7000, "021020304051", "x")))
        self.assertFalse(self.registry._accept(DeviceInfo("192.168.1.30", 7000, self.mac, "x")))
        self.assertFalse(self.registry.missing_target_ips())

    def test_temperature_and_swing_mapping_validate_before_write(self):
        room = main.ROOMS[self.seed]
        values = main._desired_properties(room, main.Command(target_temperature=25.5, vertical_swing="full"))
        self.assertEqual((values["SetTem"], values["TemRec"], values[self.extra]), (25, 1, 0))
        for command in (main.Command(auxiliary_heat=True), main.Command(lower_outlet=True)):
            with self.assertRaises(main.HTTPException):
                main._desired_properties(room, command)
