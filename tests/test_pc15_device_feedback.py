"""PC15: observe driver readbacks, never write receipts or simulated state."""
import unittest
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from tests import _env  # Keep module-level stores outside the working tree.
from app import realtime
from app.aupu import AupuCommand, AupuController
from app.ezviz_cloud import EzvizCloudClient
from app.plug import PlugCommand, PlugController
from app.miio_identity import AupuError
from app.ailink_kitchen import _observe_readback


class Feedback(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.observe = self.enterContext(patch.object(realtime, "observe"))
        self.enterContext(patch("asyncio.sleep", new_callable=AsyncMock))

    def local(self, device):
        self.enterContext(patch.object(device, "_load_config", return_value={"token": object()}))
        self.enterContext(patch.object(device, "_set"))
        return self.enterContext(patch.object(device, "_read"))

    async def test_plug_rejected_and_mismatched_readback_not_reported(self):
        plug = PlugController()
        read = self.local(plug)
        read.side_effect = [AupuError("offline"), {"online": True, "on": False, "capabilities": ["on"]}]
        with self.assertRaises(AupuError):
            await plug.command(PlugCommand(on=True))
        self.observe.assert_not_called()

    async def test_bath_heater_publishes_final_read_not_first_transition(self):
        heater = AupuController()
        read = self.local(heater)
        state = {"online": True, "mode": 1, "light": False}
        read.side_effect = [{"online": True, "mode": 0}, state]
        self.assertEqual(await heater.command(AupuCommand(mode=1)), state)
        self.assertEqual(self.observe.call_count, 1)
        self.assertEqual(self.observe.call_args.args, ("aupu", state))

    def test_oven_does_not_publish_pre_command_fallback_or_missing_temperature(self):
        snap = {"online": True, "temperature": 200, "door_open": None, "power": True}
        _observe_readback("oven", {"devState": 1}, snap, 1)
        self.observe.assert_not_called()
        fresh = {"devState": 1, "statusInfo": {"events": [{"identifier": "post", "outputData": {"powerStatus": 1}}]}}
        _observe_readback("oven", fresh, snap, 2)
        self.assertEqual(self.observe.call_args.args, ("oven", {"online": True, "power": True, "door_open": None}))

    async def test_cloud_switch_ack_and_real_privacy_status_disagree(self):
        cloud = EzvizCloudClient(store=Mock())
        self.enterContext(patch.object(type(cloud), "configured", new_callable=PropertyMock, return_value=True))
        self.enterContext(patch.object(cloud, "bind_cameras"))
        cloud._cam_serial_map = {"room": "fixture"}
        cloud.api_call = AsyncMock(side_effect=[
            {"code": "200"},  # set ACK is not a state report
            {"code": "200", "data": [{"deviceSerial": "fixture", "status": 1}]},
            {"code": "200", "data": {}},
            {"code": "200", "data": {"diskNum": 1}},
            {"code": "200", "data": {"enable": 1}},
            {"code": "200", "data": {"enable": 0}},
        ])
        with patch.object(realtime, "invalidate_privacy", wraps=realtime.invalidate_privacy) as invalidate:
            self.enterContext(patch.object(realtime, "DEVICES", {}))
            await cloud.set_privacy("room", "门口", False)
            invalidate.assert_called_once_with("ezviz:room")
            pending = realtime.snapshot(lambda _: True)["devices"]["ezviz:room"]
            self.assertEqual(pending["quality"], "unknown")
            self.assertIsNone(pending["state"]["privacy_mask"])
        self.observe.assert_not_called()
        await cloud.sync((), force=True)
        self.assertEqual(cloud.api_call.await_count, 6)
        self.assertEqual(self.observe.call_args.args, ("ezviz:room", {
            "online": None, "cloud_online": True, "privacy_mask": True, "indicator_light": False, "sd_card_ok": True}))
