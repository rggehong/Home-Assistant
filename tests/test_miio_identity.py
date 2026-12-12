import asyncio
import hashlib
import json
import unittest
from unittest.mock import AsyncMock, patch

from app import miio_identity as identity
from app.aupu import AupuController, AupuError, AUPU_MAC, AUPU_MODEL, AUPU_IP
from app.plug import PlugController, PlugCommand, PLUG_MAC, PLUG_MODEL, PLUG_IP


NEW_IP = "192.168.0.221"
DID = 12345
TEST_TOKEN = bytes(range(16))


def hello(did=DID, ip=NEW_IP):
    header = identity.MIIO_HELLO[:8] + did.to_bytes(4, "big") + bytes(20)
    return header, (ip, identity.MIIO_PORT)


def result(rows, message_id=1000):
    clear = json.dumps({"id": message_id, "result": rows}).encode()
    size = 16 - len(clear) % 16
    data = AupuController._crypt(TEST_TOKEN, clear + bytes([size]) * size, True)
    header = b"\x21\x31" + (32 + len(data)).to_bytes(2, "big") + hello()[0][4:16]
    packet = header + hashlib.md5(header + TEST_TOKEN + data).digest() + data
    return packet, (NEW_IP, identity.MIIO_PORT)


class IdentityTests(unittest.TestCase):
    def test_cloud_selection_ignores_same_model_and_reassigned_ip(self):
        for controller, mac, model, old_ip in (
            (AupuController(), AUPU_MAC, AUPU_MODEL, AUPU_IP),
            (PlugController(), PLUG_MAC, PLUG_MODEL, PLUG_IP),
        ):
            correct = dict(did=DID, mac=mac.upper().replace(":", ""), model=model,
                           token=TEST_TOKEN, localip=NEW_IP)
            wrong = dict(correct, did=DID + 1, mac="123456789abc", localip=old_ip)
            bind = getattr(controller, "bind_from_cloud", None) or controller._select_cloud_device
            with self.subTest(model=model), patch.object(controller, "_load_config", return_value={}), \
                    patch.object(controller, "_save_config") as save:
                bind([wrong, correct], "cn")
                self.assertEqual(save.call_args.args[0]["did"], DID)
                save.reset_mock()
                if isinstance(controller, AupuController):
                    with self.assertRaises(AupuError):
                        bind([wrong], "cn")
                else:
                    self.assertFalse(bind([wrong], "cn"))
                save.assert_not_called()

    def test_ambiguous_cloud_identities_cannot_overwrite_a_binding(self):
        device = dict(did=DID, mac=PLUG_MAC, model=PLUG_MODEL, token=TEST_TOKEN)
        with self.assertRaises(AupuError):
            identity.select_device([device, device], "cn", PLUG_MAC, PLUG_MODEL, {})
        for change in ({"did": DID + 1}, {"mac": "123456789abc"}, {"model": "other"}):
            self.assertIsNone(identity.select_device(
                [{**device, **change}], "cn", PLUG_MAC, PLUG_MODEL, device))

    def test_only_hello_can_reach_an_unconfirmed_device(self):
        config = dict(token=TEST_TOKEN.hex(), did=str(DID), mac=PLUG_MAC, model=PLUG_MODEL)
        for packet, match in ((hello(DID + 1), True), (hello(), False), (hello(ip=PLUG_IP), True)):
            with patch.object(identity, "candidate_ips", return_value=[NEW_IP]), \
                    patch.object(identity, "neighbor_matches", return_value=match), \
                    patch("app.aupu.socket.socket") as make:
                sock = make.return_value.__enter__.return_value
                sock.recvfrom.return_value = packet
                with self.assertRaises(AupuError):
                    PlugController()._set(config, PlugCommand(on=True))
                sock.sendto.assert_called_once_with(identity.MIIO_HELLO, (NEW_IP, identity.MIIO_PORT))

    def test_candidate_fallback_and_verified_read_use_new_ip(self):
        for target, rows in (
            (PlugController(), [{"siid": 2, "piid": 1, "code": 0, "value": True}]),
            (AupuController(), [{"siid": 4, "piid": 2, "code": 0, "value": 2}]),
        ):
            config = {"token": TEST_TOKEN.hex(), "did": DID}
            with patch.object(identity, "candidate_ips", return_value=[PLUG_IP, NEW_IP]), \
                    patch.object(identity, "neighbor_matches", return_value=True), \
                    patch("app.aupu.time.time", return_value=1), patch("app.aupu.socket.socket") as make:
                sock = make.return_value.__enter__.return_value
                sock.recvfrom.side_effect = [hello(DID + 1, PLUG_IP), hello(), result(rows)]
                state = target._read(config)
                self.assertEqual(state["ip"], NEW_IP)
                self.assertEqual(sock.sendto.call_count, 3)
                self.assertEqual(sock.sendto.call_args.args[1], (NEW_IP, identity.MIIO_PORT))

    def test_unrelated_response_does_not_confirm_power(self):
        for packet in (result([{"value": True}], message_id=1010),
                       result([{"siid": 13, "piid": 1, "value": True}])):
            with patch.object(identity, "candidate_ips", return_value=[NEW_IP]), \
                    patch.object(identity, "neighbor_matches", return_value=True), \
                    patch("app.aupu.time.time", return_value=1), patch("app.aupu.socket.socket") as make:
                sock = make.return_value.__enter__.return_value
                sock.recvfrom.side_effect = [hello(), packet]
                with self.assertRaises(AupuError):
                    PlugController()._read({"token": TEST_TOKEN.hex(), "did": DID})


class PlugReadbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_retry_read_not_write(self):
        for final in (True, False):
            plug = PlugController()
            with patch.object(plug, "_load_config", return_value={"token": "mock"}), \
                    patch.object(plug, "_set") as send, \
                    patch.object(plug, "_read", side_effect=[
                        {"capabilities": ["on"], "on": False},
                        {"capabilities": ["on"], "on": final},
                    ]) as read, patch.object(asyncio, "sleep", AsyncMock()):
                if final:
                    self.assertTrue((await plug.command(PlugCommand(on=True)))["on"])
                else:
                    with self.assertRaises(AupuError):
                        await plug.command(PlugCommand(on=True))
                send.assert_called_once()
                self.assertEqual(read.call_count, 2)

    async def test_incomplete_set_ack_is_rejected(self):
        with patch.object(AupuController, "_miio_send", return_value=[]):
            with self.assertRaises(AupuError):
                PlugController()._set({"token": "mock"}, PlugCommand(on=False))
