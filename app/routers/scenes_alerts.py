"""Whole-home scene automation, status overview, and Feishu alert routes."""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.core import auth
from app.core.container import container
from app.alerts import AlertConfigUpdate, _publish

router = APIRouter()


class AlertReadRequest(BaseModel):
    alert_id: str | None = Field(default=None, max_length=256)
    alert_ids: list[str] | None = Field(default=None, max_length=200)


class AlertAckRequest(BaseModel):
    alert_id: str = Field(min_length=1, max_length=256)
    acknowledged: bool = True


def _principal_id() -> str:
    from app.admin_policy import principal
    actor = principal()
    return str(actor.get("id") or "legacy") if isinstance(actor, dict) else "legacy"


def _check_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    same_origin = f"{'https' if auth._secure_cookie(request) else 'http'}://{request.url.netloc}"
    public_url = urlsplit((os.getenv("SMARTHOME_PUBLIC_URL") or os.getenv("GREE_PUBLIC_URL", "")))
    trusted_origins = {same_origin}
    if public_url.scheme == "https" and public_url.netloc and not public_url.username:
        trusted_origins.add(f"https://{public_url.netloc}")
    if site not in (None, "same-origin", "none") or (origin is not None and origin not in trusted_origins):
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")


@router.get("/api/scenes", dependencies=[Depends(auth.require_token)])
async def list_scenes() -> list[dict[str, Any]]:
    from app.admin_resources import scene_targets
    from app.admin_policy import principal, allowed, scene_allowed
    actor = principal()
    return [{**scene, "device_ids": sorted(scene_targets(scene["id"]))}
            for scene in container.scene_manager.list_scenes()
            if not actor or actor["role"] == "super" or scene_allowed(actor, scene["id"], allowed())]


@router.post("/api/scenes/{scene_id}/run", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def run_scene(scene_id: str, request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.scene_manager.run_scene(scene_id, container)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="场景不存在") from exc


@router.get("/api/overview", dependencies=[Depends(auth.require_token)])
async def home_overview(include_snapshots: bool = False, refresh: bool = False) -> dict[str, Any]:
    data = await container.alert_monitor.collect_overview(
        container,
        include_snapshots=include_snapshots,
        force=refresh,
    )
    data = container.alert_monitor.decorate_overview(data, _principal_id())
    if include_snapshots:
        from app.admin_policy import allowed, has, principal
        from app import admin_identity
        actor = principal()
        scope = allowed()
        snaps = dict(data.get("snapshots") or {})
        if scope is not None:
            key_map = {
                "opple": "opple",
                "plug": "plug",
                "aupu": "aupu",
                "tv": "tv",
                "water_heater": "water-heater",
                "hood": "hood",
                "oven": "oven",
                "purifier": "purifier",
                "dreame": "dreame",
                "lock": "lock",
            }
            for s_key, dev_key in key_map.items():
                if dev_key not in scope:
                    snaps[s_key] = None
            ez = snaps.get("ezviz")
            if isinstance(ez, dict) and isinstance(ez.get("cameras"), list):
                can_video = bool(actor and any(has(actor, p) for p in admin_identity.VIDEO))
                if not can_video:
                    snaps["ezviz"] = None
                else:
                    cams = [c for c in ez["cameras"] if f"ezviz:{c.get('id')}" in scope]
                    snaps["ezviz"] = {**ez, "cameras": cams}
        if snaps.get("lock") is not None and not (actor and has(actor, "lock.view")):
            snaps["lock"] = None
        data = {**data, "snapshots": snaps, "scenes": await list_scenes()}
    return data


@router.get("/api/alerts", dependencies=[Depends(auth.require_token)])
async def list_alerts(include_resolved: bool = False) -> dict[str, Any]:
    overview = await container.alert_monitor.collect_overview(container)
    decorated = container.alert_monitor.decorate_for_principal(
        overview["alerts"],
        _principal_id(),
        include_resolved=include_resolved,
    )
    return {
        "checked_at": overview["checked_at"],
        "alerts": decorated["alerts"],
        "resolved_alerts": decorated["resolved_alerts"],
        "active_count": decorated["active_count"],
        "unread_count": decorated["unread_count"],
        "unacknowledged_count": decorated["unacknowledged_count"],
        "config": container.alert_monitor.public_config(),
    }


@router.post("/api/alerts/read", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def mark_alerts_read(payload: AlertReadRequest, request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    ids: list[str] = list(payload.alert_ids or [])
    if payload.alert_id:
        ids.append(payload.alert_id)
    cleaned = [x.strip() for x in ids if isinstance(x, str) and x.strip()]
    if not cleaned:
        raise HTTPException(status_code=400, detail="缺少告警 ID")
    res = container.alert_monitor.state_store().mark_read(_principal_id(), cleaned)
    _publish("alert.updated", cleaned[0] if len(cleaned) == 1 else "batch", "info")
    return res


@router.post("/api/alerts/read-all", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def mark_all_alerts_read(request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    res = container.alert_monitor.state_store().mark_all_read(_principal_id())
    _publish("alert.updated", "all", "info")
    return res


@router.post("/api/alerts/ack", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def ack_alert(payload: AlertAckRequest, request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        res = container.alert_monitor.state_store().acknowledge(
            _principal_id(),
            payload.alert_id,
            acknowledged=payload.acknowledged,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="告警不存在或已过期") from exc
    _publish("alert.updated", payload.alert_id, "info")
    return res


@router.get("/api/alerts/config", dependencies=[Depends(auth.require_token)])
async def get_alert_config() -> dict[str, Any]:
    return container.alert_monitor.public_config()


@router.put("/api/alerts/config", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_alert_config(payload: AlertConfigUpdate, request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.alert_monitor.update_config(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"告警配置保存失败: {exc}") from exc


@router.post("/api/alerts/test", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def test_alert_push(request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.alert_monitor.send_test()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"飞书测试推送失败: {exc}") from exc
