"""Unit & integration tests for Multi-Time-Window rules, 5-tier conflict analysis & safe merge/revert."""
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
    TimeWindowSpec,
    TriggerSpec,
)
from app.automation.store import AutomationStore
from app.automation.validator import (
    analyze_intra_rule_windows,
    analyze_rule_relationships,
    build_merge_preview,
)

SH = ZoneInfo("Asia/Shanghai")


def _fake_main():
    fake = MagicMock()
    fake.aupu.status = AsyncMock(return_value={"online": True, "mode": 2})
    fake.water_heater.status = AsyncMock(return_value={"online": True, "preheat": False})
    fake.water_heater.command = AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": True})
    return fake


class MultiTimeWindowTests(unittest.IsolatedAsyncioTestCase):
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

    def test_multi_window_or_cross_midnight_boundaries_and_all_disabled(self):
        cond = {
            "operator": "TIME_RANGE",
            "time_windows": [
                {"name": "夜间", "enabled": True, "start_time": "21:00", "end_time": "01:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]},
                {"name": "早晨", "enabled": True, "start_time": "06:30", "end_time": "08:30", "weekdays": [1, 2, 3, 4, 5]},
            ],
        }
        # Inclusive start 21:00
        ok_start, _ = evaluate_condition(cond, states={}, now_local=datetime(2026, 12, 28, 21, 0, tzinfo=SH))
        self.assertTrue(ok_start)
        # Cross-midnight 00:30
        ok_mid, _ = evaluate_condition(cond, states={}, now_local=datetime(2026, 12, 29, 0, 30, tzinfo=SH))
        self.assertTrue(ok_mid)
        # Exclusive end 01:00
        ok_end, _ = evaluate_condition(cond, states={}, now_local=datetime(2026, 12, 29, 1, 0, tzinfo=SH))
        self.assertFalse(ok_end)
        # Monday 07:00 hits morning window; Saturday 07:00 does NOT
        ok_mon, _ = evaluate_condition(cond, states={}, now_local=datetime(2026, 12, 28, 7, 0, tzinfo=SH))
        ok_sat, _ = evaluate_condition(cond, states={}, now_local=datetime(2026, 12, 26, 7, 0, tzinfo=SH))
        self.assertTrue(ok_mon)
        self.assertFalse(ok_sat)

        # All windows disabled -> explicitly False (different from no time restriction)
        all_off = {
            "operator": "TIME_RANGE",
            "time_windows": [{"name": "夜间", "enabled": False, "start_time": "21:00", "end_time": "01:00"}],
        }
        ok_off, trace = evaluate_condition(all_off, states={}, now_local=datetime(2026, 12, 28, 22, 0, tzinfo=SH))
        self.assertFalse(ok_off)
        self.assertIn("均已停用", trace)

        # 24h all-day window (00:00-00:00)
        all_day = {"operator": "TIME_RANGE", "time_windows": [{"name": "全天", "enabled": True, "start_time": "00:00", "end_time": "00:00"}]}
        ok_24, _ = evaluate_condition(all_day, states={}, now_local=datetime(2026, 12, 28, 15, 0, tzinfo=SH))
        self.assertTrue(ok_24)

    def test_intra_rule_overlap_detection_and_5_tier_relationships(self):
        warns = analyze_intra_rule_windows([
            {"name": "时段A", "enabled": True, "start_time": "21:00", "end_time": "23:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]},
            {"name": "时段B", "enabled": True, "start_time": "22:00", "end_time": "01:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]},
        ])
        self.assertTrue(any("重叠" in w for w in warns))

        base_action = [ActionSpec(type="device_set_value", device_id="water-heater", property="preheat", value=True)]
        r_night = self.store.create_rule(AutomationRuleCreate(
            name="夜间热水",
            triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="IN", value=[1, 2])],
            conditions=ConditionNode(operator="AND", children=[ConditionNode(operator="TIME_RANGE", time_windows=[TimeWindowSpec(name="夜间", start_time="21:00", end_time="01:00")])]),
            actions=base_action,
        ))
        r_morn = self.store.create_rule(AutomationRuleCreate(
            name="早晨热水",
            triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="IN", value=[1, 2])],
            conditions=ConditionNode(operator="AND", children=[ConditionNode(operator="TIME_RANGE", time_windows=[TimeWindowSpec(name="早晨", start_time="06:30", end_time="08:30")])]),
            actions=base_action,
        ))
        # Different trigger value & non-overlapping window -> non_interfering
        r_noon_diff = self.store.create_rule(AutomationRuleCreate(
            name="午间杀菌热水",
            triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="IN", value=[1, 2, 6])],
            conditions=ConditionNode(operator="AND", children=[ConditionNode(operator="TIME_RANGE", time_windows=[TimeWindowSpec(name="午间", start_time="12:00", end_time="13:00")])]),
            actions=base_action,
        ))

        rels = analyze_rule_relationships([r_night, r_morn, r_noon_diff])
        night_types = {x["other_id"]: x["type"] for x in rels[r_night["automation_id"]]}
        self.assertEqual(night_types[r_morn["automation_id"]], "merge_suggested")
        self.assertEqual(night_types[r_noon_diff["automation_id"]], "non_interfering")

        # Merge preview blocks non-equivalent rules
        bad_prev = build_merge_preview([r_night, r_noon_diff])
        self.assertFalse(bad_prev["eligible"])

        # Merge preview + apply + revert on equivalent rules
        ok_prev = build_merge_preview([r_night, r_morn], merged_name="全天浴霸热水联动")
        self.assertTrue(ok_prev["eligible"])
        self.assertEqual(len(ok_prev["merged_windows"]), 2)

        merged_res = self.store.apply_rule_merge(
            [r_night["automation_id"], r_morn["automation_id"]],
            AutomationRuleCreate.model_validate(ok_prev["merged_rule"]),
        )
        # Originals disabled, merged enabled
        self.assertFalse(self.store.get_rule(r_night["automation_id"])["enabled"])
        self.assertFalse(self.store.get_rule(r_morn["automation_id"])["enabled"])
        self.assertTrue(self.store.get_rule(merged_res["merged_rule"]["automation_id"])["enabled"])

        # Revert restores originals and removes merged rule
        rev = self.store.revert_rule_merge(merged_res["merge_id"])
        assert rev is not None
        self.assertIsNone(self.store.get_rule(merged_res["merged_rule"]["automation_id"]))
        self.assertTrue(self.store.get_rule(r_night["automation_id"])["enabled"])
        self.assertTrue(self.store.get_rule(r_morn["automation_id"])["enabled"])

    async def test_overlapping_windows_fire_once_and_delay_survives_window_end(self):
        # Disable seeded default rule first
        self.store.delete_rule("night_bath_zero_cold")
        self.store.create_rule(AutomationRuleCreate(
            name="重叠多时段测试",
            triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="IN", value=[1, 2], on_enter_only=True)],
            conditions=ConditionNode(
                operator="AND",
                children=[
                    ConditionNode(
                        operator="TIME_RANGE",
                        time_windows=[
                            TimeWindowSpec(name="晚间A", start_time="21:00", end_time="23:30"),
                            TimeWindowSpec(name="晚间B", start_time="22:00", end_time="01:00"),
                        ],
                    )
                ],
            ),
            actions=[
                ActionSpec(type="device_set_value", device_id="water-heater", property="preheat", value=True, claim_ownership=True),
                ActionSpec(
                    type="delay",
                    device_id="water-heater",
                    property="preheat",
                    delay_seconds=300,
                    then_actions=[ActionSpec(type="device_set_value", device_id="water-heater", property="preheat", value=False, require_ownership=True)],
                ),
            ],
        ))
        # Baseline then enter at 22:58 (inside BOTH overlapping windows) -> must fire strictly ONCE
        t0 = datetime(2026, 12, 28, 22, 57, tzinfo=SH)
        t1 = datetime(2026, 12, 28, 22, 58, tzinfo=SH)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=t0, now_mono=10.0)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=t1, now_mono=20.0)
        self.assertEqual(self.fake.water_heater.command.await_count, 1)
        # Delayed recovery task remains pending even past window boundary
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 1)
