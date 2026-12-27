"""Unit tests for Cross-Device Timer Workflow Orchestration (WF-1)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import tests._env  # noqa: F401
from app.automation.capabilities import build_timer_catalog
from app.timer_workflow import ParallelNode, evaluate_workflow_condition
from app.timers import TimerCenter, TimerCreateRequest, compute_next_run


def _make_fake_main():
    fake = MagicMock()
    ac_dev = MagicMock()
    ac_dev.id = "living"
    ac_dev.name = "客厅空调"
    ac_dev.mac = "aa:bb:cc:dd:ee:01"
    ac_dev.status = {"Pow": 0, "Mod": 4, "SetTem": 22, "TemSen": 57}  # 17C
    ac_dev.to_public_dict.return_value = {
        "id": "living",
        "name": "客厅空调",
        "online": True,
        "power": False,
        "mode": "Heat",
        "temperature": 22,
        "indoor_temp": 17,
    }
    fake.registry.devices = {"living": ac_dev}
    fake.registry.set_device = AsyncMock(return_value=ac_dev)
    fake.registry.refresh = AsyncMock(return_value=ac_dev)

    fake.sony_tv.command = AsyncMock(return_value={"online": True, "power": True, "command_confirmed": True})
    fake.sony_tv.status = AsyncMock(return_value={"online": True, "power": True, "standby": False})
    fake.sony_tv.launch_app = AsyncMock(return_value={"online": True, "power": True, "command_confirmed": True})
    fake.sony_tv._cached_status = {"inputs": [{"uri": "extInput:hdmi?port=1", "title": "HDMI 1", "connected": True}]}

    fake.plug.command = AsyncMock(return_value={"online": True, "power": False, "command_confirmed": True})
    fake.plug.status = AsyncMock(return_value={"online": True, "power": True, "power_w": 12.5})

    fake.opple.command = AsyncMock(return_value={"online": True, "power": False, "command_confirmed": True})
    fake.opple.status = AsyncMock(return_value={"online": True, "power": True})
    fake.opple_light = fake.opple

    fake.water_heater.command = AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": True})
    fake.water_heater.status = AsyncMock(return_value={"online": True, "preheat": False})

    fake.scene_manager.list_scenes.return_value = [{"id": "away", "name": "离家全关"}]
    fake.scene_manager.run_scene = AsyncMock(return_value={"ok": True, "scene_id": "away"})

    fake.alert_monitor.send_notice = AsyncMock(return_value={"sent": True, "channel": "feishu"})
    return fake


class TimerWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "timers.db"
        self.center = TimerCenter(db_path=self.db_path)
        self.fake = _make_fake_main()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_catalog_includes_condition_devices_and_templates(self):
        cat = build_timer_catalog(self.fake)
        self.assertIn("condition_devices", cat)
        self.assertIn("templates", cat)
        self.assertTrue(len(cat["condition_devices"]) >= 5)
        self.assertTrue(len(cat["templates"]) >= 2)

    def test_parallel_rejects_same_device_conflict(self):
        with self.assertRaises(ValueError):
            ParallelNode.model_validate({
                "type": "parallel",
                "actions": [
                    {"type": "device_action", "device_id": "plug", "action_type": "device_on"},
                    {"type": "device_action", "device_id": "plug", "action_type": "device_off"},
                ],
            })

    def test_date_range_recurrence(self):
        tz = ZoneInfo("Asia/Shanghai")
        now = datetime(2026, 12, 27, 10, 0, tzinfo=tz)
        nxt = compute_next_run(
            schedule_kind="daily",
            time_of_day="08:00",
            date_start="2027-01-05",
            date_end="2027-01-10",
            after=now,
        )
        assert nxt is not None
        self.assertEqual(nxt.strftime("%Y-%m-%d %H:%M"), "2027-01-05 08:00")
        expired = compute_next_run(
            schedule_kind="daily",
            time_of_day="08:00",
            date_start="2026-12-01",
            date_end="2026-12-26",
            after=now,
        )
        self.assertIsNone(expired)

    async def test_unknown_or_offline_condition_never_evaluates_true(self):
        self.fake.plug.status = AsyncMock(return_value={"online": False, "on": False})
        matched, unknown_hit, _ = await evaluate_workflow_condition(
            {
                "operator": "AND",
                "unknown_policy": "fail",
                "items": [{"device_id": "plug", "property": "on", "operator": "NE", "value": True}],
            },
            self.fake,
        )
        self.assertFalse(matched)
        self.assertTrue(unknown_hit)

    async def test_workflow_branch_parallel_wait_state_and_notify(self):
        created = self.center.create_timer(
            TimerCreateRequest(
                name="夜间跨设备工作流",
                schedule_kind="daily",
                time_of_day="22:00",
                workflow_nodes=[
                    {
                        "type": "branch",
                        "condition": {
                            "operator": "AND",
                            "unknown_policy": "fail",
                            "items": [
                                {"device_id": "plug", "property": "power_w", "operator": "LT", "value": 50},
                            ],
                        },
                        "then_nodes": [
                            {
                                "type": "parallel",
                                "actions": [
                                    {"type": "device_action", "device_id": "opple", "action_type": "device_off"},
                                    {"type": "device_action", "device_id": "plug", "action_type": "device_off"},
                                ],
                            }
                        ],
                        "else_nodes": [],
                    },
                    {"type": "wait_state", "device_id": "tv", "property": "power", "operator": "EQ", "value": True, "timeout_seconds": 5, "poll_interval_seconds": 1},
                    {"type": "notify", "event": "always", "title": "工作流完成", "message": "已执行全部步骤"},
                ],
            ),
            self.fake,
        )
        rec = await self.center.run_now(created["id"], self.fake)
        self.assertEqual(rec["status"], "success")
        self.fake.opple.command.assert_awaited()
        self.fake.plug.command.assert_awaited()
        self.fake.alert_monitor.send_notice.assert_awaited_once()

    async def test_workflow_delay_checkpoint_survives_restart(self):
        future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        created = self.center.create_timer(
            TimerCreateRequest(
                name="零冷水延时关闭工作流",
                schedule_kind="once",
                run_at=future,
                workflow_nodes=[
                    {"type": "device_action", "device_id": "water-heater", "action_type": "device_set_value", "property": "preheat", "value": True},
                    {"type": "delay", "amount": 5, "unit": "minutes"},
                    {"type": "device_action", "device_id": "water-heater", "action_type": "device_set_value", "property": "preheat", "value": False},
                ],
            ),
            self.fake,
        )
        due_dt = datetime.fromisoformat(created["next_run_at"]) + timedelta(seconds=5)
        n = await self.center.tick_once(self.fake, now=due_dt)
        self.assertEqual(n, 1)

        # Simulate full service restart with a brand new TimerCenter instance
        restarted = TimerCenter(db_path=self.db_path)
        cps = restarted.list_checkpoints(status="pending")
        self.assertEqual(len(cps), 1)

        resume_dt = datetime.fromisoformat(cps[0]["resume_at"]) + timedelta(seconds=5)
        n2 = await restarted.tick_once(self.fake, now=resume_dt)
        self.assertEqual(n2, 1)
        self.assertEqual(len(restarted.list_checkpoints(status="pending")), 0)
        # Verify second command turned preheat off
        self.assertEqual(self.fake.water_heater.command.await_count, 2)
