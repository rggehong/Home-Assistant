"""Gree air-conditioner and persistent schedule routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.core import auth
from app.core.container import container
from app.automation.ownership import manual_command
from app.adapters.gree.ac import Command
from app.legacy_schedules import (
    AUPU_DEVICE_ID,
    MIJIA_PLUG_DEVICE_ID,
    SONY_TV_DEVICE_ID,
    ScheduleCreate,
    _standby_command,
)

router = APIRouter()


@router.get("/api/devices", dependencies=[Depends(auth.require_token)])
async def devices(refresh: bool = True) -> list[dict[str, Any]]:
    from app.admin_policy import allowed
    scope = allowed()
    if scope is not None:
        return [d for d in container.registry.cached() if "ac:" + d["id"] in scope]
    if not container.registry.devices:
        return await container.registry.discover(recovery=True)
    if refresh:
        return await container.registry.refresh()
    return container.registry.cached()


@router.post("/api/discover", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def discover() -> list[dict[str, Any]]:
    return await container.registry.discover()


@router.get("/api/devices/{device_id}", dependencies=[Depends(auth.require_token)])
async def device(device_id: str) -> dict[str, Any]:
    try:
        return (await container.registry.refresh(device_id))[0]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="device not found") from exc


@router.post("/api/devices/{device_id}/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def command(device_id: str, payload: Command) -> dict[str, Any]:
    try:
        return await manual_command(container, "ac:" + device_id, container.registry.command, payload, device_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="device not found") from exc


@router.get("/api/schedules", dependencies=[Depends(auth.require_token)])
async def list_schedules() -> list[dict[str, Any]]:
    return sorted(
        container.schedules.items.values(),
        key=lambda item: item.get("run_at", ""),
        reverse=True,
    )


@router.post("/api/schedules", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def create_schedule(payload: ScheduleCreate) -> dict[str, Any]:
    if payload.device_id == SONY_TV_DEVICE_ID:
        if not container.sony_tv.configured:
            raise HTTPException(status_code=503, detail="Sony TV is not configured")
    elif payload.device_id == MIJIA_PLUG_DEVICE_ID:
        if not (await container.plug.status()).get("configured"):
            raise HTTPException(status_code=503, detail="Mijia plug is not configured")
    elif payload.device_id == AUPU_DEVICE_ID:
        try:
            _standby_command(payload.action, payload.command)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        async with container.aupu_mode_lock:
            aupu_state = await container.aupu.status()
            if not aupu_state.get("configured") or not aupu_state.get("online"):
                raise HTTPException(status_code=503, detail="浴霸未连接，无法创建定时任务")
            return container.schedules.add(payload)
    elif payload.device_id not in container.registry.devices:
        raise HTTPException(status_code=404, detail="device not found")
    return container.schedules.add(payload)


@router.delete("/api/schedules/{schedule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def delete_schedule(schedule_id: str) -> dict[str, bool]:
    item = container.schedules.items.get(schedule_id)
    if not item:
        raise HTTPException(status_code=404, detail="schedule not found")
    if item.get("status") != "pending":
        raise HTTPException(status_code=409, detail="任务已开始执行或已结束，无法取消")
    if item.get("device_id") == AUPU_DEVICE_ID and container.aupu_mode_lock.locked():
        raise HTTPException(status_code=409, detail="浴霸正在切换模式，请稍后重新确认定时任务")
    container.schedules.remove([schedule_id])
    return {"deleted": True}
