"""Unit tests for P1 (app/core) and P2 (app/domain) platform foundation."""
from __future__ import annotations

import asyncio
import os
import unittest
from unittest.mock import patch

from app.core.config import PlatformSettings, get_env
from app.core.errors import DeviceOfflineError, PrivacyLockedError
from app.core.logging import get_logger, scrub_secrets
from app.domain.adapter import AdapterRegistry, BaseDeviceAdapter
from app.domain.events import DomainEvent, EventBus
from app.domain.executor import DeviceExecutor
from app.domain.models import ActionCommand, ActionResult, DeviceStateSnapshot, StateSource, UnifiedDevice


class _MockAdapter(BaseDeviceAdapter):
    adapter_id = "mock_vendor"
    brand = "MockBrand"
    protocol = "LAN"

    def __init__(self, *, adapter_id: str = "mock_vendor", online: bool = True, fail_first: bool = False):
        self.adapter_id = adapter_id
        self.online = online
        self.fail_first = fail_first
        self.calls = 0

    async def list_devices(self):
        return [UnifiedDevice(device_id="mock:1", name="模拟设备", device_type="plug", brand=self.brand)]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        return DeviceStateSnapshot(online=self.online, reported={"power": True}, source=StateSource.REPORTED)

    async def execute(self, command: ActionCommand) -> ActionResult:
        self.calls += 1
        if self.fail_first and self.calls == 1:
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="TEMP_ERR", error="transient", retryable=True)
        return ActionResult(ok=True, confirmed=True, device_id=command.device_id, state={"power": command.value})


class CoreAndDomainTests(unittest.TestCase):
    def test_dual_env_priority_smarthome_over_gree(self):
        with patch.dict(os.environ, {"GREE_API_TOKEN": "legacy_tok", "SMARTHOME_API_TOKEN": ""}, clear=False):
            self.assertEqual(get_env("SMARTHOME_API_TOKEN", "GREE_API_TOKEN"), "legacy_tok")
        with patch.dict(os.environ, {"GREE_API_TOKEN": "legacy_tok", "SMARTHOME_API_TOKEN": "new_tok"}, clear=False):
            self.assertEqual(get_env("SMARTHOME_API_TOKEN", "GREE_API_TOKEN"), "new_tok")
        s = PlatformSettings()
        summary = s.safe_summary()
        self.assertNotIn("new_tok", str(summary))

    def test_secret_scrubbing_and_errors(self):
        raw = "rtsp://admin:SuperSecret99@192.168.0.13:554/ch1/sub accessToken=abc12345 Bearer eyJxyz"
        scrubbed = scrub_secrets(raw)
        self.assertNotIn("SuperSecret99", scrubbed)
        self.assertNotIn("abc12345", scrubbed)
        self.assertNotIn("eyJxyz", scrubbed)
        log = get_logger("gree_home.ezviz")
        self.assertEqual(log.name, "smarthome.ezviz")

        err = PrivacyLockedError("镜头遮蔽中", device_id="ezviz:cam-living")
        self.assertEqual(err.status_code, 409)
        self.assertEqual(err.to_dict()["code"], "PRIVACY_LOCKED")
        self.assertEqual(DeviceOfflineError("offline").status_code, 503)

    def test_state_snapshot_effective_value(self):
        snap = DeviceStateSnapshot(online=True, reported={"power": True}, cached={"temp": 22})
        val1, src1 = snap.effective_value("power")
        val2, src2 = snap.effective_value("temp")
        val3, src3 = snap.effective_value("missing")
        self.assertEqual((val1, src1), (True, StateSource.REPORTED))
        self.assertEqual((val2, src2), (22, StateSource.CACHED))
        self.assertEqual((val3, src3), (None, StateSource.UNKNOWN))

    def test_executor_retry_offline_and_event_bus(self):
        async def _run():
            reg = AdapterRegistry()
            bus = EventBus()
            received = []

            def broken_handler(_ev):
                raise RuntimeError("subscriber boom")

            async def good_handler(ev: DomainEvent):
                received.append(ev)

            bus.subscribe("action_executed", broken_handler)
            bus.subscribe("action_executed", good_handler)

            ad_ok = _MockAdapter(adapter_id="mock_ok", online=True, fail_first=True)
            ad_off = _MockAdapter(adapter_id="mock_off", online=False)
            reg.register(ad_ok, prefixes=("mock:",))
            reg.register(ad_off, device_ids=("offline_dev",))
            ex = DeviceExecutor(registry=reg, bus=bus)

            # Retryable transient failure -> succeeds on attempt 2
            res1 = await ex.execute(ActionCommand(device_id="mock:1", action_type="device_set_value", property="power", value=False), max_retries=1)
            self.assertTrue(res1.ok)
            self.assertEqual(ad_ok.calls, 2)

            # Offline device -> immediate DEVICE_OFFLINE without executing
            res2 = await ex.execute(ActionCommand(device_id="offline_dev", action_type="device_on"), max_retries=2)
            self.assertFalse(res2.ok)
            self.assertTrue(res2.offline)
            self.assertEqual(res2.code, "DEVICE_OFFLINE")
            self.assertEqual(ad_off.calls, 0)

            # Event bus delivered both despite broken_handler
            self.assertEqual(len(received), 2)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
