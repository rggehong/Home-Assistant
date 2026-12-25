"""Unit tests for Steam Oven recurring and one-shot cooking schedules."""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.ailink_kitchen import KitchenApplianceError, SteamOvenCommand
from app.oven_schedules import OvenScheduleCreate, OvenScheduleStore, OvenScheduleUpdate
from app.water_heater_schedules import CHINA_TZ


class OvenScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder}))
        self.store = OvenScheduleStore()

    def test_validation_and_persistence(self) -> None:
        with self.assertRaises(ValidationError):
            OvenScheduleCreate(start_time="25:00", work_model=4)
        with self.assertRaises(ValidationError):
            OvenScheduleCreate(start_time="07:30", work_model=4, temperature=200)

        rule = self.store.add_rule(OvenScheduleCreate(start_time="07:15", repeat="workdays", work_model=4, temperature=100, minutes=15))
        self.assertEqual(rule["mode_name"], "纯蒸")
        self.assertEqual(rule["repeat_label"], "工作日（周一~五）")
        file_path = Path(self.folder) / "oven_schedules.json"
        self.assertEqual(file_path.stat().st_mode & 0o777, 0o600)

        updated = self.store.update_rule(rule["id"], OvenScheduleUpdate(enabled=False))
        self.assertFalse(updated["enabled"])
        self.store.delete_rule(rule["id"])
        self.assertEqual(self.store.list_rules(), [])

    async def test_once_schedule_executes_and_auto_disables(self) -> None:
        rule = self.store.add_rule(OvenScheduleCreate(start_time="07:30", repeat="once", work_model=4, temperature=100, minutes=15))
        ctrl = AsyncMock()
        ctrl.command = AsyncMock(return_value={"device_status": 1})

        # Monday 07:30:20
        now = datetime(2026, 12, 28, 7, 30, 20, tzinfo=CHINA_TZ)
        ran = await self.store.tick(ctrl, now=now)
        self.assertEqual(len(ran), 1)
        self.assertEqual(ran[0]["last_status"], "ok")
        self.assertFalse(ran[0]["enabled"])  # one-shot auto-disabled
        ctrl.command.assert_awaited_once_with(SteamOvenCommand(action="start", work_model=4, temperature=100, minutes=15))

        # Idempotent re-tick does not fire again
        ran2 = await self.store.tick(ctrl, now=now)
        self.assertEqual(ran2, [])

    async def test_door_open_records_failure_cleanly(self) -> None:
        self.store.add_rule(OvenScheduleCreate(start_time="18:00", repeat="daily", work_model=1, temperature=180, minutes=25))
        ctrl = AsyncMock()
        ctrl.command = AsyncMock(side_effect=KitchenApplianceError("蒸烤箱炉门未关闭，安全策略禁止远程启动烹饪"))

        now = datetime(2026, 12, 28, 18, 0, 10, tzinfo=CHINA_TZ)
        ran = await self.store.tick(ctrl, now=now)
        self.assertEqual(len(ran), 1)
        self.assertEqual(ran[0]["last_status"], "failed")
        self.assertIn("炉门未关闭", ran[0]["last_error"])


if __name__ == "__main__":
    unittest.main()
