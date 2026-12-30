"""Cross-Device Timer Workflow Orchestrator (8 standard node types).

Reuses:
- ``app.automation.capabilities.is_timer_action_allowed``
- ``app.automation.device_hub.execute_device_action`` & ``read_device_state``
- ``app.automation.evaluator._compare_leaf``
- ``app.scenes`` & ``app.alerts.AlertMonitor.send_notice``

No duplicate device protocol code. Unknown/offline device states are NEVER
silently treated as ``False``/off or condition-matched.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import time
from typing import Any, Literal, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from app.automation.capabilities import is_timer_action_allowed
from app.automation.device_hub import execute_device_action, read_device_state
from app.automation.evaluator import _compare_leaf
from app.domain.scene_result import scene_result
from app.control_context import provenance
from app.realtime import emit

MAX_WORKFLOW_NODES = 24
MAX_PARALLEL_ACTIONS = 4
MAX_DELAY_SECONDS = 86400  # 24 hours
MAX_WAIT_STATE_SECONDS = 300

CondOp = Literal["EQ", "NE", "GT", "GTE", "LT", "LTE", "IN", "NOT_IN", "BETWEEN"]
UnknownPolicy = Literal["fail", "skip", "proceed"]


class ConditionLeaf(BaseModel):
    device_id: str = Field(min_length=1)
    property: str = Field(min_length=1)
    operator: CondOp = "EQ"
    value: Any = None


class WorkflowConditionGroup(BaseModel):
    operator: Literal["AND", "OR"] = "AND"
    unknown_policy: UnknownPolicy = "fail"
    items: list[ConditionLeaf] = Field(min_length=1, max_length=10)


class DeviceActionNode(BaseModel):
    type: Literal["device_action"] = "device_action"
    device_id: str = Field(min_length=1)
    action_type: Literal["device_on", "device_off", "device_set_mode", "device_set_value"] = "device_off"
    property: str | None = None
    value: Any = None


class SceneNode(BaseModel):
    type: Literal["scene"] = "scene"
    scene_id: str = Field(min_length=1)


class DelayNode(BaseModel):
    type: Literal["delay"] = "delay"
    amount: int = Field(ge=1, le=86400)
    unit: Literal["seconds", "minutes", "hours"] = "minutes"

    def total_seconds(self) -> int:
        mult = 1 if self.unit == "seconds" else (60 if self.unit == "minutes" else 3600)
        return self.amount * mult

    @model_validator(mode="after")
    def validate_bounds(self) -> "DelayNode":
        if self.total_seconds() > MAX_DELAY_SECONDS:
            raise ValueError("单次延时等待不能超过 24 小时")
        return self


class WaitStateNode(BaseModel):
    type: Literal["wait_state"] = "wait_state"
    device_id: str = Field(min_length=1)
    property: str = Field(min_length=1)
    operator: CondOp = "EQ"
    value: Any = True
    timeout_seconds: int = Field(default=30, ge=3, le=MAX_WAIT_STATE_SECONDS)
    poll_interval_seconds: int = Field(default=3, ge=1, le=15)
    on_timeout: Literal["abort", "continue", "skip"] = "abort"


class ConditionNode(BaseModel):
    type: Literal["condition"] = "condition"
    condition: WorkflowConditionGroup
    on_false: Literal["stop", "continue"] = "stop"


class ParallelNode(BaseModel):
    type: Literal["parallel"] = "parallel"
    actions: list[DeviceActionNode] = Field(min_length=2, max_length=MAX_PARALLEL_ACTIONS)

    @model_validator(mode="after")
    def validate_no_same_device_conflict(self) -> "ParallelNode":
        seen: set[str] = set()
        for act in self.actions:
            if act.device_id in seen:
                raise ValueError(f"并行执行节点不允许对同一设备 ({act.device_id}) 同时下发多个冲突动作")
            seen.add(act.device_id)
        return self


class NotifyNode(BaseModel):
    type: Literal["notify"] = "notify"
    event: Literal["always", "on_success", "on_failure", "on_partial"] = "always"
    title: str = Field(default="定时联动通知", min_length=1, max_length=60)
    message: str = Field(default="", max_length=300)


SimpleWorkflowNode = Union[
    DeviceActionNode,
    SceneNode,
    DelayNode,
    WaitStateNode,
    ConditionNode,
    ParallelNode,
    NotifyNode,
]


class BranchNode(BaseModel):
    type: Literal["branch"] = "branch"
    condition: WorkflowConditionGroup
    then_nodes: list[SimpleWorkflowNode] = Field(default_factory=list, max_length=8)
    else_nodes: list[SimpleWorkflowNode] = Field(default_factory=list, max_length=8)


WorkflowNode = Union[
    DeviceActionNode,
    SceneNode,
    DelayNode,
    WaitStateNode,
    ConditionNode,
    BranchNode,
    ParallelNode,
    NotifyNode,
]


def parse_workflow_nodes(raw_nodes: list[dict[str, Any]]) -> list[WorkflowNode]:
    """Validate and parse raw workflow node dicts."""
    if not raw_nodes or len(raw_nodes) > MAX_WORKFLOW_NODES:
        raise ValueError(f"工作流步骤数量必须在 1～{MAX_WORKFLOW_NODES} 之间")
    type_map: dict[str, type[BaseModel]] = {
        "device_action": DeviceActionNode,
        "scene": SceneNode,
        "delay": DelayNode,
        "wait_state": WaitStateNode,
        "condition": ConditionNode,
        "branch": BranchNode,
        "parallel": ParallelNode,
        "notify": NotifyNode,
    }
    parsed: list[WorkflowNode] = []
    for item in raw_nodes:
        if not isinstance(item, dict):
            raise ValueError("工作流节点必须是对象")
        ntype = str(item.get("type") or "")
        cls = type_map.get(ntype)
        if cls is None:
            raise ValueError(f"不支持的工作流节点类型: {ntype}")
        parsed.append(cls.model_validate(item))  # type: ignore[arg-type]
    return parsed


def validate_workflow_safety(nodes: list[dict[str, Any]], main_module: Any) -> None:
    """Validate every device_action and scene reference in a workflow against Capability Registry."""
    parsed = parse_workflow_nodes(nodes)
    valid_scenes = {s.get("id") for s in main_module.scene_manager.list_scenes()}

    def _check_node(node: Any) -> None:
        if isinstance(node, DeviceActionNode):
            ok, reason = is_timer_action_allowed(
                node.device_id, node.action_type, node.property, node.value, main_module
            )
            if not ok:
                raise ValueError(reason)
        elif isinstance(node, SceneNode):
            if node.scene_id not in valid_scenes:
                raise ValueError(f"未知场景: {node.scene_id}")
        elif isinstance(node, ParallelNode):
            for act in node.actions:
                _check_node(act)
        elif isinstance(node, BranchNode):
            for sub in node.then_nodes:
                _check_node(sub)
            for sub in node.else_nodes:
                _check_node(sub)

    for n in parsed:
        _check_node(n)


def is_workflow_protective_off(nodes: list[dict[str, Any]]) -> bool:
    """True when every device action in the workflow is a protective off/stop action."""
    found_dev = False

    def _walk(items: list[dict[str, Any]]) -> bool:
        nonlocal found_dev
        for n in items:
            t = n.get("type")
            if t == "device_action":
                found_dev = True
                if n.get("action_type") == "device_off":
                    continue
                if n.get("action_type") == "device_set_value" and n.get("value") is False:
                    continue
                return False
            if t == "parallel":
                if not _walk(n.get("actions") or []):
                    return False
            if t == "branch":
                if not _walk(n.get("then_nodes") or []) or not _walk(n.get("else_nodes") or []):
                    return False
        return True

    return _walk(nodes) and found_dev


async def evaluate_workflow_condition(
    cond: dict[str, Any],
    main_module: Any,
) -> tuple[bool, bool, str]:
    """Evaluate a WorkflowConditionGroup against real refreshed device states.

    Returns ``(matched, has_unknown_or_offline, human_trace)``.
    Unknown/offline states NEVER default to False/off or condition-matched.
    """
    group = WorkflowConditionGroup.model_validate(cond)
    device_ids = sorted({item.device_id for item in group.items})
    states: dict[str, dict[str, Any]] = {}
    for dev_id in device_ids:
        try:
            st = await read_device_state(dev_id, main_module, force=True)
            states[dev_id] = st if isinstance(st, dict) else {"online": False}
        except Exception as exc:
            states[dev_id] = {"online": False, "_error": str(exc)}

    traces: list[str] = []
    unknown_hit = False
    item_results: list[bool] = []

    for item in group.items:
        st = states.get(item.device_id) or {}
        if st.get("online") is False:
            unknown_hit = True
            traces.append(f"{item.device_id}离线(未知)")
            item_results.append(group.unknown_policy == "proceed")
            continue
        actual = st.get(item.property)
        if actual is None:
            unknown_hit = True
            traces.append(f"{item.device_id}.{item.property}=未知")
            item_results.append(group.unknown_policy == "proceed")
            continue
        ok = _compare_leaf(item.operator, actual, item.value)
        traces.append(f"{item.device_id}.{item.property}({actual}){item.operator}({item.value})={'✓' if ok else '✗'}")
        item_results.append(ok)

    if group.operator == "AND":
        matched = all(item_results)
    else:
        matched = any(item_results)

    if unknown_hit and group.unknown_policy != "proceed":
        # Strict safety: if AND hit unknown, cannot be matched; if OR had no true real item, cannot be matched
        if group.operator == "AND" or not matched:
            matched = False

    joiner = " 且 " if group.operator == "AND" else " 或 "
    return matched, unknown_hit, joiner.join(traces)


async def _exec_single_device_action(
    node: dict[str, Any],
    main_module: Any,
    *,
    max_retries: int,
) -> dict[str, Any]:
    try:
        res = await execute_device_action(
            source="timer",
            device_id=node["device_id"],
            action_type=node["action_type"],
            prop=node.get("property"),
            value=node.get("value"),
            params={},
            main_module=main_module,
            max_retries=max_retries,
        )
        ok = bool(res.get("ok", True)) if isinstance(res, dict) else True
        confirmed = bool(res.get("confirmed", ok)) if isinstance(res, dict) else ok
        if not ok:
            return {
                "node_type": "device_action",
                "action": node,
                "ok": False,
                "confirmed": False,
                "attempts": int(res.get("attempts", 1)) if isinstance(res, dict) else 1,
                "error": str(res.get("error") or "执行失败"),
            }
        return {
            "node_type": "device_action",
            "action": node,
            "ok": True,
            "confirmed": confirmed,
            "attempts": int(res.get("attempts", 1)) if isinstance(res, dict) else 1,
            "detail": "已执行并确认" if confirmed else "指令已下发（待设备回报确认）",
        }
    except Exception as exc:
        return {
            "node_type": "device_action",
            "action": node,
            "ok": False,
            "confirmed": False,
            "attempts": 1,
            "error": str(exc),
        }


async def execute_workflow_nodes(
    nodes: list[dict[str, Any]],
    main_module: Any,
    *,
    max_retries: int = 1,
    persist_delay_threshold_sec: int = 10,
    visited_scenes: set[str] | None = None,
    prior_results: list[dict[str, Any]] | None = None,
    step_offset: int = 0,
) -> dict[str, Any]:
    """Execute workflow nodes sequentially; yields a persistent checkpoint on long delays."""
    results: list[dict[str, Any]] = list(prior_results or [])
    seen_scenes = set(visited_scenes or set())
    # Delay/branch/notification bookkeeping isn't a successful device action.
    # A failed scene must still trigger on_failure after resuming a checkpoint.
    any_ok = any(
        r.get("partial") or (r.get("ok") and r.get("node_type") not in ("delay", "branch", "condition", "notify"))
        for r in results
    )
    any_fail = any(r.get("ok") is False for r in results)
    all_confirmed = all(r.get("confirmed", True) for r in results if r.get("ok"))
    errors: list[str] = [r["error"] for r in results if r.get("error")]

    timer_id = provenance().get("timer_id")
    for idx, node in enumerate(nodes):
        ntype = str(node.get("type") or "")
        if timer_id:
            state = {"wait_state": "waiting_state", "delay": "waiting_delay"}.get(ntype, "running")
            emit("workflow.step", timer_id, timer_id=timer_id, step=step_offset + len(results) + 1,
                 action=ntype, status=state)

        if ntype == "device_action":
            rec = await _exec_single_device_action(node, main_module, max_retries=max_retries)
            results.append(rec)
            if rec["ok"]:
                any_ok = True
                if not rec["confirmed"]:
                    all_confirmed = False
            else:
                any_fail = True
                all_confirmed = False
                if rec.get("error"):
                    errors.append(rec["error"])

        elif ntype == "scene":
            sid = str(node.get("scene_id") or "")
            if sid in seen_scenes:
                err = f"检测到场景循环引用 ({sid})，已阻止执行"
                results.append({"node_type": "scene", "action": node, "ok": False, "confirmed": False, "error": err})
                any_fail = True
                all_confirmed = False
                errors.append(err)
                continue
            seen_scenes.add(sid)
            try:
                outcome = scene_result(await main_module.scene_manager.run_scene(sid, main_module))
                results.append({
                    "node_type": "scene", "action": node, "ok": outcome.ok,
                    "confirmed": outcome.confirmed, "partial": outcome.partial,
                    "detail": outcome.error or f"场景 {sid} 已执行", "error": outcome.error,
                })
                any_ok |= outcome.ok or outcome.partial
                all_confirmed &= outcome.confirmed
                if not outcome.ok:
                    any_fail = True
                    errors.append(outcome.error)
            except Exception as exc:
                results.append({"node_type": "scene", "action": node, "ok": False, "confirmed": False, "error": str(exc)})
                any_fail = True
                all_confirmed = False
                errors.append(str(exc))

        elif ntype == "delay":
            dnode = DelayNode.model_validate(node)
            total_sec = dnode.total_seconds()
            remaining = nodes[idx + 1 :]
            if total_sec >= persist_delay_threshold_sec and remaining:
                results.append({
                    "node_type": "delay",
                    "action": node,
                    "ok": True,
                    "confirmed": True,
                    "detail": f"已持久化等待 {dnode.amount} {dnode.unit}，到期自动续跑剩余 {len(remaining)} 步",
                })
                return {
                    "status": "waiting_delay",
                    "confirmed": all_confirmed,
                    "error": "; ".join(errors),
                    "results": results,
                    "paused_checkpoint": {
                        "resume_after_seconds": total_sec,
                        "remaining_nodes": remaining,
                    },
                }
            if total_sec > 0 and remaining:
                await asyncio.sleep(min(total_sec, persist_delay_threshold_sec))
            results.append({
                "node_type": "delay",
                "action": node,
                "ok": True,
                "confirmed": True,
                "detail": f"等待 {dnode.amount} {dnode.unit} 完成",
            })

        elif ntype == "wait_state":
            wnode = WaitStateNode.model_validate(node)
            deadline = time.monotonic() + wnode.timeout_seconds
            matched = False
            last_actual: Any = None
            last_online = False
            while True:
                try:
                    st = await read_device_state(wnode.device_id, main_module, force=True)
                    last_online = bool(isinstance(st, dict) and st.get("online") is not False)
                    last_actual = st.get(wnode.property) if isinstance(st, dict) else None
                    if last_online and last_actual is not None and _compare_leaf(wnode.operator, last_actual, wnode.value):
                        matched = True
                        break
                except Exception:
                    last_online = False
                if time.monotonic() >= deadline:
                    break
                await asyncio.sleep(min(wnode.poll_interval_seconds, max(0.05, deadline - time.monotonic())))

            if matched:
                any_ok = True
                results.append({
                    "node_type": "wait_state",
                    "action": node,
                    "ok": True,
                    "confirmed": True,
                    "detail": f"已确认 {wnode.device_id}.{wnode.property}={last_actual}",
                })
            else:
                msg = f"等待 {wnode.device_id}.{wnode.property} 超时({wnode.timeout_seconds}s)，当前={'离线' if not last_online else last_actual}"
                if wnode.on_timeout == "continue":
                    results.append({"node_type": "wait_state", "action": node, "ok": True, "confirmed": False, "detail": msg + "（按策略继续）"})
                    all_confirmed = False
                elif wnode.on_timeout == "skip":
                    results.append({"node_type": "wait_state", "action": node, "ok": True, "confirmed": False, "detail": msg + "（已跳过后续步骤）"})
                    return {"status": "skipped", "confirmed": False, "error": msg, "results": results}
                else:
                    results.append({"node_type": "wait_state", "action": node, "ok": False, "confirmed": False, "error": msg})
                    any_fail = True
                    all_confirmed = False
                    errors.append(msg)
                    break

        elif ntype == "condition":
            cnode = ConditionNode.model_validate(node)
            matched, unknown_hit, trace = await evaluate_workflow_condition(cnode.condition.model_dump(), main_module)
            if matched:
                results.append({"node_type": "condition", "action": node, "ok": True, "confirmed": True, "detail": f"条件成立：{trace}"})
            else:
                reason = f"条件未满足({ '含未知/离线状态' if unknown_hit else '不匹配' })：{trace}"
                if cnode.on_false == "stop":
                    results.append({"node_type": "condition", "action": node, "ok": True, "confirmed": True, "detail": reason + "，已终止后续步骤"})
                    if not any_ok and not any_fail:
                        return {"status": "skipped", "confirmed": True, "error": reason, "results": results}
                    break
                results.append({"node_type": "condition", "action": node, "ok": True, "confirmed": True, "detail": reason + "（继续）"})

        elif ntype == "branch":
            bnode = BranchNode.model_validate(node)
            matched, unknown_hit, trace = await evaluate_workflow_condition(bnode.condition.model_dump(), main_module)
            taken = "then" if matched else "else"
            branch_nodes = [n.model_dump() for n in (bnode.then_nodes if matched else bnode.else_nodes)]
            results.append({
                "node_type": "branch",
                "action": node,
                "ok": True,
                "confirmed": True,
                "detail": f"分支走向 {'IF(成立)' if matched else 'ELSE(不成立)'}：{trace}",
                "branch_taken": taken,
            })
            if branch_nodes:
                sub = await execute_workflow_nodes(
                    branch_nodes,
                    main_module,
                    max_retries=max_retries,
                    persist_delay_threshold_sec=persist_delay_threshold_sec,
                    visited_scenes=seen_scenes,
                    step_offset=step_offset + len(results),
                )
                results.extend(sub["results"])
                if sub["status"] == "waiting_delay" and sub.get("paused_checkpoint"):
                    # Append remaining outer nodes after the branch's remaining nodes
                    rem = list(sub["paused_checkpoint"]["remaining_nodes"]) + nodes[idx + 1 :]
                    return {
                        "status": "waiting_delay",
                        "confirmed": all_confirmed and sub["confirmed"],
                        "error": "; ".join(e for e in (errors + ([sub["error"]] if sub.get("error") else [])) if e),
                        "results": results,
                        "paused_checkpoint": {
                            "resume_after_seconds": sub["paused_checkpoint"]["resume_after_seconds"],
                            "remaining_nodes": rem,
                        },
                    }
                if sub["status"] in ("success", "partial_success"):
                    any_ok = True
                if sub["status"] in ("failed", "partial_success"):
                    any_fail = True
                    all_confirmed = False
                    if sub.get("error"):
                        errors.append(sub["error"])
                if not sub["confirmed"]:
                    all_confirmed = False

        elif ntype == "parallel":
            pnode = ParallelNode.model_validate(node)
            sem = asyncio.Semaphore(MAX_PARALLEL_ACTIONS)

            async def _bounded(act_dict: dict[str, Any]) -> dict[str, Any]:
                async with sem:
                    return await _exec_single_device_action(act_dict, main_module, max_retries=max_retries)

            sub_recs = await asyncio.gather(*(_bounded(a.model_dump()) for a in pnode.actions))
            ok_cnt = sum(1 for r in sub_recs if r["ok"])
            fail_cnt = len(sub_recs) - ok_cnt
            grp_ok = fail_cnt == 0
            grp_conf = all(r["confirmed"] for r in sub_recs)
            if ok_cnt > 0:
                any_ok = True
            if fail_cnt > 0:
                any_fail = True
                all_confirmed = False
                for r in sub_recs:
                    if r.get("error"):
                        errors.append(r["error"])
            if not grp_conf:
                all_confirmed = False
            results.append({
                "node_type": "parallel",
                "action": node,
                "ok": grp_ok,
                "partial": 0 < ok_cnt < len(sub_recs),
                "confirmed": grp_conf,
                "detail": f"并行执行完成：成功 {ok_cnt}/{len(sub_recs)}",
                "sub_results": sub_recs,
            })

        elif ntype == "notify":
            from app.admin_policy import executable
            if timer_id and not executable("timer", timer_id, node):
                error = "通知执行授权已失效"
                results.append({"node_type": "notify", "ok": False, "confirmed": False, "error": error})
                errors.append(error)
                any_fail = True
                all_confirmed = False
                continue
            nnode = NotifyNode.model_validate(node)
            cur_status = "failed" if (any_fail and not any_ok) else ("partial_success" if (any_ok and any_fail) else "success")
            should_send = (
                nnode.event == "always"
                or (nnode.event == "on_success" and cur_status == "success")
                or (nnode.event == "on_failure" and cur_status == "failed")
                or (nnode.event == "on_partial" and cur_status == "partial_success")
            )
            if not should_send:
                results.append({"node_type": "notify", "action": node, "ok": True, "confirmed": True, "detail": f"当前状态({cur_status})未命中通知条件({nnode.event})"})
                continue
            alert_mon = getattr(main_module, "alert_monitor", None)
            if alert_mon is None or not hasattr(alert_mon, "send_notice"):
                results.append({"node_type": "notify", "action": node, "ok": True, "confirmed": False, "detail": "系统未启用通知模块"})
                continue
            try:
                now_str = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
                lines = [
                    f"**时间**：{now_str}",
                    f"**结果**：{cur_status}",
                ]
                if nnode.message:
                    lines.append(f"**说明**：{nnode.message}")
                if errors:
                    lines.append(f"**异常**：{'; '.join(errors[:3])}")
                level = "red" if cur_status == "failed" else ("orange" if cur_status == "partial_success" else "green")
                nres = await alert_mon.send_notice(nnode.title, lines, level=level)
                results.append({
                    "node_type": "notify",
                    "action": node,
                    "ok": True,
                    "confirmed": bool(nres.get("sent")),
                    "detail": "飞书通知已发送" if nres.get("sent") else str(nres.get("detail") or "未发送"),
                })
            except Exception as exc:
                results.append({"node_type": "notify", "action": node, "ok": False, "confirmed": False, "error": f"通知发送失败: {exc}"})

    if any_ok and not any_fail:
        status = "success"
    elif any_ok and any_fail:
        status = "partial_success"
    elif any_fail:
        status = "failed"
    else:
        status = "success"

    return {
        "status": status,
        "confirmed": all_confirmed and not any_fail,
        "error": "; ".join(errors),
        "results": results,
    }
