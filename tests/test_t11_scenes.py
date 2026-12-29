"""Exercise all three orchestration paths without talking to devices."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import tests._env  # noqa: F401
from app.automation.engine import AutomationEngine
from app.automation.models import ActionSpec, AutomationRuleCreate, TriggerSpec
from app.automation.store import AutomationStore
from app.scenes import SceneManager
from app.timer_workflow import execute_workflow_nodes
from app.timers import TimerCenter, TimerCreateRequest


def record(ok, failed, skipped=0):
    return {"ok_count": ok, "failed_count": failed, "skipped_count": skipped,
            "results": [{"status": status} for status in
                        ["ok"] * ok + ["failed"] * failed + ["skipped"] * skipped]}


class SceneContracts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.center = TimerCenter(root / "timer.db")
        self.manager = SceneManager()
        self.manager.run_scene = AsyncMock()
        self.services = SimpleNamespace(scene_manager=self.manager)
        self.engine = AutomationEngine(AutomationStore(root / "auto.db"))
        self.engine.bind_main(self.services)
        self.node = {"type": "scene", "scene_id": "away"}

    async def check_both(self, response, status, confirmed):
        self.manager.run_scene.reset_mock()
        self.manager.run_scene.return_value = response
        run = await self.center._execute_action_list(
            [{"kind": "scene", "scene_id": "away"}], self.services, max_retries=2)
        flow = await execute_workflow_nodes([self.node], self.services)
        self.assertEqual((run[0], run[1]), (status, confirmed))
        self.assertEqual((flow["status"], flow["confirmed"]), (status, confirmed))
        self.assertEqual(self.manager.run_scene.await_count, 2)
        if status != "success":
            self.assertTrue(run[2] and flow["error"])

    async def test_recurring_timer_calls_the_real_manager_contract_once(self):
        self.manager.run_scene.return_value = record(2, 0)
        item = self.center.create_timer(TimerCreateRequest(
            name="离家", schedule_kind="daily", time_of_day="09:30",
            actions=[{"kind": "scene", "scene_id": "away"}]), self.services)
        result = await self.center.run_now(item["id"], self.services)
        self.assertEqual(result["status"], "success")
        self.assertTrue(result["confirmed"])
        self.manager.run_scene.assert_awaited_once_with("away", self.services)

    async def test_scene_failure_is_not_success(self):
        await self.check_both(record(0, 1), "failed", False)

    async def test_partial_scene_and_resume(self):
        await self.check_both(record(1, 1), "partial_success", False)
        out = await execute_workflow_nodes([self.node], self.services)
        resumed = await execute_workflow_nodes([], self.services, prior_results=out["results"])
        self.assertEqual(resumed["status"], "partial_success")
        self.assertFalse(resumed["confirmed"])

    async def test_delay_and_notification_do_not_turn_failed_scene_into_partial_success(self):
        self.manager.run_scene.return_value = record(0, 1)
        notice = AsyncMock(return_value={"sent": True})
        self.services.alert_monitor = SimpleNamespace(send_notice=notice)
        paused = await execute_workflow_nodes([
            self.node, {"type": "delay", "amount": 1, "unit": "minutes"},
            {"type": "notify", "event": "on_failure"},
        ], self.services)
        self.assertEqual(paused["status"], "waiting_delay")
        resumed = await execute_workflow_nodes(
            paused["paused_checkpoint"]["remaining_nodes"], self.services, prior_results=paused["results"])
        self.assertEqual(resumed["status"], "failed")
        self.assertFalse(resumed["confirmed"])
        notice.assert_awaited_once()
        self.manager.run_scene.assert_awaited_once()

    async def test_skips_and_invalid_results_cannot_confirm(self):
        sent = record(1, 0)
        sent["results"][0]["confirmed"] = False
        await self.check_both(sent, "success", False)
        await self.check_both(record(1, 0, 1), "success", False)
        for result in (record(0, 0, 2), record(0, 0), None, {}, {"ok": False},
                       {"failed_count": "0", "ok_count": 1}):
            with self.subTest(result=result):
                await self.check_both(result, "failed", False)

    async def test_explicit_legacy_result_and_exception(self):
        await self.check_both({"ok": True, "confirmed": False}, "success", False)
        self.manager.run_scene.side_effect = RuntimeError("no response")
        await self.check_both(None, "failed", False)

    async def test_rule_records_scene_failures(self):
        for response, status in ((record(0, 2), "failed"), (record(1, 1), "failed"),
                                 (record(0, 0, 2), "failed"), (record(2, 0), "completed")):
            self.manager.run_scene.return_value = response
            rule = self.engine.store.create_rule(AutomationRuleCreate(
                name="离家", trigger_type="device_state",
                triggers=[TriggerSpec(type="device_state", device_id="plug",
                                      property="power", operator="EQ", value=True)],
                actions=[ActionSpec(type="execute_scene", scene_id="away")]))
            self.assertEqual((await self.engine.trigger_rule(rule))["status"], status)
