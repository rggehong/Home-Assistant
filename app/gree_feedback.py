"""Use actual Gree status datagrams, never the optimistic setter cache."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from typing import Any

from greeclimate.device import Device, Props
from greeclimate.network import Response

from app.lan_addresses import compact_mac


class ConfirmedDevice(Device):
    response_timeout = 1.4
    last_seen = 0.0
    fault = ""
    _waiting = None
    _sequence = 0

    def handle_device_bound(self, key: str) -> None:
        # The library normally schedules a second, unsolicited status request.
        # Use just the explicitly awaited request after binding instead.
        self.device_cipher.key = key
        self.ready.set()

    def packet_received(self, obj, addr) -> None:
        info = self.device_info
        if addr != (info.ip, info.port) or not isinstance(obj, dict):
            return
        body = obj.get("pack")
        if not isinstance(body, dict):
            return
        expected = compact_mac(info.mac)
        if not expected or compact_mac(obj.get("cid")) != expected:
            return
        if body.get("mac") and compact_mac(body["mac"]) != expected:
            return
        if body.get("t") == Response.BIND_OK.value:
            if not self.ready.is_set():
                super().packet_received(obj, addr)
            return
        # A "res" echoes a write. Only a separate "dat" confirms the result.
        future = self._waiting
        if body.get("t") != Response.DATA.value or not future or future.done():
            return
        cols, values = body.get("cols"), body.get("dat")
        if cols != self._columns or not isinstance(values, list) or len(cols) != len(values):
            return
        observed = dict(zip(cols, values))
        if observed.get("Pow") not in (0, 1) or observed.get("Mod") is None:
            return
        future.set_result(observed)

    def error_received(self, exc: Exception) -> None:
        if self._waiting and not self._waiting.done():
            self._waiting.set_exception(ConnectionError("格力空调暂时无法连接"))

    async def read_status(self, extra: str | Sequence[str]) -> dict[str, Any]:
        if self._waiting is not None:
            raise RuntimeError("空调状态读取已在进行")
        # Gree echoes the ordered column list. Rotate it to distinguish a late
        # pre-write reply from a post-write read without changing the protocol.
        keys = [prop.value for prop in Props]
        index = self._sequence % len(keys)
        self._sequence += 1
        extras = [extra] if isinstance(extra, str) else list(extra)
        self._columns = keys[index:] + keys[:index] + extras
        if not self.hid:
            self._columns.append("hid")
        self._waiting = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(self.response_timeout):
                await self.send(self.create_status_message(self.device_info, *self._columns))
                data = await self._waiting
            self.raw_properties.clear()
            self.handle_state_update(**data)
            self.last_seen = time.monotonic()
            self.fault = ""
            return data
        except (OSError, TimeoutError):
            self.fault = "未收到空调的有效状态回包"
            raise
        finally:
            self._waiting.cancel()
            self._waiting = None

    @property
    def recently_online(self) -> bool:
        return not self.fault and self.last_seen > 0 and time.monotonic() - self.last_seen <= 30

    async def set_verified(self, desired: dict[str, int], extra: str | Sequence[str]) -> None:
        # The caller holds the per-device lock and just read the full status.
        if all(self.raw_properties.get(k) == v for k, v in desired.items()):
            return
        await self.send(self.create_command_message(self.device_info, **desired))
        for attempt, delay in enumerate((0.12, 0.38)):
            await asyncio.sleep(delay)
            try:
                observed = await self.read_status(extra)
            except OSError:
                if attempt:
                    raise
                continue
            if all(observed.get(k) == v for k, v in desired.items()):
                return
        raise ValueError("空调回读与目标不一致，未确认设置生效")
