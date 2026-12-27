"""Sony BRAVIA TV control and ADB status routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from app import main

router = APIRouter()


@router.get("/api/tv", dependencies=[Depends(main.require_token)])
async def tv_status() -> dict[str, Any]:
    return await main.sony_tv.status()


@router.get("/api/tv/screenshot", dependencies=[Depends(main.require_token)])
async def tv_screenshot() -> Response:
    try:
        image = await main.sony_tv.screenshot()
    except main.SonyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.get("/api/tv/foreground", dependencies=[Depends(main.require_token)])
async def tv_foreground() -> dict[str, Any]:
    try:
        return await main.sony_tv.foreground_app()
    except main.SonyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/api/tv/apps/{app_id}", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def tv_launch_app(app_id: str) -> dict[str, Any]:
    try:
        return await main.sony_tv.launch_app(app_id)
    except main.SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/tv/cleanup", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def tv_cleanup_apps() -> dict[str, Any]:
    try:
        return await main.sony_tv.cleanup_apps()
    except main.SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/tv/command", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def tv_command(payload: main.TVCommand) -> dict[str, Any]:
    try:
        return await main.sony_tv.command(payload)
    except main.SonyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
