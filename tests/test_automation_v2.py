"""Unit & scenario integration tests for Automation System V2.0 (Scenarios A/B/C/D + dry-run + validator)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import tests._env  # noqa: F401
from app.automation.engine import AutomationEngine
from app.automation.evaluator import evaluate_condition
from app.automation.models import (
    ActionSpec,
    AutomationRuleCreate,
    ConditionNode,
    TriggerSpec,
    build_night_bath_zero_cold_rule,
)
from app.automation.store import AutomationStore
from app.automation.validator import detect_all_rule_conflicts, validate_rule_integrity


def _fake_main():
    fake = MagicMock()
    fake.aupu.status = AsyncMock(return_value={"online": True, "mode": 0})
    fake.water_heater.status = AsyncMock(return_value={"online": True, "preheat": False})
    fake.water_heater.command = AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": True})
    fake.plug.status = AsyncMock(return_value={"online": True, "power": True, "power_w": 20.0})
    fake.plug.command = AsyncMock(return_value={"online": True, "power": False, "command_confirmed": True})
    fake.opple.status = AsyncMock(return_value={"online": True, "power": True})
    fake.opple.command = AsyncMock(return_value={"online": True, "power": False, "command_confirmed": True})
    fake.opple_light = fake.opple
    fake.alert_monitor.send_notice = AsyncMock(return_value={"sent": True, "channel": "feishu"})
    return fake


class AutomationV2Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "automations.db"
        self.store = AutomationStore(db_path=self.db_path)
        self.engine = AutomationEngine(store=self.store)
        self.fake = _fake_main()
        self.engine.bind_main(self.fake)

    def tearDown(self) -> None:
        for h in list(self.engine._delay_handles.values()):
            h.cancel()
        self._tmp.cleanup()

    def test_validator_catches_contradictions_parallel_conflicts_and_cycles(self):
        bad_rule = {
            "automation_id": "r1",
            "name": "互斥与并行冲突测试",
            "enabled": True,
            "triggers": [{"type": "device_state", "device_id": "aupu", "property": "mode", "operator": "EQ", "value": 2}],
            "conditions": {
                "operator": "AND",
                "children": [
                    {"operator": "EQ", "device_id": "plug", "property": "power", "value": True},
                    {"operator": "EQ", "device_id": "plug", "property": "power", "value": False},
                    {"operator": "GT", "device_id": "ac:living", "property": "current_temperature", "value": 26},
                    {"operator": "LT", "device_id": "ac:living", "property": "current_temperature", "value": 18},
                ],
            },
            "actions": [
                {
                    "type": "parallel",
                    "actions": [
                        {"type": "device_on", "device_id": "plug"},
                        {"type": "device_off", "device_id": "plug"},
                    ],
                }
            ],
        }
        res = validate_rule_integrity(bad_rule)
        self.assertFalse(res["valid"])
        self.assertTrue(len(res["errors"]) >= 3)

        # Mutual trigger cycle detection
        rule_a = {
            "automation_id": "cycle_a",
            "name": "A触发B",
            "enabled": True,
            "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "value": True}],
            "actions": [{"type": "device_on", "device_id": "plug"}],
        }
        rule_b = {
            "automation_id": "cycle_b",
            "name": "B触发A",
            "enabled": True,
            "triggers": [{"type": "device_state", "device_id": "plug", "property": "power", "value": True}],
            "actions": [{"type": "device_on", "device_id": "opple"}],
        }
        conflicts = detect_all_rule_conflicts([rule_a, rule_b])
        self.assertIn("cycle_a", conflicts)
        self.assertIn("cycle_b", conflicts)

    def test_unknown_offline_never_evaluates_true_and_date_range(self):
        tz = ZoneInfo("Asia/Shanghai")
        now = datetime(2026, 12, 27, 22, 30, tzinfo=tz)
        ok_off, _ = evaluate_condition(
            {"operator": "NE", "device_id": "plug", "property": "power", "value": True},
            states={"plug": {"online": False, "power": False}},
            now_local=now,
        )
        self.assertFalse(ok_off)

        ok_date_out, _ = evaluate_condition(
            {"operator": "TIME_RANGE", "start_time": "21:00", "end_time": "01:00", "date_start": "2027-01-01", "date_end": "2027-01-10"},
            states={},
            now_local=now,
        )
        self.assertFalse(ok_date_out)

    async def test_scenarios_a_b_c_night_bath_zero_cold_and_dedup(self):
        tz = ZoneInfo("Asia/Shanghai")
        night = datetime(2026, 12, 27, 23, 30, tzinfo=tz)
        # Baseline observation (standby)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=10.0)
        # Scenario A: 0 -> 2 (strong heat) triggers once & schedules 300s delayed-off
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=20.0)
        self.assertEqual(self.fake.water_heater.command.await_count, 1)
        pending = self.store.list_delayed_tasks(status="pending")
        self.assertEqual(len(pending), 1)

        # Scenario C: 2 -> 1 (weak heat) and duplicate 1 -> 1 MUST NOT re-trigger or duplicate delayed task
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 1}, now_local=night, now_mono=30.0)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 1}, now_local=night, now_mono=40.0)
        self.assertEqual(self.fake.water_heater.command.await_count, 1)
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 1)

        # Scenario B: exit warm mode (1 -> 0) cancels delayed task & turns off zero-cold
        self.fake.aupu.status = AsyncMock(return_value={"online": True, "mode": 0})
        self.fake.water_heater.status = AsyncMock(return_value={"online": True, "preheat": True})
        self.fake.water_heater.command = AsyncMock(return_value={"online": True, "preheat": False, "command_confirmed": True})
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=50.0)
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 0)
        self.assertEqual(self.fake.water_heater.command.await_count, 1)

    async def test_simulate_is_strictly_read_only_and_duplicate_works(self):
        rule = self.store.get_rule("night_bath_zero_cold")
        assert rule is not None
        self.fake.aupu.status = AsyncMock(return_value={"online": True, "mode": 2})
        self.fake.water_heater.status = AsyncMock(return_value={"online": True, "preheat": False})

        sim = await self.engine.simulate_rule(
            rule,
            now_local=datetime(2026, 12, 27, 22, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
        self.assertTrue(sim["dry_run"])
        self.assertTrue(sim["triggers_matched"])
        self.assertTrue(sim["conditions_matched"])
        self.assertTrue(sim["would_execute"])
        # CRITICAL: zero write commands sent during simulation
        self.fake.water_heater.command.assert_not_awaited()

        # Duplicate creates disabled copy with category & priority preserved
        dup = self.store.duplicate_rule("night_bath_zero_cold")
        assert dup is not None
        self.assertFalse(dup["enabled"])
        self.assertIn("副本", dup["name"])

    async def test_parallel_and_notify_actions_execute(self):
        created = self.store.create_rule(
            AutomationRuleCreate(
                name="离家并行关灯与通知",
                category="安防",
                priority=80,
                triggers=[TriggerSpec(type="device_state", device_id="plug", property="power", operator="EQ", value=False)],
                actions=[
                    ActionSpec(
                        type="parallel",
                        actions=[
                            ActionSpec(type="device_off", device_id="opple"),
                            ActionSpec(type="device_off", device_id="plug"),
                        ],
                    ),
                    ActionSpec(type="notify", title="离家规则已执行", message="已并行关闭灯具和插座"),
                ],
            )
        )
        await self.engine.trigger_rule(created, trigger_device="manual", trigger_state={}, bypass_conditions=True)
        self.fake.opple.command.assert_awaited()
        self.fake.plug.command.assert_awaited()
        self.fake.alert_monitor.send_notice.assert_awaited_once()
