"""Comprehensive unit & integration tests for Custom Automation Engine V1.0 (P2-P7)."""
from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app.automation.engine import AutomationEngine
from app.automation.evaluator import evaluate_condition, is_in_time_range
from app.automation.models import (
    ActionSpec,
    AutomationRuleCreate,
    AutomationRuleUpdate,
    ConditionNode,
    TriggerSpec,
)
from app.automation.store import AutomationStore


class FakeHomeMain:
    """In-memory mock of app.main controllers for deterministic automation testing."""

    def __init__(self) -> None:
        self.aupu_state = {"online": True, "mode": 0, "mode_name": "待机", "light": False, "external_light": False}
        self.wh_state = {"online": True, "control_ready": True, "power": True, "preheat": False, "boost": False, "mode": 0, "target_temperature": 45, "current_temperature": 24, "burning": False, "looping": False}
        self.wh_commands: list[dict] = []
        self.aupu_commands: list[dict] = []

        self.aupu = SimpleNamespace(
            status=AsyncMock(side_effect=self._aupu_status),
            command=AsyncMock(side_effect=self._aupu_cmd),
        )
        self.water_heater = SimpleNamespace(
            status=AsyncMock(side_effect=self._wh_status),
            command=AsyncMock(side_effect=self._wh_cmd),
        )
        self.registry = SimpleNamespace(cached=lambda: [])
        self.scene_manager = SimpleNamespace(
            list_scenes=lambda: [{"id": "away", "name": "离家全关"}],
            run_scene=AsyncMock(return_value={"ok": True}),
        )

    async def _aupu_status(self):
        return dict(self.aupu_state)

    async def _aupu_cmd(self, payload):
        d = payload.model_dump(exclude_none=True)
        self.aupu_commands.append(d)
        self.aupu_state.update(d)
        return dict(self.aupu_state)

    async def _wh_status(self, *, force: bool = False):
        return dict(self.wh_state)

    async def _wh_cmd(self, payload):
        d = payload.model_dump(exclude_none=True)
        self.wh_commands.append(d)
        self.wh_state.update(d)
        return {**self.wh_state, "command_confirmed": True}


class AutomationEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": self.tmp}))
        self.store = AutomationStore(Path(self.tmp) / "automations.db")
        self.engine = AutomationEngine(self.store)
        self.fake_main = FakeHomeMain()
        self.engine.bind_main(self.fake_main)

    def test_store_seeds_night_bath_rule_and_crud(self):
        rules = self.store.list_rules()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["automation_id"], "night_bath_zero_cold")
        self.assertTrue(rules[0]["enabled"])

        created = self.store.create_rule(
            AutomationRuleCreate(
                name="测试联动",
                description="插座开启联动",
                trigger_type="device_state",
                triggers=[TriggerSpec(type="device_state", device_id="plug", property="power", operator="EQ", value=True)],
                actions=[ActionSpec(type="device_on", device_id="opple")],
            )
        )
        self.assertEqual(created["version"], 1)
        updated = self.store.update_rule(
            created["automation_id"],
            AutomationRuleUpdate(name="测试联动V2", actions=[ActionSpec(type="device_off", device_id="opple")]),
        )
        self.assertEqual(updated["name"], "测试联动V2")
        self.assertEqual(updated["version"], 2)

        reordered = self.store.reorder_rules([created["automation_id"], "night_bath_zero_cold"])
        self.assertEqual(reordered[0]["automation_id"], created["automation_id"])

        self.assertTrue(self.store.delete_rule(created["automation_id"]))
        self.assertIsNone(self.store.get_rule(created["automation_id"]))

    def test_evaluator_all_13_operators_and_cross_midnight_time_range(self):
        # Cross-midnight 21:00 - 06:00
        self.assertTrue(is_in_time_range("21:00", "06:00", datetime(2026, 12, 26, 21, 0)))
        self.assertTrue(is_in_time_range("21:00", "06:00", datetime(2026, 12, 26, 23, 45)))
        self.assertTrue(is_in_time_range("21:00", "06:00", datetime(2026, 12, 27, 5, 59)))
        self.assertFalse(is_in_time_range("21:00", "06:00", datetime(2026, 12, 27, 6, 0)))
        self.assertFalse(is_in_time_range("21:00", "06:00", datetime(2026, 12, 26, 14, 30)))

        states = {"aupu": {"mode": 2, "light": True}, "ac:1": {"current_temperature": 25.5}}
        now = datetime(2026, 12, 26, 22, 15)
        since = {("aupu", "mode"): 100.0}

        tree = {
            "operator": "AND",
            "children": [
                {"operator": "TIME_RANGE", "start_time": "21:00", "end_time": "06:00"},
                {"operator": "IN", "device_id": "aupu", "property": "mode", "value": [1, 2]},
                {"operator": "NOT_IN", "device_id": "aupu", "property": "mode", "value": [0, 3]},
                {"operator": "EQ", "device_id": "aupu", "property": "light", "value": True},
                {"operator": "NE", "device_id": "aupu", "property": "mode", "value": 0},
                {"operator": "GT", "device_id": "ac:1", "property": "current_temperature", "value": 24},
                {"operator": "GTE", "device_id": "ac:1", "property": "current_temperature", "value": 25.5},
                {"operator": "LT", "device_id": "ac:1", "property": "current_temperature", "value": 28},
                {"operator": "LTE", "device_id": "ac:1", "property": "current_temperature", "value": 25.5},
                {"operator": "BETWEEN", "device_id": "ac:1", "property": "current_temperature", "value": [20, 26]},
                {"operator": "STATE_DURATION", "device_id": "aupu", "property": "mode", "value": [1, 2], "duration_seconds": 30},
                {"operator": "OR", "children": [
                    {"operator": "EQ", "device_id": "aupu", "property": "mode", "value": 99},
                    {"operator": "NOT", "children": [{"operator": "EQ", "device_id": "aupu", "property": "mode", "value": 0}]},
                ]},
            ],
        }
        ok, _ = evaluate_condition(tree, states=states, now_local=now, state_since=since, now_mono=140.0)
        self.assertTrue(ok)

        # STATE_DURATION fails if only 10s elapsed
        ok_short, _ = evaluate_condition(tree, states=states, now_local=now, state_since=since, now_mono=110.0)
        self.assertFalse(ok_short)

    async def test_night_bath_full_lifecycle_delay_and_no_retrigger_on_heat_switch(self):
        night = datetime(2026, 12, 26, 22, 30)
        day = datetime(2026, 12, 26, 14, 0)

        # Baseline observation: aupu standby
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=day, now_mono=10.0)

        # 1. Daytime 14:00 -> Aupu turns on strong heat (2) -> skipped due to time window
        self.fake_main.aupu_state["mode"] = 2
        res_day = await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=day, now_mono=20.0)
        self.assertEqual(res_day[0]["status"], "skipped")
        self.assertEqual(len(self.fake_main.wh_commands), 0)

        # Back to standby
        self.fake_main.aupu_state["mode"] = 0
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=30.0)

        # 2. Night 22:30 -> Aupu enters strong heat (2), water heater preheat is OFF
        self.fake_main.aupu_state["mode"] = 2
        res_night = await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=40.0)
        self.assertEqual(res_night[0]["status"], "waiting_delay")
        self.assertEqual(self.fake_main.wh_commands, [{"preheat": True}])
        self.assertTrue(self.fake_main.wh_state["preheat"])

        # Ownership claimed & 300s delayed task persisted
        owner = self.store.get_ownership("water-heater:preheat")
        self.assertEqual(owner["owner_type"], "automation")
        self.assertEqual(owner["automation_id"], "night_bath_zero_cold")
        pending = self.store.list_delayed_tasks(automation_id="night_bath_zero_cold", status="pending")
        self.assertEqual(len(pending), 1)

        # 3. Duplicate report of mode=2 -> deduplicated, NO second command
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=50.0)
        # Switch strong heat (2) -> weak heat (1) -> stays in [1, 2], NO exit & NO retrigger!
        self.fake_main.aupu_state["mode"] = 1
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 1}, now_local=night, now_mono=60.0)
        self.assertEqual(len(self.fake_main.wh_commands), 1)
        self.assertEqual(len(self.store.list_delayed_tasks(automation_id="night_bath_zero_cold", status="pending")), 1)

        # 4. 300s task fires -> turns off preheat & releases ownership
        fire_res = await self.engine.execute_delayed_task(pending[0]["task_id"])
        self.assertEqual(fire_res["status"], "completed")
        self.assertFalse(self.fake_main.wh_state["preheat"])
        self.assertEqual(self.fake_main.wh_commands[-1], {"preheat": False})
        # Idempotent: calling again does nothing
        fire_again = await self.engine.execute_delayed_task(pending[0]["task_id"])
        self.assertEqual(fire_again["status"], "skipped")
        self.assertEqual(len(self.fake_main.wh_commands), 2)

    async def test_night_bath_early_exit_cancels_delay_and_turns_off_immediately(self):
        night = datetime(2026, 12, 26, 23, 0)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=10.0)
        self.fake_main.aupu_state["mode"] = 2
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=20.0)
        self.assertTrue(self.fake_main.wh_state["preheat"])
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 1)

        # User switches Aupu from strong heat (2) to ventilation (4) -> exit triggers!
        self.fake_main.aupu_state["mode"] = 4
        exit_res = await self.engine.on_device_state_event("aupu", {"online": True, "mode": 4}, now_local=night, now_mono=40.0)
        self.assertEqual(exit_res[0]["status"], "exited")
        self.assertFalse(self.fake_main.wh_state["preheat"])
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 0)
        cancelled = self.store.list_delayed_tasks(status="cancelled")
        self.assertEqual(len(cancelled), 1)

    async def test_manual_already_on_and_manual_override_protection(self):
        night = datetime(2026, 12, 26, 22, 0)

        # Case A: User ALREADY turned zero-cold ON manually before Aupu started
        self.fake_main.wh_state["preheat"] = True
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=10.0)
        self.fake_main.aupu_state["mode"] = 2
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=20.0)
        self.assertEqual(len(self.fake_main.wh_commands), 0)  # Did NOT resend ON
        self.assertEqual(len(self.store.list_delayed_tasks(status="pending")), 0)  # Did NOT arm 300s task

        # Aupu exits -> must NOT turn off user's manually-opened zero-cold
        self.fake_main.aupu_state["mode"] = 0
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=40.0)
        self.assertTrue(self.fake_main.wh_state["preheat"])
        self.assertEqual(len(self.fake_main.wh_commands), 0)

        # Case B: Automation opens zero-cold, then user manually overrides mid-countdown
        self.fake_main.wh_state["preheat"] = False
        self.fake_main.aupu_state["mode"] = 1
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 1}, now_local=night, now_mono=60.0)
        self.assertTrue(self.fake_main.wh_state["preheat"])
        pending = self.store.list_delayed_tasks(status="pending")
        self.assertEqual(len(pending), 1)

        # User manually operates water-heater preheat -> ownership moves to manual
        self.engine.on_manual_control("water-heater", ["preheat"])
        fire_res = await self.engine.execute_delayed_task(pending[0]["task_id"])
        self.assertEqual(fire_res["status"], "cancelled")
        self.assertEqual(fire_res["reason"], "manual_override")
        self.assertTrue(self.fake_main.wh_state["preheat"])  # Still ON!

    async def test_offline_exit_reports_honest_failure_and_recovery_on_restart(self):
        night = datetime(2026, 12, 26, 22, 45)
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=10.0)
        self.fake_main.aupu_state["mode"] = 2
        await self.engine.on_device_state_event("aupu", {"online": True, "mode": 2}, now_local=night, now_mono=20.0)

        # Water heater goes offline before exit -> must report failed honestly
        self.fake_main.wh_state["online"] = False
        self.fake_main.aupu_state["mode"] = 0
        exit_res = await self.engine.on_device_state_event("aupu", {"online": True, "mode": 0}, now_local=night, now_mono=40.0)
        self.assertEqual(exit_res[0]["status"], "failed")
        failed_logs = self.store.query_logs(automation_id="night_bath_zero_cold", status="failed")
        self.assertTrue(any("离线" in l["summary"] for l in failed_logs))

        # Test persistent delayed task recovery across engine restart
        now_utc = datetime.now(timezone.utc)
        t_valid = self.store.create_delayed_task(
            automation_id="night_bath_zero_cold", execution_id="e1", device_id="water-heater",
            resource_key="water-heater:preheat", action={"actions": []}, delay_seconds=180,
            execution_version=1, now=now_utc,
        )
        t_expired = self.store.create_delayed_task(
            automation_id="night_bath_zero_cold", execution_id="e2", device_id="water-heater",
            resource_key="water-heater:preheat", action={"actions": []}, delay_seconds=10,
            execution_version=1, now=now_utc - timedelta(seconds=300),
        )
        engine2 = AutomationEngine(self.store)
        summary = engine2.recover_pending_tasks(now_utc=now_utc)
        self.assertEqual(summary["recovered"], 1)
        self.assertEqual(summary["expired"], 1)
        self.assertEqual(self.store.get_delayed_task(t_valid["task_id"])["status"], "pending")
        self.assertEqual(self.store.get_delayed_task(t_expired["task_id"])["status"], "expired")
        engine2.cancel_delayed_task(t_valid["task_id"], "cleanup")
