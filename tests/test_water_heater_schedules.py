"""Unit tests for recurring A.O. Smith zero-cold-water schedules."""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

import tests._env  # noqa: F401
from app.water_heater import WaterHeaterCommand
from app.water_heater_schedules import (
    CHINA_TZ,
    ZeroColdScheduleCreate,
    ZeroColdScheduleStore,
    ZeroColdScheduleUpdate,
    matches_weekday,
)


class ZeroColdScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder}))
        self.store = ZeroColdScheduleStore()

    def test_validation_and_weekday_matching(self):
        self.assertEqual(ZeroColdScheduleCreate(action="on", time="07:15", repeat="workdays").time, "07:15")
        self.assertEqual(ZeroColdScheduleCreate(action="off", time="23:59", repeat="weekends").time, "23:59")
        for bad_time in ("7:30", "24:00", "12:60", "abc", ""):
            with self.assertRaises(ValidationError):
                ZeroColdScheduleCreate(action="on", time=bad_time)
        # 0..4 Mon-Fri = workdays, 5..6 Sat-Sun = weekends
        self.assertTrue(all(matches_weekday("workdays", d) for d in range(5)))
        self.assertFalse(any(matches_weekday("workdays", d) for d in (5, 6)))
        self.assertTrue(all(matches_weekday("weekends", d) for d in (5, 6)))
        self.assertFalse(any(matches_weekday("weekends", d) for d in range(5)))
        self.assertTrue(all(matches_weekday("daily", d) for d in range(7)))

    async def test_workday_vs_weekend_execution_and_no_double_fire(self):
        r_work = self.store.add_rule(ZeroColdScheduleCreate(action="on", time="07:30", repeat="workdays"))
        r_wknd = self.store.add_rule(ZeroColdScheduleCreate(action="on", time="09:15", repeat="weekends"))
        r_off = self.store.add_rule(ZeroColdScheduleCreate(action="off", time="22:45", repeat="daily"))

        ctrl = MagicMock()
        ctrl.command = AsyncMock(return_value={})

        # Friday 2026-12-25 07:30:30 CST (weekday=4 -> workday!)
        fri_morning = datetime(2026, 12, 25, 7, 30, 30, tzinfo=CHINA_TZ)
        ran1 = await self.store.tick(ctrl, now_cn=fri_morning)
        self.assertEqual([x["id"] for x in ran1], [r_work["id"]])
        ctrl.command.assert_awaited_once_with(WaterHeaterCommand(preheat=True))

        # Second tick 20s later on same Friday -> must NOT double-fire
        ran2 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 30, 50, tzinfo=CHINA_TZ))
        self.assertEqual(ran2, [])
        self.assertEqual(ctrl.command.await_count, 1)

        # Friday 09:15 -> weekend rule must NOT fire
        ran3 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 9, 15, 10, tzinfo=CHINA_TZ))
        self.assertEqual(ran3, [])

        # Saturday 2026-12-26 09:15:10 CST (weekday=5 -> weekend!)
        sat_morning = datetime(2026, 12, 26, 9, 15, 10, tzinfo=CHINA_TZ)
        ran4 = await self.store.tick(ctrl, now_cn=sat_morning)
        self.assertEqual([x["id"] for x in ran4], [r_wknd["id"]])

        # Saturday 22:45:05 -> daily OFF fires
        ran5 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 26, 22, 45, 5, tzinfo=CHINA_TZ))
        self.assertEqual([x["id"] for x in ran5], [r_off["id"]])
        ctrl.command.assert_awaited_with(WaterHeaterCommand(preheat=False))

        # File permissions 0600
        store_file = Path(self.folder) / "water_heater_schedules.json"
        self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)

    async def test_stale_on_window_skipped_and_disable_delete(self):
        rule = self.store.add_rule(ZeroColdScheduleCreate(action="on", time="07:00", repeat="daily"))
        ctrl = MagicMock()
        ctrl.command = AsyncMock(return_value={})

        # 3 minutes past 07:00 -> exceeds 2-min safety window for ON -> skipped
        ran = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 3, 1, tzinfo=CHINA_TZ))
        self.assertEqual(ran, [])
        ctrl.command.assert_not_awaited()

        # Disable & delete
        updated = self.store.update_rule(rule["id"], ZeroColdScheduleUpdate(enabled=False))
        self.assertFalse(updated["enabled"])
        self.assertTrue(self.store.delete_rule(rule["id"]))
        self.assertEqual(self.store.list_rules(), [])
