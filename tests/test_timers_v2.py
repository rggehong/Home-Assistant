"""TIMER-1 & TIMER-2 unit tests: catalog, safety rules, recurrence, misfire, followups, retry."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import tests._env  # noqa: F401
from app import main
from app.automation.capabilities import build_timer_catalog, is_timer_action_allowed
from app.timers import (
    TimerActionItem,
    TimerCenter,
    TimerCreateRequest,
    TimerFollowupSpec,
    compute_next_run,
)


def _fake_main() -> SimpleNamespace:
    return SimpleNamespace(
        Command=main.Command,
        registry=SimpleNamespace(
            cached=lambda: [
                {
                    "id": "living",
                    "room": "客厅",
                    "online": True,
                    "mode": "Heat",
                    "capabilities": {"mode_constraints": True, "auxiliary_heat_tri_state": True, "xfan": True},
                }
            ],
            command=AsyncMock(return_value={"power": False}),
        ),
        sony_tv=SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "power": True}),
            set_power_verified=AsyncMock(return_value={"online": True, "power": False}),
            command=AsyncMock(return_value={"online": True, "power": True, "input_uri": "extInput:hdmi?port=1"}),
            launch_app=AsyncMock(return_value={"ok": True}),
            _cached_status={"inputs": [{"uri": "extInput:hdmi?port=1", "title": "HDMI 1", "connected": True}]},
        ),
        water_heater=SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "preheat": False}),
            command=AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": True}),
        ),
        plug=SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "power": True}),
            command=AsyncMock(return_value={"online": True, "power": False}),
        ),
        scene_manager=SimpleNamespace(
            list_scenes=lambda: [{"id": "away", "name": "离家全关"}],
            run_scene=AsyncMock(return_value={"ok_count": 1, "failed_count": 0, "skipped_count": 0, "results": [{"status": "ok"}]}),
        ),
    )


class TimerCenterV2Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.center = TimerCenter(db_path=Path(self._tmp.name) / "timers.db")
        self.fake = _fake_main()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_catalog_and_safety_boundaries(self):
        cat = build_timer_catalog(self.fake)
        ids = {d["device_id"] for d in cat["devices"]}
        self.assertIn("tv", ids)
        self.assertIn("ac:living", ids)
        self.assertNotIn("ezviz", ids)
        self.assertNotIn("ais-light", ids)
        self.assertNotIn("xiaomi-scale", ids)

        # Unsafe unattended actions blocked
        ok_lift, _ = is_timer_action_allowed("hotata", "device_set_mode", "action", "down", self.fake)
        self.assertFalse(ok_lift)
        ok_oven_cook, _ = is_timer_action_allowed("oven", "device_set_mode", "action", "power_on", self.fake)
        self.assertFalse(ok_oven_cook)
        ok_oven_stop, _ = is_timer_action_allowed("oven", "device_set_mode", "action", "stop", self.fake)
        self.assertTrue(ok_oven_stop)
        ok_tv_hdmi, _ = is_timer_action_allowed("tv", "device_set_value", "input_uri", "extInput:hdmi?port=1", self.fake)
        self.assertTrue(ok_tv_hdmi)
        bad_tv_uri, _ = is_timer_action_allowed("tv", "device_set_value", "input_uri", "http://evil", self.fake)
        self.assertFalse(bad_tv_uri)

    def test_cross_midnight_and_weekday_recurrence(self):
        tz = ZoneInfo("Asia/Shanghai")
        # Friday 23:50 -> next workday is Monday 07:00
        fri_late = datetime(2026, 12, 25, 23, 50, tzinfo=tz)
        nxt = compute_next_run(schedule_kind="workdays", time_of_day="07:00", tz_name="Asia/Shanghai", after=fri_late)
        assert nxt is not None
        self.assertEqual(nxt.weekday(), 0)  # Monday
        self.assertEqual((nxt.hour, nxt.minute), (7, 0))

        # Weekend next from Friday 23:50 -> Saturday 09:30
        wk = compute_next_run(schedule_kind="weekends", time_of_day="09:30", tz_name="Asia/Shanghai", after=fri_late)
        assert wk is not None
        self.assertEqual(wk.weekday(), 5)  # Saturday

    async def test_multi_action_partial_failure_and_followup_recovery(self):
        self.fake.plug.command = AsyncMock(side_effect=RuntimeError("plug offline"))
        future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        created = self.center.create_timer(
            TimerCreateRequest(
                name="夜间热水+关插座",
                schedule_kind="once",
                run_at=future,
                actions=[
                    TimerActionItem(kind="device", device_id="water-heater", action_type="device_set_value", property="preheat", value=True),
                    TimerActionItem(kind="device", device_id="plug", action_type="device_off"),
                ],
                followup=TimerFollowupSpec(
                    delay_minutes=5,
                    action=TimerActionItem(kind="device", device_id="water-heater", action_type="device_set_value", property="preheat", value=False),
                ),
            ),
            self.fake,
        )
        # Execute via tick_once at exact due time
        due_dt = datetime.fromisoformat(created["next_run_at"]) + timedelta(seconds=5)
        n = await self.center.tick_once(self.fake, now=due_dt)
        self.assertEqual(n, 1)
        runs = self.center.list_runs(timer_id=created["id"])
        self.assertEqual(runs[0]["status"], "partial_success")
        self.assertFalse(runs[0]["confirmed"])

        # Persistent followup created and survives a fresh TimerCenter instance (simulated restart)
        restarted = TimerCenter(db_path=self.center.db_path)
        fus = restarted.list_followups(status="pending")
        self.assertEqual(len(fus), 1)
        self.fake.water_heater.command = AsyncMock(return_value={"online": True, "preheat": False, "command_confirmed": True})
        n2 = await restarted.tick_once(self.fake, now=datetime.fromisoformat(fus[0]["scheduled_at"]) + timedelta(seconds=5))
        self.assertEqual(n2, 1)
        self.assertEqual(len(restarted.list_followups(status="pending")), 0)

    async def test_misfire_skips_stale_start_and_run_now_preserves_recurring_next_run(self):
        t = self.center.create_timer(
            TimerCreateRequest(
                name="每日早间场景",
                schedule_kind="daily",
                time_of_day="07:00",
                actions=[TimerActionItem(kind="scene", action_type="execute_scene", scene_id="away")],
            ),
            self.fake,
        )
        orig_next = t["next_run_at"]
        run = await self.center.run_now(t["id"], self.fake)
        self.assertEqual(run["status"], "success")
        self.assertEqual(run["source"], "manual_run")
        # Recurring next_run_at MUST remain unchanged
        self.assertEqual(self.center.get_timer(t["id"])["next_run_at"], orig_next)

        # Simulate server down for 30 minutes past due -> skipped, not replayed!
        stale_now = datetime.fromisoformat(orig_next) + timedelta(minutes=30)
        await self.center.tick_once(self.fake, now=stale_now)
        latest = self.center.list_runs(timer_id=t["id"])[0]
        self.assertEqual(latest["status"], "skipped")
        # Recurring timer advanced to the next day
        self.assertGreater(self.center.get_timer(t["id"])["next_run_at"], stale_now.isoformat())

    async def test_delete_or_disable_cancels_pending_followups(self):
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
        t = self.center.create_timer(
            TimerCreateRequest(
                name="测试延时取消",
                schedule_kind="once",
                run_at=future,
                actions=[TimerActionItem(kind="device", device_id="water-heater", action_type="device_set_value", property="preheat", value=True)],
                followup=TimerFollowupSpec(
                    delay_minutes=10,
                    action=TimerActionItem(kind="device", device_id="water-heater", action_type="device_set_value", property="preheat", value=False),
                ),
            ),
            self.fake,
        )
        await self.center.run_now(t["id"], self.fake)
        self.assertEqual(len(self.center.list_followups(status="pending")), 1)
        self.center.delete_timer(t["id"])
        self.assertEqual(len(self.center.list_followups(status="pending")), 0)


if __name__ == "__main__":
    unittest.main()
