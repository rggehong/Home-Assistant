"""Ezviz camera and Xiaomi scale routes."""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app import main

router = APIRouter()


@router.get("/api/xiaomi-scale", dependencies=[Depends(main.require_token)])
async def xiaomi_scale_status(scan_seconds: int = 10) -> dict[str, Any]:
    return await main.xiaomi_scale.status(scan_seconds=scan_seconds)


@router.get("/api/xiaomi-scale/history", dependencies=[Depends(main.require_token)])
async def xiaomi_scale_history(limit: int = 50) -> list[dict[str, Any]]:
    return main.xiaomi_scale.history(limit)


@router.get("/api/xiaomi-scale/summary", dependencies=[Depends(main.require_token)])
async def xiaomi_scale_summary(days: int = 90) -> dict[str, Any]:
    return main.xiaomi_scale.summary(days)


@router.get("/api/xiaomi-scale/preferences", dependencies=[Depends(main.require_token)])
async def xiaomi_scale_preferences() -> dict[str, Any]:
    return main.xiaomi_scale.preferences()


@router.put("/api/xiaomi-scale/preferences", dependencies=[Depends(main.require_token), Depends(main.require_same_origin)])
async def update_xiaomi_scale_preferences(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return main.xiaomi_scale.update_preferences(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/xiaomi-scale/export", dependencies=[Depends(main.require_token)])
async def xiaomi_scale_export(format: str = "csv", days: int = 3650) -> Response:
    rows = main.xiaomi_scale.export_rows(days)
    if format.lower() == "json":
        return JSONResponse(rows, headers={"Content-Disposition": "attachment; filename=xiaomi-scale-history.json"})
    if format.lower() != "csv":
        raise HTTPException(status_code=422, detail="format must be csv or json")
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=["measured_at", "recorded_at", "weight", "unit", "weight_kg", "rssi", "mac", "raw"],
        extrasaction="ignore",
    )
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=xiaomi-scale-history.csv"},
    )


@router.get("/api/ezviz", dependencies=[Depends(main.require_token)])
async def ezviz_status() -> dict[str, Any]:
    return await main.ezviz.status()


@router.get("/api/ezviz/{camera_id}/snapshot", dependencies=[Depends(main.require_token)])
async def ezviz_snapshot(camera_id: str) -> Response:
    try:
        image = await main.ezviz.snapshot(camera_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="camera not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.get(
    "/api/ezviz/{camera_id}/live.mjpeg",
    dependencies=[Depends(main.require_token)],
)
async def ezviz_live(camera_id: str) -> StreamingResponse:
    try:
        main.ezviz._get_camera(camera_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="camera not found") from exc
    return StreamingResponse(
        main.ezviz.mjpeg_stream(camera_id),
        media_type="multipart/x-mixed-replace; boundary=camera",
        headers={"Cache-Control": "no-store"},
    )
