from __future__ import annotations

import asyncio
import binascii
import os
import random
import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from typing import Any

from pydantic import BaseModel, Field

from app import realtime
from app.lan_addresses import candidate_ips


OPPLE_IP = os.getenv("OPPLE_LIGHT_IP", "192.168.0.122")
OPPLE_MAC = os.getenv("OPPLE_LIGHT_MAC", "68:79:c4:4a:e3:82").lower().replace("-", ":")
OPPLE_DISCOVERY_PORT = 0xD6D9
BODY_OFFSET = 0x7C

MESSAGE_SEARCH = 0x02010000
MESSAGE_QUERY = 0x030F0000
MESSAGE_POWER = 0x03110000
MESSAGE_BRIGHTNESS = 0x03130000
MESSAGE_COLOR_TEMPERATURE = 0x031B0000


class OppleError(RuntimeError):
    pass


class OppleCommand(BaseModel):
    power: bool | None = None
    brightness: int | None = Field(default=None, ge=4, le=100)
    color_temperature: int | None = Field(default=None, ge=2700, le=6500)


@dataclass(frozen=True)
class OppleDevice:
    ip: str
    port: int
    device_id: int
    mac: bytes
    name: str
    version: int
    class_sku: int


def _put(packet: bytearray, offset: int, value: int, length: int = 4) -> None:
    packet[offset : offset + length] = value.to_bytes(length, "big")


def _build_message(
    message_type: int,
    *,
    body: bytes = b"",
    device: OppleDevice | None = None,
    local_port: int = 0,
) -> tuple[bytes, int]:
    packet = bytearray(BODY_OFFSET) + bytearray(body)
    request_serial = random.randint(1, 0x7FFFFFFF)
    _put(packet, 0x10, 0x03F2)
    _put(packet, 0x14, 0x2775)
    _put(packet, 0x20, 0x0001)
    _put(packet, 0x24, 0x0002)
    _put(packet, 0x28, 0x0003)
    _put(packet, 0x30, 0x0005)
    _put(packet, 0x3C, 0x6A68)
    _put(packet, 0x50, 0x0001)
    _put(packet, 0x64, request_serial)
    _put(packet, 0x74, message_type)
    _put(packet, 0x1C, len(body) + 0x68)
    _put(packet, 0x6C, len(body) + 0x18)
    if device is not None:
        _put(packet, 0x0C, local_port)
        _put(packet, 0x54, device.device_id)
    _put(packet, 0x70, binascii.crc_hqx(bytes(packet[0x64:]), 0))
    if device is not None and body:
        for index in range(len(body)):
            packet[BODY_OFFSET + index] ^= device.mac[index % len(device.mac)]
    return bytes(packet), request_serial


def _matching_replies(
    sock: socket.socket,
    request_serial: int,
    timeout: float,
) -> Iterator[tuple[bytes, str]]:
    # The entire exchange has one deadline, even with unrelated datagrams.
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OppleError("欧普灯具暂时没有响应")
        sock.settimeout(remaining)
        try:
            packet, address = sock.recvfrom(2048)
        except socket.timeout as exc:
            raise OppleError("欧普灯具暂时没有响应") from exc
        if len(packet) < BODY_OFFSET:
            continue
        response_serial = int.from_bytes(packet[0x68:0x6C], "big")
        if response_serial == request_serial:
            yield packet[BODY_OFFSET:], address[0]


class OppleController:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self._last_ip: str | None = None
        self._retry_broadcast_at = 0.0

    @staticmethod
    def _search(sock: socket.socket, target: str, network: IPv4Network) -> OppleDevice:
        packet, serial = _build_message(MESSAGE_SEARCH)
        broadcast = target == str(network.broadcast_address)
        sock.sendto(packet, (target, OPPLE_DISCOVERY_PORT))
        for body, source in _matching_replies(sock, serial, 1.5 if broadcast else 0.8):
            if len(body) < 0x34 or (not broadcast and source != target):
                continue
            mac = body[0x09:0x0F]
            ip = IPv4Address(body[0x1F:0x23])
            port = int.from_bytes(body[0x23:0x25], "big")
            if (mac.hex(":") != OPPLE_MAC or str(ip) != source or ip not in network
                    or ip in (network.network_address, network.broadcast_address) or not port):
                continue
            return OppleDevice(
                ip=source,
                port=port,
                device_id=int.from_bytes(body[0x13:0x17], "big"),
                mac=mac,
                name=body[0x25:0x33].rstrip(b"@\x00").decode("gbk", "replace"),
                version=int.from_bytes(body[0x1B:0x1F], "big"),
                class_sku=int.from_bytes(body[0x03:0x07], "big"),
            )
        raise OppleError("暂未发现已绑定的欧普灯具")

    def _discover(self, sock: socket.socket) -> OppleDevice:
        # A cached IP is a hint only: DHCP may already have given it to another
        # light. Repeat the inexpensive identity check before every operation.
        try:
            network = IPv4Network(f"{OPPLE_IP}/24", strict=False)
        except ValueError as exc:
            raise OppleError("欧普灯具局域网地址无效") from exc
        if not network.is_private or network.is_loopback or network.is_link_local:
            raise OppleError("欧普灯具地址不在家庭局域网")
        candidates = candidate_ips(OPPLE_MAC, self._last_ip or OPPLE_IP)
        if self._last_ip and self._last_ip != OPPLE_IP:
            candidates = [*candidates, *candidate_ips(OPPLE_MAC, OPPLE_IP)]
        for target in dict.fromkeys(candidates):
            ip = IPv4Address(target)
            if ip not in network or ip in (network.network_address, network.broadcast_address):
                continue
            try:
                device = self._search(sock, target, network)
            except (OppleError, OSError):
                continue
            self._last_ip = device.ip
            self._retry_broadcast_at = 0.0
            return device
        if time.monotonic() < self._retry_broadcast_at:
            raise OppleError("暂未发现已绑定的欧普灯具")
        # One uncredentialed discovery broadcast per recovery attempt. No
        # queries or writes ever go to the broadcast address.
        self._retry_broadcast_at = time.monotonic() + 30
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            device = self._search(sock, str(network.broadcast_address), network)
        finally:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 0)
        self._last_ip = device.ip
        self._retry_broadcast_at = 0.0
        return device

    @staticmethod
    def _query(sock: socket.socket, device: OppleDevice) -> dict[str, Any]:
        packet, serial = _build_message(
            MESSAGE_QUERY,
            device=device,
            local_port=sock.getsockname()[1],
        )
        sock.sendto(packet, (device.ip, device.port))
        for data, source in _matching_replies(sock, serial, 1.5):
            if source == device.ip:
                break
        else:
            raise OppleError("欧普灯具未返回状态")
        body = bytes(b ^ device.mac[i % len(device.mac)] for i, b in enumerate(data))
        if len(body) < 9:
            raise OppleError("欧普灯具返回了无法识别的状态数据")
        brightness_raw = body[2]
        return {
            "configured": True,
            "online": True,
            "ip": device.ip,
            "name": "欧普智能灯",
            "device_name": device.name,
            "model": f"0x{device.class_sku:08x}",
            "firmware": device.version,
            "mac": ":".join(f"{value:02x}" for value in device.mac),
            "capabilities": ["power", "brightness", "color_temperature"],
            "power": bool(body[1]),
            "brightness": round(brightness_raw * 100 / 255),
            "brightness_raw": brightness_raw,
            "color_temperature": int.from_bytes(body[7:9], "big"),
        }

    @staticmethod
    def _send_value(
        sock: socket.socket,
        device: OppleDevice,
        message_type: int,
        value: bytes,
    ) -> None:
        packet, _ = _build_message(
            message_type,
            body=value,
            device=device,
            local_port=sock.getsockname()[1],
        )
        sock.sendto(packet, (device.ip, device.port))

    def _status(self) -> dict[str, Any]:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("0.0.0.0", 0))
            sock.settimeout(2.5)
            device = self._discover(sock)
            return self._query(sock, device)

    def _command(self, payload: OppleCommand) -> dict[str, Any]:
        target = {
            key: getattr(payload, key)
            for key in ("power", "brightness", "color_temperature")
            if getattr(payload, key) is not None
        }
        if not target:
            raise OppleError("没有可执行的欧普灯具操作")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("0.0.0.0", 0))
            sock.settimeout(2.5)
            device = self._discover(sock)
            current = self._query(sock, device)
            if all(current[key] == value for key, value in target.items()):
                return current
            if payload.power is not None and payload.power != current["power"]:
                self._send_value(
                    sock,
                    device,
                    MESSAGE_POWER,
                    bytes((1 if payload.power else 0,)),
                )
            if (
                payload.brightness is not None
                and payload.brightness != current["brightness"]
            ):
                raw_brightness = max(
                    10,
                    min(255, round(payload.brightness * 255 / 100)),
                )
                self._send_value(
                    sock,
                    device,
                    MESSAGE_BRIGHTNESS,
                    bytes((raw_brightness,)),
                )
            if (
                payload.color_temperature is not None
                and payload.color_temperature != current["color_temperature"]
            ):
                self._send_value(
                    sock,
                    device,
                    MESSAGE_COLOR_TEMPERATURE,
                    payload.color_temperature.to_bytes(2, "big"),
                )
            # Allow delayed state propagation or one lost query, never resend
            # the control datagrams. Check every requested property together.
            for delay in (0.18, 0.35):
                time.sleep(delay)
                try:
                    observed = self._query(sock, device)
                except OppleError:
                    continue
                if all(observed[key] == value for key, value in target.items()):
                    return observed
            raise OppleError("未确认欧普灯具已达到目标状态，请检查实际状态")

    async def status(self) -> dict[str, Any]:
        async with self.lock:
            try:
                return await asyncio.to_thread(self._status)
            except (OppleError, OSError) as exc:
                return {
                    "configured": True,
                    "online": False,
                    "ip": self._last_ip or OPPLE_IP,
                    "name": "欧普智能灯",
                    "capabilities": ["power", "brightness", "color_temperature"],
                    "power": None,
                    "brightness": None,
                    "color_temperature": None,
                    "error": str(exc) if isinstance(exc, OppleError) else "欧普灯具通信异常",
                }

    async def command(self, payload: OppleCommand) -> dict[str, Any]:
        async with self.lock:
            try:
                started = time.time()
                observed = await asyncio.to_thread(self._command, payload)
                realtime.observe("opple", observed, started=started)
                return observed
            except OSError as exc:
                raise OppleError("欧普灯具通信异常，请检查实际状态") from exc


opple_light = OppleController()
