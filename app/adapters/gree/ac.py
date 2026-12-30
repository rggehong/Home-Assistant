"""Gree Wi-Fi air-conditioner LAN protocol adapter and device registry.

Extracted from ``app/main.py`` during Phase P3 so that Gree-specific protocol
constants, room profiles, discovery/binding logic, and command validation live
in an isolated vendor adapter package rather than the platform entrypoint.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from enum import Enum, IntEnum
from ipaddress import IPv4Address, IPv4Network
from typing import Any, Literal

from fastapi import HTTPException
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
from pydantic import BaseModel, Field

from app.domain.adapter import BaseDeviceAdapter
from app.domain.models import (
    ActionCommand,
    ActionResult,
    DeviceStateSnapshot,
    StateSource,
    UnifiedDevice,
    matches_readback,
)
from app.gree_feedback import ConfirmedDevice
from app.lan_addresses import candidate_ips, compact_mac, identities


def _hook(name: str, default: Any) -> Any:
    """Honor legacy test monkeypatches applied on ``app.main`` without importing it."""
    main_mod = sys.modules.get("app.main")
    if main_mod is not None:
        override = getattr(main_mod, name, None)
        if override is not None and override is not default:
            return override
    return default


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
            "anti_direct": bool(
                room.get("anti_direct")
                and device.raw_properties.get(ExtraProps.ANTI_DIRECT.value) is not None
            ),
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
            if room.get("anti_direct")
            and device.raw_properties.get(ExtraProps.ANTI_DIRECT.value) is not None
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


def _lookup(values: dict[str, IntEnum], value: str, field: str) -> IntEnum:
    try:
        return values[value.lower()]
    except KeyError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"invalid {field}; allowed: {', '.join(values)}",
        ) from exc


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
        ("mode", Props.MODE, MODE_NAMES),
        ("fan_speed", Props.FAN_SPEED, FAN_NAMES),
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
        ("power", Props.POWER),
        ("light", Props.LIGHT),
        ("quiet", Props.QUIET),
        ("turbo", Props.TURBO),
        ("xfan", Props.XFAN),
        ("sleep", Props.SLEEP),
        ("health", Props.ANION),
        ("anti_direct", ExtraProps.ANTI_DIRECT),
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
        target_ips = os.getenv("SMARTHOME_GREE_TARGET_IPS") or os.getenv("GREE_TARGET_IPS", "")
        self.target_ips = {item.strip() for item in target_ips.split(",") if item.strip()}
        disc_raw = os.getenv("SMARTHOME_GREE_DISCOVERY_SECONDS") or os.getenv("GREE_DISCOVERY_SECONDS", "5")
        self.discovery_seconds = int(disc_raw)
        self.devices: dict[str, ConfirmedDevice] = {}
        identities_fn = _hook("identities", identities)
        self.bound = {mac: ip for ip, mac in identities_fn().items() if ip in (self.target_ips or ROOMS)}
        self.lock = asyncio.Lock()
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._offline: dict[str, str] = {}
        self._next_discovery = 0.0
        self._refresh_task = None

    def _lock(self, key: str) -> asyncio.Lock:
        return self._device_locks.setdefault(key, asyncio.Lock())

    def missing_target_ips(self) -> set[str]:
        present = {
            self.bound.get(key, device.device_info.ip)
            for key, device in self.devices.items()
            if key not in self._offline
        }
        return (self.target_ips or set(self.bound.values())) - present

    def cached(self) -> list[dict[str, Any]]:
        sort_fn = _hook("_sort_devices", _sort_devices)
        return sort_fn([self._snapshot(key, device) for key, device in self.devices.items()])

    def _snapshot(self, key: str, device: Device) -> dict[str, Any]:
        serialize_fn = _hook("_serialize", _serialize)
        state = serialize_fn(device)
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
            update_fn = _hook("_update_device_state", _update_device_state)
            try:
                await device.bind()
                await update_fn(device)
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
            update_fn = _hook("_update_device_state", _update_device_state)
            try:
                await asyncio.wait_for(update_fn(device), timeout=3)
            except Exception as exc:
                self._offline[key] = str(exc) or "状态读取超时"
            else:
                self._offline.pop(key, None)
            state = self._snapshot(key, device)
            from app.telemetry import observe
            observe(f"ac:{key}", state)
            return state

    async def refresh(self, device_id: str | None = None) -> list[dict[str, Any]]:
        if device_id is not None:
            if device_id not in self.devices:
                raise KeyError(device_id)
            return [await self._refresh_one(device_id)]
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.gather(*(self._refresh_one(key) for key in self.devices))
        sort_fn = _hook("_sort_devices", _sort_devices)
        return sort_fn(await asyncio.shield(self._refresh_task))

    async def command(self, device_id: str, command: Command) -> dict[str, Any]:
        pinned = device_id in self.bound
        if not pinned and device_id not in self.devices:
            raise KeyError(device_id)
        update_fn = _hook("_update_device_state", _update_device_state)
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
                    await update_fn(device)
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
                result = self._snapshot(device_id, device)
                from app.realtime import observe
                observe("ac:" + device_id, result)
                return result
        raise HTTPException(504, "未发现已绑定的空调，未发送操作")

    def close(self) -> None:
        for device in self.devices.values():
            if device._transport:
                device.close()


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


class GreeACAdapter(BaseDeviceAdapter):
    """Domain-layer adapter wrapping ``Registry`` into ``BaseDeviceAdapter``."""

    adapter_id = "gree"
    brand = "gree"
    protocol = "gree_lan_udp"

    def __init__(self, reg: Registry) -> None:
        self.registry = reg

    async def list_devices(self) -> list[UnifiedDevice]:
        devices: list[UnifiedDevice] = []
        for snap in self.registry.cached():
            dev_id = str(snap.get("id") or "")
            if not dev_id:
                continue
            room = str(snap.get("room") or "格力空调")
            devices.append(
                UnifiedDevice(
                    device_id=dev_id,
                    name=f"{room}空调" if not room.endswith("空调") else room,
                    device_type="ac",
                    brand=self.brand,
                    model=str(snap.get("model_name") or snap.get("model") or ""),
                    room=room,
                    vendor_device_id=str(snap.get("mac") or dev_id),
                    protocol=self.protocol,
                    capabilities=dict(snap.get("capabilities") or {}),
                    state=DeviceStateSnapshot(
                        online=bool(snap.get("online", False)),
                        cached=snap,
                        source=StateSource.CACHED,
                        error=snap.get("error"),
                    ),
                )
            )
        return devices

    @staticmethod
    def _raw_id(device_id: str) -> str:
        return device_id.split(":", 1)[1] if ":" in device_id else device_id

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        ac_id = self._raw_id(device_id)
        if force and ac_id in self.registry.devices:
            items = await self.registry.refresh(ac_id)
            snap = items[0] if items else {}
            return DeviceStateSnapshot(
                online=bool(snap.get("online", False)),
                reported=snap,
                source=StateSource.REPORTED if snap else StateSource.UNKNOWN,
                error=snap.get("error"),
            )
        snap = next((d for d in self.registry.cached() if d.get("id") == ac_id), {})
        return DeviceStateSnapshot(
            online=bool(snap.get("online", False)) if snap else None,
            cached=snap,
            source=StateSource.CACHED if snap else StateSource.UNKNOWN,
            error=snap.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        if not snapshot.reported and not snapshot.cached:
            return {"online": False}
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": raw.get("online") is not False,
            "power": bool(raw.get("power")),
            "mode": _norm(raw.get("mode")),
            "target_temperature": raw.get("target_temperature"),
            "current_temperature": raw.get("current_temperature"),
            "fan_speed": _norm(raw.get("fan_speed")),
            "vertical_swing": _norm(raw.get("vertical_swing")),
            "horizontal_swing": _norm(raw.get("horizontal_swing")),
            "sleep": raw.get("sleep"),
            "light": raw.get("light"),
            "quiet": raw.get("quiet"),
            "lower_outlet": raw.get("lower_outlet"),
            "anti_direct": raw.get("anti_direct"),
            "turbo": raw.get("turbo"),
            "xfan": raw.get("xfan"),
            "health": raw.get("health"),
            "auxiliary_heat_mode": raw.get("auxiliary_heat_mode"),
            "steady_heat": raw.get("steady_heat"),
            "defrost": raw.get("defrost"),
            "auto_clean": raw.get("auto_clean"),
            "mode_constraints": bool((raw.get("capabilities") or {}).get("mode_constraints")),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        ac_id = self._raw_id(command.device_id)
        action_type = _norm(command.action_type)
        prop = _norm(command.property)
        value = command.value
        # A rule's free-form params must never override an approved action.
        if action_type in ("device_on", "device_off"):
            params = {"power": action_type == "device_on"}
        elif prop == "mode" or (not prop and action_type == "device_set_mode"):
            params = {"power": True, "mode": _norm(value)}
        elif prop in ("fan_speed", "vertical_swing", "horizontal_swing", "auxiliary_heat_mode"):
            params = {prop: _norm(value)}
        elif prop == "target_temperature":
            params = {prop: value}
        elif prop in ("power", "sleep", "light", "quiet", "lower_outlet", "anti_direct", "turbo", "xfan", "health"):
            params = {prop: value}
        elif command.source not in ("automation", "timer") and command.params:
            params = dict(command.params)
        else:
            return ActionResult(False, False, command.device_id, code="UNSUPPORTED_PROPERTY", error=f"空调不支持属性 {prop}")

        try:
            cmd = Command(**params)
            expected = cmd.model_dump(exclude_none=True)
            if not expected:
                return ActionResult(False, False, command.device_id, code="EMPTY_COMMAND", error="空调控制参数为空")
            current = next((d for d in self.registry.cached() if d.get("id") == ac_id), {})
            if (current.get("capabilities") or {}).get("mode_constraints"):
                _validate_kfr72lw_mode_constraints(cmd.mode or current.get("mode"), cmd)
            state = await self.registry.command(ac_id, cmd)
            confirmed = isinstance(state, dict) and all(matches_readback(state.get(k), v) for k, v in expected.items())
            return ActionResult(
                ok=confirmed, confirmed=confirmed, device_id=command.device_id,
                code="OK" if confirmed else "UNCONFIRMED",
                error="" if confirmed else "空调回读与目标不一致",
                state=state if isinstance(state, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except HTTPException as exc:
            return ActionResult(
                ok=False,
                confirmed=False,
                device_id=command.device_id,
                code=f"HTTP_{exc.status_code}",
                error=str(exc.detail),
                offline=exc.status_code == 504,
                retryable=exc.status_code in (502, 504),
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return ActionResult(
                ok=False,
                confirmed=False,
                device_id=command.device_id,
                code=type(exc).__name__,
                error=str(exc) or type(exc).__name__,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

    async def health(self) -> dict[str, Any]:
        cached = self.registry.cached()
        online = sum(1 for item in cached if item.get("online"))
        return {
            "adapter": self.brand,
            "protocol": self.protocol,
            "total": len(cached),
            "online": online,
            "offline": len(cached) - online,
            "missing_target_ips": sorted(self.registry.missing_target_ips()),
        }


registry = Registry()
