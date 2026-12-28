"""Regression tests for purifier schedule nested heating readback, contiguous boundary conflict, and honest status classification."""
from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from app.purifier_schedules import PurifierScheduleCreate, PurifierScheduleStore, _extract_heating
from app.water_heater_schedules import CHINA_TZ


class _NestedUnconfirmedController:
    """Simulates real A.O. Smith AI-LiNK returning unconfirmed first, then nested control.heating on fresh status read."""

    def __init__(self, *, final_heating: bool = True, offline: bool = False, auth_expired: bool = False):
        self.calls: list[bool] = []
        self.status_calls: list[dict] = []
        self.final_heating = final_heating
        self.offline = offline
        self.auth_expired = auth_expired

    async def set_heating(self, enabled: bool):
        self.calls.append(enabled)
        return {"result": "unconfirmed", "status": {"online": True, "control": {"heating": not enabled}}}

    async def status(self, refresh: bool = True, force: bool = False):
        self.status_calls.append({"refresh": refresh, "force": force})
        if self.auth_expired:
            return {"state": "auth_expired", "online": None}
        if self.offline:
            return {"state": "offline", "online": False}
        return {"state": "connected", "online": True, "control": {"heating": self.final_heating}}


class PurifierScheduleFixTests(unittest.TestCase):
    def test_extract_heating_nested_and_flat(self):
        self.assertTrue(_extract_heating({"control": {"heating": True}}))
        self.assertFalse(_extract_heating({"control": {"heating": False}}))
        self.assertTrue(_extract_heating({"heating": True}))
        self.assertIsNone(_extract_heating({"online": True}))

    def test_nested_readback_confirms_instead_of_false_fail(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                with patch.dict(os.environ, {"GREE_DATA_DIR": tmp}):
                    store = PurifierScheduleStore()
                    r = store.add_rule(PurifierScheduleCreate(start_time="05:45", end_time="06:00", repeat="workdays"))
                    ctrl = _NestedUnconfirmedController(final_heating=True)
                    with patch("app.purifier_schedules.asyncio.sleep", return_value=None):
                        now = datetime(2026, 12, 28, 5, 45, 10, tzinfo=CHINA_TZ)
                        res = await store.tick(ctrl, now_cn=now)
                    self.assertEqual(len(res), 1)
                    self.assertEqual(res[0]["last_on_status"], "ok")
                    self.assertIsNone(res[0]["last_on_error"])
                    self.assertTrue(any(c["force"] for c in ctrl.status_calls))
                    self.assertIsNotNone(res[0]["next_run_at"])

        asyncio.run(_run())

    def test_contiguous_1830_off_and_on_skips_off(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                with patch.dict(os.environ, {"GREE_DATA_DIR": tmp}):
                    store = PurifierScheduleStore()
                    r_day = store.add_rule(PurifierScheduleCreate(start_time="09:00", end_time="18:30", repeat="workdays"))
                    r_eve = store.add_rule(PurifierScheduleCreate(start_time="18:30", end_time="23:00", repeat="daily"))
                    ctrl = _NestedUnconfirmedController(final_heating=True)
                    with patch("app.purifier_schedules.asyncio.sleep", return_value=None):
                        now = datetime(2026, 12, 28, 18, 30, 10, tzinfo=CHINA_TZ)
                        res = await store.tick(ctrl, now_cn=now)
                    by_id = {x["id"]: x for x in res}
                    self.assertEqual(by_id[r_eve["id"]]["last_on_status"], "ok")
                    self.assertEqual(by_id[r_day["id"]]["last_off_status"], "skipped")
                    # set_heating should ONLY have been called once (for ON), never OFF!
                    self.assertEqual(ctrl.calls, [True])

        asyncio.run(_run())

    def test_offline_classified_honestly(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                with patch.dict(os.environ, {"GREE_DATA_DIR": tmp}):
                    store = PurifierScheduleStore()
                    store.add_rule(PurifierScheduleCreate(start_time="09:00", end_time="18:30", repeat="workdays"))
                    ctrl = _NestedUnconfirmedController(offline=True)
                    with patch("app.purifier_schedules.asyncio.sleep", return_value=None):
                        now = datetime(2026, 12, 28, 9, 0, 10, tzinfo=CHINA_TZ)
                        res = await store.tick(ctrl, now_cn=now)
                    self.assertEqual(res[0]["last_on_status"], "offline")
                    self.assertIn("离线", res[0]["last_on_error"])

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
