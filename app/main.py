"""SmartHome Platform FastAPI application entrypoint.

Phase P3 refactored Gree AC protocol/registry logic into ``app.adapters.gree.ac``,
authentication & CSRF guards into ``app.core.auth``, and platform service wiring
into ``app.core.container``. Routers no longer depend on this entrypoint;
legacy symbols remain re-exported for direct callers and test suites.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import html
import io
import json
import logging
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from greeclimate.device import (
    Device,
    FanSpeed,
    HorizontalSwing,
    Mode,
    Props,
    TemperatureUnits,
    VerticalSwing,
)
from greeclimate.discovery import Discovery
from app.gree_feedback import ConfirmedDevice
from app.lan_addresses import candidate_ips, compact_mac, identities

from app.adapters.gree.ac import (
    ASS_HEAT_LABELS,
    ASS_HEAT_MODES,
    FAN_NAMES,
    HORIZONTAL_SWING_NAMES,
    LOWER_OUTLET_FORCED,
    LOWER_OUTLET_OFF,
    MODE_NAMES,
    ROOM_ORDER,
    ROOMS,
    VERTICAL_SWING_NAMES,
    Command,
    ExtraProps,
    GreeACAdapter,
    Registry,
    _desired_properties,
    _device_id,
    _enum_name,
    _extra_status,
    _lookup,
    _lower_outlet_command_value,
    _lower_outlet_enabled,
    _room,
    _serialize,
    _sort_devices,
    _update_device_state,
    _validate_kfr72lw_mode_constraints,
    registry,
)
from app.core.auth import (
    LOGIN_MAX_FAILURES,
    LOGIN_WINDOW,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    LoginRequest,
    _api_token,
    _client_address,
    _has_valid_api_token_header,
    _is_trusted_proxy,
    _login_password,
    _origin_tuple,
    _same_secret,
    _secure_cookie,
    _session_secret,
    _session_value,
    _valid_session,
    login_failures,
    require_same_origin,
    require_token,
)
from app.core.container import container, get_container
from app.scheduling import ScheduleCoordinator, dispatch_claimed, run_periodic
from app.legacy_schedules import (
    power_command,
    AUPU_DEVICE_ID,
    MIJIA_PLUG_DEVICE_ID,
    SONY_TV_DEVICE_ID,
    AupuTimedMode,
    ScheduleCreate,
    change_aupu,
    _standby_command,
)

from app.alerts import AlertMonitor
from app.scenes import SceneManager
from app.aupu import MODE_LABELS, AupuCommand, AupuError, AupuQrStartRequest, aupu
from app.plug import PlugCommand, plug
from app.opple import OppleCommand, OppleError, opple_light
from app.purifier import (
    PurifierCommand,
    PurifierControlError,
    PurifierError,
    PurifierLoginRequest,
    PurifierSmsRequest,
    purifier,
)
from app.sony import SonyError, TVCommand, sony_tv
from app.water_heater import water_heater
from app.water_heater_schedules import zero_cold_schedules
from app.purifier_schedules import purifier_schedules
from app.ailink_kitchen import (
    KitchenApplianceError,
    RangeHoodCommand,
    SteamOvenCommand,
    range_hood,
    steam_oven,
)
from app.oven_schedules import oven_schedules
from app.automation.engine import automation_engine
from app.dreame import (
    DreameCommand,
    DreameError,
    DreameLoginRequest,
    DreameSettingRequest,
    dreame,
)
from app.tmall import tmall_status
from app.ais_light import AisLightCommand, AisLightError, ais_light
from app.xiaomi_scale import xiaomi_scale
from app.ezviz import ezviz
from app.hotata import (
    HotataCommand,
    HotataError,
    HotataLoginRequest,
    HotataSettings,
    hotata,
)
from app.aligenie import aligenie_oauth, error_response, response_header
from app.aligenie_personal import (
    PersonalCommand,
    parse_personal_command,
    personal_response,
)


logging.getLogger().setLevel(logging.INFO)
logging.getLogger("greeclimate").setLevel(logging.WARNING)
scheduler_logger = logging.getLogger("smarthome.scheduler")

# Serialize mode changes, the associated timer changes, and due standby jobs.
# AupuController.lock alone covers just the individual device request.
aupu_mode_lock = asyncio.Lock()


class ScheduleStore:
    START_GRACE = timedelta(minutes=2)
    _save_pending = False
    _directory_pending = False

    def __init__(self) -> None:
        data_dir = Path(
            os.getenv("SMARTHOME_DATA_DIR")
            or os.getenv(
                "GREE_DATA_DIR",
                str(Path(__file__).resolve().parent.parent / "data"),
            )
        )
        self.path = data_dir / "schedules.json"
        self.items: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = {
                item["id"]: item
                for item in raw
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            for item in self.items.values():
                if item.get("status") == "executing":
                    # The process stopped after claiming this job. We cannot
                    # tell if the device acted, so never replay a start.
                    if item.get("action") == "off":
                        item["status"] = "pending"
                    else:
                        item.update(status="failed", error="服务重启，无法确认开机结果")
                    self._save_pending = True
        except (FileNotFoundError, json.JSONDecodeError, TypeError):
            self.items = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(list(self.items.values()), output, ensure_ascii=False, indent=2)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(self.path)
        if hasattr(os, "O_DIRECTORY"):
            try:
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError:
                # replace() already committed the new contents. Rolling back
                # just the in-memory view would hide a real pending command.
                self._directory_pending = True
                scheduler_logger.exception("定时文件已替换，目录同步将在下轮重试")
            else:
                self._directory_pending = False

    def add(self, payload: ScheduleCreate) -> dict[str, Any]:
        run_at = payload.run_at
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=timezone.utc)
        run_at = run_at.astimezone(timezone.utc)
        if run_at <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="run_at must be in the future")
        item = {
            "id": uuid4().hex,
            "device_id": payload.device_id,
            "device_type": (
                "tv"
                if payload.device_id == SONY_TV_DEVICE_ID
                else "plug"
                if payload.device_id == MIJIA_PLUG_DEVICE_ID
                else "aupu"
                if payload.device_id == AUPU_DEVICE_ID
                else "ac"
            ),
            "action": payload.action,
            "run_at": run_at.isoformat(),
            "label": payload.label,
            "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if payload.device_id == AUPU_DEVICE_ID:
            _standby_command(payload.action, payload.command)
            item["command"] = {"mode": 0}
        elif payload.command:
            item["command"] = payload.command
        self.items[item["id"]] = item
        try:
            self.save()
        except OSError:
            self.items.pop(item["id"])
            raise
        return item

    def remove(self, ids: list[str]) -> None:
        if not ids:
            return
        previous = self.items.copy()
        for item_id in ids:
            self.items.pop(item_id)
        try:
            self.save()
        except OSError:
            self.items = previous
            raise

    def cancel_aupu_timers(self, *, keep: str | None = None) -> None:
        self.remove([
            item_id
            for item_id, item in self.items.items()
            if item.get("status") == "pending"
            and item.get("device_id") == AUPU_DEVICE_ID
            and item_id != keep
        ])

    def _checkpoint(self) -> bool:
        try:
            self.save()
        except OSError:
            self._save_pending = True
            scheduler_logger.exception("定时状态未能落盘，将在下一轮重试")
            return False
        self._save_pending = False
        return True

    def _next_due(self, now: datetime) -> dict[str, Any] | None:
        groups: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
        for item in self.items.values():
            if item.get("status") != "pending":
                continue
            try:
                when = datetime.fromisoformat(item["run_at"])
                if when > now:
                    continue
                target = item["device_id"]
                if not isinstance(target, str) or not target or item["action"] not in ("on", "off"):
                    raise ValueError("无效的设备或定时开关动作")
                if target == AUPU_DEVICE_ID:
                    _standby_command(item["action"], item.get("command"))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                item.update(status="failed", error=str(exc))
                self._save_pending = True
                continue

            if item["action"] == "on" and now - when > self.START_GRACE:
                item.update(status="skipped", error="开机时间已超过两分钟，未补开")
                self._save_pending = True
                continue
            groups.setdefault(target, []).append((when, item))

        if not groups:
            return None
        latest = (
            max(group, key=lambda pair: (pair[0], pair[1]["action"] == "off"))
            for group in groups.values()
        )
        _, chosen = min(latest, key=lambda pair: (pair[1]["action"] == "on", pair[0]))
        for _, other in groups[chosen["device_id"]]:
            if other is not chosen:
                other.update(status="skipped", error="已由同一设备的到期任务取代")
                self._save_pending = True
        return chosen

    async def _dispatch(self, item: dict[str, Any], executor: Any) -> None:
        target = item["device_id"]
        start = item["action"] == "on"
        item.update(status="executing", claimed_at=datetime.now(timezone.utc).isoformat())
        try:
            if not self._checkpoint() and start:
                raise OSError("无法保存执行记录，未发送开机指令")
            result = await dispatch_claimed(executor, power_command(item))
            if not (result.ok and result.confirmed):
                raise RuntimeError(result.error or result.code)
            if target == AUPU_DEVICE_ID:
                self.cancel_aupu_timers()
        except Exception as exc:
            item.update(status="failed", error=str(exc) or type(exc).__name__)
            scheduler_logger.error(
                "schedule failed id=%s device=%s action=%s error=%s",
                item["id"], target, item["action"], item["error"],
            )
        else:
            item["status"] = "executed"
            scheduler_logger.info(
                "schedule executed id=%s device=%s action=%s",
                item["id"], target, item["action"],
            )
        item["executed_at"] = datetime.now(timezone.utc).isoformat()
        self._checkpoint()

    async def tick(self, executor: Any) -> None:
        if self._save_pending or self._directory_pending:
            self._checkpoint()
        while (item := self._next_due(datetime.now(timezone.utc))) is not None:
            if item["device_id"] == AUPU_DEVICE_ID:
                async with aupu_mode_lock:
                    if self.items.get(item["id"]) is item and item["status"] == "pending":
                        await self._dispatch(item, executor)
            else:
                await self._dispatch(item, executor)
        if self._save_pending:
            self._checkpoint()

    async def run(self, *, executor: Any = None) -> None:
        if executor is None:
            executor = container.device_executor
        await run_periodic("power", lambda: self.tick(executor), interval=10)


schedule_coordinator = ScheduleCoordinator()
schedules = ScheduleStore()
scene_manager = SceneManager()
alert_monitor = AlertMonitor()
from app.timers import timer_center
from app.energy import energy_service
from app.smart_lock import smart_lock_service
smart_lock = smart_lock_service

gree_adapter = GreeACAdapter(registry)
container.bind_platform_services(
    aligenie_oauth=aligenie_oauth,
    tmall_status=tmall_status,
    change_aupu=change_aupu,
    registry=registry,
    gree_adapter=gree_adapter,
    aupu=aupu,
    aupu_mode_lock=aupu_mode_lock,
    plug=plug,
    opple_light=opple_light,
    purifier=purifier,
    sony_tv=sony_tv,
    water_heater=water_heater,
    range_hood=range_hood,
    steam_oven=steam_oven,
    dreame=dreame,
    hotata=hotata,
    ezviz=ezviz,
    xiaomi_scale=xiaomi_scale,
    ais_light=ais_light,
    schedules=schedules,
    scene_manager=scene_manager,
    alert_monitor=alert_monitor,
    automation_engine=automation_engine,
    timer_center=timer_center,
    energy=energy_service,
    smart_lock=smart_lock_service,
    zero_cold_schedules=zero_cold_schedules,
    purifier_schedules=purifier_schedules,
    oven_schedules=oven_schedules,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await registry.discover()
    except Exception as exc:
        # Service remains healthy so discovery can be retried explicitly.
        scheduler_logger.debug("initial AC discovery deferred: %s", exc)
    from app import telemetry
    collector = telemetry.start()
    schedule_coordinator.start(container)
    discovery_task = asyncio.create_task(maintain_discovery())
    xiaomi_scale_task = asyncio.create_task(xiaomi_scale.run_collector())
    alert_task = asyncio.create_task(alert_monitor.run_monitor(container))
    wh_mqtt_task = asyncio.create_task(water_heater.start_mqtt_if_authorized())
    LOCK_EVENT_BUS_TOPICS = (
        "lock.unlocked",
        "lock.locked",
        "lock.doorbell_ring",
        "lock.wandering",
        "lock.alarm",
        "lock.battery_low",
        "lock.active_monitor",
        "lock.door_open_too_long",
        "lock.offline",
        "lock.event",
        "device_offline",
        "device_online",
    )
    automation_engine.bind_main(container)
    for _lock_topic in LOCK_EVENT_BUS_TOPICS:
        container.event_bus.subscribe(_lock_topic, automation_engine.on_domain_event)
        container.event_bus.subscribe(_lock_topic, alert_monitor.on_lock_event)
    auto_engine_task = asyncio.create_task(automation_engine.run_loop(container))
    try:
        await ezviz.start()
        await smart_lock_service.start()
        yield
    finally:
        for _lock_topic in LOCK_EVENT_BUS_TOPICS:
            container.event_bus.unsubscribe(_lock_topic, automation_engine.on_domain_event)
            container.event_bus.unsubscribe(_lock_topic, alert_monitor.on_lock_event)
        await telemetry.stop(collector)
        await schedule_coordinator.stop()
        water_heater.cancel_auto_off()
        await water_heater.stop_mqtt()
        await smart_lock_service.stop()
        await ezviz.stop()
        discovery_task.cancel()
        xiaomi_scale_task.cancel()
        alert_task.cancel()
        wh_mqtt_task.cancel()
        auto_engine_task.cancel()
        await asyncio.gather(
            discovery_task,
            xiaomi_scale_task,
            alert_task,
            wh_mqtt_task,
            auto_engine_task,
            return_exceptions=True,
        )
        registry.close()


async def maintain_discovery() -> None:
    while True:
        await asyncio.sleep(10)
        try:
            stale = [
                key
                for key, device in registry.devices.items()
                if not device.recently_online and key not in registry._offline
            ]
            if stale:
                await asyncio.gather(*(registry.refresh(key) for key in stale))
            if registry.missing_target_ips():
                await registry.discover(recovery=True)
        except Exception as exc:
            scheduler_logger.debug("background discovery cycle deferred: %s", exc)


app = FastAPI(
    title="SmartHome Platform",
    version="2.2.0",
    description="Unified multi-brand smart home management platform.",
    lifespan=lifespan,
)
from app.admin_audit import AuditMiddleware
from app.admin_policy import PolicyContext
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler


@app.exception_handler(RequestValidationError)
async def safe_validation(request: Request, exc: RequestValidationError):
    if request.url.path.startswith(("/api/auth/", "/api/admin/users", "/api/lock/auth/", "/api/lock/calls/")):
        from starlette.responses import JSONResponse
        return JSONResponse({"detail": "账号信息或密码格式不符合要求"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


app.add_middleware(PolicyContext)
app.add_middleware(AuditMiddleware)
container.app_version = app.version
STATIC_DIR = Path(__file__).with_name("static")
container.static_dir = STATIC_DIR
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

from app.routers import ac_schedules as _ac_schedules_router
from app.routers import aligenie as _aligenie_router
from app.routers import appliances as _appliances_router
from app.routers import media_health as _media_health_router
from app.routers import tv as _tv_router
from app.routers import scenes_alerts as _scenes_alerts_router
from app.routers import automations as _automations_router
from app.routers import timers as _timers_router
from app.routers import web_auth as _web_auth_router
from app.routers import resources as _resources_router
from app.routers import analytics as _analytics_router
from app.routers import identity as _identity_router
from app.routers import audit as _audit_router
from app.routers import realtime as _realtime_router
from app.routers import energy as _energy_router
from app.routers import lock as _lock_router

for _router_module in (
    _web_auth_router,
    _resources_router,
    _analytics_router,
    _identity_router,
    _audit_router,
    _realtime_router,
    _ac_schedules_router,
    _tv_router,
    _appliances_router,
    _media_health_router,
    _aligenie_router,
    _scenes_alerts_router,
    _automations_router,
    _timers_router,
    _energy_router,
    _lock_router,
):
    app.include_router(_router_module.router)

# Backward-compatible re-exports for unit tests and direct callers
create_schedule = _ac_schedules_router.create_schedule
delete_schedule = _ac_schedules_router.delete_schedule
list_schedules = _ac_schedules_router.list_schedules
_change_aupu = change_aupu
aupu_command = _appliances_router.aupu_command
aupu_timed_mode = _appliances_router.aupu_timed_mode
_run_personal_command = _aligenie_router._run_personal_command
