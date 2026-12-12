import socket
import unittest
from ipaddress import IPv4Address
from unittest.mock import patch

from app import opple


OLD = "192.168.0.122"
NEW = "192.168.0.150"
BROADCAST = "192.168.0.255"
MAC = bytes.fromhex("020304050607")
PORT = 54321


def identity(ip=NEW, mac=MAC, port=PORT):
    body = bytearray(0x34)
    body[9:15] = mac
    body[0x1F:0x23] = IPv4Address(ip).packed
    body[0x23:0x25] = port.to_bytes(2, "big")
    return body


def state(on=False, brightness=128, kelvin=3500):
    body = bytearray(9)
    body[1] = int(on)
    body[2] = brightness
    body[7:9] = kelvin.to_bytes(2, "big")
    return bytes(value ^ MAC[i % 6] for i, value in enumerate(body))


class OppleIdentityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(opple, "OPPLE_IP", OLD))
        self.enterContext(patch.object(opple, "OPPLE_MAC", MAC.hex(":")))
        self.candidates = self.enterContext(patch.object(
            opple, "candidate_ips", side_effect=lambda mac, ip: [ip]))
        self.enterContext(patch.object(opple.time, "sleep"))
        sock = self.enterContext(patch.object(opple.socket, "socket"))
        self.sock = sock.return_value.__enter__.return_value
        self.sock.getsockname.return_value = ("0.0.0.0", 2000)
        self.sock.recvfrom.side_effect = self.receive
        self.sock.sendto.side_effect = self.send
        self.controller = opple.OppleController()
        self.search = {NEW: [(NEW, identity())]}
        self.readings = []
        self.packets = []
        self.sent = []

    def receive(self, _):
        if not self.packets:
            raise socket.timeout
        return self.packets.pop(0)

    def send(self, packet, address):
        kind = int.from_bytes(packet[0x74:0x78], "big")
        serial = int.from_bytes(packet[0x64:0x68], "big")
        self.sent.append((kind, address))
        if kind == opple.MESSAGE_SEARCH:
            replies = self.search.get(address[0], [])
        elif kind == opple.MESSAGE_QUERY:
            replies = self.readings.pop(0)
        else:
            return
        for source, body, *adjustment in replies:
            header = bytearray(opple.BODY_OFFSET)
            number = serial + (adjustment[0] if adjustment else 0)
            header[0x68:0x6C] = number.to_bytes(4, "big")
            self.packets.append((bytes(header + body), (source, PORT)))

    def test_neighbor_candidate_and_query_match_source_and_serial(self):
        self.candidates.side_effect = lambda mac, ip: [NEW, OLD]
        self.readings = [[(OLD, state()), (NEW, state(), 1), (NEW, state(True))]]
        result = self.controller._status()
        self.assertEqual((result["ip"], result["power"]), (NEW, True))
        self.assertEqual(self.sent, [
            (opple.MESSAGE_SEARCH, (NEW, opple.OPPLE_DISCOVERY_PORT)),
            (opple.MESSAGE_QUERY, (NEW, PORT)),
        ])

    def test_only_verified_address_receives_commands_and_cache_is_rechecked(self):
        self.search[OLD] = [(OLD, identity(OLD, bytes(6)))]
        self.search[BROADCAST] = [(OLD, identity(OLD, bytes(6))), (NEW, identity())]
        self.readings = [[(NEW, state())], [(NEW, state(True))], [(NEW, state(True))]]
        result = self.controller._command(opple.OppleCommand(power=True))
        self.assertEqual(result["ip"], NEW)
        self.controller._status()
        self.assertEqual([addr[0] for kind, addr in self.sent if kind == opple.MESSAGE_SEARCH],
                         [OLD, BROADCAST, NEW])
        self.assertTrue(all(addr == (NEW, PORT) for kind, addr in self.sent
                            if kind != opple.MESSAGE_SEARCH))

    def test_invalid_discovery_never_reaches_query_or_write_and_broadcast_is_limited(self):
        self.search[OLD] = [(NEW, identity())]  # Wrong sender for a unicast reply.
        self.search[BROADCAST] = [
            (OLD, identity(OLD, bytes(6))), (OLD, identity(NEW)), (NEW, identity(), 1),
            (NEW, identity(port=0)), ("192.168.1.20", identity("192.168.1.20")),
        ]
        for _ in range(2):
            with self.assertRaises(opple.OppleError):
                self.controller._command(opple.OppleCommand(power=True))
        self.assertTrue(all(kind == opple.MESSAGE_SEARCH for kind, _ in self.sent))
        self.assertEqual(sum(addr[0] == BROADCAST for _, addr in self.sent), 1)

    def test_lost_readback_retries_only_query(self):
        self.candidates.side_effect = lambda mac, ip: [NEW]
        self.readings = [[(NEW, state())], [], [(NEW, state(True))]]
        self.assertTrue(self.controller._command(opple.OppleCommand(power=True))["power"])
        self.assertEqual(sum(kind == opple.MESSAGE_POWER for kind, _ in self.sent), 1)

    def test_partial_update_never_reports_success(self):
        self.candidates.side_effect = lambda mac, ip: [NEW]
        self.readings = [[(NEW, state())], [(NEW, state(True))], [(NEW, state(True))]]
        with self.assertRaisesRegex(opple.OppleError, "未确认"):
            self.controller._command(opple.OppleCommand(power=True, brightness=80))
        self.assertEqual(sum(kind == opple.MESSAGE_BRIGHTNESS for kind, _ in self.sent), 1)
