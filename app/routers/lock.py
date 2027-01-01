"""Smart Lock Center API routes (LOCK-P2 strictly read-only cloud integration + local nickname mapping)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core import auth
from app.core.container import container
from app.core.logging import get_logger
from app.smart_lock import SmartLockError, SmartLockService, smart_lock_service

logger = get_logger("smart_lock.router")
router = APIRouter(prefix="/api/lock", tags=["lock"])


def _svc() -> SmartLockService:
    svc = getattr(container, "smart_lock", None)
    return svc if svc is not None else smart_lock_service


def _handle(exc: Exception) -> None:
    if isinstance(exc, SmartLockError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.warning("smart_lock API unexpected error: %s", type(exc).__name__)
    raise HTTPException(status_code=500, detail=f"智能门锁服务异常: {type(exc).__name__}") from exc


class LockLoginRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=20)
    password: str = Field(..., min_length=1, max_length=128)
    client_id: str | None = Field(default=None, max_length=128)


class LockUserNicknameUpdateRequest(BaseModel):
    local_nickname: str = Field(..., max_length=40)


@router.get("/status", dependencies=[Depends(auth.require_token)])
async def lock_status() -> dict[str, Any]:
    try:
        return _svc().status_snapshot()
    except Exception as exc:
        _handle(exc)


@router.get("/devices", dependencies=[Depends(auth.require_token)])
async def lock_devices() -> dict[str, Any]:
    try:
        items = _svc().list_devices()
        return {"ok": True, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}", dependencies=[Depends(auth.require_token)])
async def lock_device_detail(device_id: str) -> dict[str, Any]:
    try:
        detail = _svc().get_device_detail(device_id)
        return {"ok": True, "device": detail}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}/events", dependencies=[Depends(auth.require_token)])
async def lock_device_events(
    device_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=5000),
    event_type: str | None = Query(default=None, max_length=64),
    include_backfill: bool = Query(default=True),
) -> dict[str, Any]:
    try:
        items = _svc().list_device_events(
            device_id,
            limit=limit,
            offset=offset,
            event_type=event_type,
            include_backfill=include_backfill,
        )
        return {"ok": True, "device_id": device_id, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}/users", dependencies=[Depends(auth.require_token)])
async def lock_device_users(device_id: str) -> dict[str, Any]:
    try:
        items = _svc().list_device_users(device_id)
        return {"ok": True, "device_id": device_id, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/health/ws", dependencies=[Depends(auth.require_token)])
async def lock_ws_health(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    try:
        return _svc().ws_health_report(limit=limit)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/login", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_auth_login(body: LockLoginRequest) -> dict[str, Any]:
    try:
        return await _svc().login(phone=body.phone, password=body.password, client_id=body.client_id)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/logout", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_auth_logout() -> dict[str, Any]:
    try:
        return await _svc().logout()
    except Exception as exc:
        _handle(exc)


@router.post("/sync", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_sync() -> dict[str, Any]:
    try:
        return await _svc().sync(source="manual", bypass_cooldown=False)
    except Exception as exc:
        _handle(exc)


@router.put(
    "/devices/{device_id}/users/{auth_method}/{user_slot_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_update_user_local_nickname(
    device_id: str,
    auth_method: str,
    user_slot_id: str,
    body: LockUserNicknameUpdateRequest,
) -> dict[str, Any]:
    """Update local-only friendly member nickname in SQLite (zero vendor cloud writes)."""
    try:
        user = _svc().update_user_local_nickname(
            device_id=device_id,
            auth_method=auth_method,
            user_slot_id=user_slot_id,
            local_nickname=body.local_nickname,
        )
        return {"ok": True, "user": user}
    except Exception as exc:
        _handle(exc)
