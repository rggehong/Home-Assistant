"""Unit tests for recurring time-range A.O. Smith zero-cold-water schedules."""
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
        rule = ZeroColdScheduleCreate(start_time="07:15", end_time="08:45", repeat="workdays")
        self.assertEqual((rule.start_time, rule.end_time), ("07:15", "08:45"))
        # Same start and end must fail
        with self.assertRaises(ValidationError):
            ZeroColdScheduleCreate(start_time="07:30", end_time="07:30")
        for bad_time in ("7:30", "24:00", "12:60", "abc", ""):
            with self.assertRaises(ValidationError):
                ZeroColdScheduleCreate(start_time=bad_time, end_time="08:00")
        self.assertTrue(all(matches_weekday("workdays", d) for d in range(5)))
        self.assertFalse(any(matches_weekday("workdays", d) for d in (5, 6)))
        self.assertTrue(all(matches_weekday("weekends", d) for d in (5, 6)))
        self.assertFalse(any(matches_weekday("weekends", d) for d in range(5)))

    async def test_time_range_fires_on_at_start_and_off_at_end(self):
        r_work = self.store.add_rule(ZeroColdScheduleCreate(start_time="07:30", end_time="08:45", repeat="workdays"))
        r_wknd = self.store.add_rule(ZeroColdScheduleCreate(start_time="09:00", end_time="10:30", repeat="weekends"))

        ctrl = MagicMock()
        ctrl.command = AsyncMock(return_value={})

        # Friday 07:30:20 -> workday range turns ON
        ran1 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 30, 20, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"]) for x in ran1], [(r_work["id"], "on")])
        ctrl.command.assert_awaited_once_with(WaterHeaterCommand(preheat=True))

        # 20s later -> no double fire
        ran2 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 30, 40, tzinfo=CHINA_TZ))
        self.assertEqual(ran2, [])

        # Friday 08:45:10 -> workday range turns OFF
        ran3 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 8, 45, 10, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"]) for x in ran3], [(r_work["id"], "off")])
        ctrl.command.assert_awaited_with(WaterHeaterCommand(preheat=False))

        # Friday 09:00 -> weekend rule must NOT fire
        ran4 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 9, 0, 10, tzinfo=CHINA_TZ))
        self.assertEqual(ran4, [])

        # Saturday 09:00:10 -> weekend rule turns ON
        ran5 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 26, 9, 0, 10, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"]) for x in ran5], [(r_wknd["id"], "on")])

        store_file = Path(self.folder) / "water_heater_schedules.json"
        self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)

    async def test_cross_midnight_range_and_disable_delete(self):
        rule = self.store.add_rule(ZeroColdScheduleCreate(start_time="23:00", end_time="00:30", repeat="workdays"))
        ctrl = MagicMock()
        ctrl.command = AsyncMock(return_value={})

        # Friday 23:00 -> ON
        ran_on = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 23, 0, 10, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"]) for x in ran_on], [(rule["id"], "on")])

        # Saturday 00:30 (yesterday was Friday=workday!) -> OFF fires properly
        ran_off = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 26, 0, 30, 10, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"]) for x in ran_off], [(rule["id"], "off")])

        # Disable & delete
        updated = self.store.update_rule(rule["id"], ZeroColdScheduleUpdate(enabled=False))
        self.assertFalse(updated["enabled"])
        self.assertTrue(self.store.delete_rule(rule["id"]))
        self.assertEqual(self.store.list_rules(), [])
