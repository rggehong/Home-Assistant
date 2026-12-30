"""Ezviz camera and Xiaomi scale routes."""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.core import auth
from app.core.container import container
from app.automation.ownership import external_write
from app.ezviz_cloud import EzvizCloudError
from app.core.logging import get_logger

logger = get_logger("routers.media_health")

router = APIRouter()


@router.get("/api/xiaomi-scale", dependencies=[Depends(auth.require_token)])
async def xiaomi_scale_status(scan_seconds: int = 0) -> dict[str, Any]:
    return await container.xiaomi_scale.status(scan_seconds=scan_seconds)


@router.get("/api/xiaomi-scale/history", dependencies=[Depends(auth.require_token)])
async def xiaomi_scale_history(limit: int = 50) -> list[dict[str, Any]]:
    return container.xiaomi_scale.history(limit)


@router.get("/api/xiaomi-scale/summary", dependencies=[Depends(auth.require_token)])
async def xiaomi_scale_summary(days: int = 90) -> dict[str, Any]:
    return container.xiaomi_scale.summary(days)


@router.get("/api/xiaomi-scale/preferences", dependencies=[Depends(auth.require_token)])
async def xiaomi_scale_preferences() -> dict[str, Any]:
    return container.xiaomi_scale.preferences()


@router.put("/api/xiaomi-scale/preferences", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_xiaomi_scale_preferences(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return container.xiaomi_scale.update_preferences(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/xiaomi-scale/export", dependencies=[Depends(auth.require_token)])
async def xiaomi_scale_export(format: str = "csv", days: int = 3650) -> Response:
    rows = container.xiaomi_scale.export_rows(days)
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


def _handle_ezviz_error(exc: Exception) -> None:
    if isinstance(exc, KeyError):
        raise HTTPException(status_code=404, detail="camera not found") from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    if isinstance(exc, EzvizCloudError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/api/ezviz", dependencies=[Depends(auth.require_token)])
async def ezviz_status(force: bool = False) -> dict[str, Any]:
    state = await container.ezviz.status(force_cloud=force)
    from app.admin_policy import allowed
    scope = allowed()
    if scope is not None:
        state = {"cameras": [c for c in state.get("cameras", []) if "ezviz:" + c["id"] in scope]}
    for camera in state.get("cameras") or ():
        if isinstance(camera, dict) and camera.get("id"):
            container.alert_monitor.observe_connectivity(f"ezviz:{camera['id']}", camera)
    return state


@router.get("/api/ezviz/captures", dependencies=[Depends(auth.require_token)])
async def ezviz_list_captures(camera_id: str | None = None, limit: int = 30) -> dict[str, Any]:
    from app.admin_policy import allowed
    items = container.ezviz.cloud.store.list_captures(camera_id=camera_id, limit=limit)
    scope = allowed()
    return {"captures": [c for c in items if scope is None or "ezviz:" + c["camera_id"] in scope]}


@router.get("/api/ezviz/captures/{capture_id}/image", dependencies=[Depends(auth.require_token)])
async def ezviz_capture_image(capture_id: str) -> Response:
    path = container.ezviz.cloud.store.get_capture_file(capture_id)
    if not path:
        raise HTTPException(status_code=404, detail="capture not found")
    return Response(
        content=path.read_bytes(),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store"},
    )


@router.delete(
    "/api/ezviz/captures/{capture_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_delete_capture(capture_id: str) -> dict[str, Any]:
    deleted = container.ezviz.cloud.store.delete_capture(capture_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="capture not found")
    return {"ok": True, "id": capture_id}


@router.get("/api/ezviz/events", dependencies=[Depends(auth.require_token)])
async def ezviz_events(camera_id: str | None = None, limit: int = 40, sync: bool = False) -> dict[str, Any]:
    if sync and container.ezviz.cloud.configured:
        try:
            await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
            await container.ezviz.cloud.sync_alarms(container.ezviz.cameras)
        except Exception as fallback_error:
            logger.debug("camera alarm sync: %s", type(fallback_error).__name__)
    events = container.ezviz.cloud.store.list_events(camera_id=camera_id, limit=limit)
    from app.admin_policy import allowed
    scope = allowed()
    if scope is not None:
        events = [e for e in events if "ezviz:" + e.get("camera_id","") in scope]
    unread = sum(1 for e in events if not e.get("acknowledged"))
    return {"events": events, "unread_count": unread}


@router.post(
    "/api/ezviz/events/ack",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_ack_events(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    event_id = (payload or {}).get("event_id")
    count = container.ezviz.cloud.store.ack_events(str(event_id) if event_id else None)
    return {"ok": True, "acknowledged": count}


@router.get("/api/ezviz/stats", dependencies=[Depends(auth.require_token)])
async def ezviz_api_stats(days: int = 7) -> dict[str, Any]:
    return container.ezviz.cloud.store.get_api_stats(days=days)


@router.get("/api/ezviz/templates", dependencies=[Depends(auth.require_token)])
async def ezviz_automation_templates() -> dict[str, Any]:
    """Opt-in camera automation templates (never auto-enabled; user confirms before creation)."""
    return {
        "templates": [
            {
                "id": "tpl-home-privacy",
                "name": "回家自动开启隐私遮蔽",
                "description": "当客厅照明开启且当前在家时，自动开启客厅摄像头镜头遮蔽并撤防（默认关闭，需手动启用）。",
                "tags": ["隐私保护", "客厅"],
                "rule": {
                    "name": "回家隐私保护（摄像头）",
                    "description": "客厅开灯后自动开启客厅摄像头镜头遮蔽并撤防",
                    "enabled": False,
                    "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "op": "eq", "value": True}],
                    "conditions": {"logic": "AND", "items": []},
                    "actions": [
                        {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "privacy_mask", "value": True},
                        {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "defence", "value": False},
                    ],
                },
            },
            {
                "id": "tpl-night-bedroom-led",
                "name": "夜间自动关闭卧室摄像头指示灯",
                "description": "每天 22:30 自动关闭卧室摄像头指示灯，避免夜间光污染。",
                "tags": ["睡眠护眼", "卧室"],
                "rule": {
                    "name": "夜间关闭卧室摄像头指示灯",
                    "description": "每晚 22:30 关闭卧室摄像头状态指示灯",
                    "enabled": False,
                    "triggers": [{"type": "schedule", "time": "22:30", "days": [0, 1, 2, 3, 4, 5, 6]}],
                    "conditions": {"logic": "AND", "items": []},
                    "actions": [
                        {"type": "device_set_value", "device_id": "ezviz:cam-bedroom", "property": "indicator_light", "value": False},
                    ],
                },
            },
            {
                "id": "tpl-night-living-alarm",
                "name": "夜间客厅告警自动抓拍开灯",
                "description": "23:00 至次日 06:00 客厅摄像头触发移动/人形告警时，自动高清抓拍留存并打开客厅照明。",
                "tags": ["夜间安防", "跨设备联动"],
                "rule": {
                    "name": "夜间客厅告警联动抓拍",
                    "description": "夜间 23:00-06:00 客厅检测到移动或人形时自动抓拍并开灯",
                    "enabled": False,
                    "triggers": [{"type": "device_state", "device_id": "ezviz:cam-living", "property": "last_event_type", "op": "in", "value": ["motion_detected", "human_detected"]}],
                    "conditions": {
                        "logic": "AND",
                        "items": [{"type": "time_window", "start": "23:00", "end": "06:00", "days": [0, 1, 2, 3, 4, 5, 6]}],
                    },
                    "actions": [
                        {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "capture", "value": True},
                        {"type": "device_on", "device_id": "opple"},
                    ],
                },
            },
            {
                "id": "tpl-daily-patrol-capture",
                "name": "每日定时巡检抓拍",
                "description": "每天 12:00 自动对客厅摄像头执行一次本地高清抓拍留存（零云端费用；隐私遮蔽开启时自动跳过）。",
                "tags": ["定时巡检", "零流量费"],
                "rule": {
                    "name": "每日午间客厅安全抓拍",
                    "description": "每天 12:00 本地抓拍客厅画面存档",
                    "enabled": False,
                    "triggers": [{"type": "schedule", "time": "12:00", "days": [0, 1, 2, 3, 4, 5, 6]}],
                    "conditions": {"logic": "AND", "items": []},
                    "actions": [
                        {"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "capture", "value": True},
                    ],
                },
            },
        ]
    }


@router.get("/api/ezviz/{camera_id}/snapshot", dependencies=[Depends(auth.require_token)])
async def ezviz_snapshot(camera_id: str, quality: str = "sub") -> Response:
    try:
        image = await container.ezviz.snapshot(camera_id, quality=quality)
    except Exception as exc:
        _handle_ezviz_error(exc)
    return Response(
        content=image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


STREAM_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
    "X-Accel-Buffering": "no",
}


@router.get("/api/ezviz/{camera_id}/stream-info", dependencies=[Depends(auth.require_token)])
async def ezviz_stream_info(camera_id: str, quality: str = "sub") -> dict[str, Any]:
    try:
        return await container.ezviz.probe_stream_info(camera_id, quality=quality)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.get(
    "/api/ezviz/{camera_id}/live.mjpeg",
    dependencies=[Depends(auth.require_token)],
)
async def ezviz_live(camera_id: str, quality: str = "sub") -> StreamingResponse:
    try:
        container.ezviz._get_camera(camera_id)
        container.ezviz._assert_not_private(camera_id)
    except Exception as exc:
        _handle_ezviz_error(exc)
    return StreamingResponse(
        container.ezviz.mjpeg_stream(camera_id, quality=quality),
        media_type="multipart/x-mixed-replace; boundary=camera",
        headers=STREAM_HEADERS,
    )


@router.get(
    "/api/ezviz/{camera_id}/live.mp4",
    dependencies=[Depends(auth.require_token)],
)
async def ezviz_live_mp4(camera_id: str, quality: str = "sub", audio: bool = True) -> StreamingResponse:
    try:
        container.ezviz._get_camera(camera_id)
        container.ezviz._assert_not_private(camera_id)
    except Exception as exc:
        _handle_ezviz_error(exc)
    return StreamingResponse(
        container.ezviz.fmp4_stream(camera_id, quality=quality, audio=audio),
        media_type="video/mp4",
        headers=STREAM_HEADERS,
    )


@router.get(
    "/api/ezviz/{camera_id}/live.mp3",
    dependencies=[Depends(auth.require_token)],
)
async def ezviz_live_mp3(camera_id: str) -> StreamingResponse:
    try:
        container.ezviz._get_camera(camera_id)
        container.ezviz._assert_not_private(camera_id)
    except Exception as exc:
        _handle_ezviz_error(exc)
    return StreamingResponse(
        container.ezviz.audio_stream(camera_id),
        media_type="audio/mpeg",
        headers=STREAM_HEADERS,
    )


@router.post(
    "/api/ezviz/{camera_id}/capture",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_capture(camera_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = payload or {}
    quality = str(body.get("quality") or "hd")
    source = str(body.get("source") or "local_rtsp")
    note = str(body.get("note") or "")
    try:
        item = await container.ezviz.capture_and_save(camera_id, quality=quality, note=note, source=source)
        return {"ok": True, "capture": item}
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/privacy",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_set_privacy(camera_id: str, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    enabled = payload.get("enabled")
    if type(enabled) is not bool:
        raise HTTPException(status_code=422, detail="请明确选择是否开启隐私遮蔽")
    try:
        cam = container.ezviz._get_camera(camera_id)
        async with external_write(container.automation_engine, "ezviz:" + camera_id, ["privacy_mask"]):
            await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
            # The user may have logged out or lost camera permissions while waiting.
            auth.require_token(request, request.headers.get("authorization"), request.headers.get("x-api-token"),
                               request.cookies.get(auth.SESSION_COOKIE))
            ack = await container.ezviz.cloud.set_privacy(camera_id, cam.name, enabled)
            state = await container.ezviz.confirm_privacy(camera_id, enabled, ack)
    except HTTPException:
        raise
    except Exception as exc:
        _handle_ezviz_error(exc)
    if not state.get("confirmed") or state.get("privacy_mask") is not enabled:
        raise HTTPException(status_code=409, detail="已发送遮蔽设置，尚未确认设备状态，请稍后查看")
    return {k: state[k] for k in ("ok", "confirmed", "camera_id", "privacy_mask") if k in state}


@router.post(
    "/api/ezviz/{camera_id}/defence",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_set_defence(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        cam = container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        async with external_write(container.automation_engine, "ezviz:" + camera_id, ["defence"]):
            return await container.ezviz.cloud.set_defence(camera_id, cam.name, bool(payload.get("enabled")))
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/indicator-light",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_set_light(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        async with external_write(container.automation_engine, "ezviz:" + camera_id, ["indicator_light"]):
            return await container.ezviz.cloud.set_indicator_light(camera_id, bool(payload.get("enabled")))
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/mirror",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_mirror(camera_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        cmd = (payload or {}).get("command", "center")
        return await container.ezviz.cloud.mirror_flip(camera_id, cmd)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/ptz/start",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_ptz_start(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        return await container.ezviz.cloud.ptz_start(
            camera_id,
            payload.get("direction", "left"),
            speed=int(payload.get("speed", 1)),
            max_seconds=float(payload.get("max_seconds", 3.0)),
        )
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/ptz/stop",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_ptz_stop(camera_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        direction = (payload or {}).get("direction")
        return await container.ezviz.cloud.ptz_stop(camera_id, direction=direction)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.get("/api/ezviz/{camera_id}/presets", dependencies=[Depends(auth.require_token)])
async def ezviz_list_presets(camera_id: str) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
    except Exception as exc:
        _handle_ezviz_error(exc)
    return {"presets": container.ezviz.cloud.store.list_presets(camera_id)}


@router.post(
    "/api/ezviz/{camera_id}/presets",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_add_preset(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        return await container.ezviz.cloud.add_preset(camera_id, str(payload.get("name") or ""))
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/presets/{index}/move",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_move_preset(camera_id: str, index: int) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        return await container.ezviz.cloud.move_preset(camera_id, index)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.patch(
    "/api/ezviz/{camera_id}/presets/{index}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_rename_preset(camera_id: str, index: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        saved = container.ezviz.cloud.store.upsert_preset(camera_id, index, str(payload.get("name") or ""))
        return {"ok": True, "preset": saved}
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.delete(
    "/api/ezviz/{camera_id}/presets/{index}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_delete_preset(camera_id: str, index: int) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        return await container.ezviz.cloud.delete_preset(camera_id, index)
    except Exception as exc:
        _handle_ezviz_error(exc)



@router.get("/api/ezviz/sessions", dependencies=[Depends(auth.require_token)])
async def ezviz_video_sessions() -> dict[str, Any]:
    """Sanitized active live + playback video session diagnostics (zero credentials/URLs)."""
    live_streams = []
    for (cam_id, kind), proc in list(container.ezviz._active_by_key.items()):
        live_streams.append({
            "camera_id": cam_id,
            "mode": "live",
            "stream_source": "local_rtsp",
            "kind": kind,
            "ffmpeg_alive": bool(proc is not None and proc.returncode is None),
        })
    pb = container.ezviz.playback.list_sessions()
    return {
        "ok": True,
        "live_active_count": len(live_streams),
        "live_streams": live_streams,
        "playback": pb,
        "total_ffmpeg_processes": len(live_streams) + sum(1 for s in pb["active"] if s["ffmpeg_alive"]),
    }


@router.get("/api/ezviz/{camera_id}/recordings", dependencies=[Depends(auth.require_token)])
async def ezviz_recordings(
    camera_id: str,
    date: str,
    source: str = "local",
) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        container.ezviz._assert_not_private(camera_id)
        return await container.ezviz.cloud.list_recordings(camera_id, date, source=source)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/playback",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_playback(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        start_time = str(payload.get("start_time") or "").strip()
        stop_time = str(payload.get("stop_time") or "").strip()
        if not start_time or not stop_time:
            raise ValueError("start_time 和 stop_time 不能为空")
        source = str(payload.get("source") or "local")
        return await container.ezviz.cloud.get_playback_address(camera_id, start_time, stop_time, source=source)
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.post(
    "/api/ezviz/{camera_id}/playback/session",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_playback_session_start(camera_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        container.ezviz._get_camera(camera_id)
        await container.ezviz.cloud.sync(container.ezviz.cameras, force=False)
        container.ezviz._assert_not_private(camera_id)
        start_time = str(payload.get("start_time") or "").strip()
        stop_time = str(payload.get("stop_time") or "").strip()
        if not start_time or not stop_time:
            raise ValueError("start_time 和 stop_time 不能为空")
        source = str(payload.get("source") or "local")
        # For SD-card local recordings, prefer direct LAN RTSP playback (/Streaming/tracks/101):
        # zero Ezviz Cloud concurrency quota (never hits 9048) and zero cloud bandwidth cost.
        if source == "local":
            try:
                local_uri = await container.ezviz.local_playback_uri(camera_id, start_time, stop_time)
                return await container.ezviz.playback.start_session(
                    camera_id,
                    local_uri,
                    start_time=start_time,
                    stop_time=stop_time,
                    source=source,
                    transport="local_rtsp",
                )
            except PermissionError:
                raise
            except Exception as lan_exc:
                logger.warning(
                    "Local LAN RTSP playback unavailable for %s (%s), falling back to Ezviz Cloud HLS",
                    camera_id,
                    type(lan_exc).__name__,
                )
        addr = await container.ezviz.cloud.get_playback_address(camera_id, start_time, stop_time, source=source)
        upstream_url = str(addr.get("url") or "").strip()
        if not upstream_url:
            raise EzvizCloudError("当前时间段暂无录像", code="EMPTY_PLAYBACK", status_code=404)
        return await container.ezviz.playback.start_session(
            camera_id,
            upstream_url,
            start_time=start_time,
            stop_time=stop_time,
            source=source,
            transport="cloud_hls",
        )
    except Exception as exc:
        _handle_ezviz_error(exc)


@router.get(
    "/api/ezviz/playback/sessions/{session_id}/{filename}",
    dependencies=[Depends(auth.require_token)],
)
async def ezviz_playback_session_file(session_id: str, filename: str) -> Response:
    found = container.ezviz.playback.get_file(session_id, filename)
    if not found:
        raise HTTPException(status_code=404, detail="回放会话已过期或分片不存在")
    path, media_type = found
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.delete(
    "/api/ezviz/playback/sessions/{session_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def ezviz_playback_session_stop(session_id: str) -> dict[str, Any]:
    stopped = await container.ezviz.playback.stop_session(session_id)
    return {"ok": True, "stopped": stopped}
