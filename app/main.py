from __future__ import annotations

import asyncio
import csv
import html
import hashlib
import hmac
import io
import json
import logging
import os
import sys
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from enum import Enum, IntEnum
from ipaddress import IPv4Address, IPv4Network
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
from app.ailink_kitchen import KitchenApplianceError, RangeHoodCommand, SteamOvenCommand, range_hood, steam_oven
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
scheduler_logger = logging.getLogger("gree_home.scheduler")

MODE_NAMES = {
    "auto": Mode.Auto,
    "cool": Mode.Cool,
    "dry": Mode.Dry,
    "fan": Mode.Fan,
    "heat": Mode.Heat,
}
FAN_NAMES = {
    "auto": FanSpeed.Auto,
    "low": FanSpeed.Low,
    "medium_low": FanSpeed.MediumLow,
    "medium": FanSpeed.Medium,
    "medium_high": FanSpeed.MediumHigh,
    "high": FanSpeed.High,
}
VERTICAL_SWING_NAMES = {
    "default": VerticalSwing.Default,
    "full": VerticalSwing.FullSwing,
    "upper": VerticalSwing.FixedUpper,
    "upper_middle": VerticalSwing.FixedUpperMiddle,
    "middle": VerticalSwing.FixedMiddle,
    "lower_middle": VerticalSwing.FixedLowerMiddle,
    "lower": VerticalSwing.FixedLower,
}
HORIZONTAL_SWING_NAMES = {
    "default": HorizontalSwing.Default,
    "full": HorizontalSwing.FullSwing,
    "left": HorizontalSwing.Left,
    "left_center": HorizontalSwing.LeftCenter,
    "center": HorizontalSwing.Center,
    "right_center": HorizontalSwing.RightCenter,
    "right": HorizontalSwing.Right,
}


class ExtraProps(str, Enum):
    LOWER_OUTLET = "UDFanPort"
    ANTI_DIRECT = "AntiDirectBlow"
    ASS_HEAT = "AssHt"
    DEFROST = "Defrost"
    AUTO_CLEAN = "AutoClean"
    TIMER_ON = "TmrOn"
    TIMER_OFF = "TmrOff"


LOWER_OUTLET_OFF = 0
LOWER_OUTLET_FORCED = 2

# Hardware-verified on living-room KFR-72LW (U-WB04MAV1.70.bin) via read-only status diff
ASS_HEAT_MODES = {"off": 0, "on": 1, "auto": 2}
ASS_HEAT_LABELS = {0: "off", 1: "on", 2: "auto"}


def _lower_outlet_enabled(value: Any) -> bool:
    """Return whether the living-room lower outlet is explicitly forced on.

    The KFR-72LW accepts multiple UDFanPort values. Value 1 is acknowledged
    but does not force the physical lower outlet open; value 2 does.
    """
    try:
        return int(value) == LOWER_OUTLET_FORCED
    except (TypeError, ValueError):
        return False


def _lower_outlet_command_value(enabled: bool) -> int:
    return LOWER_OUTLET_FORCED if enabled else LOWER_OUTLET_OFF


ROOMS = {
    "192.168.0.112": {
        "room": "客厅",
        "model_name": "KFR-72LW",
        "model_id": "110007e000019",
        "vertical_swing": ["full", "upper", "upper_middle", "middle", "lower_middle", "lower"],
        "horizontal_swing": [],
        "lower_outlet": True,
        "anti_direct": False,
        "turbo": True,
        "health": True,
        "auxiliary_heat_tri_state": True,
        "mode_constraints": "kfr72lw",
        "extra_status_keys": (
            ExtraProps.LOWER_OUTLET.value,
            ExtraProps.ASS_HEAT.value,
            ExtraProps.DEFROST.value,
            ExtraProps.AUTO_CLEAN.value,
            ExtraProps.TIMER_ON.value,
            ExtraProps.TIMER_OFF.value,
        ),
    },
    "192.168.0.114": {
        "room": "主卧",
        "model_name": "KFR-35GW",
        "model_id": "10014",
        "vertical_swing": ["full", "upper", "upper_middle", "middle", "lower_middle", "lower"],
        "horizontal_swing": ["full", "left", "left_center", "center", "right_center", "right"],
        "lower_outlet": False,
        "anti_direct": True,
        "turbo": True,
        "health": True,
    },
    "192.168.0.104": {
        "room": "次卧",
        "model_name": "KFR-35GW",
        "model_id": "10014",
        "vertical_swing": ["full", "upper", "upper_middle", "middle", "lower_middle", "lower"],
        "horizontal_swing": ["full", "left", "left_center", "center", "right_center", "right"],
        "lower_outlet": False,
        "anti_direct": True,
        "turbo": True,
        "health": True,
    },
}
ROOM_ORDER = {"客厅": 0, "主卧": 1, "次卧": 2}
SONY_TV_DEVICE_ID = "sony-living-tv"
MIJIA_PLUG_DEVICE_ID = "mijia-plug-3"
AUPU_DEVICE_ID = "aupu-q360a-pro"


class Command(BaseModel):
    power: bool | None = None
    mode: str | None = None
    target_temperature: float | None = Field(
        default=None,
        ge=16,
        le=30,
        multiple_of=0.5,
    )
    fan_speed: str | None = None
    vertical_swing: str | None = None
    horizontal_swing: str | None = None
    light: bool | None = None
    quiet: bool | None = None
    turbo: bool | None = None
    xfan: bool | None = None
    sleep: bool | None = None
    lower_outlet: bool | None = None
    anti_direct: bool | None = None
    health: bool | None = None
    auxiliary_heat: bool | None = None
    auxiliary_heat_mode: Literal["off", "on", "auto"] | None = None


class ScheduleCreate(BaseModel):
    device_id: str
    action: Literal["on", "off"]
    run_at: datetime
    label: str | None = Field(default=None, max_length=60)
    command: dict[str, Any] | None = None


class AupuTimedMode(BaseModel):
    mode: int = Field(strict=True, ge=1, le=6)


def _standby_command(action: str, command: dict[str, Any] | None) -> AupuCommand:
    # Legacy H5 supplied only "off". Never turn an empty or contradictory
    # schedule into a heating command, including after a restart.
    if action != "off" or (command and command != {"mode": 0}):
        raise ValueError("浴霸仅支持定时关机，请在浴霸面板选择具体模式开启")
    return AupuCommand(mode=0)


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def _enum_name(enum_type: type[IntEnum], value: Any) -> str | None:
    if value is None:
        return None
    try:
        return enum_type(value).name
    except (ValueError, TypeError):
        return str(value)


def _device_id(device: Device) -> str:
    info = device.device_info
    raw = getattr(info, "mac", None) or getattr(info, "name", None) or info.ip
    return str(raw).lower().replace(":", "").replace("-", "")


def _room(device: Device) -> dict[str, Any]:
    return ROOMS.get(getattr(device, "room_ip", device.device_info.ip), {})


def _serialize(device: Device) -> dict[str, Any]:
    info = device.device_info
    room = _room(device)
    target_temperature = device.target_temperature
    if (
        device.temperature_units == TemperatureUnits.C
        and target_temperature is not None
        and device.raw_properties.get(Props.TEMP_BIT.value) == 1
    ):
        target_temperature = float(target_temperature) + 0.5
    return {
        "id": _device_id(device),
        "ip": info.ip,
        "port": info.port,
        "mac": getattr(info, "mac", None),
        "name": getattr(info, "name", None),
        "brand": getattr(info, "brand", None),
        "model": getattr(info, "model", None),
        "model_name": room.get("model_name"),
        "model_id": room.get("model_id"),
        "firmware": getattr(device, "hid", None),
        "protocol_version": getattr(device, "version", None),
        "room": room.get("room", "格力空调"),
        "capabilities": {
            "vertical_swing": room.get("vertical_swing", list(VERTICAL_SWING_NAMES)),
            "horizontal_swing": room.get("horizontal_swing", list(HORIZONTAL_SWING_NAMES)),
            "lower_outlet": (
                room.get("lower_outlet", False)
                and device.raw_properties.get(ExtraProps.LOWER_OUTLET.value) is not None
            ),
            "anti_direct": bool(room.get("anti_direct") and
                                device.raw_properties.get(ExtraProps.ANTI_DIRECT.value) is not None),
            "turbo": room.get("turbo", False) and device.turbo is not None,
            "health": room.get("health", False) and device.anion is not None,
            "xfan": device.xfan is not None,
            "auxiliary_heat": bool(
                room.get("auxiliary_heat_tri_state")
                and device.raw_properties.get(ExtraProps.ASS_HEAT.value) in (0, 1, 2)
            ),
            "auxiliary_heat_tri_state": bool(
                room.get("auxiliary_heat_tri_state")
                and device.raw_properties.get(ExtraProps.ASS_HEAT.value) in (0, 1, 2)
            ),
            "mode_constraints": room.get("mode_constraints") == "kfr72lw",
            "defrost_status": device.raw_properties.get(ExtraProps.DEFROST.value) is not None,
            "auto_clean_status": device.raw_properties.get(ExtraProps.AUTO_CLEAN.value) is not None,
            "sleep": device.sleep is not None,
            "light": device.light is not None,
            "quiet": device.quiet is not None,
            "schedules": True,
        },
        "online": device.recently_online,
        "power": device.power,
        "mode": _enum_name(Mode, device.mode),
        "target_temperature": target_temperature,
        "current_temperature": device.current_temperature,
        "fan_speed": _enum_name(FanSpeed, device.fan_speed),
        "vertical_swing": _enum_name(VerticalSwing, device.vertical_swing),
        "horizontal_swing": _enum_name(HorizontalSwing, device.horizontal_swing),
        "light": device.light,
        "quiet": bool(device.quiet) if device.quiet is not None else None,
        "turbo": device.turbo,
        "health": device.anion,
        "auxiliary_heat": (
            int(device.raw_properties[ExtraProps.ASS_HEAT.value]) == 1
            if room.get("auxiliary_heat_tri_state")
            and device.raw_properties.get(ExtraProps.ASS_HEAT.value) in (0, 1, 2)
            else None
        ),
        "auxiliary_heat_mode": (
            ASS_HEAT_LABELS.get(int(device.raw_properties[ExtraProps.ASS_HEAT.value]))
            if room.get("auxiliary_heat_tri_state")
            and device.raw_properties.get(ExtraProps.ASS_HEAT.value) in (0, 1, 2)
            else None
        ),
        "steady_heat": device.steady_heat,
        "power_save": device.power_save,
        "defrost": (
            bool(device.raw_properties[ExtraProps.DEFROST.value])
            if device.raw_properties.get(ExtraProps.DEFROST.value) is not None
            else None
        ),
        "auto_clean": (
            bool(device.raw_properties[ExtraProps.AUTO_CLEAN.value])
            if device.raw_properties.get(ExtraProps.AUTO_CLEAN.value) is not None
            else None
        ),
        "timer_on": (
            int(device.raw_properties[ExtraProps.TIMER_ON.value])
            if device.raw_properties.get(ExtraProps.TIMER_ON.value) is not None
            else None
        ),
        "timer_off": (
            int(device.raw_properties[ExtraProps.TIMER_OFF.value])
            if device.raw_properties.get(ExtraProps.TIMER_OFF.value) is not None
            else None
        ),
        "anti_direct": (
            bool(device.raw_properties.get(ExtraProps.ANTI_DIRECT.value, 0))
            if room.get("anti_direct") and device.raw_properties.get(ExtraProps.ANTI_DIRECT.value) is not None
            else None
        ),
        "xfan": device.xfan,
        "sleep": device.sleep,
        "lower_outlet": (
            _lower_outlet_enabled(
                device.raw_properties.get(ExtraProps.LOWER_OUTLET.value)
            )
            if room.get("lower_outlet", False)
            and device.raw_properties.get(ExtraProps.LOWER_OUTLET.value) is not None
            else None
        ),
    }


def _sort_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        devices,
        key=lambda item: (
            ROOM_ORDER.get(item.get("room", ""), len(ROOM_ORDER)),
            item.get("ip", ""),
        ),
    )


def _extra_status(room: dict[str, Any]) -> str | tuple[str, ...]:
    if room.get("extra_status_keys"):
        return tuple(room["extra_status_keys"])
    return ExtraProps.LOWER_OUTLET.value if room.get("lower_outlet") else ExtraProps.ANTI_DIRECT.value


async def _update_device_state(device: ConfirmedDevice) -> None:
    await device.read_status(_extra_status(_room(device)))


def _validate_kfr72lw_mode_constraints(
    effective_mode: str | None,
    command: Command,
) -> None:
    """Enforce KFR-72LW official manual mode constraints."""
    mode = (effective_mode or "").strip().lower()
    if command.quiet is True and command.turbo is True:
        raise HTTPException(422, "静音与强劲属于同一风速循环，不能同时开启")
    wants_aux = command.auxiliary_heat_mode is not None or command.auxiliary_heat is not None
    if mode == "auto":
        if command.target_temperature is not None:
            raise HTTPException(422, "自动模式下不可调节设定温度")
        if command.sleep is True:
            raise HTTPException(422, "自动模式下不能开启睡眠模式")
        if command.quiet is True or command.turbo is True:
            raise HTTPException(422, "静音和强劲仅可在制冷或制热模式下开启")
        if wants_aux:
            raise HTTPException(422, "电辅热仅可在制热模式下设置")
    elif mode == "dry":
        if command.fan_speed is not None and command.fan_speed.lower() != "low":
            raise HTTPException(422, "除湿模式下强制低风速，不可调整为其他风速")
        if command.sleep is True:
            raise HTTPException(422, "除湿模式下不能开启睡眠模式")
        if command.quiet is True or command.turbo is True:
            raise HTTPException(422, "静音和强劲仅可在制冷或制热模式下开启")
        if wants_aux:
            raise HTTPException(422, "电辅热仅可在制热模式下设置")
    elif mode == "fan":
        if command.sleep is True:
            raise HTTPException(422, "送风模式下不能开启睡眠模式")
        if command.quiet is True or command.turbo is True:
            raise HTTPException(422, "静音和强劲仅可在制冷或制热模式下开启")
        if wants_aux:
            raise HTTPException(422, "电辅热仅可在制热模式下设置")
    elif mode == "cool":
        if wants_aux:
            raise HTTPException(422, "电辅热仅可在制热模式下设置")


def _desired_properties(
    room: dict[str, Any],
    command: Command,
    *,
    current_mode: str | None = None,
) -> dict[str, int]:
    """Validate the entire request before changing anything in the driver."""
    effective_mode = (command.mode or current_mode or "").strip().lower() or None
    if room.get("mode_constraints") == "kfr72lw":
        _validate_kfr72lw_mode_constraints(effective_mode, command)
    result: dict[str, int] = {}
    for key, prop, options in (
        ("mode", Props.MODE, MODE_NAMES), ("fan_speed", Props.FAN_SPEED, FAN_NAMES),
        ("vertical_swing", Props.SWING_VERT, VERTICAL_SWING_NAMES),
        ("horizontal_swing", Props.SWING_HORIZ, HORIZONTAL_SWING_NAMES),
    ):
        value = getattr(command, key)
        if value is not None:
            if key in room and value not in room[key]:
                raise HTTPException(422, f"当前空调不支持该设置：{key}")
            result[prop.value] = int(_lookup(options, value, key))
    if command.target_temperature is not None:
        temp = command.target_temperature
        result.update(SetTem=int(temp), TemRec=int(temp % 1 == 0.5), TemUn=int(TemperatureUnits.C))
    for field, prop in (
        ("power", Props.POWER), ("light", Props.LIGHT), ("quiet", Props.QUIET),
        ("turbo", Props.TURBO), ("xfan", Props.XFAN), ("sleep", Props.SLEEP),
        ("health", Props.ANION), ("anti_direct", ExtraProps.ANTI_DIRECT),
        ("lower_outlet", ExtraProps.LOWER_OUTLET),
    ):
        value = getattr(command, field)
        if value is None:
            continue
        if field in {"turbo", "health", "anti_direct", "lower_outlet"} and not room.get(field):
            raise HTTPException(422, f"当前空调不支持该设置：{field}")
        if field == "lower_outlet":
            result[prop.value] = _lower_outlet_command_value(value)
        else:
            result[prop.value] = 2 if field == "quiet" and value else int(value)
        if field == "sleep":
            result[Props.SLEEP_MODE.value] = int(value)
    if room.get("mode_constraints") == "kfr72lw":
        # Quiet and Turbo share the fan-speed cycle; clear the opposite bit on activation
        if command.quiet is True and command.turbo is None:
            result[Props.TURBO.value] = 0
        elif command.turbo is True and command.quiet is None:
            result[Props.QUIET.value] = 0
    if command.auxiliary_heat_mode is not None or command.auxiliary_heat is not None:
        if not room.get("auxiliary_heat_tri_state"):
            # StHt is 8-degree frost protection, not the electric auxiliary heater.
            raise HTTPException(422, "此机型的独立电辅热指令尚未确认")
        if command.auxiliary_heat_mode is not None:
            result[ExtraProps.ASS_HEAT.value] = ASS_HEAT_MODES[command.auxiliary_heat_mode]
        else:
            result[ExtraProps.ASS_HEAT.value] = 1 if command.auxiliary_heat else 0
    if command.vertical_swing is not None and room.get("anti_direct") and command.anti_direct is None:
        result[ExtraProps.ANTI_DIRECT.value] = 0
    if not result:
        raise HTTPException(422, "未提供空调操作")
    return result


class Registry:
    def __init__(self) -> None:
        target_ips = os.getenv("GREE_TARGET_IPS", "")
        self.target_ips = {item.strip() for item in target_ips.split(",") if item.strip()}
        self.discovery_seconds = int(os.getenv("GREE_DISCOVERY_SECONDS", "5"))
        self.devices: dict[str, ConfirmedDevice] = {}
        self.bound = {mac: ip for ip, mac in identities().items() if ip in (self.target_ips or ROOMS)}
        self.lock = asyncio.Lock()
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._offline: dict[str, str] = {}
        self._next_discovery = 0.0
        self._refresh_task = None

    def _lock(self, key: str) -> asyncio.Lock:
        return self._device_locks.setdefault(key, asyncio.Lock())

    def missing_target_ips(self) -> set[str]:
        present = {self.bound.get(key, device.device_info.ip)
                   for key, device in self.devices.items() if key not in self._offline}
        return (self.target_ips or set(self.bound.values())) - present

    def cached(self) -> list[dict[str, Any]]:
        return _sort_devices([self._snapshot(key, device) for key, device in self.devices.items()])

    def _snapshot(self, key: str, device: Device) -> dict[str, Any]:
        state = _serialize(device)
        if key in self._offline:
            state.update(online=False, error=self._offline[key])
        return state

    def _accept(self, info) -> bool:
        mac = compact_mac(info.mac)
        if not mac or info.port != 7000:
            return False
        if mac in self.bound:
            return IPv4Address(info.ip) in IPv4Network(f"{self.bound[mac]}/24", strict=False)
        # Never assign a pinned room to an unknown MAC. Installations without
        # identity configuration retain the previous explicitly directed mode.
        if self.bound:
            return False
        return not self.target_ips or info.ip in self.target_ips

    async def _attach(self, info) -> None:
        key = compact_mac(info.mac)
        async with self._lock(key):
            previous = self.devices.get(key)
            if previous and key not in self._offline and previous.device_info.ip == info.ip:
                return
            device = ConfirmedDevice(info, timeout=2, bind_timeout=2)
            device.room_ip = self.bound.get(key, info.ip)
            try:
                await device.bind()
                await _update_device_state(device)
            except Exception:
                self._offline[key] = "未能确认空调身份或读取状态"
                return
            finally:
                if not device.recently_online and device._transport:
                    device.close()
            if previous and previous._transport:
                previous.close()
            self.devices[key] = device
            self._offline.pop(key, None)

    async def discover(self, *, recovery: bool = False) -> list[dict[str, Any]]:
        async with self.lock:
            if recovery and time.monotonic() < self._next_discovery:
                return self.cached()
            self._next_discovery = time.monotonic() + 20
            discovery = Discovery()
            targets = {IPv4Address(ip) for ip in self.target_ips - set(self.bound.values())}
            for mac, ip in self.bound.items():
                targets.update(IPv4Address(x) for x in candidate_ips(mac, ip))
                network = IPv4Network(f"{ip}/24", strict=False)
                if network.is_private and not network.is_loopback:
                    targets.add(network.broadcast_address)
            try:
                # Initialize one UDP transport before the driver fans out.
                addresses = sorted(targets)
                if len(addresses) > 1:
                    await discovery.search_on_interface(addresses.pop(0))
                infos = await discovery.scan(
                    wait_for=min(2, max(1, self.discovery_seconds)),
                    bcast_ifaces=addresses or None,
                )
            finally:
                if discovery._transport:
                    discovery.close()
            await asyncio.gather(*(self._attach(info) for info in infos if self._accept(info)))
            return self.cached()

    async def _refresh_one(self, key: str) -> dict[str, Any]:
        async with self._lock(key):
            device = self.devices[key]
            try:
                await asyncio.wait_for(_update_device_state(device), timeout=3)
            except Exception as exc:
                self._offline[key] = str(exc) or "状态读取超时"
            else:
                self._offline.pop(key, None)
            return self._snapshot(key, device)

    async def refresh(self, device_id: str | None = None) -> list[dict[str, Any]]:
        if device_id is not None:
            if device_id not in self.devices:
                raise KeyError(device_id)
            return [await self._refresh_one(device_id)]
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.gather(*(self._refresh_one(key) for key in self.devices))
        return _sort_devices(await asyncio.shield(self._refresh_task))

    async def command(self, device_id: str, command: Command) -> dict[str, Any]:
        pinned = device_id in self.bound
        if not pinned and device_id not in self.devices:
            raise KeyError(device_id)
        # Discovery also takes per-device locks. Only retry the preflight,
        # outside the lock, before any control datagram could have been sent.
        for attempt in range(2):
            if attempt:
                await self.discover()
            async with self._lock(device_id):
                device = self.devices.get(device_id)
                if device is None:
                    continue
                room = _room(device)
                _desired_properties(room, command)
                try:
                    await _update_device_state(device)
                except (OSError, TimeoutError) as exc:
                    self._offline[device_id] = "空调暂时离线，未发送操作"
                    if pinned and not attempt:
                        continue
                    raise HTTPException(504, self._offline[device_id]) from exc
                self._offline.pop(device_id, None)
                desired = _desired_properties(
                    room,
                    command,
                    current_mode=_enum_name(Mode, device.mode),
                )
                anti = ExtraProps.ANTI_DIRECT.value
                if anti in desired and device.raw_properties.get(anti) is None:
                    if command.anti_direct is not None:
                        raise HTTPException(422, "当前设备未上报防直吹状态")
                    desired.pop(anti)
                try:
                    await device.set_verified(desired, _extra_status(room))
                except ValueError as exc:
                    raise HTTPException(502, "设备回读不一致，请确认空调实际状态") from exc
                except Exception as exc:
                    self._offline[device_id] = "空调未确认响应，请刷新后检查实际状态"
                    raise HTTPException(504, self._offline[device_id]) from exc
                return self._snapshot(device_id, device)
        raise HTTPException(504, "未发现已绑定的空调，未发送操作")

    def close(self) -> None:
        for device in self.devices.values():
            if device._transport:
                device.close()


def _lookup(values: dict[str, IntEnum], value: str, field: str) -> IntEnum:
    try:
        return values[value.lower()]
    except KeyError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"invalid {field}; allowed: {', '.join(values)}",
        ) from exc


registry = Registry()
# Serialize mode changes, the associated timer changes, and due standby jobs.
# AupuController.lock alone covers just the individual device request.
aupu_mode_lock = asyncio.Lock()


class ScheduleStore:
    START_GRACE = timedelta(minutes=2)
    _save_pending = False
    _directory_pending = False

    def __init__(self) -> None:
        data_dir = Path(
            os.getenv(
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
                item["id"]: item for item in raw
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
        # Recompute after every awaited command: tasks may have been cancelled
        # or a newer action may have become due while a device was busy.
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

            # Expired starts cannot displace protective shutdowns. For the
            # same instant, off wins regardless of the order of creation.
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
        # Dispatch shutdowns first. Do not supersede tasks for other devices
        # yet: a later start may be cancelled or expire while we await this one.
        _, chosen = min(latest, key=lambda pair: (pair[1]["action"] == "on", pair[0]))
        for _, other in groups[chosen["device_id"]]:
            if other is not chosen:
                other.update(status="skipped", error="已由同一设备的到期任务取代")
                self._save_pending = True
        return chosen

    async def _dispatch(self, item: dict[str, Any]) -> None:
        target = item["device_id"]
        start = item["action"] == "on"
        item.update(status="executing", claimed_at=datetime.now(timezone.utc).isoformat())
        try:
            # An uncertain start is never replayed on restart. If storage is
            # unavailable we still attempt idempotent power-off/standby.
            if not self._checkpoint() and start:
                raise OSError("无法保存执行记录，未发送开机指令")
            if target == AUPU_DEVICE_ID:
                await aupu.command(_standby_command(item["action"], item.get("command")))
                self.cancel_aupu_timers()
            elif target == SONY_TV_DEVICE_ID:
                await sony_tv.set_power_verified(start)
            elif target == MIJIA_PLUG_DEVICE_ID:
                await plug.command(PlugCommand(on=start))
            else:
                await registry.command(target, Command(power=start))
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

    async def run(self) -> None:
        while True:
            try:
                if self._save_pending or self._directory_pending:
                    self._checkpoint()
                while (item := self._next_due(datetime.now(timezone.utc))) is not None:
                    if item["device_id"] == AUPU_DEVICE_ID:
                        async with aupu_mode_lock:
                            # Changing modes while this task waits cancels it.
                            if self.items.get(item["id"]) is item and item["status"] == "pending":
                                await self._dispatch(item)
                    else:
                        await self._dispatch(item)
                if self._save_pending:
                    self._checkpoint()
            except Exception:
                # Avoid silently killing the only scheduler on malformed data
                # or an unexpected adapter failure. Cancellation still propagates.
                scheduler_logger.exception("定时任务轮询异常，将在下一轮恢复")
            await asyncio.sleep(10)


schedules = ScheduleStore()

SESSION_COOKIE = "gree_home_session"
SESSION_MAX_AGE = 30 * 24 * 60 * 60
LOGIN_WINDOW = 15 * 60
LOGIN_MAX_FAILURES = 8
login_failures: dict[str, list[float]] = {}


def _api_token() -> str:
    value = os.getenv("GREE_API_TOKEN")
    if not value:
        raise HTTPException(status_code=503, detail="GREE_API_TOKEN is not configured")
    return value


def _login_password() -> str:
    return os.getenv("GREE_WEB_PASSWORD") or _api_token()


def _session_secret() -> str:
    return os.getenv("GREE_SESSION_SECRET") or _api_token()


def _session_value(expires_at: int) -> str:
    payload = f"v1:{expires_at}"
    signature = hmac.new(
        _session_secret().encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}:{signature}"


def _valid_session(value: str | None) -> bool:
    if not value:
        return False
    try:
        version, expires_text, supplied_signature = value.split(":", 2)
        expires_at = int(expires_text)
    except (TypeError, ValueError):
        return False
    if version != "v1" or expires_at < int(time.time()):
        return False
    expected_signature = _session_value(expires_at).rsplit(":", 1)[1]
    return hmac.compare_digest(supplied_signature, expected_signature)


def _is_trusted_proxy(request: Request) -> bool:
    direct = request.client.host if request.client else ""
    extra = {x.strip() for x in os.getenv("GREE_TRUSTED_PROXIES", "").split(",") if x.strip()}
    return direct in {"127.0.0.1", "::1"} | extra


def _secure_cookie(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    if _is_trusted_proxy(request):
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
        return forwarded_proto == "https"
    return False


def _origin_tuple(raw: str) -> tuple[str, str, int] | None:
    parts = urlsplit(raw.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    try:
        port = parts.port if parts.port is not None else (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return (scheme, parts.hostname.lower(), port)


def _has_valid_api_token_header(request: Request) -> bool:
    try:
        expected = _api_token()
    except HTTPException:
        return False
    supplied = request.headers.get("x-api-token")
    auth = request.headers.get("authorization")
    if auth and auth.lower().startswith("bearer "):
        supplied = auth[7:]
    return bool(supplied and _same_secret(supplied, expected))


def _client_address(request: Request) -> str:
    direct = request.client.host if request.client else "unknown"
    if direct in {"127.0.0.1", "::1"}:
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if forwarded:
            return forwarded
    return direct


def _same_secret(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))




def require_same_origin(request: Request) -> None:
    """Strict (scheme, host, port) origin & Sec-Fetch-Site CSRF guard.

    - Non-browser clients authenticated via explicit API token header bypass origin checks.
    - Cookie-authenticated browser writes must pass both Sec-Fetch-Site and exact Origin match.
    - Only trusts X-Forwarded-Proto when the direct peer is a trusted loopback/configured proxy.
    """
    if _has_valid_api_token_header(request):
        return
    site = request.headers.get("sec-fetch-site")
    if site is not None and site.strip().lower() not in {"same-origin", "none"}:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    origin = request.headers.get("origin")
    if origin is None:
        return
    parsed_origin = _origin_tuple(origin)
    if parsed_origin is None:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    scheme = "https" if _secure_cookie(request) else "http"
    trusted: set[tuple[str, str, int]] = set()
    req_origin = _origin_tuple(f"{scheme}://{request.url.netloc}")
    if req_origin:
        trusted.add(req_origin)
    public_url = os.getenv("GREE_PUBLIC_URL", "").strip()
    if public_url:
        pub = _origin_tuple(public_url)
        if pub and pub[0] == "https":
            trusted.add(pub)
    for extra in os.getenv("GREE_TRUSTED_ORIGINS", "").split(","):
        if extra.strip():
            ex = _origin_tuple(extra)
            if ex:
                trusted.add(ex)
    if parsed_origin not in trusted:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")


def require_token(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None),
    gree_home_session: str | None = Cookie(default=None),
) -> None:
    expected = _api_token()
    supplied = x_api_token
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    if supplied and _same_secret(supplied, expected):
        return
    if _valid_session(gree_home_session):
        return
    raise HTTPException(status_code=401, detail="authentication required")


scene_manager = SceneManager()
alert_monitor = AlertMonitor()
from app.timers import timer_center


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await registry.discover()
    except Exception:
        # Service remains healthy so discovery can be retried explicitly.
        pass
    schedule_task = asyncio.create_task(schedules.run())
    discovery_task = asyncio.create_task(maintain_discovery())
    xiaomi_scale_task = asyncio.create_task(xiaomi_scale.run_collector())
    alert_task = asyncio.create_task(alert_monitor.run_monitor(sys.modules[__name__]))
    wh_sched_task = asyncio.create_task(zero_cold_schedules.run_loop(water_heater))
    purifier_sched_task = asyncio.create_task(purifier_schedules.run_loop(purifier))
    oven_sched_task = asyncio.create_task(oven_schedules.run_loop(steam_oven))
    auto_engine_task = asyncio.create_task(automation_engine.run_loop(sys.modules[__name__]))
    timer_v2_task = asyncio.create_task(timer_center.run_loop(sys.modules[__name__]))
    await ezviz.start()
    try:
        yield
    finally:
        water_heater.cancel_auto_off()
        await ezviz.stop()
        schedule_task.cancel()
        discovery_task.cancel()
        xiaomi_scale_task.cancel()
        alert_task.cancel()
        wh_sched_task.cancel()
        purifier_sched_task.cancel()
        oven_sched_task.cancel()
        auto_engine_task.cancel()
        timer_v2_task.cancel()
        await asyncio.gather(
            schedule_task, discovery_task, xiaomi_scale_task, alert_task, wh_sched_task, purifier_sched_task, oven_sched_task, auto_engine_task, timer_v2_task,
            return_exceptions=True,
        )
        registry.close()


async def maintain_discovery() -> None:
    while True:
        await asyncio.sleep(10)
        try:
            # A timer may be the first user after a DHCP change. Check only
            # stale devices; normal foreground refreshes satisfy this check.
            stale = [key for key, device in registry.devices.items()
                     if not device.recently_online and key not in registry._offline]
            if stale:
                await asyncio.gather(*(registry.refresh(key) for key in stale))
            if registry.missing_target_ips():
                await registry.discover(recovery=True)
        except Exception:
            # A later cycle or an authenticated page refresh will retry.
            pass


app = FastAPI(
    title="Gree AC LAN Bridge",
    version="1.0.0",
    description="Local-only HTTP bridge for Gree Wi-Fi air conditioners.",
    lifespan=lifespan,
)
STATIC_DIR = Path(__file__).with_name("static")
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

for _router_module in (
    _web_auth_router,
    _ac_schedules_router,
    _tv_router,
    _appliances_router,
    _media_health_router,
    _aligenie_router,
    _scenes_alerts_router,
    _automations_router,
    _timers_router,
):
    app.include_router(_router_module.router)

# Backward-compatible re-exports for unit tests and direct callers
create_schedule = _ac_schedules_router.create_schedule
delete_schedule = _ac_schedules_router.delete_schedule
list_schedules = _ac_schedules_router.list_schedules
_change_aupu = _appliances_router._change_aupu
aupu_command = _appliances_router.aupu_command
aupu_timed_mode = _appliances_router.aupu_timed_mode
_run_personal_command = _aligenie_router._run_personal_command
