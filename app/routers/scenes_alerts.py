"""Whole-home scene automation, status overview, and Feishu alert routes."""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.core import auth
from app.core.container import container
from app.alerts import AlertConfigUpdate

router = APIRouter()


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
async def home_overview() -> dict[str, Any]:
    return await container.alert_monitor.collect_overview(container)


@router.get("/api/alerts", dependencies=[Depends(auth.require_token)])
async def list_alerts() -> dict[str, Any]:
    overview = await container.alert_monitor.collect_overview(container)
    return {
        "checked_at": overview["checked_at"],
        "alerts": overview["alerts"],
        "config": container.alert_monitor.public_config(),
    }


@router.get("/api/alerts/config", dependencies=[Depends(auth.require_token)])
async def get_alert_config() -> dict[str, Any]:
    return container.alert_monitor.public_config()


@router.put("/api/alerts/config", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_alert_config(payload: AlertConfigUpdate, request: Request, response: Response) -> dict[str, Any]:
    _check_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.alert_monitor.update_config(payload)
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
