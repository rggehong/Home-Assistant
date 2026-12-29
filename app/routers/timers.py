"""REST API routes for Smart Home Timer Center V2.0."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core import auth
from app.core.container import container
from app.automation.capabilities import build_timer_catalog
from app.timers import (
    TimerCreateRequest,
    TimerToggleRequest,
    TimerUpdateRequest,
)

router = APIRouter()


@router.get("/api/timers/catalog", dependencies=[Depends(auth.require_token)])
async def get_timer_catalog() -> dict[str, Any]:
    return build_timer_catalog(container)


@router.get("/api/timers/summary", dependencies=[Depends(auth.require_token)])
async def get_timer_summary() -> dict[str, Any]:
    return container.timer_center.summary()


@router.get("/api/timers", dependencies=[Depends(auth.require_token)])
async def list_timers(
    device_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
) -> list[dict[str, Any]]:
    return container.timer_center.list_timers(device_id=device_id, status=status, enabled=enabled)


@router.post(
    "/api/timers",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def create_timer(payload: TimerCreateRequest) -> dict[str, Any]:
    try:
        return container.timer_center.create_timer(payload, container)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put(
    "/api/timers/{timer_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def update_timer(timer_id: str, payload: TimerUpdateRequest) -> dict[str, Any]:
    try:
        return container.timer_center.update_timer(timer_id, payload, container)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时任务不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/api/timers/{timer_id}/toggle",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def toggle_timer(timer_id: str, payload: TimerToggleRequest) -> dict[str, Any]:
    try:
        return container.timer_center.toggle_timer(timer_id, payload.enabled)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时任务不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/api/timers/{timer_id}/duplicate",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def duplicate_timer(timer_id: str) -> dict[str, Any]:
    try:
        return container.timer_center.duplicate_timer(timer_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时任务不存在") from exc


@router.post(
    "/api/timers/{timer_id}/run",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def run_timer_now(timer_id: str) -> dict[str, Any]:
    try:
        return await container.timer_center.run_now(timer_id, container)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时任务不存在") from exc


@router.delete(
    "/api/timers/{timer_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def delete_timer(timer_id: str) -> dict[str, bool]:
    if not container.timer_center.delete_timer(timer_id):
        raise HTTPException(status_code=404, detail="定时任务不存在")
    return {"deleted": True}


@router.get("/api/timers/runs", dependencies=[Depends(auth.require_token)])
async def list_timer_runs(
    timer_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=80, ge=1, le=200),
) -> list[dict[str, Any]]:
    return container.timer_center.list_runs(timer_id=timer_id, device_id=device_id, status=status, limit=limit)


@router.post(
    "/api/timers/runs/{run_id}/retry",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def retry_timer_run(run_id: str) -> dict[str, Any]:
    try:
        return await container.timer_center.retry_run(run_id, container)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="执行记录或对应任务不存在") from exc


@router.get("/api/timers/followups", dependencies=[Depends(auth.require_token)])
async def list_timer_followups(status: str | None = Query(default="pending")) -> list[dict[str, Any]]:
    return container.timer_center.list_followups(status=status)


@router.delete(
    "/api/timers/followups/{followup_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def cancel_timer_followup(followup_id: str) -> dict[str, bool]:
    if not container.timer_center.cancel_followup(followup_id):
        raise HTTPException(status_code=404, detail="待执行后续任务不存在或已结束")
    return {"cancelled": True}


@router.get("/api/timers/checkpoints", dependencies=[Depends(auth.require_token)])
async def list_workflow_checkpoints(status: str | None = Query(default="pending")) -> list[dict[str, Any]]:
    return container.timer_center.list_checkpoints(status=status)


@router.delete(
    "/api/timers/checkpoints/{checkpoint_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def cancel_workflow_checkpoint(checkpoint_id: str) -> dict[str, bool]:
    if not container.timer_center.cancel_checkpoint(checkpoint_id):
        raise HTTPException(status_code=404, detail="待恢复工作流延时节点不存在或已结束")
    return {"cancelled": True}
