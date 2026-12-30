"""Comprehensive 15-scenario lifecycle & ownership regression tests for AutomationEngine."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from app.automation.engine import AutomationEngine
from app.automation.models import (
    ActionSpec,
    AutomationRuleCreate,
    AutomationRuleUpdate,
    ConditionNode,
    ExecutionPolicy,
    TriggerSpec,
)
from app.automation.store import AutomationStore

CST = timezone(timedelta(hours=8))


def _bath_rule(aid: str = "night_bath", *, extra_action: ActionSpec | None = None, extra_exit: ActionSpec | None = None) -> AutomationRuleCreate:
    delay_follow = [
        ActionSpec(
            type="device_set_value",
            device_id="water-heater",
            property="preheat",
            value=False,
            require_ownership=True,
        )
    ]
    actions = [
        ActionSpec(
            type="device_set_value",
            device_id="water-heater",
            property="preheat",
            value=True,
            skip_if_already_active=True,
            claim_ownership=True,
        ),
        ActionSpec(type="delay", delay_seconds=300, device_id="water-heater", property="preheat", then_actions=delay_follow),
    ]
    if extra_action:
        actions.insert(1, extra_action)

    exit_actions = [
        ActionSpec(
            type="device_set_value",
            device_id="water-heater",
            property="preheat",
            value=False,
            require_ownership=True,
        )
    ]
    if extra_exit:
        exit_actions.append(extra_exit)

    return AutomationRuleCreate(
        automation_id=aid,
        name="浴霸智能热水联动",
        enabled=True,
        triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="IN", value=[1, 2], on_enter_only=True)],
        conditions=ConditionNode(
            operator="AND",
            children=[
                ConditionNode(
                    operator="TIME_RANGE",
                    time_windows=[dict(id="tw1", name="夜间时段", enabled=True, start_time="15:00", end_time="01:00", weekdays=[1, 2, 3, 4, 5, 6, 7])],
                )
            ],
        ),
        actions=actions,
        exit_conditions=dict(
            enabled=True,
            triggers=[TriggerSpec(type="device_state", device_id="aupu", property="mode", operator="NOT_IN", value=[1, 2], on_enter_only=True)],
            verify_real_state=True,
            cancel_delayed_tasks=True,
            actions=exit_actions,
        ),
        execution_policy=ExecutionPolicy(ownership_tracking=True, respect_manual_override=True, cooldown_seconds=0),
    )


class AutomationLifecycle15Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="auto_lc_")
        self.store = AutomationStore(Path(self._tmp.name) / "automations.db")
        for r in self.store.list_rules():
            self.store.delete_rule(r["automation_id"])
        self.engine = AutomationEngine(self.store)
        self.engine.bind_main(object())
        self.aupu = {"online": True, "mode": 0, "mode_name": "待机", "power": False}
        self.wh = {"online": True, "preheat": False}
        self.fan = {"online": True, "power": False}
        self.commands: list[tuple[str, str, object]] = []
        self.wh_write_fail = False
        self.now_local = datetime(2026, 12, 30, 22, 43, 0, tzinfo=CST)

        async def fake_read(did, main, force=False):
            if did == "aupu":
                return dict(self.aupu)
            if did == "water-heater":
                return dict(self.wh)
            if did == "fan":
                return dict(self.fan)
            return {"online": False}

        async def fake_exec(**kw):
            did = kw["device_id"]
            val = kw.get("value")
            prop = kw.get("prop") or kw.get("property") or ("power" if kw.get("action_type") in ("device_on", "device_off") else "")
            self.commands.append((did, prop, val))
            if did == "water-heater":
                if self.wh_write_fail or not self.wh.get("online"):
                    return {"ok": False, "error": "offline_or_failed"}
                self.wh["preheat"] = bool(val)
                return {"ok": True, "confirmed": True, "state": dict(self.wh)}
            if did == "fan":
                self.fan["power"] = bool(val)
                return {"ok": True, "confirmed": True, "state": dict(self.fan)}
            return {"ok": True, "confirmed": True}

        self._p1 = patch("app.automation.engine.read_device_state", side_effect=fake_read)
        self._p2 = patch("app.automation.engine.execute_device_action", side_effect=fake_exec)
        self._p3 = patch("app.admin_policy.executable", return_value=True)
        self._p1.start()
        self._p2.start()
        self._p3.start()

    def tearDown(self) -> None:
        self._p3.stop()
        self._p2.stop()
        self._p1.stop()
        for t in list(self.engine._delay_handles.values()):
            t.cancel()
        self._tmp.cleanup()

    async def _set_aupu(self, mode: int, *, online: bool = True, dt: datetime | None = None) -> list[dict]:
        self.aupu = {"online": online, "mode": mode if online else None, "power": bool(mode) if online else None}
        return await self.engine.on_device_state_event("aupu", dict(self.aupu), source="poll", now_local=dt or self.now_local)

    async def _init_baseline(self) -> None:
        await self._set_aupu(0)

    def _pending(self, aid: str = "night_bath") -> list[dict]:
        return self.store.list_delayed_tasks(automation_id=aid, status="pending", limit=20)

    # 1. 正常运行5分钟后自动关闭
    async def test_01_normal_5min_auto_close(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        self.assertEqual(self.commands, [("water-heater", "preheat", True)])
        tasks = self._pending()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(self.store.get_ownership("water-heater:preheat")["automation_id"], "night_bath")

        res = await self.engine.execute_delayed_task(tasks[0]["task_id"])
        self.assertEqual(res["status"], "completed")
        self.assertEqual(self.commands, [("water-heater", "preheat", True), ("water-heater", "preheat", False)])
        self.assertIsNone(self.store.get_ownership("water-heater:preheat"))
        self.assertEqual(len(self._pending()), 0)

    # 2. 运行2分钟后提前关闭浴霸
    async def test_02_early_exit_after_2min(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        self.assertEqual(len(self._pending()), 1)

        await self._set_aupu(0, dt=self.now_local + timedelta(minutes=2))
        self.assertEqual(self.commands, [("water-heater", "preheat", True), ("water-heater", "preheat", False)])
        self.assertEqual(len(self._pending()), 0)
        self.assertIsNone(self.store.get_ownership("water-heater:preheat"))

    # 3. 自动关闭后17分钟再关闭浴霸 (exact 22:43 -> 22:48 -> 23:05 production case!)
    async def test_03_close_aupu_17min_after_auto_close_no_missing_owner(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]
        await self.engine.execute_delayed_task(task_id)
        runs_before = self.store.list_execution_runs(automation_id="night_bath")
        self.assertEqual(len(runs_before), 1)
        self.assertEqual(runs_before[0]["result_code"], "completed")

        # 17 minutes later: turn off Aupu
        res = await self._set_aupu(0, dt=self.now_local + timedelta(minutes=22))
        self.assertEqual(res[0]["status"], "already_completed")
        # Zero extra device commands, zero new executions, zero missing_owner logs!
        self.assertEqual(self.commands, [("water-heater", "preheat", True), ("water-heater", "preheat", False)])
        runs_after = self.store.list_execution_runs(automation_id="night_bath")
        self.assertEqual(len(runs_after), 1)
        codes = [((l.get("detail") or {}).get("code")) for l in self.store.query_logs(automation_id="night_bath")]
        self.assertNotIn("missing_owner", codes)
        # Next round after exiting warm wind and turning back ON must work cleanly
        await self._set_aupu(1, dt=self.now_local + timedelta(minutes=25))
        self.assertEqual(len(self.commands), 3)
        self.assertEqual(self.commands[-1], ("water-heater", "preheat", True))

    # 4. 零冷水原本已经开启
    async def test_04_preheat_already_on_noop(self):
        self.wh["preheat"] = True
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        self.assertEqual(self.commands, [])
        self.assertIsNone(self.store.get_ownership("water-heater:preheat"))
        runs = self.store.list_execution_runs(automation_id="night_bath")
        self.assertEqual(runs[0]["result_code"], "noop")

    # 5. 用户中途手动关闭
    async def test_05_manual_off_mid_run(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]
        self.wh["preheat"] = False
        self.engine.on_manual_control("water-heater", ["preheat"])

        res = await self.engine.execute_delayed_task(task_id)
        self.assertEqual(res["reason"], "manual_override")
        self.assertEqual(self.commands, [("water-heater", "preheat", True)])

    # 6. 用户中途手动关闭后再次开启
    async def test_06_manual_off_then_manual_on_survives(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]
        self.wh["preheat"] = False
        self.engine.on_manual_control("water-heater", ["preheat"])
        self.wh["preheat"] = True
        self.engine.on_manual_control("water-heater", ["preheat"])

        await self.engine.execute_delayed_task(task_id)
        await self._set_aupu(0)
        self.assertTrue(self.wh["preheat"])
        self.assertEqual(self.commands, [("water-heater", "preheat", True)])

    # 7. 强暖切换弱暖不重复触发、不重置计时
    async def test_07_strong_to_weak_warm_does_not_retrigger(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        orig_task = self._pending()[0]
        res = await self._set_aupu(1, dt=self.now_local + timedelta(minutes=1))
        self.assertEqual(res, [])
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self._pending()[0]["task_id"], orig_task["task_id"])

    # 8. 快速重复开关 + 离线抖动恢复不误触发
    async def test_08_rapid_toggle_and_offline_blip_dedup(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        # Transient offline poll blip then back online with same mode=2 -> must NOT retrigger!
        await self._set_aupu(0, online=False)
        res_blip = await self._set_aupu(2, online=True)
        self.assertEqual(res_blip, [])
        self.assertEqual(len(self.commands), 1)
        # Rapid off then on -> cleanly exits then starts new round
        await self._set_aupu(0)
        await self._set_aupu(2)
        self.assertEqual(self.commands, [
            ("water-heater", "preheat", True),
            ("water-heater", "preheat", False),
            ("water-heater", "preheat", True),
        ])

    # 9. 延时到期与退出事件同时发生 -> 严格幂等，仅执行一次关闭
    async def test_09_delay_expiry_and_exit_race_idempotent(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]

        await asyncio.gather(
            self.engine.execute_delayed_task(task_id),
            self._set_aupu(0, dt=self.now_local + timedelta(minutes=5)),
        )
        offs = [c for c in self.commands if c == ("water-heater", "preheat", False)]
        self.assertEqual(len(offs), 1)
        self.assertIsNone(self.store.get_ownership("water-heater:preheat"))

    # 10. 服务重启后恢复运行状态
    async def test_10_restart_recovers_pending_task(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        self.assertEqual(len(self._pending()), 1)

        engine2 = AutomationEngine(self.store)
        engine2.bind_main(object())
        rec = engine2.recover_pending_tasks()
        self.assertEqual(rec["recovered"], 1)
        for t in list(engine2._delay_handles.values()):
            t.cancel()

    # 11. 多条规则同时控制一个设备
    async def test_11_two_rules_contend_single_device(self):
        self.store.create_rule(_bath_rule("bath_a"))
        self.store.create_rule(_bath_rule("bath_b"))
        await self._init_baseline()
        await self._set_aupu(2)
        # Only one rule turns it ON and owns it; the second sees already_active
        ons = [c for c in self.commands if c == ("water-heater", "preheat", True)]
        self.assertEqual(len(ons), 1)
        owner = self.store.get_ownership("water-heater:preheat")
        self.assertIn(owner["automation_id"], ("bath_a", "bath_b"))

    # 12. 规则修改后旧任务继续到期 -> version_mismatch 取消
    async def test_12_rule_update_invalidates_old_delayed_task(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]
        self.store.update_rule("night_bath", AutomationRuleUpdate(actions=_bath_rule().actions))

        res = await self.engine.execute_delayed_task(task_id)
        self.assertIn(res["status"], ("skipped", "cancelled"))
        self.assertEqual(self.commands, [("water-heater", "preheat", True)])

    # 13. 跨午夜运行 (15:00-01:00 at 00:30)
    async def test_13_cross_midnight_window(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        midnight_dt = datetime(2026, 12, 31, 0, 30, 0, tzinfo=CST)
        await self._set_aupu(2, dt=midnight_dt)
        self.assertEqual(self.commands, [("water-heater", "preheat", True)])
        self.assertEqual(len(self._pending()), 1)

    # 14. 自动恢复失败及设备离线 -> 保留控制权并记录失败
    async def test_14_restore_failure_and_offline_preserves_owner(self):
        self.store.create_rule(_bath_rule())
        await self._init_baseline()
        await self._set_aupu(2)
        task_id = self._pending()[0]["task_id"]
        self.wh["online"] = False

        res = await self.engine.execute_delayed_task(task_id)
        self.assertEqual(res["status"], "failed")
        self.assertEqual(self.store.get_ownership("water-heater:preheat")["automation_id"], "night_bath")
        runs = self.store.list_execution_runs(automation_id="night_bath")
        self.assertIn(runs[0]["result_code"], ("failed", "partial_failed"))

    # 15. 多设备场景部分动作提前完成 -> 退出时只恢复剩余设备且不报 missing_owner
    async def test_15_multi_device_partial_completion(self):
        rule = _bath_rule(
            extra_action=ActionSpec(type="device_set_value", device_id="fan", property="power", value=True, skip_if_already_active=True, claim_ownership=True),
            extra_exit=ActionSpec(type="device_set_value", device_id="fan", property="power", value=False, require_ownership=True),
        )
        self.store.create_rule(rule)
        await self._init_baseline()
        await self._set_aupu(2)
        self.assertTrue(self.wh["preheat"])
        self.assertTrue(self.fan["power"])

        # 5 min: water-heater auto-closes via delay, while fan is still owned by rule
        task_id = self._pending()[0]["task_id"]
        await self.engine.execute_delayed_task(task_id)
        self.assertFalse(self.wh["preheat"])
        self.assertTrue(self.fan["power"])

        # 10 min: user turns off Aupu -> fan MUST turn off, water-heater MUST NOT re-send or log missing_owner!
        res = await self._set_aupu(0, dt=self.now_local + timedelta(minutes=10))
        self.assertEqual(res[0]["status"], "exited")
        self.assertFalse(self.fan["power"])
        self.assertEqual(self.commands.count(("water-heater", "preheat", False)), 1)
        self.assertEqual(self.commands.count(("fan", "power", False)), 1)
        codes = [((l.get("detail") or {}).get("code")) for l in self.store.query_logs(automation_id="night_bath")]
        self.assertNotIn("missing_owner", codes)


if __name__ == "__main__":
    unittest.main()
