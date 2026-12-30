"""REST API routes for the Custom Smart Home Automation Engine V1.0."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.core import auth
from app.core.container import container
from app.automation.capabilities import REGISTRY_VERSION, build_capability_registry
from app.automation.device_hub import get_capability_registry, list_capabilities
from app.automation.semantics import get_semantic_catalog
from app.automation.validator import (
    analyze_rule_relationships, build_merge_preview, detect_all_rule_conflicts,
    validate_ownership, validate_rule_integrity,
)
from app.automation.models import (
    AutomationMergeRequest,
    AutomationReorderRequest,
    AutomationRuleCreate,
    AutomationRuleUpdate,
    DelayedTaskExtendRequest,
    RuleVersionConflict,
)

router = APIRouter()


def _check_same_origin(request: Request) -> None:
    auth.require_same_origin(request)


def _require_valid(report: dict[str, Any]) -> None:
    if not report["valid"]:
        detail = "；".join(dict.fromkeys(issue["message"] for issue in report["errors"]))
        raise HTTPException(status_code=422, detail=detail)


def _prepare_update(current: dict[str, Any], payload: AutomationRuleUpdate) -> AutomationRuleUpdate:
    if payload.expected_version is not None and payload.expected_version != current["version"]:
        raise HTTPException(status_code=409, detail="规则已更新，请重新加载后核对。")
    # Even an older client without an editor version must not race the read/check/write.
    changes = payload.model_dump(exclude_unset=True)
    changes["expected_version"] = current["version"]
    if payload.enabled is False and changes.keys() <= {"enabled", "expected_version"}:
        # A legacy rule must always be pausable, even when no longer valid for new writes.
        return AutomationRuleUpdate.model_validate(changes)
    for key in ("execution_policy", "exit_conditions"):
        if isinstance(changes.get(key), dict):
            changes[key] = {**(current.get(key) or {}), **changes[key]}
    # Only the optional condition trees accept an explicit clear. Lists are
    # full replacements; omitted fields preserve the stored tree and its IDs.
    changes = {k: v for k, v in changes.items() if v is not None or k in ("conditions", "exit_conditions")}
    _require_valid(validate_rule_integrity({**current, **changes}))
    return AutomationRuleUpdate.model_validate(changes)


@router.get("/api/capabilities", dependencies=[Depends(auth.require_token)])
async def get_device_capability_registry() -> dict[str, Any]:
    specs = build_capability_registry(container)
    flat = get_capability_registry(container)
    from app.admin_policy import allowed
    scope = allowed()
    if scope is not None:
        specs = [s for s in specs if s.device_id in scope]
        flat = [item for item in flat if item["device_id"] in scope]
    return {
        "version": REGISTRY_VERSION,
        "devices": [s.to_legacy_device_dict() for s in specs],
        "capabilities": flat,
        "summary": {
            "device_count": len(specs),
            "capability_count": len(flat),
            "writable_count": sum(1 for c in flat if c["writable"]),
            "schedulable_count": sum(1 for c in flat if c["schedule_supported"]),
        },
    }


@router.get("/api/automations/capabilities", dependencies=[Depends(auth.require_token)])
async def get_automation_capabilities() -> dict[str, Any]:
    return {
        "registry_version": REGISTRY_VERSION,
        "devices": list_capabilities(container),
        "scenes": container.scene_manager.list_scenes(),
        "semantics": get_semantic_catalog(),
        "operators": [
            {"id": "EQ", "label": "等于"},
            {"id": "NE", "label": "不等于"},
            {"id": "GT", "label": "大于"},
            {"id": "GTE", "label": "大于等于"},
            {"id": "LT", "label": "小于"},
            {"id": "LTE", "label": "小于等于"},
            {"id": "IN", "label": "属于任一"},
            {"id": "NOT_IN", "label": "不属于"},
            {"id": "BETWEEN", "label": "区间内"},
            {"id": "STATE_DURATION", "label": "状态持续"},
            {"id": "TIME_RANGE", "label": "时间段内"},
        ],
    }


@router.get("/api/automations/activity", dependencies=[Depends(auth.require_token)])
async def automation_activity(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await asyncio.to_thread(container.automation_engine.store.activity, datetime.now(timezone.utc))
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=503, detail="自动化执行记录暂不可用") from exc


@router.get("/api/automations/status/summary", dependencies=[Depends(auth.require_token)])
async def get_automation_summary() -> dict[str, Any]:
    rules = container.automation_engine.store.list_rules()
    pending_tasks = container.automation_engine.store.list_delayed_tasks(status="pending", limit=50)
    ownership = container.automation_engine.store.list_ownership()
    return {
        "total_rules": len(rules),
        "enabled_rules": sum(1 for r in rules if r.get("enabled")),
        "pending_tasks": pending_tasks,
        "ownership": ownership,
    }


@router.get("/api/automations/tasks/list", dependencies=[Depends(auth.require_token)])
async def list_delayed_tasks(
    automation_id: str | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return container.automation_engine.store.list_delayed_tasks(
        automation_id=automation_id, status=status, limit=limit
    )


@router.post("/api/automations/tasks/{task_id}/cancel", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def cancel_delayed_task(task_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    ok = container.automation_engine.cancel_delayed_task(task_id, reason="用户手动取消延时任务")
    if not ok:
        raise HTTPException(status_code=404, detail="未找到待执行的延时任务")
    return {"ok": True, "task_id": task_id, "status": "cancelled"}


@router.post("/api/automations/tasks/{task_id}/extend", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def extend_delayed_task(
    task_id: str,
    payload: DelayedTaskExtendRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    updated = container.automation_engine.extend_delayed_task(task_id, payload.extend_seconds)
    if not updated:
        raise HTTPException(status_code=404, detail="未找到待执行的延时任务")
    return updated



@router.get("/api/automations/runs", dependencies=[Depends(auth.require_token)])
async def query_automation_runs(
    automation_id: str | None = None,
    result_code: str | None = None,
    limit: int = Query(default=40, ge=1, le=200),
) -> list[dict[str, Any]]:
    return container.automation_engine.store.list_execution_runs(
        automation_id=automation_id,
        result_code=result_code,
        limit=limit,
    )

@router.get("/api/automations/logs/list", dependencies=[Depends(auth.require_token)])
async def query_automation_logs(
    automation_id: str | None = None,
    device_id: str | None = None,
    status: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = Query(default=80, ge=1, le=300),
) -> list[dict[str, Any]]:
    return container.automation_engine.store.query_logs(
        automation_id=automation_id,
        device_id=device_id,
        status=status,
        since=since,
        until=until,
        limit=limit,
    )


@router.get("/api/automations", dependencies=[Depends(auth.require_token)])
async def list_automations() -> list[dict[str, Any]]:
    rules = container.automation_engine.store.list_rules()
    pending = container.automation_engine.store.list_delayed_tasks(status="pending", limit=100)
    stats = container.automation_engine.store.rule_execution_stats()
    conflicts = detect_all_rule_conflicts(rules)
    relationships = analyze_rule_relationships(rules)
    by_auto: dict[str, list[dict[str, Any]]] = {}
    for t in pending:
        by_auto.setdefault(t["automation_id"], []).append(t)
    for r in rules:
        aid = r["automation_id"]
        r["pending_tasks"] = by_auto.get(aid, [])
        r["stats"] = stats.get(aid, {"run_count": 0, "success_count": 0, "failed_count": 0, "success_rate": None})
        r["conflicts"] = conflicts.get(aid, [])
        r["relationships"] = relationships.get(aid, [])
        r["diagnostics"] = container.automation_engine.rule_diagnostics(r)
    return rules


@router.post("/api/automations", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def create_automation(
    payload: AutomationRuleCreate,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    _require_valid(validate_rule_integrity(payload.model_dump()))
    return container.automation_engine.store.create_rule(payload)


@router.post("/api/automations/reorder", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def reorder_automations(
    payload: AutomationReorderRequest,
    request: Request,
    response: Response,
) -> list[dict[str, Any]]:
    response.headers["Cache-Control"] = "no-store"
    return container.automation_engine.store.reorder_rules(payload.ordered_ids)


@router.get("/api/automations/merges", dependencies=[Depends(auth.require_token)])
async def list_automation_merges() -> list[dict[str, Any]]:
    return container.automation_engine.store.list_merges(active_only=True)


@router.get("/api/automations/{automation_id}", dependencies=[Depends(auth.require_token)])
async def get_automation(automation_id: str) -> dict[str, Any]:
    rule = container.automation_engine.store.get_rule(automation_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    rule["pending_tasks"] = container.automation_engine.store.list_delayed_tasks(
        automation_id=automation_id, status="pending"
    )
    rule["diagnostics"] = container.automation_engine.rule_diagnostics(rule)
    return rule


@router.put("/api/automations/{automation_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_automation(
    automation_id: str,
    payload: AutomationRuleUpdate,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    store = container.automation_engine.store
    current = store.get_rule(automation_id)
    if not current:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    try:
        updated = store.update_rule(automation_id, _prepare_update(current, payload))
    except RuleVersionConflict as exc:
        raise HTTPException(status_code=409, detail="规则已更新，请重新加载后核对。") from exc
    if not updated:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    if current["version"] != updated["version"]:
        container.automation_engine.cancel_tasks_for_automation(automation_id, reason="规则已更新或暂停")
    return updated


@router.delete("/api/automations/{automation_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def delete_automation(automation_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    container.automation_engine.cancel_tasks_for_automation(automation_id, reason="规则已删除")
    ok = container.automation_engine.store.delete_rule(automation_id)
    if not ok:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    return {"ok": True, "automation_id": automation_id}


@router.post("/api/automations/{automation_id}/run", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def run_automation_now(automation_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    rule = container.automation_engine.store.get_rule(automation_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    _require_valid(validate_ownership(rule))
    container.automation_engine.bind_main(container)
    return await container.automation_engine.trigger_rule(
        rule,
        trigger_device="manual",
        trigger_state={},
        trigger_reason="用户手动试运行",
        bypass_conditions=True,
    )

@router.post("/api/automations/validate", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def validate_automation_rule(payload: dict[str, Any], request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    existing = container.automation_engine.store.list_rules()
    return validate_rule_integrity(payload, existing_rules=existing)


@router.post("/api/automations/{automation_id}/duplicate", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def duplicate_automation(automation_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    store = container.automation_engine.store
    rule = store.get_rule(automation_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    _require_valid(validate_rule_integrity(rule))
    copied = store.duplicate_rule(automation_id)
    if not copied:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    return copied


@router.post("/api/automations/{automation_id}/simulate", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def simulate_automation(automation_id: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    rule = container.automation_engine.store.get_rule(automation_id)
    if not rule:
        raise HTTPException(status_code=404, detail="自动化规则不存在")
    container.automation_engine.bind_main(container)
    return await container.automation_engine.simulate_rule(rule)


@router.post("/api/automations/merge/preview", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def preview_automation_merge(
    payload: AutomationMergeRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    src_rules = []
    for rid in payload.rule_ids:
        r = container.automation_engine.store.get_rule(rid)
        if not r:
            raise HTTPException(status_code=404, detail=f"规则不存在: {rid}")
        src_rules.append(r)
    return build_merge_preview(src_rules, merged_name=payload.name)


@router.post("/api/automations/merge/apply", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def apply_automation_merge(
    payload: AutomationMergeRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    src_rules = []
    for rid in payload.rule_ids:
        r = container.automation_engine.store.get_rule(rid)
        if not r:
            raise HTTPException(status_code=404, detail=f"规则不存在: {rid}")
        src_rules.append(r)
    preview = build_merge_preview(src_rules, merged_name=payload.name)
    if not preview["eligible"] or not preview["merged_rule"]:
        raise HTTPException(status_code=422, detail="；".join(preview["reasons"]))
    merged_create = AutomationRuleCreate.model_validate(preview["merged_rule"])
    res = container.automation_engine.store.apply_rule_merge(payload.rule_ids, merged_create)
    for rid in payload.rule_ids:
        container.automation_engine.cancel_tasks_for_automation(rid, reason="规则已合并为多时段规则")
    return res


@router.post("/api/automations/merge/{merge_id}/revert", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def revert_automation_merge(
    merge_id: str,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        res = container.automation_engine.store.revert_rule_merge(merge_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="原规则未通过安全校验，请先检查并修复。") from exc
    if not res:
        raise HTTPException(status_code=404, detail="未找到可撤销的合并记录")
    container.automation_engine.cancel_tasks_for_automation(res["deleted_merged_rule_id"], reason="用户撤销规则合并")
    return res

