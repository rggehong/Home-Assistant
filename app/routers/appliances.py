"""Home appliance routes (Aupu, Hotata, Plug, Opple, AIS Light, Purifier, Water Heater, Tmall, Dreame)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.control_context import control_context
from app.core import auth
from app.core.container import container
from app.ais_light import AisLightCommand, AisLightError
from app.aupu import AupuCommand, AupuError, AupuQrStartRequest
from app.dreame import DreameCommand, DreameError, DreameLoginRequest, DreameSettingRequest
from app.hotata import HotataCommand, HotataError, HotataLoginRequest, HotataSettings
from app.legacy_schedules import AupuTimedMode
from app.opple import OppleCommand, OppleError
from app.plug import PlugCommand
from app.purifier import PurifierCommand, PurifierControlError, PurifierError, PurifierLoginRequest, PurifierSmsRequest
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
from app.core.logging import get_logger

logger = get_logger("routers.appliances")

router = APIRouter()


@router.get("/api/aupu", dependencies=[Depends(auth.require_token)])
async def aupu_status() -> dict[str, Any]:
    state = await container.aupu.status()
    from app.telemetry import observe
    observe("aupu", state, "lan")
    return state


@router.post("/api/aupu/qr/start", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def aupu_qr_start(payload: AupuQrStartRequest) -> dict[str, Any]:
    try:
        return await container.aupu.start_qr(payload)
    except AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/aupu/qr/{session_id}", dependencies=[Depends(auth.require_token)])
async def aupu_qr_status(session_id: str) -> dict[str, Any]:
    try:
        return await container.aupu.qr_status(session_id)
    except AupuError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/aupu/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def aupu_command(payload: AupuCommand) -> dict[str, Any]:
    try:
        res = await container.change_aupu(payload)
        try:
            container.automation_engine.on_manual_control("aupu", payload.model_dump(exclude_none=True))
        except Exception as fallback_error:
            logger.debug("manual mode notification: %s", type(fallback_error).__name__)
        return res
    except AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/aupu/timed-mode", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def aupu_timed_mode(payload: AupuTimedMode) -> dict[str, Any]:
    try:
        return await container.change_aupu(AupuCommand(mode=payload.mode), timed=True)
    except AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/hotata", dependencies=[Depends(auth.require_token)])
async def hotata_status() -> dict[str, Any]:
    state = await container.hotata.status()
    container.alert_monitor.observe_connectivity("hotata", state)
    return state


@router.post("/api/hotata/login", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def hotata_login(payload: HotataLoginRequest) -> dict[str, Any]:
    try:
        return await container.hotata.login(payload)
    except HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/hotata/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def hotata_command(payload: HotataCommand) -> dict[str, Any]:
    try:
        return await container.hotata.command(payload)
    except HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/api/hotata/settings", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def hotata_settings(payload: HotataSettings) -> dict[str, Any]:
    try:
        return await container.hotata.update_settings(payload)
    except HotataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/plug", dependencies=[Depends(auth.require_token)])
async def plug_status() -> dict[str, Any]:
    state = await container.plug.status()
    from app.telemetry import observe
    observe("plug", state, "lan")
    return state


@router.post("/api/plug/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def plug_command(payload: PlugCommand) -> dict[str, Any]:
    try:
        res = await container.plug.command(payload)
        try:
            container.automation_engine.on_manual_control("plug", payload.model_dump(exclude_none=True))
        except Exception as fallback_error:
            logger.debug("manual plug notification: %s", type(fallback_error).__name__)
        return res
    except AupuError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/opple", dependencies=[Depends(auth.require_token)])
async def opple_status() -> dict[str, Any]:
    state = await container.opple_light.status()
    from app.telemetry import observe
    observe("opple", state, "lan")
    return state


@router.post("/api/opple/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def opple_command(payload: OppleCommand) -> dict[str, Any]:
    try:
        res = await container.opple_light.command(payload)
        try:
            container.automation_engine.on_manual_control("opple", payload.model_dump(exclude_none=True))
        except Exception as fallback_error:
            logger.debug("manual light notification: %s", type(fallback_error).__name__)
        return res
    except OppleError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/ais-light", dependencies=[Depends(auth.require_token)])
async def ais_light_status() -> dict[str, Any]:
    state = await container.ais_light.status()
    from app.telemetry import observe
    observe("ais-light", state, "lan")
    return state


@router.post("/api/ais-light/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def ais_light_command(payload: AisLightCommand) -> dict[str, Any]:
    try:
        return await container.ais_light.command(payload)
    except AisLightError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/ais-light/bind", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def ais_light_bind() -> dict[str, Any]:
    try:
        return await container.ais_light.bind()
    except AisLightError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/purifier", dependencies=[Depends(auth.require_token)])
async def purifier_status() -> dict[str, Any]:
    state = await container.purifier.status()
    from app.telemetry import observe
    observe("purifier", state, "cloud")
    return state


@router.get("/api/purifier/schedules", dependencies=[Depends(auth.require_token)])
async def list_purifier_schedules() -> list[dict[str, Any]]:
    return container.purifier_schedules.list_rules()


@router.post("/api/purifier/schedules", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def create_purifier_schedule(payload: PurifierScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.purifier_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/purifier/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_purifier_schedule(rule_id: str, payload: PurifierScheduleUpdate, response: Response,
                                   stop_heating: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.purifier_schedules.change_rule(
            rule_id, payload, stop_heating=stop_heating,
            executor=container.device_executor, controller=container.purifier)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/purifier/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def delete_purifier_schedule(rule_id: str, response: Response, stop_heating: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.purifier_schedules.change_rule(
            rule_id, None, stop_heating=stop_heating,
            executor=container.device_executor, controller=container.purifier)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc


@router.post("/api/purifier/captcha", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def purifier_captcha(payload: PurifierSmsRequest) -> dict[str, Any]:
    try:
        return await container.purifier.send_captcha(payload)
    except PurifierError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/purifier/login", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def purifier_login(payload: PurifierLoginRequest) -> dict[str, Any]:
    try:
        return await container.purifier.login(payload)
    except PurifierError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/purifier/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def purifier_command(payload: PurifierCommand, request: Request, response: Response) -> dict[str, Any]:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="此操作需要 JSON 请求")
    auth.require_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        surface = request.headers.get("X-Control-Surface")
        actor = "api_token" if auth._has_valid_api_token_header(request) else "household_session"
        with control_context("manual", actor=actor,
                             surface=surface if surface in ("home", "desktop", "detail") else "api"):
            res = await container.purifier.set_control(payload)
        if res.get("result") == "rejected":
            return res
        try:
            container.automation_engine.on_manual_control("purifier", payload.model_dump(exclude_none=True))
        except Exception as fallback_error:
            logger.debug("manual purifier notification: %s", type(fallback_error).__name__)
        return res
    except PurifierControlError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/hood", dependencies=[Depends(auth.require_token)])
async def hood_status(refresh: bool = False) -> dict[str, Any]:
    state = await container.range_hood.status(refresh=refresh)
    from app.telemetry import observe
    observe("hood", state, "cloud")
    return state


def _check_kitchen_origin(request: Request) -> None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="此操作需要 JSON 请求")
    auth.require_same_origin(request)


@router.post("/api/hood/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def hood_command(payload: RangeHoodCommand, request: Request, response: Response) -> dict[str, Any]:
    _check_kitchen_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.range_hood.command(payload)
    except KitchenApplianceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/oven", dependencies=[Depends(auth.require_token)])
async def oven_status(refresh: bool = False) -> dict[str, Any]:
    state = await container.steam_oven.status(refresh=refresh)
    from app.telemetry import observe
    observe("oven", state, "cloud")
    return state


@router.post("/api/oven/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def oven_command(payload: SteamOvenCommand, request: Request, response: Response) -> dict[str, Any]:
    _check_kitchen_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.steam_oven.command(payload)
    except KitchenApplianceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/oven/schedules", dependencies=[Depends(auth.require_token)])
async def list_oven_schedules() -> list[dict[str, Any]]:
    return container.oven_schedules.list_rules()


@router.post("/api/oven/schedules", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def create_oven_schedule(payload: OvenScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.oven_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/oven/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_oven_schedule(rule_id: str, payload: OvenScheduleUpdate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.oven_schedules.update_rule(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/oven/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def delete_oven_schedule(rule_id: str, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        container.oven_schedules.delete_rule(rule_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc


@router.get("/api/water-heater", dependencies=[Depends(auth.require_token)])
async def water_heater_status(response: Response, refresh: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    state = await container.water_heater.status(force=refresh)
    from app.admin_policy import principal, has
    if principal() and not has(principal(), "device.configure"):
        state = {k:v for k,v in state.items() if k not in {"discovered_devices","services","auth","account","mqtt"}}
    from app.telemetry import observe
    observe("water-heater", state, "cloud")
    return state

@router.post("/api/water-heater/auth/begin", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_auth_begin(payload: HuaweiAuthBeginRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.water_heater.begin_auth(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/send-code", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_auth_send_code(payload: HuaweiAuthSendCodeRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.water_heater.send_auth_code(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/verify", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_auth_verify(payload: HuaweiAuthVerifyRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await container.water_heater.verify_auth_code(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/water-heater/auth/logout", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_auth_logout(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await container.water_heater.logout()


@router.post("/api/water-heater/select", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_select(payload: WaterHeaterSelectRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await container.water_heater.select_device(payload.dev_id)


@router.post("/api/water-heater/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def water_heater_command(payload: WaterHeaterCommand, request: Request, response: Response) -> dict[str, Any]:
    auth.require_same_origin(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        changed = [k for k in ('power', 'preheat', 'boost', 'target_temperature', 'mode') if getattr(payload, k, None) is not None]
        if changed:
            container.automation_engine.on_manual_control('water-heater', changed)
        return await container.water_heater.command(payload)
    except WaterHeaterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

@router.get("/api/water-heater/schedules", dependencies=[Depends(auth.require_token)])
async def list_water_heater_schedules() -> list[dict[str, Any]]:
    return container.zero_cold_schedules.list_rules()


@router.post("/api/water-heater/schedules", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def create_water_heater_schedule(payload: ZeroColdScheduleCreate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.zero_cold_schedules.add_rule(payload)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.put("/api/water-heater/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def update_water_heater_schedule(rule_id: str, payload: ZeroColdScheduleUpdate, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return container.zero_cold_schedules.update_rule(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"定时保存失败：{exc}") from exc


@router.delete("/api/water-heater/schedules/{rule_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def delete_water_heater_schedule(rule_id: str, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        container.zero_cold_schedules.delete_rule(rule_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="定时规则不存在") from exc




@router.get("/api/tmall", dependencies=[Depends(auth.require_token)])
async def tmall_devices_status() -> dict[str, Any]:
    result = await container.tmall_status()
    from app.admin_policy import principal, has
    if principal() and not has(principal(), "system.manage"):
        return {"devices": [{k:v for k,v in d.items() if k in {"name", "online", "model"}}
                            for d in result.get("devices", [])]}
    result["voice_bridge"] = container.aligenie_oauth.setup()
    return result


@router.get("/api/dreame", dependencies=[Depends(auth.require_token)])
async def dreame_status() -> dict[str, Any]:
    state = await container.dreame.status()
    container.alert_monitor.observe_connectivity("dreame", state)
    return state


@router.post("/api/dreame/login", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def dreame_login(payload: DreameLoginRequest) -> dict[str, Any]:
    try:
        return await container.dreame.login(payload)
    except DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/dreame/command", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def dreame_command(payload: DreameCommand) -> dict[str, Any]:
    try:
        return await container.dreame.command(payload)
    except DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/dreame/setting", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def dreame_setting(payload: DreameSettingRequest) -> dict[str, Any]:
    try:
        return await container.dreame.setting(payload)
    except DreameError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
