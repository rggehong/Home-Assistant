"""Unit tests for recurring DR1600HF2 purifier heating time-range schedules."""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

import tests._env  # noqa: F401
from app.purifier_schedules import (
    CHINA_TZ,
    PurifierScheduleCreate,
    PurifierScheduleStore,
    PurifierScheduleUpdate,
)


class PurifierScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.folder}))
        self.store = PurifierScheduleStore()

    def test_validation(self):
        r = PurifierScheduleCreate(start_time="06:30", end_time="22:30", repeat="workdays")
        self.assertEqual((r.start_time, r.end_time), ("06:30", "22:30"))
        with self.assertRaises(ValidationError):
            PurifierScheduleCreate(start_time="08:00", end_time="08:00")

    async def test_heating_range_start_end_and_idempotency(self):
        rule = self.store.add_rule(PurifierScheduleCreate(start_time="07:00", end_time="22:00", repeat="workdays"))
        ctrl = MagicMock()
        ctrl.set_heating = AsyncMock(return_value={"result": "confirmed"})

        # Friday 07:00:15 -> ON
        ran1 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 0, 15, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"], x["last_on_status"]) for x in ran1], [(rule["id"], "on", "ok")])
        ctrl.set_heating.assert_awaited_once_with(True)

        # No double fire 20s later
        self.assertEqual(await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 7, 0, 35, tzinfo=CHINA_TZ)), [])

        # Friday 22:00:10 -> OFF
        ran2 = await self.store.tick(ctrl, now_cn=datetime(2026, 12, 25, 22, 0, 10, tzinfo=CHINA_TZ))
        self.assertEqual([(x["id"], x["action"], x["last_off_status"]) for x in ran2], [(rule["id"], "off", "ok")])
        ctrl.set_heating.assert_awaited_with(False)

        # Saturday 07:00 -> workday rule must not fire
        self.assertEqual(await self.store.tick(ctrl, now_cn=datetime(2026, 12, 26, 7, 0, 10, tzinfo=CHINA_TZ)), [])

        # Permissions 0600 + update/delete
        store_file = Path(self.folder) / "purifier_schedules.json"
        self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)
        upd = self.store.update_rule(rule["id"], PurifierScheduleUpdate(enabled=False))
        self.assertFalse(upd["enabled"])
        self.assertTrue(self.store.delete_rule(rule["id"]))
        self.assertEqual(self.store.list_rules(), [])
