"""Gree air-conditioner and persistent schedule routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app import main

router = APIRouter()


@router.get("/api/devices", dependencies=[Depends(main.require_token)])
async def devices(refresh: bool = True) -> list[dict[str, Any]]:
    if not main.registry.devices:
        return await main.registry.discover(recovery=True)
    if refresh:
        return await main.registry.refresh()
    return main.registry.cached()


@router.post("/api/discover", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def discover() -> list[dict[str, Any]]:
    return await main.registry.discover()


@router.get("/api/devices/{device_id}", dependencies=[Depends(main.require_token)])
async def device(device_id: str) -> dict[str, Any]:
    try:
        return (await main.registry.refresh(device_id))[0]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="device not found") from exc


@router.post("/api/devices/{device_id}/command", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def command(device_id: str, payload: main.Command) -> dict[str, Any]:
    try:
        return await main.registry.command(device_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="device not found") from exc


@router.get("/api/schedules", dependencies=[Depends(main.require_token)])
async def list_schedules() -> list[dict[str, Any]]:
    return sorted(
        main.schedules.items.values(),
        key=lambda item: item.get("run_at", ""),
        reverse=True,
    )


@router.post("/api/schedules", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def create_schedule(payload: main.ScheduleCreate) -> dict[str, Any]:
    if payload.device_id == main.SONY_TV_DEVICE_ID:
        if not main.sony_tv.configured:
            raise HTTPException(status_code=503, detail="Sony TV is not configured")
    elif payload.device_id == main.MIJIA_PLUG_DEVICE_ID:
        if not (await main.plug.status()).get("configured"):
            raise HTTPException(status_code=503, detail="Mijia plug is not configured")
    elif payload.device_id == main.AUPU_DEVICE_ID:
        try:
            main._standby_command(payload.action, payload.command)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        async with main.aupu_mode_lock:
            aupu_state = await main.aupu.status()
            if not aupu_state.get("configured") or not aupu_state.get("online"):
                raise HTTPException(status_code=503, detail="浴霸未连接，无法创建定时任务")
            return main.schedules.add(payload)
    elif payload.device_id not in main.registry.devices:
        raise HTTPException(status_code=404, detail="device not found")
    return main.schedules.add(payload)


@router.delete("/api/schedules/{schedule_id}", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def delete_schedule(schedule_id: str) -> dict[str, bool]:
    item = main.schedules.items.get(schedule_id)
    if not item:
        raise HTTPException(status_code=404, detail="schedule not found")
    if item.get("status") != "pending":
        raise HTTPException(status_code=409, detail="任务已开始执行或已结束，无法取消")
    if item.get("device_id") == main.AUPU_DEVICE_ID and main.aupu_mode_lock.locked():
        raise HTTPException(status_code=409, detail="浴霸正在切换模式，请稍后重新确认定时任务")
    main.schedules.remove([schedule_id])
    return {"deleted": True}
