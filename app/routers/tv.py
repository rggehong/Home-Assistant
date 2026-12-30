"""Sony BRAVIA TV control and ADB status routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core import auth
from app.core.container import container
from app.automation.ownership import manual_command
from app.sony import SonyError, TVCommand

router = APIRouter()


@router.get("/api/tv", dependencies=[Depends(auth.require_token)])
async def tv_status() -> dict[str, Any]:
    state = await container.sony_tv.status()
    from app.telemetry import observe
    observe("tv", state)
    return state


@router.get("/api/tv/screenshot", dependencies=[Depends(auth.require_token)])
async def tv_screenshot() -> Response:
    try:
        image = await container.sony_tv.screenshot()
    except SonyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.get("/api/tv/foreground", dependencies=[Depends(auth.require_token)])
async def tv_foreground() -> dict[str, Any]:
    try:
        return await container.sony_tv.foreground_app()
    except SonyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/api/tv/apps/{app_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def tv_launch_app(app_id: str) -> dict[str, Any]:
    try:
        return await container.sony_tv.launch_app(app_id)
    except SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/tv/cleanup", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def tv_cleanup_apps() -> dict[str, Any]:
    try:
        return await container.sony_tv.cleanup_apps()
    except SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/tv/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def tv_command(payload: TVCommand) -> dict[str, Any]:
    try:
        return await manual_command(container, "tv", container.sony_tv.command, payload)
    except SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
