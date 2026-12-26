"""Home appliance routes (Aupu, Hotata, Plug, Opple, AIS Light, Purifier, Water Heater, Tmall, Dreame)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app import main
from app.water_heater_schedules import ZeroColdScheduleCreate, ZeroColdScheduleUpdate
from app.purifier_schedules import PurifierScheduleCreate, PurifierScheduleUpdate
from app.ailink_kitchen import KitchenApplianceError, RangeHoodCommand, SteamOvenCommand
from app.oven_schedules import OvenScheduleCreate, OvenScheduleUpdate
from app.water_heater import (
    HuaweiAuthBeginRequest,
    HuaweiAuthSendCodeRequest,
    HuaweiAuthVerifyRequest,
    WaterHeaterCommand,
    WaterHeaterError,
    WaterHeaterSelectRequest,
)

router = APIRouter()


@router.get("/api/aupu", dependencies=[Depends(main.require_token)])
async def aupu_status() -> dict[str, Any]:
    return await main.aupu.status()


@router.post("/api/aupu/qr/start", dependencies=[Depends(main.require_token)])
async def aupu_qr_start(payload: main.AupuQrStartRequest) -> dict[str, Any]:
    try:
        return await main.aupu.start_qr(payload)
    except main.AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/aupu/qr/{session_id}", dependencies=[Depends(main.require_token)])
async def aupu_qr_status(session_id: str) -> dict[str, Any]:
    try:
        return await main.aupu.qr_status(session_id)
    except main.AupuError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _change_aupu(payload: main.AupuCommand, *, timed: bool = False) -> dict[str, Any]:
    if payload.mode is None:
        return await main.aupu.command(payload)
    async with main.aupu_mode_lock:
        timer = None
        if timed:
            status = await main.aupu.status()
            if not status.get("configured") or not status.get("online"):
                raise main.AupuError("浴霸未连接，未启动定时模式")
            # Persist the shutoff BEFORE sending the start command. A lost
            # acknowledgement must not remove this or the previous safeguard.
            try:
                timer = main.schedules.add(main.ScheduleCreate(
                    device_id=main.AUPU_DEVICE_ID,
                    action="off",
                    run_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                    label=f"浴霸{main.MODE_LABELS[payload.mode]} 30分钟后自动关闭 · 模式{payload.mode}",
                ))
            except OSError as exc:
                raise main.AupuError("自动关闭任务保存失败，未启动浴霸") from exc
        try:
            result = await main.aupu.command(payload)
        except main.AupuError as exc:
            if timer:
                raise main.AupuError("未确认浴霸是否启动，已保留自动关闭任务，请检查实际状态") from exc
            raise
        try:
            main.schedules.cancel_aupu_timers(keep=timer["id"] if timer else None)
        except OSError as exc:
            raise main.AupuError("浴霸模式已切换，但旧定时未能取消，请检查定时任务") from exc
        return {"device": result, "schedule": timer} if timer else result


@router.post("/api/aupu/command", dependencies=[Depends(main.require_token)])
async def aupu_command(payload: main.AupuCommand) -> dict[str, Any]:
    try:
        res = await _change_aupu(payload)
        try:
            main.automation_engine.on_manual_control("aupu", payload.model_dump(exclude_none=True))
        except Exception:
            pass
        return res
    except main.AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/aupu/timed-mode", dependencies=[Depends(main.require_token)])
async def aupu_timed_mode(payload: main.AupuTimedMode) -> dict[str, Any]:
    try:
        return await _change_aupu(main.AupuCommand(mode=payload.mode), timed=True)
    except main.AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/hotata", dependencies=[Depends(main.require_token)])
async def hotata_status() -> dict[str, Any]:
    return await main.hotata.status()


@router.post("/api/hotata/login", dependencies=[Depends(main.require_token)])
async def hotata_login(payload: main.HotataLoginRequest) -> dict[str, Any]:
    try:
        return await main.hotata.login(payload)
    except main.HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/hotata/command", dependencies=[Depends(main.require_token)])
async def hotata_command(payload: main.HotataCommand) -> dict[str, Any]:
    try:
        return await main.hotata.command(payload)
    except main.HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/api/hotata/settings", dependencies=[Depends(main.require_token)])
async def hotata_settings(payload: main.HotataSettings) -> dict[str, Any]:
    try:
        return await main.hotata.update_settings(payload)
    except main.HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/plug", dependencies=[Depends(main.require_token)])
async def plug_status() -> dict[str, Any]:
    return await main.plug.status()


@router.post("/api/plug/command", dependencies=[Depends(main.require_token)])
async def plug_command(payload: main.PlugCommand) -> dict[str, Any]:
    try:
        res = await main.plug.command(payload)
        try:
            main.automation_engine.on_manual_control("plug", payload.model_dump(exclude_none=True))
        except Exception:
            pass
        return res
    except main.AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/opple", dependencies=[Depends(main.require_token)])
async def opple_status() -> dict[str, Any]:
    return await main.opple_light.status()


@router.post("/api/opple/command", dependencies=[Depends(main.require_token)])
async def opple_command(payload: main.OppleCommand) -> dict[str, Any]:
    try:
        res = await main.opple_light.command(payload)
        try:
            main.automation_engine.on_manual_control("opple", payload.model_dump(exclude_none=True))
        except Exception:
            pass
        return res
    except main.OppleError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/ais-light", dependencies=[Depends(main.require_token)])
async def ais_light_status() -> dict[str, Any]:
    return await main.ais_light.status()


@router.post("/api/ais-light/command", dependencies=[Depends(main.require_token)])
async def ais_light_command(payload: main.AisLightCommand) -> dict[str, Any]:
    try:
        return await main.ais_light.command(payload)
    except main.AisLightError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/ais-light/bind", dependencies=[Depends(main.require_token)])
async def ais_light_bind() -> dict[str, Any]:
    try:
        return await main.ais_light.bind()
    except main.AisLightError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/purifier", dependencies=[Depends(main.require_token)])
async def purifier_status() -> dict[str, Any]:
    return await main.purifier.status()


@router.get("/api/purifier/schedules", dependencies=[Depends(main.require_token)])
async def list_purifier_schedules() -> list[dict[str, Any]]:
    return main.purifier_schedules.list_rules()


@router.post("/api/purifier/schedules", dependencies=[Depends(main.require_token)])
async def create_purifier_schedule(payload: PurifierScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.purifier_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/purifier/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def update_purifier_schedule(rule_id: str, payload: PurifierScheduleUpdate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.purifier_schedules.update_rule(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/purifier/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def delete_purifier_schedule(rule_id: str, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        main.purifier_schedules.delete_rule(rule_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc


@router.post("/api/purifier/captcha", dependencies=[Depends(main.require_token)])
async def purifier_captcha(payload: main.PurifierSmsRequest) -> dict[str, Any]:
    try:
        return await main.purifier.send_captcha(payload)
    except main.PurifierError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/purifier/login", dependencies=[Depends(main.require_token)])
async def purifier_login(payload: main.PurifierLoginRequest) -> dict[str, Any]:
    try:
        return await main.purifier.login(payload)
    except main.PurifierError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/purifier/command", dependencies=[Depends(main.require_token)])
async def purifier_command(payload: main.PurifierCommand, request: Request, response: Response) -> dict[str, Any]:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="此操作需要 JSON 请求")
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    same_origin = f"{'https' if main._secure_cookie(request) else 'http'}://{request.url.netloc}"
    public_url = urlsplit(os.getenv("GREE_PUBLIC_URL", ""))
    trusted_origins = {same_origin}
    if public_url.scheme == "https" and public_url.netloc and not public_url.username:
        trusted_origins.add(f"https://{public_url.netloc}")
    if site not in (None, "same-origin", "none") or (origin is not None and origin not in trusted_origins):
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    response.headers["Cache-Control"] = "no-store"
    try:
        res = await main.purifier.set_control(payload)
        try:
            main.automation_engine.on_manual_control("purifier", payload.model_dump(exclude_none=True))
        except Exception:
            pass
        return res
    except main.PurifierControlError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/hood", dependencies=[Depends(main.require_token)])
async def hood_status(refresh: bool = False) -> dict[str, Any]:
    return await main.range_hood.status(refresh=refresh)


def _check_kitchen_origin(request: Request) -> None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="此操作需要 JSON 请求")
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    same_origin = f"{'https' if main._secure_cookie(request) else 'http'}://{request.url.netloc}"
    public_url = urlsplit(os.getenv("GREE_PUBLIC_URL", ""))
    trusted_origins = {same_origin}
    if public_url.scheme == "https" and public_url.netloc and not public_url.username:
        trusted_origins.add(f"https://{public_url.netloc}")
    if site not in (None, "same-origin", "none") or (origin is not None and origin not in trusted_origins):
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")


@router.post("/api/hood/command", dependencies=[Depends(main.require_token)])
async def hood_command(payload: RangeHoodCommand, request: Request, response: Response) -> dict[str, Any]:
    _check_kitchen_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await main.range_hood.command(payload)
    except KitchenApplianceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/oven", dependencies=[Depends(main.require_token)])
async def oven_status(refresh: bool = False) -> dict[str, Any]:
    return await main.steam_oven.status(refresh=refresh)


@router.post("/api/oven/command", dependencies=[Depends(main.require_token)])
async def oven_command(payload: SteamOvenCommand, request: Request, response: Response) -> dict[str, Any]:
    _check_kitchen_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await main.steam_oven.command(payload)
    except KitchenApplianceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/oven/schedules", dependencies=[Depends(main.require_token)])
async def list_oven_schedules() -> list[dict[str, Any]]:
    return main.oven_schedules.list_rules()


@router.post("/api/oven/schedules", dependencies=[Depends(main.require_token)])
async def create_oven_schedule(payload: OvenScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.oven_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/oven/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def update_oven_schedule(rule_id: str, payload: OvenScheduleUpdate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.oven_schedules.update_rule(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/oven/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def delete_oven_schedule(rule_id: str, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        main.oven_schedules.delete_rule(rule_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc


@router.get("/api/water-heater", dependencies=[Depends(main.require_token)])
async def water_heater_status(response: Response, refresh: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await main.water_heater.status(force=refresh)

@router.post("/api/water-heater/auth/begin", dependencies=[Depends(main.require_token)])
async def water_heater_auth_begin(payload: HuaweiAuthBeginRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await main.water_heater.begin_auth(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/send-code", dependencies=[Depends(main.require_token)])
async def water_heater_auth_send_code(payload: HuaweiAuthSendCodeRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await main.water_heater.send_auth_code(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/verify", dependencies=[Depends(main.require_token)])
async def water_heater_auth_verify(payload: HuaweiAuthVerifyRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await main.water_heater.verify_auth_code(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/logout", dependencies=[Depends(main.require_token)])
async def water_heater_auth_logout(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await main.water_heater.logout()


@router.post("/api/water-heater/select", dependencies=[Depends(main.require_token)])
async def water_heater_select(payload: WaterHeaterSelectRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await main.water_heater.select_device(payload.dev_id)


@router.post("/api/water-heater/command", dependencies=[Depends(main.require_token)])
async def water_heater_command(payload: WaterHeaterCommand, request: Request, response: Response) -> dict[str, Any]:
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    same_origin = f"{'https' if main._secure_cookie(request) else 'http'}://{request.url.netloc}"
    public_url = urlsplit(os.getenv("GREE_PUBLIC_URL", ""))
    trusted_origins = {same_origin}
    if public_url.scheme == "https" and public_url.netloc and not public_url.username:
        trusted_origins.add(f"https://{public_url.netloc}")
    if site not in (None, "same-origin", "none") or (origin is not None and origin not in trusted_origins):
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    response.headers["Cache-Control"] = "no-store"
    try:
        changed = [k for k in ('power', 'preheat', 'boost', 'target_temperature', 'mode') if getattr(payload, k, None) is not None]
        if changed:
            main.automation_engine.on_manual_control('water-heater', changed)
        return await main.water_heater.command(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

@router.get("/api/water-heater/schedules", dependencies=[Depends(main.require_token)])
async def list_water_heater_schedules() -> list[dict[str, Any]]:
    return main.zero_cold_schedules.list_rules()


@router.post("/api/water-heater/schedules", dependencies=[Depends(main.require_token)])
async def create_water_heater_schedule(payload: ZeroColdScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.zero_cold_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/water-heater/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def update_water_heater_schedule(rule_id: str, payload: ZeroColdScheduleUpdate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return main.zero_cold_schedules.update_rule(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/water-heater/schedules/{rule_id}", dependencies=[Depends(main.require_token)])
async def delete_water_heater_schedule(rule_id: str, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        main.zero_cold_schedules.delete_rule(rule_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc




@router.get("/api/tmall", dependencies=[Depends(main.require_token)])
async def tmall_devices_status() -> dict[str, Any]:
    result = await main.tmall_status()
    result["voice_bridge"] = main.aligenie_oauth.setup()
    return result


@router.get("/api/dreame", dependencies=[Depends(main.require_token)])
async def dreame_status() -> dict[str, Any]:
    return await main.dreame.status()


@router.post("/api/dreame/login", dependencies=[Depends(main.require_token)])
async def dreame_login(payload: main.DreameLoginRequest) -> dict[str, Any]:
    try:
        return await main.dreame.login(payload)
    except main.DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/dreame/command", dependencies=[Depends(main.require_token)])
async def dreame_command(payload: main.DreameCommand) -> dict[str, Any]:
    try:
        return await main.dreame.command(payload)
    except main.DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/dreame/setting", dependencies=[Depends(main.require_token)])
async def dreame_setting(payload: main.DreameSettingRequest) -> dict[str, Any]:
    try:
        return await main.dreame.setting(payload)
    except main.DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
