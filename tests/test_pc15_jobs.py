"""Isolated PC-15 event contracts. No scheduler, device or remote I/O."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from app.automation.engine import AutomationEngine
from app.automation.models import AutomationRuleCreate
from app.automation.store import AutomationStore
from app.scenes import SceneManager, _send
from app.timers import TimerCenter


class JobEvents(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.timers = TimerCenter(root / "timers.db")
        self.engine = AutomationEngine(AutomationStore(root / "automation.db"))
        self.messages = []
        for module in ("timers", "timer_workflow", "automation.engine", "automation.store", "scenes"):
            self.enterContext(patch(f"app.{module}.emit", side_effect=self.event))
        self.enterContext(patch("app.admin_policy.executable", return_value=True))
        self.enterContext(patch("app.admin_policy.guard_scene"))

    def event(self, topic, resource, **payload):
        self.messages.append((topic, resource, payload))

    def assert_safe(self):
        self.assertNotIn("private", repr(self.messages))
        for _, resource, payload in self.messages:
            self.assertIn(resource, payload.values())
            self.assertLessEqual(set(payload), {"automation_id", "timer_id", "scene_id",
                                                "status", "step", "action", "duration_ms"})

    async def test_timer_receipts_and_failure_do_not_change_execution(self):
        timer = {"name": "private", "id": "job", "actions": [
            {"kind": "device", "device_id": "private", "action_type": "device_off"}]}
        for ok, confirmed, status in [(True, False, "unconfirmed"), (True, True, "confirmed"), (False, False, "failed")]:
            self.messages.clear()
            result = {"ok": ok, "confirmed": confirmed, "error": "" if ok else "private"}
            with patch("app.timers.execute_device_action", AsyncMock(return_value=result)) as send:
                record = await self.timers.execute_timer(timer, None)
            send.assert_awaited_once()
            self.assertEqual(record["status"], "success" if ok else "failed")
            self.assertEqual([e[0] for e in self.messages], ["schedule.started", "schedule.step", "schedule.finished"])
            self.assertEqual(self.messages[0][2]["status"], "accepted")
            self.assertEqual(self.messages[-1][2]["status"], status)
            self.assert_safe()

    async def test_workflow_delay_never_confirms_completion(self):
        timer = {"id": "flow", "name": "private", "workflow_nodes": [
            {"type": "delay", "amount": 1, "unit": "minutes"}, {"type": "notify", "title": "private"}]}
        record = await self.timers.execute_timer(timer, None)
        self.assertEqual(record["status"], "waiting_delay")
        self.assertEqual([e[0] for e in self.messages], ["workflow.started", "workflow.step", "workflow.finished"])
        self.assertEqual(self.messages[1][2]["step"], 1)
        self.assertEqual(self.messages[-1][2]["status"], "waiting_delay")
        self.assertEqual(len(self.timers.list_checkpoints()), 1)
        self.assert_safe()

    async def test_unconfirmed_automation_keeps_original_rule_semantics(self):
        rule = self.engine.store.create_rule(AutomationRuleCreate(
            name="private", trigger_type="device_state",
            triggers=[{"type": "device_state", "device_id": "plug", "property": "power", "operator": "EQ", "value": True}],
            actions=[{"type": "device_off", "device_id": "plug"}]))
        with patch("app.automation.engine.execute_device_action",
                   AsyncMock(return_value={"ok": True, "confirmed": False})) as send:
            result = await self.engine.trigger_rule(rule)
        send.assert_awaited_once()
        self.assertEqual(result["status"], "completed")
        self.assertEqual([e[0] for e in self.messages], ["automation.started", "automation.step", "automation.finished"])
        self.assertEqual(self.messages[-1][2]["status"], "unconfirmed")
        self.assert_safe()

    async def test_scene_partial_and_failed_dispatch(self):
        async def actions(_):
            await _send("private", "power", AsyncMock(return_value={}))
            return [{"status": "ok", "target": "private"}, {"status": "failed", "detail": "private"}]

        manager = SceneManager()
        with patch.object(manager, "_run_away", actions), patch.object(manager, "_save_run"), \
                patch("app.admin_db.database") as db:
            db.return_value.is_file.return_value = False
            record = await manager.run_scene("away", SimpleNamespace())
        self.assertEqual(record["failed_count"], 1)
        self.assertEqual([e[0] for e in self.messages], ["scene.started", "scene.step", "scene.finished"])
        self.assertEqual(self.messages[-1][2]["status"], "partial_success")
        with patch.object(manager, "_run_away", AsyncMock(side_effect=RuntimeError("private"))):
            with self.assertRaises(RuntimeError):
                await manager.run_scene("away", None)
        self.assertEqual(self.messages[-1][2]["status"], "failed")
        self.assert_safe()
