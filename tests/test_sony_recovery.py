from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import sony


IP = "192.168.0.201"
ENDPOINT = f"{IP}:40000"


def result(text: str, code: int = 0):
    return subprocess.CompletedProcess([], code, text.encode(), b"")


class SonyRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tv = sony.SonyTV()
        self.enterContext(patch.dict(os.environ, {"SONY_TV_ADB_ENDPOINT": ""}))
        self.bound = self.enterContext(patch.object(sony, "bound_ip", return_value=IP))
        self.enterContext(patch.object(sony, "identities", return_value={self.tv.ip: "test"}))
        self.mac = self.enterContext(patch.object(sony, "neighbor_matches", return_value=True))
        self.http = self.enterContext(patch.object(sony, "HTTPConnection"))
        self.run = self.enterContext(patch.object(sony.subprocess, "run"))

    async def test_ip_conflict_blocks_all_transports(self):
        self.bound.side_effect = ValueError("conflict")
        self.assertFalse((await self.tv.status())["online"])
        with self.assertRaises(sony.SonyError):
            await self.tv.send_remote("up")
        with self.assertRaises(sony.SonyError):
            await self.tv.foreground_app()
        self.http.assert_not_called()
        self.run.assert_not_called()

    async def test_connected_address_rechecked_before_sending_http(self):
        self.mac.return_value = False
        with self.assertRaises(sony.SonyError):
            await self.tv.call("system", "getPowerStatus")
        self.http.assert_called_once_with(IP, timeout=5)
        self.http.return_value.request.assert_not_called()
        self.http.return_value.close.assert_called_once()

    async def test_standby_combines_duplicate_reads_and_skips_adb(self):
        response = self.http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"result":[{"status":"standby"}]}'
        statuses = await asyncio.gather(*(self.tv.status() for _ in range(5)))
        self.assertTrue(all(s["online"] and not s["power"] and s["ip"] == IP for s in statuses))
        self.http.return_value.request.assert_called_once()
        self.assertFalse((await self.tv.foreground_app())["available"])
        self.run.assert_not_called()

    async def test_unauthorized_and_pairing_are_not_connections(self):
        os.environ["SONY_TV_ADB_ENDPOINT"] = f"{IP}:30000"
        self.tv._adb_run = Mock(side_effect=[
            result(f"{ENDPOINT}\tunauthorized\n"),
            result(f"name _adb-tls-pairing._tcp. {IP}:30000\n"
                   f"name _adb-tls-connect._tcp 192.168.0.202:40000\n"
                   f"name _adb-tls-connect._tcp {IP}:70000"),
        ])
        with self.assertRaises(sony.SonyError):
            await self.tv.foreground_app()
        self.assertEqual(self.tv._adb_run.call_count, 2)

    async def test_advertised_endpoint_must_be_authorized_after_connect(self):
        self.tv._adb_run = Mock(side_effect=[
            result(""), result(f"name _adb-tls-connect._tcp. {ENDPOINT}"),
            result("connected"), result(f"{ENDPOINT}\toffline"),
        ])
        with self.assertRaises(sony.SonyError):
            await self.tv._adb_endpoint()
        self.assertEqual(self.tv._adb_run.call_args_list[2].args, ("connect", ENDPOINT))

    async def test_shared_resolver_recovers_after_backoff_and_does_not_redial(self):
        self.tv._adb_run = Mock(side_effect=[
            result(""), result(""),
            result(""), result(f"name _adb-tls-connect._tcp {ENDPOINT}"),
            result("connected"), result(f"{ENDPOINT}\tdevice"),
            result(f"{ENDPOINT}\tdevice"),
        ])
        responses = await asyncio.gather(
            self.tv.foreground_app(), self.tv.screenshot(), return_exceptions=True)
        self.assertTrue(all(isinstance(r, sony.SonyError) for r in responses))
        with self.assertRaises(sony.SonyError):
            await self.tv._adb_endpoint()
        self.assertEqual(self.tv._adb_run.call_count, 2)
        self.tv._adb_retry_at = time.monotonic() - 1
        self.assertEqual(await self.tv._adb_endpoint(), ENDPOINT)
        self.assertEqual(await self.tv._adb_endpoint(), ENDPOINT)
        self.assertEqual(self.tv._adb_run.call_count, 7)
        self.assertEqual(self.tv._adb_failures, 0)

    async def test_foreground_cancellation_does_not_duplicate_worker(self):
        self.tv._adb_endpoint_sync = Mock(return_value=ENDPOINT)
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def foreground(endpoint):
            loop.call_soon_threadsafe(started.set)
            release.wait(3)
            return {"available": True, "package": "example"}

        self.tv._foreground_app_sync = Mock(side_effect=foreground)
        first = asyncio.create_task(self.tv.foreground_app())
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(self.tv.foreground_app())
            await asyncio.sleep(0)
        finally:
            release.set()
        self.assertEqual((await second)["package"], "example")
        self.tv._foreground_app_sync.assert_called_once_with(ENDPOINT)

    async def test_unknown_shortcut_never_wakes_tv_and_offline_is_not_confirmed_off(self):
        self.tv.status = AsyncMock(return_value={"online": False, "power": False})
        self.tv.call = AsyncMock(side_effect=sony.SonyError("offline"))
        with self.assertRaises(sony.SonyError):
            await self.tv.launch_app("unknown")
        self.tv.status.assert_not_awaited()
        with patch.object(asyncio, "sleep", AsyncMock()):
            with self.assertRaises(sony.SonyError):
                await self.tv.set_power_verified(False, attempts=1)

    async def test_cold_start_waits_until_system_is_ready(self):
        self.tv._adb_endpoint = AsyncMock(return_value=ENDPOINT)
        self.tv._adb_run = Mock(side_effect=[result("0"), result("1")])
        with patch.object(asyncio, "sleep", AsyncMock()):
            self.assertEqual(await self.tv._wait_for_adb_ready(5), ENDPOINT)
        self.assertEqual(self.tv._adb_run.call_count, 2)
