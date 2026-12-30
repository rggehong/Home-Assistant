"""Event-driven Custom Automation Execution Engine with persistent delayed tasks & manual override."""
from __future__ import annotations

import asyncio
import os
import time
from zoneinfo import ZoneInfo
from datetime import datetime, timezone
from typing import Any

from app.automation.device_hub import (
    execute_device_action,
    is_lan_device,
    read_device_state,
    resource_key_for,
)
from app.automation.evaluator import evaluate_condition, trigger_matches
from app.automation.store import AutomationStore
from app.automation.validator import validate_rule_integrity
from app.domain.scene_result import scene_result
from app.control_context import control_context
from app.realtime import emit
from app.core.logging import get_logger

logger = get_logger("automation.engine")

# Expired delayed tasks older than this grace window on restart are marked expired instead of firing late.
RECOVERY_GRACE_SECONDS = 120.0


class AutomationEngine:
    """Independent event-driven automation runtime."""

    def __init__(self, store: AutomationStore | None = None) -> None:
        self.store = store or AutomationStore()
        self._main: Any = None
        self._device_states: dict[str, dict[str, Any]] = {}
        self._state_since: dict[tuple[str, str], float] = {}
        self._rule_locks: dict[str, asyncio.Lock] = {}
        self._last_rule_fire: dict[str, float] = {}
        self._delay_handles: dict[str, asyncio.Task[None]] = {}
        self._last_minute_tick: str = ""
        self._running = False
        self._chain_depth: int = 0
        self._max_chain_depth: int = 3

    def bind_main(self, main_module: Any) -> None:
        self._main = main_module

    def _rule_lock(self, automation_id: str) -> asyncio.Lock:
        lock = self._rule_locks.get(automation_id)
        if lock is None:
            lock = asyncio.Lock()
            self._rule_locks[automation_id] = lock
        return lock

    @staticmethod
    def _local_now(now: datetime | None = None) -> datetime:
        tz = ZoneInfo((os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai")))
        if now is not None:
            return now.astimezone(tz) if now.tzinfo else now.replace(tzinfo=tz)
        return datetime.now(tz)

    # --- Manual Override Priority ---

    def on_manual_control(self, device_id: str, properties: list[str] | tuple[str, ...]) -> None:
        """Called whenever a user controls a device directly via Web/H5 API."""
        for prop in properties:
            rk = f"{device_id}:{prop}"
            prev = self.store.mark_manual_override(rk)
            if prev and prev.get("owner_type") == "automation" and prev.get("automation_id"):
                aid = str(prev["automation_id"])
                rule = self.store.get_rule(aid)
                name = rule["name"] if rule else aid
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=prev.get("execution_id"),
                    device_id=device_id,
                    phase="manual_override",
                    status="ok",
                    summary=f"检测到用户手动操作 {rk}，已将控制权移交用户（自动化后续不越权覆盖）",
                    detail={"resource_key": rk},
                )

    # --- State Event Ingestion & Deduplication ---

    async def on_device_state_event(
        self,
        device_id: str,
        new_state: dict[str, Any],
        *,
        source: str = "poll",
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> list[dict[str, Any]]:
        """Process one device state update; deduplicate identical reports and evaluate rules."""
        mono = time.monotonic() if now_mono is None else now_mono
        prev_state = self._device_states.get(device_id)
        clean_new = dict(new_state)

        # Track per-property duration timestamps & detect actual changes
        changed_fields: list[str] = []
        if prev_state is None:
            for k, v in clean_new.items():
                self._state_since[(device_id, k)] = mono
            self._device_states[device_id] = clean_new
            # First baseline observation does not fire spurious transition events
            return []

        for k, v in clean_new.items():
            if prev_state.get(k) != v:
                changed_fields.append(k)
                self._state_since[(device_id, k)] = mono
        self._device_states[device_id] = clean_new

        if not changed_fields:
            return []  # Strict dedup: repeated identical reports never re-trigger

        local_dt = self._local_now(now_local)
        rules = self.store.list_rules(enabled_only=True)
        tasks = []
        for rule in rules:
            tasks.append(
                self._evaluate_rule_for_event(
                    rule=rule,
                    device_id=device_id,
                    prev_state=prev_state,
                    new_state=clean_new,
                    changed_fields=changed_fields,
                    source=source,
                    now_local=local_dt,
                    now_mono=mono,
                )
            )
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [r for r in results if isinstance(r, dict)]

    async def _evaluate_rule_for_event(
        self,
        *,
        rule: dict[str, Any],
        device_id: str,
        prev_state: dict[str, Any],
        new_state: dict[str, Any],
        changed_fields: list[str],
        source: str,
        now_local: datetime,
        now_mono: float,
    ) -> dict[str, Any] | None:
        aid = rule["automation_id"]

        # 1. Check Exit Conditions FIRST if enabled and subscribed to this device
        exit_cfg = rule.get("exit_conditions")
        if exit_cfg and exit_cfg.get("enabled"):
            exit_triggers = exit_cfg.get("triggers") or []
            for trig in exit_triggers:
                if trig.get("device_id") != device_id:
                    continue
                was_matched = trigger_matches(trig, prev_state)
                now_matched = trigger_matches(trig, new_state)
                if trig.get("on_enter_only", True):
                    fired = (not was_matched) and now_matched
                else:
                    fired = now_matched
                if fired:
                    return await self._run_exit_condition(
                        rule=rule,
                        device_id=device_id,
                        trigger_state=new_state,
                        now_local=now_local,
                        now_mono=now_mono,
                    )

        # 2. Check Entry Triggers
        triggers = rule.get("triggers") or []
        matched_trigger = None
        for trig in triggers:
            if trig.get("device_id") != device_id:
                continue
            was_matched = trigger_matches(trig, prev_state)
            now_matched = trigger_matches(trig, new_state)
            if trig.get("on_enter_only", True):
                fired = (not was_matched) and now_matched
            else:
                fired = now_matched
            if fired:
                matched_trigger = trig
                break

        if not matched_trigger:
            return None

        return await self.trigger_rule(
            rule,
            trigger_device=device_id,
            trigger_state=new_state,
            trigger_reason=f"{device_id}.{matched_trigger.get('property') or matched_trigger.get('type')} 满足触发条件 ({source})",
            now_local=now_local,
            now_mono=now_mono,
        )

    async def trigger_rule(
        self,
        rule: dict[str, Any],
        *,
        trigger_device: str | None = None,
        trigger_state: dict[str, Any] | None = None,
        trigger_reason: str = "事件触发",
        bypass_conditions: bool = False,
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> dict[str, Any]:
        aid = rule["automation_id"]
        name = rule["name"]
        policy = rule.get("execution_policy") or {}
        cooldown = int(policy.get("cooldown_seconds") or 0)
        mono = time.monotonic() if now_mono is None else now_mono
        local_dt = self._local_now(now_local)

        from app.admin_policy import executable, validate_invoker
        if trigger_device == "manual":
            validate_invoker("automation", rule)
        if not executable("automation", aid, rule):
            self.store.add_log(automation_id=aid, automation_name=name, phase="trigger", status="skipped",
                               summary="执行授权失效")
            return {"automation_id": aid, "status": "skipped", "reason": "permission_revoked"}
        lock = self._rule_lock(aid)
        if lock.locked() and policy.get("overlap_policy", "ignore") == "ignore":
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                device_id=trigger_device,
                phase="trigger",
                status="skipped",
                summary="规则正在执行中，已跳过重复并发触发",
            )
            return {"automation_id": aid, "status": "skipped", "reason": "already_running"}

        async with lock:
            last_t = self._last_rule_fire.get(aid)
            if not bypass_conditions and cooldown > 0 and last_t is not None and (mono - last_t) < cooldown:
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    device_id=trigger_device,
                    phase="trigger",
                    status="skipped",
                    summary=f"处于冷却期 ({cooldown}s)，跳过重复触发",
                )
                return {"automation_id": aid, "status": "skipped", "reason": "cooldown"}

            # Evaluate additional conditions (time window + device states)
            if not bypass_conditions and rule.get("conditions"):
                await self._prefetch_condition_devices(rule["conditions"])
                cond_ok, trace = evaluate_condition(
                    rule["conditions"],
                    states=self._device_states,
                    now_local=local_dt,
                    state_since=self._state_since,
                    now_mono=mono,
                )
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    device_id=trigger_device,
                    phase="condition",
                    status="ok" if cond_ok else "skipped",
                    summary=f"条件判断{'通过' if cond_ok else '不满足'}：{trace}",
                    detail={"matched": cond_ok, "trace": trace},
                )
                if not cond_ok:
                    return {"automation_id": aid, "status": "skipped", "reason": trace}

            self._last_rule_fire[aid] = mono
            exec_version = int(rule.get("version") or 1)
            exec_id = self.store.create_execution(
                automation_id=aid,
                execution_version=exec_version,
                trigger_device=trigger_device,
                trigger_state=trigger_state,
                trigger_reason=trigger_reason,
            )
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=exec_id,
                device_id=trigger_device,
                phase="trigger",
                status="ok",
                summary=f"规则已触发：{trigger_reason}",
                detail={"trigger_state": trigger_state},
            )

            ctx = {
                "rule": rule,
                "execution_id": exec_id,
                "execution_version": exec_version,
                "owned_resources": [],
                "had_failure": False,
                "had_delay": False,
                "now_local": local_dt,
                "now_mono": mono,
            }
            try:
                with control_context("automation", automation_id=aid, execution_id=exec_id):
                    await self._run_action_list(rule.get("actions") or [], ctx)
                final_status = "failed" if ctx["had_failure"] else ("waiting_delay" if ctx["had_delay"] else "completed")
                self.store.finish_execution(exec_id, final_status, owned_resources=ctx["owned_resources"])
                self.store.record_rule_run(aid, "failed" if ctx["had_failure"] else "ok")
                self._report_result(ctx, final_status)
                return {
                    "automation_id": aid,
                    "execution_id": exec_id,
                    "status": final_status,
                    "owned_resources": ctx["owned_resources"],
                }
            except Exception as exc:
                self.store.finish_execution(exec_id, "failed", error_message=str(exc))
                self.store.record_rule_run(aid, "failed")
                self._report_result(ctx, "failed")
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="error",
                    status="failed",
                    summary=f"规则执行异常：{exc}",
                )
                return {"automation_id": aid, "execution_id": exec_id, "status": "failed", "error": str(exc)}

    async def _prefetch_condition_devices(self, node: dict[str, Any] | None) -> None:
        if not node or not self._main:
            return
        dev_ids: set[str] = set()

        def walk(n: dict[str, Any]) -> None:
            if n.get("device_id"):
                dev_ids.add(str(n["device_id"]))
            for c in n.get("children") or []:
                walk(c)

        walk(node)
        for did in dev_ids:
            if did not in self._device_states:
                self._device_states[did] = await read_device_state(did, self._main)

    @staticmethod
    def _report_result(ctx: dict[str, Any], status: str) -> None:
        # Execution state and device confirmation are different. Do not alter
        # persisted outcomes, ownership, trigger policies or retry behaviour.
        aid = ctx["rule"]["automation_id"]
        if status in ("completed", "exited"):
            if ctx["had_delay"]:
                status = "waiting_delay"
            elif ctx.get("unconfirmed"):
                status = "unconfirmed"
            elif ctx.get("device_receipt") and status == "completed":
                status = "confirmed"
        emit("automation.finished", aid, automation_id=aid, status=status)

    async def _run_action_list(self, actions: list[dict[str, Any]], ctx: dict[str, Any]) -> None:
        rule = ctx["rule"]
        aid = rule["automation_id"]
        name = rule["name"]
        exec_id = ctx["execution_id"]
        exec_ver = ctx["execution_version"]
        policy = rule.get("execution_policy") or {}
        timeout = float(policy.get("timeout_seconds") or 15.0)
        max_retries = int(policy["max_retries"]) if policy.get("max_retries") is not None else 1

        from app.admin_policy import executable

        for act in actions:
            atype = act.get("type")
            ctx["step"] = ctx.get("step", 0) + 1
            emit("automation.step", aid, automation_id=aid, step=ctx["step"], action=atype,
                 status="waiting_state" if atype == "wait_until" else "running")
            # These side effects do not pass through DeviceExecutor. Re-evaluate
            # each one after a delay, without suppressing a later protective off.
            if atype in {"notify", "cancel_task", "delay"} and not executable("automation", aid, act):
                ctx["had_failure"] = True
                self.store.add_log(
                    automation_id=aid, automation_name=name, execution_id=exec_id,
                    phase="action", status="skipped", summary=f"{atype} 执行授权失效",
                )
                continue

            if atype == "parallel":
                sub_acts = act.get("actions") or []
                seen_devs: set[str] = set()
                valid_subs: list[dict[str, Any]] = []
                for sa in sub_acts[:4]:
                    sd = str(sa.get("device_id") or "")
                    if sd and sd in seen_devs:
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            device_id=sd,
                            phase="action",
                            status="skipped",
                            summary=f"并行组内跳过同设备冲突动作：{sd}",
                        )
                        continue
                    if sd:
                        seen_devs.add(sd)
                    valid_subs.append(sa)
                sem = asyncio.Semaphore(4)

                async def _run_par(one: dict[str, Any]) -> None:
                    async with sem:
                        await self._run_action_list([one], ctx)

                await asyncio.gather(*(_run_par(sa) for sa in valid_subs), return_exceptions=True)
                continue

            if atype == "notify":
                ev_filter = str(act.get("notify_event") or "always")
                cur_failed = bool(ctx.get("had_failure"))
                should_send = (
                    ev_filter == "always"
                    or (ev_filter == "on_success" and not cur_failed)
                    or (ev_filter == "on_failure" and cur_failed)
                    or (ev_filter == "on_partial" and cur_failed)
                )
                alert_mon = getattr(self._main, "alert_monitor", None) if self._main else None
                if should_send and alert_mon and hasattr(alert_mon, "send_notice"):
                    title = str(act.get("title") or f"自动化通知 · {name}")
                    msg = str(act.get("message") or f"规则「{name}」已执行")
                    lines = [f"**规则**：{name}", f"**说明**：{msg}"]
                    try:
                        nres = await alert_mon.send_notice(title, lines, level="red" if cur_failed else "green")
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="notify",
                            status="ok" if nres.get("sent") else "skipped",
                            summary="飞书通知已发送" if nres.get("sent") else str(nres.get("detail") or "未配置飞书通知"),
                        )
                    except Exception as exc:
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="notify",
                            status="failed",
                            summary=f"飞书通知发送失败：{exc}",
                        )
                continue

            if atype == "action_group":
                await self._run_action_list(act.get("actions") or [], ctx)
                continue

            if atype == "condition":
                cond = act.get("condition")
                # Always refresh live device state for devices referenced inside IF branch
                if cond and self._main:
                    dev_ids: set[str] = set()
                    def _collect(n: dict[str, Any]) -> None:
                        if n.get("device_id"):
                            dev_ids.add(str(n["device_id"]))
                        for ch in n.get("children") or []:
                            _collect(ch)
                    _collect(cond)
                    for did in dev_ids:
                        self._device_states[did] = await read_device_state(did, self._main, force=True)

                ok, trace = evaluate_condition(
                    cond,
                    states=self._device_states,
                    now_local=ctx["now_local"],
                    state_since=self._state_since,
                    now_mono=ctx["now_mono"],
                )
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="condition",
                    status="ok" if ok else "skipped",
                    summary=f"分支判断 ({'THEN' if ok else 'ELSE'})：{trace}",
                )
                branch = act.get("then_actions") if ok else act.get("else_actions")
                if branch:
                    await self._run_action_list(branch, ctx)
                continue

            if atype == "delay":
                delay_sec = int(act.get("delay_seconds") or 60)
                dev_id = act.get("device_id") or ""
                prop = act.get("property")
                follow_actions = act.get("then_actions") or []
                rk = resource_key_for(dev_id, prop, "device_set_value") if dev_id else None
                task = self.store.create_delayed_task(
                    automation_id=aid,
                    execution_id=exec_id,
                    device_id=dev_id or "multi",
                    resource_key=rk,
                    action={"actions": follow_actions},
                    delay_seconds=delay_sec,
                    execution_version=exec_ver,
                )
                ctx["had_delay"] = True
                self._arm_delay_timer(task)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    device_id=dev_id or None,
                    phase="delay_create",
                    status="pending",
                    summary=f"已创建 {delay_sec} 秒延时任务 ({task['task_id']})",
                    detail={"task_id": task["task_id"], "scheduled_at": task["scheduled_at"], "resource_key": rk},
                )
                continue

            if atype == "cancel_task":
                target_aid = act.get("target_automation_id") or aid
                reason = act.get("cancel_reason") or "由自动化动作取消"
                cancelled = self.cancel_tasks_for_automation(target_aid, reason=reason)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="delay_cancel",
                    status="cancelled",
                    summary=f"已取消 {len(cancelled)} 条待执行延时任务（原因：{reason}）",
                )
                continue

            if atype == "execute_scene":
                scene_id = act.get("scene_id")
                if not scene_id or not self._main:
                    ctx["had_failure"] = True
                    self.store.add_log(
                        automation_id=aid, automation_name=name, execution_id=exec_id,
                        phase="action", status="failed", summary="场景或执行环境缺失",
                    )
                else:
                    try:
                        res = await self._main.scene_manager.run_scene(scene_id, self._main)
                        outcome = scene_result(res)
                        if not outcome.ok:
                            ctx["had_failure"] = True
                        elif not outcome.confirmed or ("ok_count" in res and not all(
                            r.get("confirmed") is True for r in res["results"]
                        )):
                            ctx["unconfirmed"] = True
                        receipt = outcome.error or ("已确认" if outcome.confirmed else "已执行，未全部确认")
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="action",
                            status="ok" if outcome.ok else "failed",
                            summary=f"执行联动场景「{scene_id}」{receipt}",
                            detail=res if isinstance(res, dict) else None,
                        )
                    except Exception as exc:
                        ctx["had_failure"] = True
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            phase="action",
                            status="failed",
                            summary=f"执行场景「{scene_id}」失败：{exc}",
                        )
                continue

            if atype == "wait_until":
                w_cond = act.get("wait_condition")
                w_timeout = min(int(act.get("timeout_seconds") or 30), 120)
                deadline = time.monotonic() + w_timeout
                matched = False
                while time.monotonic() < deadline:
                    ok, _ = evaluate_condition(
                        w_cond, states=self._device_states, now_local=self._local_now(),
                        state_since=self._state_since, now_mono=time.monotonic(),
                    )
                    if ok:
                        matched = True
                        break
                    await asyncio.sleep(1.0)
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=exec_id,
                    phase="condition",
                    status="ok" if matched else "skipped",
                    summary="等待状态条件达成" if matched else f"等待状态条件超时 ({w_timeout}s)",
                )
                if matched and act.get("then_actions"):
                    await self._run_action_list(act["then_actions"], ctx)
                elif not matched and act.get("else_actions"):
                    await self._run_action_list(act["else_actions"], ctx)
                continue

            # Device control actions: device_on / device_off / device_set_mode / device_set_value
            if atype in ("device_on", "device_off", "device_set_mode", "device_set_value"):
                dev_id = act.get("device_id") or ""
                prop = act.get("property")
                val = act.get("value")
                rk = resource_key_for(dev_id, prop, atype)

                # Ownership guard: never turn off a resource owned by manual user or another automation
                if act.get("require_ownership") and policy.get("respect_manual_override", True):
                    owner = self.store.get_ownership(rk)
                    if not owner or owner.get("owner_type") != "automation" or owner.get("automation_id") != aid:
                        reason = "当前归属为用户手动操作，跳过自动关闭" if (owner and owner.get("owner_type") == "manual") else "该资源并非由本自动化开启，跳过关闭"
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            device_id=dev_id,
                            phase="action",
                            status="skipped",
                            summary=f"{rk}：{reason}",
                            detail={"owner": owner},
                        )
                        continue

                # Skip-if-already-active guard: do NOT resend or hijack user's existing ON state
                if act.get("skip_if_already_active") and self._main:
                    live = await read_device_state(dev_id, self._main, force=True)
                    self._device_states[dev_id] = live
                    check_prop = (rk.rsplit(":", 1)[-1] if atype in ("device_on", "device_off")
                                  else prop or "power")
                    expected_val = True if atype == "device_on" else (False if atype == "device_off" else val)
                    if live.get("online") and live.get(check_prop) == expected_val:
                        self.store.add_log(
                            automation_id=aid,
                            automation_name=name,
                            execution_id=exec_id,
                            device_id=dev_id,
                            phase="action",
                            status="skipped",
                            summary=f"{dev_id}.{check_prop} 已处于目标状态 ({expected_val})，不重复下发也不接管控制权",
                        )
                        continue

                res = await execute_device_action(
                    device_id=dev_id,
                    action_type=atype,
                    prop=prop,
                    value=val,
                    params=act.get("params") or {},
                    main_module=self._main,
                    source="automation",
                    timeout=timeout,
                    max_retries=max_retries,
                )
                if res.get("state"):
                    self._device_states[dev_id] = {**(self._device_states.get(dev_id) or {}), **res["state"]}

                if res.get("ok"):
                    ctx["device_receipt"] = True
                    if res.get("confirmed") is not True:
                        ctx["unconfirmed"] = True
                    if act.get("claim_ownership") and policy.get("ownership_tracking", True):
                        self.store.claim_ownership(
                            rk, automation_id=aid, execution_id=exec_id, execution_version=exec_ver
                        )
                        ctx["owned_resources"].append(rk)
                    elif act.get("require_ownership"):
                        self.store.release_ownership(rk, automation_id=aid)

                    receipt = "回读已确认" if res.get("confirmed") else "指令已下发，未确认回读"
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        execution_id=exec_id,
                        device_id=dev_id,
                        phase="readback",
                        status="ok",
                        summary=f"已执行 {dev_id}.{prop or atype} -> {val if val is not None else atype}（{receipt}）",
                        detail={"confirmed": res.get("confirmed"), "resource_key": rk},
                    )
                else:
                    ctx["had_failure"] = True
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        execution_id=exec_id,
                        device_id=dev_id,
                        phase="readback",
                        status="failed",
                        summary=f"执行 {dev_id}.{prop or atype} 失败：{res.get('error') or '未知错误'}",
                        detail={"offline": res.get("offline"), "error": res.get("error")},
                    )

    # --- Exit Condition Execution ---

    async def _run_exit_condition(
        self,
        *,
        rule: dict[str, Any],
        device_id: str,
        trigger_state: dict[str, Any],
        now_local: datetime,
        now_mono: float,
    ) -> dict[str, Any]:
        aid = rule["automation_id"]
        name = rule["name"]
        exit_cfg = rule.get("exit_conditions") or {}

        # Only skip if there are no pending delayed tasks, no owned resources, AND no unconditional exit actions
        pending_tasks = self.store.list_delayed_tasks(automation_id=aid, status="pending")
        owned = [o for o in self.store.list_ownership() if o.get("owner_type") == "automation" and o.get("automation_id") == aid]
        exit_actions = exit_cfg.get("actions") or []
        has_unconditional_action = any(not a.get("require_ownership") for a in exit_actions)
        if not pending_tasks and not owned and not has_unconditional_action:
            return {"automation_id": aid, "status": "skipped", "reason": "no_active_task_or_ownership"}

        async with self._rule_lock(aid):
            # Step 1: Re-verify real device state before firing exit actions
            if exit_cfg.get("verify_real_state", True) and self._main:
                verified = await read_device_state(device_id, self._main, force=True)
                self._device_states[device_id] = verified
            if exit_cfg.get("conditions"):
                ok, trace = evaluate_condition(
                    exit_cfg["conditions"],
                    states=self._device_states,
                    now_local=now_local,
                    state_since=self._state_since,
                    now_mono=now_mono,
                )
                if not ok:
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        device_id=device_id,
                        phase="exit",
                        status="skipped",
                        summary=f"退出条件实测回读未确认，已取消退出：{trace}",
                    )
                    return {"automation_id": aid, "status": "skipped", "reason": "exit_verify_failed"}

            exec_ver = int(rule.get("version") or 1)
            exec_id = self.store.create_execution(
                automation_id=aid,
                execution_version=exec_ver,
                trigger_device=device_id,
                trigger_state=trigger_state,
                trigger_reason=f"退出条件满足 ({device_id})",
            )

            # Step 2: Cancel pending delayed tasks
            from app.admin_policy import executable
            if exit_cfg.get("cancel_delayed_tasks", True) and executable("automation", aid, exit_cfg):
                cancelled = self.cancel_tasks_for_automation(aid, reason="退出条件触发，提前取消延时任务")
                if cancelled:
                    self.store.add_log(
                        automation_id=aid,
                        automation_name=name,
                        execution_id=exec_id,
                        device_id=device_id,
                        phase="delay_cancel",
                        status="cancelled",
                        summary=f"退出条件触发，已取消 {len(cancelled)} 条未执行的延时任务",
                        detail={"task_ids": [t["task_id"] for t in cancelled]},
                    )

            # Step 3: Execute exit actions (respecting ownership & honest offline reporting)
            ctx = {
                "rule": rule,
                "execution_id": exec_id,
                "execution_version": exec_ver,
                "owned_resources": [],
                "had_failure": False,
                "had_delay": False,
                "now_local": now_local,
                "now_mono": now_mono,
            }
            with control_context("automation_exit", automation_id=aid, execution_id=exec_id):
                await self._run_action_list(exit_cfg.get("actions") or [], ctx)
            status = "failed" if ctx["had_failure"] else "exited"
            self.store.finish_execution(exec_id, status)
            self._report_result(ctx, status)
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=exec_id,
                device_id=device_id,
                phase="exit",
                status="failed" if ctx["had_failure"] else "ok",
                summary="退出条件执行完成" if not ctx["had_failure"] else "退出条件执行存在设备离线或失败",
            )
            return {"automation_id": aid, "execution_id": exec_id, "status": status}

    # --- Persistent Delayed Task Management ---

    def _arm_delay_timer(self, task: dict[str, Any]) -> None:
        tid = task["task_id"]
        old = self._delay_handles.pop(tid, None)
        if old and not old.done():
            old.cancel()
        try:
            loop = asyncio.get_running_loop()
            self._delay_handles[tid] = loop.create_task(self._wait_and_fire_task(tid))
        except RuntimeError as fallback_error:
            logger.debug("delay timer scheduling: %s", type(fallback_error).__name__)

    async def _wait_and_fire_task(self, task_id: str) -> None:
        try:
            task = self.store.get_delayed_task(task_id)
            if not task or task["status"] != "pending":
                return
            sched_dt = datetime.fromisoformat(task["scheduled_at"])
            delay = max(0.0, (sched_dt - datetime.now(timezone.utc)).total_seconds())
            if delay > 0:
                await asyncio.sleep(delay)
            await self.execute_delayed_task(task_id)
        except asyncio.CancelledError:
            return
        finally:
            self._delay_handles.pop(task_id, None)

    async def execute_delayed_task(self, task_id: str) -> dict[str, Any]:
        """Idempotently execute a due persistent delayed task with version & ownership checks."""
        task = self.store.get_delayed_task(task_id)
        if not task or task["status"] != "pending":
            return {"task_id": task_id, "status": "skipped", "reason": "not_pending"}

        rule = self.store.get_rule(task["automation_id"])
        if not rule or not rule.get("enabled"):
            self.store.mark_task_status(task_id, "cancelled", cancel_reason="规则已禁用或删除")
            emit("automation.finished", task["automation_id"], automation_id=task["automation_id"], status="cancelled")
            return {"task_id": task_id, "status": "cancelled", "reason": "rule_disabled"}

        if int(rule.get("version") or 1) != int(task["execution_version"]):
            self.store.mark_task_status(task_id, "cancelled", cancel_reason="规则已更新，旧版本任务作废")
            emit("automation.finished", task["automation_id"], automation_id=task["automation_id"], status="cancelled")
            return {"task_id": task_id, "status": "cancelled", "reason": "version_mismatch"}

        # Atomic claim so duplicate timers cannot double-execute
        if not self.store.claim_pending_task_for_run(task_id):
            return {"task_id": task_id, "status": "skipped", "reason": "already_claimed"}

        aid = rule["automation_id"]
        name = rule["name"]
        rk = task.get("resource_key")
        policy = rule.get("execution_policy") or {}

        # Verify ownership / manual override before firing
        if rk and policy.get("respect_manual_override", True):
            owner = self.store.get_ownership(rk)
            if owner and owner.get("owner_type") == "manual":
                self.store.mark_task_status(task_id, "cancelled", cancel_reason="已被用户手动覆盖")
                emit("automation.finished", aid, automation_id=aid, status="cancelled")
                self.store.add_log(
                    automation_id=aid,
                    automation_name=name,
                    execution_id=task["execution_id"],
                    device_id=task["device_id"],
                    phase="delay_fire",
                    status="cancelled",
                    summary=f"延时任务 {task_id} 到期，但 {rk} 已被用户手动操作覆盖，取消自动关闭",
                )
                return {"task_id": task_id, "status": "cancelled", "reason": "manual_override"}

        follow_actions = (task.get("action") or {}).get("actions") or []
        emit("automation.started", aid, automation_id=aid, status="running", action="delay_fire")
        ctx = {
            "rule": rule,
            "execution_id": task["execution_id"],
            "execution_version": task["execution_version"],
            "owned_resources": [],
            "had_failure": False,
            "had_delay": False,
            "now_local": self._local_now(),
            "now_mono": time.monotonic(),
        }
        try:
            with control_context("delay", automation_id=aid, execution_id=task["execution_id"], task_id=task_id):
                await self._run_action_list(follow_actions, ctx)
            final_st = "failed" if ctx["had_failure"] else "completed"
            self.store.mark_task_status(task_id, final_st)
            self.store.finish_execution(task["execution_id"], final_st)
            self._report_result(ctx, final_st)
            self.store.add_log(
                automation_id=aid,
                automation_name=name,
                execution_id=task["execution_id"],
                device_id=task["device_id"],
                phase="delay_fire",
                status="failed" if ctx["had_failure"] else "ok",
                summary=f"延时任务 {task_id} 到期执行{'成功' if not ctx['had_failure'] else '失败'}",
            )
            return {"task_id": task_id, "status": final_st}
        except Exception as exc:
            self.store.mark_task_status(task_id, "failed", cancel_reason=str(exc))
            self._report_result(ctx, "failed")
            return {"task_id": task_id, "status": "failed", "error": str(exc)}

    def cancel_delayed_task(self, task_id: str, reason: str = "手动取消") -> bool:
        handle = self._delay_handles.pop(task_id, None)
        if handle and not handle.done():
            handle.cancel()
        return self.store.cancel_delayed_task(task_id, reason)

    def cancel_tasks_for_automation(self, automation_id: str, reason: str = "任务取消") -> list[dict[str, Any]]:
        cancelled = self.store.cancel_tasks_for_automation(automation_id, reason)
        for t in cancelled:
            h = self._delay_handles.pop(t["task_id"], None)
            if h and not h.done():
                h.cancel()
        return cancelled

    def extend_delayed_task(self, task_id: str, extend_seconds: int) -> dict[str, Any] | None:
        updated = self.store.extend_delayed_task(task_id, extend_seconds)
        if updated:
            self._arm_delay_timer(updated)
        return updated

    def reset_delayed_task(self, task_id: str, delay_seconds: int) -> dict[str, Any] | None:
        updated = self.store.reset_delayed_task(task_id, delay_seconds)
        if updated:
            self._arm_delay_timer(updated)
        return updated

    def recover_pending_tasks(self, *, now_utc: datetime | None = None) -> dict[str, int]:
        """Restore valid unexpired pending delayed tasks and finalize orphaned running executions after restart."""
        now = now_utc or datetime.now(timezone.utc)
        stale_closed = self.store.finalize_stale_running_executions("服务重启导致执行中断")
        pending = self.store.list_delayed_tasks(status="pending", limit=500)
        recovered = 0
        expired = 0
        cancelled = 0
        for task in pending:
            rule = self.store.get_rule(task["automation_id"])
            if not rule or not rule.get("enabled") or int(rule.get("version") or 1) != int(task["execution_version"]):
                self.store.mark_task_status(task["task_id"], "cancelled", cancel_reason="重启恢复时规则已变更或禁用")
                cancelled += 1
                continue
            sched_dt = datetime.fromisoformat(task["scheduled_at"])
            age_past = (now - sched_dt).total_seconds()
            if age_past > RECOVERY_GRACE_SECONDS:
                self.store.mark_task_status(task["task_id"], "expired", cancel_reason="服务离线期间任务已过期")
                expired += 1
                continue
            self._arm_delay_timer(task)
            recovered += 1
        logger.info("automation recovery: recovered=%d expired=%d cancelled=%d", recovered, expired, cancelled)
        return {"recovered": recovered, "expired": expired, "cancelled": cancelled}

    # --- Subscribed Device Monitor & Time Trigger Loop ---

    def _subscribed_devices(self) -> set[str]:
        devs: set[str] = set()
        for rule in self.store.list_rules(enabled_only=True):
            for trig in rule.get("triggers") or []:
                if trig.get("device_id"):
                    devs.add(str(trig["device_id"]))
            ec = rule.get("exit_conditions")
            if ec and ec.get("enabled"):
                for trig in ec.get("triggers") or []:
                    if trig.get("device_id"):
                        devs.add(str(trig["device_id"]))
        return devs

    async def tick_time_triggers(self, now_local: datetime | None = None) -> None:
        local_dt = self._local_now(now_local)
        minute_key = local_dt.strftime("%Y-%m-%d %H:%M")
        if minute_key == self._last_minute_tick:
            return
        self._last_minute_tick = minute_key
        hhmm = local_dt.strftime("%H:%M")
        iso_day = local_dt.isoweekday()

        for rule in self.store.list_rules(enabled_only=True):
            for trig in rule.get("triggers") or []:
                if trig.get("type") not in ("time", "schedule"):
                    continue
                if trig.get("at_time") != hhmm:
                    continue
                wd = trig.get("weekdays")
                if wd and iso_day not in wd:
                    continue
                await self.trigger_rule(
                    rule,
                    trigger_device="clock",
                    trigger_state={"time": hhmm, "weekday": iso_day},
                    trigger_reason=f"定时触发 ({hhmm})",
                    now_local=local_dt,
                )
                break

    async def run_loop(self, main_module: Any) -> None:
        """Main background loop: recovers delayed tasks, watches subscribed devices, ticks time triggers."""
        self.bind_main(main_module)
        self._running = True
        self.recover_pending_tasks()
        last_cloud_poll = 0.0
        try:
            while self._running:
                try:
                    await self.tick_time_triggers()
                    subscribed = self._subscribed_devices()
                    now_m = time.monotonic()
                    poll_cloud = (now_m - last_cloud_poll) >= 15.0
                    if poll_cloud:
                        last_cloud_poll = now_m
                    for did in subscribed:
                        if not is_lan_device(did) and not poll_cloud:
                            continue
                        st = await read_device_state(did, main_module, force=False, timeout=5.0)
                        await self.on_device_state_event(did, st, source="poll")
                except Exception as exc:
                    logger.debug("automation loop iteration warning: %s", exc)
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            self._running = False
            for h in list(self._delay_handles.values()):
                if not h.done():
                    h.cancel()
            self._delay_handles.clear()
            raise


    # --- Strictly Read-Only Dry-Run Simulation (Never sends write commands) ---

    async def simulate_rule(
        self,
        rule: dict[str, Any],
        *,
        now_local: datetime | None = None,
    ) -> dict[str, Any]:
        """Evaluate triggers, conditions, and planned actions against real states WITHOUT writing to any device."""
        local_dt = self._local_now(now_local)
        mono = time.monotonic()

        # Collect all referenced device IDs from triggers, conditions, and actions
        dev_ids: set[str] = set()
        for t in rule.get("triggers") or []:
            if t.get("device_id"):
                dev_ids.add(str(t["device_id"]))

        def _walk_cond(node: dict[str, Any] | None) -> None:
            if not isinstance(node, dict):
                return
            if node.get("device_id"):
                dev_ids.add(str(node["device_id"]))
            for ch in node.get("children") or []:
                _walk_cond(ch)

        def _walk_acts(acts: list[dict[str, Any]] | None) -> None:
            for a in acts or []:
                if a.get("device_id"):
                    dev_ids.add(str(a["device_id"]))
                _walk_cond(a.get("condition"))
                _walk_acts(a.get("then_actions"))
                _walk_acts(a.get("else_actions"))
                _walk_acts(a.get("actions"))

        _walk_cond(rule.get("conditions"))
        _walk_acts(rule.get("actions"))

        snapshots: dict[str, dict[str, Any]] = {}
        for did in sorted(dev_ids):
            if self._main is not None:
                try:
                    st = await read_device_state(did, self._main, force=True)
                    snapshots[did] = st if isinstance(st, dict) else {"online": False}
                    continue
                except Exception as fallback_error:
                    logger.debug("simulation read; using cached state: %s", type(fallback_error).__name__)
            snapshots[did] = dict(self._device_states.get(did) or {"online": False})

        # Evaluate triggers against current real state
        trigger_evals: list[dict[str, Any]] = []
        any_trig = False
        for t in rule.get("triggers") or []:
            ttype = t.get("type")
            if ttype in ("time", "schedule"):
                at_t = t.get("at_time") or ""
                now_hm = local_dt.strftime("%H:%M")
                wd = t.get("weekdays")
                ok = (at_t == now_hm) and (not wd or local_dt.isoweekday() in wd)
                trigger_evals.append({"type": ttype, "matched": ok, "detail": f"计划时间 {at_t}，当前 {now_hm}"})
                if ok:
                    any_trig = True
            else:
                did = str(t.get("device_id") or "")
                st = snapshots.get(did) or {"online": False}
                ok = bool(st.get("online")) and trigger_matches(t, st)
                trigger_evals.append({
                    "type": ttype,
                    "device_id": did,
                    "matched": ok,
                    "detail": f"{did}.{t.get('property')} 当前={st.get(t.get('property') or '')}，在线={'是' if st.get('online') else '否'}",
                })
                if ok:
                    any_trig = True

        # Evaluate additional conditions
        cond_ok, cond_trace = evaluate_condition(
            rule.get("conditions"),
            states=snapshots,
            now_local=local_dt,
            state_since=self._state_since,
            now_mono=mono,
        )

        # Build dry-run planned actions preview (never sends commands!)
        planned_steps: list[dict[str, Any]] = []

        def _plan_acts(acts: list[dict[str, Any]] | None) -> None:
            for a in acts or []:
                at = a.get("type")
                if at == "condition":
                    bok, btr = evaluate_condition(a.get("condition"), states=snapshots, now_local=local_dt, now_mono=mono)
                    planned_steps.append({"type": "condition", "summary": f"条件分支 {'成立(IF)' if bok else '不成立(ELSE)'}：{btr}"})
                    _plan_acts(a.get("then_actions") if bok else a.get("else_actions"))
                elif at == "delay":
                    planned_steps.append({"type": "delay", "summary": f"延时等待 {a.get('delay_seconds')} 秒后执行后续动作（服务端持久化）"})
                    _plan_acts(a.get("then_actions"))
                elif at == "parallel":
                    sub_names = [f"{s.get('device_id')}.{s.get('property') or s.get('type')}" for s in (a.get("actions") or [])]
                    planned_steps.append({"type": "parallel", "summary": f"并行执行：{', '.join(sub_names)}"})
                elif at == "notify":
                    planned_steps.append({"type": "notify", "summary": f"发送飞书通知：{a.get('title') or rule.get('name')}"})
                elif at == "execute_scene":
                    planned_steps.append({"type": "execute_scene", "summary": f"执行智能场景：{a.get('scene_id')}"})
                else:
                    did = a.get("device_id")
                    st = snapshots.get(str(did)) or {}
                    offline_note = "（当前离线，实际执行将按离线策略处理）" if st.get("online") is False else ""
                    planned_steps.append({
                        "type": at,
                        "device_id": did,
                        "summary": f"拟执行 {did}.{a.get('property') or at} -> {a.get('value')}{offline_note}",
                    })

        _plan_acts(rule.get("actions"))
        validation = validate_rule_integrity(rule, existing_rules=self.store.list_rules())

        return {
            "simulated": True,
            "dry_run": True,
            "automation_id": rule.get("automation_id"),
            "name": rule.get("name"),
            "evaluated_at": local_dt.isoformat(),
            "timezone": (os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai")),
            "triggers_matched": any_trig,
            "trigger_details": trigger_evals,
            "conditions_matched": cond_ok,
            "condition_trace": cond_trace,
            "would_execute": bool(any_trig and cond_ok),
            "planned_steps": planned_steps,
            "device_snapshots": snapshots,
            "validation": validation,
            "note": "模拟执行仅读取实时设备状态并推演结果，未向任何设备发送控制指令。",
        }


automation_engine = AutomationEngine()
