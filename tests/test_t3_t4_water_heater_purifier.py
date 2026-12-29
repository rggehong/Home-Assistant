"""Unit tests for T-03 (Huawei water heater MQTT startup) & T-04 (purifier staged OFF readback)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.purifier_schedules import CHINA_TZ, PurifierScheduleCreate, PurifierScheduleStore
from app.water_heater import WaterHeaterController


class TestT3WaterHeaterMqttStartup(unittest.IsolatedAsyncioTestCase):
    async def test_start_mqtt_if_authorized_connects_when_session_present(self):
        ctrl = WaterHeaterController()
        fake_session = SimpleNamespace(user_id="u1", oauth_access_token="tok", device_name="test")
        with patch.object(ctrl, "_load_store", return_value={"session": {"user_id": "u1"}}), \
             patch.object(ctrl, "_ensure_session", AsyncMock(return_value=fake_session)) as ens_sess, \
             patch.object(ctrl, "_ensure_mqtt_connected", AsyncMock()) as ens_mqtt:
            ok = await ctrl.start_mqtt_if_authorized()
            self.assertTrue(ok)
            ens_sess.assert_awaited_once()
            ens_mqtt.assert_awaited_once_with(fake_session)

    async def test_start_mqtt_if_authorized_skips_when_no_session(self):
        ctrl = WaterHeaterController()
        with patch.object(ctrl, "_load_store", return_value={}), \
             patch.object(ctrl, "_ensure_mqtt_connected", AsyncMock()) as ens_mqtt:
            ok = await ctrl.start_mqtt_if_authorized()
            self.assertFalse(ok)
            ens_mqtt.assert_not_awaited()

    async def test_start_mqtt_if_authorized_handles_transient_error_gracefully(self):
        ctrl = WaterHeaterController()
        with patch.object(ctrl, "_load_store", return_value={"session": {"user_id": "u1"}}), \
             patch.object(ctrl, "_ensure_session", AsyncMock(side_effect=RuntimeError("network down"))):
            ok = await ctrl.start_mqtt_if_authorized()
            self.assertFalse(ok)


class TestT4PurifierStagedOffReadback(unittest.IsolatedAsyncioTestCase):
    async def test_slow_off_confirms_on_third_staged_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {"SMARTHOME_DATA_DIR": tmp}, clear=False):
                store = PurifierScheduleStore()
                store.add_rule(PurifierScheduleCreate(start_time="05:45", end_time="06:00", repeat="daily"))
                calls = 0

                async def fake_status(refresh: bool = False, force: bool = False):
                    nonlocal calls
                    calls += 1
                    # First 2 probes still report heating=True; 3rd probe reflects OFF!
                    return {"online": True, "state": "connected", "control": {"heating": calls < 3}}

                ctrl = SimpleNamespace(
                    set_heating=AsyncMock(return_value={"result": "unconfirmed", "status": {"control": {"heating": True}}}),
                    status=fake_status,
                )
                now = datetime(2026, 12, 29, 6, 0, 5, tzinfo=CHINA_TZ)
                with patch("asyncio.sleep", AsyncMock()) as mock_sleep:
                    executed = await store.tick(ctrl, now_cn=now)
                self.assertEqual(len(executed), 1)
                self.assertEqual(executed[0]["action"], "off")
                self.assertEqual(executed[0]["last_off_status"], "ok")
                self.assertIsNone(executed[0]["last_off_error"])
                self.assertEqual(calls, 3)
                self.assertEqual(mock_sleep.await_count, 3)


if __name__ == "__main__":
    unittest.main()
