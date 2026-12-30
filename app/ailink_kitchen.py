"""A.O. Smith AI-LiNK kitchen appliances: Range Hood (CXW-350-Q2CAi/Wi) and Steam Oven (KZQ45-M1Wi)."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, model_validator

from app import purifier_data as readings, realtime
from app.purifier import AuthorizationExpired, PurifierError, purifier

HOOD_CATEGORY = "18"
HOOD_MODEL = "CXW-350-Q2CAi/Wi"
OVEN_CATEGORY = "39"
OVEN_MODEL = "KZQ45-M1Wi"

HOOD_WIND_LABELS: dict[int, str] = {
    0: "关闭",
    1: "低速",
    2: "中速",
    3: "高速",
    4: "爆炒",
}

OVEN_WORK_MODELS: list[str] = [
    "",
    "风焙烤",
    "热风烤",
    "烧烤",
    "纯蒸",
    "强力蒸",
    "再加热",
    "发酵",
    "解冻",
    "除垢",
    "冲洗",
    "烘干",
    "除菌",
    "标准烤",
    "加湿烤",
    "空气炸",
    "快速蒸",
    "保温",
    "营养炖",
    "烤果干",
]

# M1-verified quick cooking modes: id -> (label, default_temp, min_temp, max_temp, default_minutes)
OVEN_MODES: dict[int, dict[str, Any]] = {
    4: {"id": 4, "name": "纯蒸", "default_temp": 100, "min_temp": 35, "max_temp": 100, "default_min": 20},
    5: {"id": 5, "name": "强力蒸", "default_temp": 110, "min_temp": 110, "max_temp": 110, "default_min": 15},
    1: {"id": 1, "name": "风焙烤", "default_temp": 180, "min_temp": 100, "max_temp": 230, "default_min": 25},
    2: {"id": 2, "name": "热风烤", "default_temp": 180, "min_temp": 40, "max_temp": 230, "default_min": 25},
    3: {"id": 3, "name": "烧烤", "default_temp": 170, "min_temp": 170, "max_temp": 170, "default_min": 15},
    14: {"id": 14, "name": "加湿烤", "default_temp": 180, "min_temp": 40, "max_temp": 230, "default_min": 25},
    8: {"id": 8, "name": "解冻", "default_temp": 45, "min_temp": 45, "max_temp": 45, "default_min": 20},
    7: {"id": 7, "name": "发酵", "default_temp": 35, "min_temp": 28, "max_temp": 45, "default_min": 40},
    6: {"id": 6, "name": "再加热", "default_temp": 120, "min_temp": 120, "max_temp": 120, "default_min": 10},
}

OVEN_STATUS_LABELS: dict[int, str] = {
    0: "待机",
    1: "工作中",
    2: "已暂停",
}


class KitchenApplianceError(RuntimeError):
    """Raised when an AI-LiNK kitchen appliance read/write fails or is blocked."""


class RangeHoodCommand(BaseModel):
    power: StrictBool | None = None
    wind_speed: StrictInt | None = Field(default=None, ge=0, le=4)
    light: StrictBool | None = None
    delay_minutes: StrictInt | None = Field(default=None, ge=0, le=3)
    linkage: StrictBool | None = None
    cleaning_lock: StrictBool | None = None

    @model_validator(mode="after")
    def require_single_action(self) -> "RangeHoodCommand":
        fields = [
            k for k in ("power", "wind_speed", "light", "delay_minutes", "linkage", "cleaning_lock")
            if getattr(self, k) is not None
        ]
        if len(fields) != 1:
            raise ValueError("每次油烟机操作只能设置一个控制项")
        return self


class SteamOvenCommand(BaseModel):
    action: Literal["power_on", "power_off", "light_on", "light_off", "start", "pause", "resume", "stop"]
    work_model: StrictInt | None = Field(default=None, ge=1, le=19)
    temperature: StrictInt | None = Field(default=None, ge=28, le=230)
    minutes: StrictInt | None = Field(default=None, ge=1, le=180)
    humidify: StrictBool = False

    @model_validator(mode="after")
    def validate_start_params(self) -> "SteamOvenCommand":
        if self.action == "start":
            if self.work_model not in OVEN_MODES:
                raise ValueError("请选择受支持的蒸烤箱烹饪模式")
            spec = OVEN_MODES[self.work_model]
            temp = spec["default_temp"] if self.temperature is None else self.temperature
            if not (spec["min_temp"] <= temp <= spec["max_temp"]):
                raise ValueError(f"{spec['name']}温度范围应为 {spec['min_temp']}–{spec['max_temp']}℃")
            self.temperature = temp
            if self.minutes is None:
                self.minutes = spec["default_min"]
        return self


def _parse_status_info(detail: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Extract (profile, outputData, faults) from AI-LiNK statusInfo JSON."""
    raw = detail.get("statusInfo")
    if not raw and isinstance(detail.get("appDeviceStatusInfoEntity"), dict):
        raw = detail["appDeviceStatusInfoEntity"].get("statusInfo")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
    elif isinstance(raw, dict):
        parsed = raw
    else:
        parsed = {}

    profile = parsed.get("profile") if isinstance(parsed.get("profile"), dict) else {}
    output: dict[str, Any] = {}
    faults: list[dict[str, Any]] = []
    for ev in parsed.get("events") or []:
        if not isinstance(ev, dict):
            continue
        ident = str(ev.get("identifier") or "")
        od = ev.get("outputData")
        if ident == "post" and isinstance(od, dict):
            output.update(od)
        elif ident in ("faultReportEvent", "warnReportEvent") and isinstance(od, list):
            for item in od:
                if isinstance(item, dict) and str(item.get("errorCode") or "0") not in ("0", ""):
                    faults.append(item)
    return profile, output, faults


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


async def _find_ailink_device(config: dict[str, Any], category: str, model_hint: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Find device entry in homepage and fetch its current detail."""
    ids = {"userId": config["user_id"], "familyId": config["family_id"]}
    info = await purifier._read_cloud("/appDevice/getHomepageV2", config, {"homePageVersion": "3", **ids})
    candidates: list[dict[str, Any]] = []
    for item in info.get("devInfoItemInfoList") or []:
        if isinstance(item, dict):
            candidates.append(item)
    for room in info.get("roomInfoItemInfoList") or []:
        if isinstance(room, dict):
            for item in room.get("devInfoItemInfoList") or []:
                if isinstance(item, dict):
                    candidates.append(item)

    entry = None
    for item in candidates:
        cat = str(item.get("deviceCategory") or item.get("productMajorClassCode") or "")
        st_str = str(item.get("statusInfo") or "")
        if cat == category or model_hint in st_str:
            entry = item
            break
    if not entry:
        return None, None
    device_id = readings.text(entry.get("deviceId"))
    if not device_id:
        return entry, None
    detail = await purifier._read_cloud("/appDevice/getDeviceCurrInfo", config, {"deviceId": device_id, **ids})
    return entry, detail


async def _invoke_ailink(config: dict[str, Any], device_id: str, profile: dict[str, Any], identifier: str, input_data: dict[str, Any]) -> None:
    """Send a single verified AI-LiNK invokeMethod command (exact official 3-field profile)."""
    clean_profile = {
        "deviceId": readings.text(profile.get("deviceId") or device_id),
        "productType": readings.text(profile.get("productType")),
        "deviceType": readings.text(profile.get("deviceType")),
    }
    payload = {
        "userId": config["user_id"],
        "familyId": config["family_id"],
        "appSource": 2,
        "commandSource": 1,
        "invokeTime": datetime.now(readings.CHINA).strftime("%Y-%m-%d %H:%M:%S"),
        "payLoad": json.dumps({
            "profile": clean_profile,
            "service": {"identifier": identifier, "inputData": input_data},
        }, ensure_ascii=False, separators=(",", ":")),
    }
    response, new_token = await purifier._request("/device/invokeMethod", payload, config)
    if str(response.get("status")) != "200" or not purifier._is_success(response):
        msg = purifier._response_message(response) or "AI-LiNK 拒绝了本次指令"
        raise KitchenApplianceError(msg)
    if new_token and new_token != config.get("token"):
        config["token"] = new_token
        purifier._save_config(config)


def _observe_readback(device: str, fresh: dict, snapshot: dict, started: float) -> None:
    # _snapshot also supplies UI defaults and may fall back to the pre-command
    # entry. Only fields in this explicit cloud read constitute observations.
    props = readings.properties(fresh)
    if not props or readings.online(fresh) is not True:
        return
    keys = ({"powerStatus": ("power",), "windSpeed": ("wind_speed", "wind_label"), "light": ("light",)}
            if device == "hood" else
            {"powerStatus": ("power",), "deviceStatus": ("device_status", "status_label"),
             "lightStatus": ("light",), "temperature": ("temperature",), "remainingTime": ("remaining_minutes",)})
    observed = {"online": True}
    for key, names in keys.items():
        if readings.text(props.get(key)).isdigit():
            observed.update({name: snapshot.get(name) for name in names})
    if device == "oven":
        observed["door_open"] = snapshot.get("door_open")
    realtime.observe(device, observed, started=started)


class RangeHoodController:
    """Controller for A.O. Smith AI-LiNK Range Hood (CXW-350-Q2CAi/Wi)."""

    CACHE_TTL = 4.0

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._last_profile: dict[str, Any] = {}
        self._last_device_id: str = ""

    def _base(self, *, configured: bool, online: bool, state: str, error: str | None = None) -> dict[str, Any]:
        return {
            "id": "aosmith-hood",
            "name": "史密斯油烟机",
            "model": HOOD_MODEL,
            "room": "厨房",
            "configured": configured,
            "online": online,
            "state": state,
            "power": False,
            "wind_speed": 0,
            "wind_label": "关闭",
            "wind_max": 4,
            "light": False,
            "delay_minutes": 0,
            "linkage": False,
            "change_air": False,
            "cleaning_lock": False,
            "run_hours": 0,
            "wind_volume": 0,
            "faults": [],
            "reported_at": None,
            "can_write": False,
            "error": error,
        }

    def _snapshot(self, entry: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
        profile, out, faults = _parse_status_info(detail)
        if not out:
            p2, out2, f2 = _parse_status_info(entry)
            profile = profile or p2
            out = out2
            faults = faults or f2

        dev_state = detail.get("devState", entry.get("devState"))
        online = _to_int(dev_state, 0) == 1
        wind = _to_int(out.get("windSpeed"), 0)
        power = _to_int(out.get("powerStatus"), 0) == 1 or wind > 0
        light = _to_int(out.get("light"), 0) == 1
        delay = _to_int(out.get("delayTime"), 0)
        linkage = _to_int(out.get("linkStatus"), 0) == 1
        change_air = _to_int(out.get("changeAirOnOff"), 0) == 1
        lock_screen = _to_int(out.get("lockScreen"), 0) == 1
        err_code = _to_int(out.get("errorCode"), 0)
        can_write = online and err_code == 0 and not faults

        self._last_device_id = readings.text(detail.get("deviceId") or entry.get("deviceId"))
        self._last_profile = {
            "deviceId": self._last_device_id,
            "productType": readings.text(detail.get("productMajorClassCode") or entry.get("deviceCategory") or profile.get("productType") or HOOD_CATEGORY),
            "deviceType": readings.text(detail.get("productModel") or profile.get("deviceType") or HOOD_MODEL),
        }

        return {
            "id": "aosmith-hood",
            "device_id": self._last_device_id,
            "name": readings.text((detail.get("appSpaceDeviceMappingEntity") or {}).get("deviceName")) or "史密斯油烟机",
            "model": readings.text(detail.get("productModel") or profile.get("deviceType")) or HOOD_MODEL,
            "room": readings.text((detail.get("appSpaceDeviceMappingEntity") or {}).get("roomName") or entry.get("roomName")) or "厨房",
            "configured": True,
            "online": online,
            "state": "connected" if online else "offline",
            "power": power,
            "wind_speed": wind,
            "wind_label": HOOD_WIND_LABELS.get(wind, f"{wind}档"),
            "wind_max": max(4, _to_int(out.get("windMax"), 4)),
            "light": light,
            "delay_minutes": delay,
            "linkage": linkage,
            "change_air": change_air,
            "cleaning_lock": lock_screen,
            "run_hours": _to_int(out.get("runTime"), 0),
            "wind_volume": _to_int(out.get("windVolume"), 0),
            "faults": faults,
            "reported_at": readings.text(profile.get("eventTime")) or None,
            "can_write": can_write,
            "error": None if can_write else ("油烟机离线" if not online else "设备存在故障告警"),
        }

    async def status(self, refresh: bool = False) -> dict[str, Any]:
        config = purifier._load_config()
        if not all(config.get(k) for k in ("user_id", "family_id", "token")):
            return self._base(configured=False, online=False, state="unconfigured", error="请先在净水机页面完成 AI-LiNK 家庭授权")
        async with self.lock:
            if not refresh and self._cache and (time.monotonic() - self._cache[0]) < self.CACHE_TTL:
                return dict(self._cache[1])
            started = time.time()
            try:
                entry, detail = await _find_ailink_device(config, HOOD_CATEGORY, HOOD_MODEL)
                if not entry or not detail:
                    return self._base(configured=True, online=False, state="not_found", error="AI-LiNK 家庭中未发现油烟机")
                snap = self._snapshot(entry, detail)
                self._cache = (time.monotonic(), dict(snap))
                _observe_readback("hood", detail, snap, started)
                return snap
            except AuthorizationExpired:
                return self._base(configured=True, online=False, state="auth_expired", error="AI-LiNK 授权已过期，请在净水机页重新登录")
            except (PurifierError, KitchenApplianceError, OSError, ValueError) as exc:
                return self._base(configured=True, online=False, state="unavailable", error=str(exc))

    async def command(self, payload: RangeHoodCommand) -> dict[str, Any]:
        config = purifier._load_config()
        if not all(config.get(k) for k in ("user_id", "family_id", "token")):
            raise KitchenApplianceError("请先在净水机页面完成 AI-LiNK 家庭授权")
        async with self.lock:
            self._cache = None
            try:
                entry, detail = await _find_ailink_device(config, HOOD_CATEGORY, HOOD_MODEL)
                if not entry or not detail:
                    raise KitchenApplianceError("未发现史密斯油烟机")
                snap = self._snapshot(entry, detail)
                if not snap["can_write"]:
                    raise KitchenApplianceError(snap["error"] or "油烟机当前不可远程操作")

                if payload.power is not None:
                    ident, data = "SetDeviceOnOff", {"CommandValue": "1" if payload.power else "0"}
                elif payload.wind_speed is not None:
                    ident, data = "WindSpeedSet", {"CommandValue": str(payload.wind_speed)}
                elif payload.light is not None:
                    ident, data = "LightingSet", {"CommandValue": "1" if payload.light else "0"}
                elif payload.delay_minutes is not None:
                    ident, data = "CookerHoodDelayOffSet", {"CommandValue": str(payload.delay_minutes)}
                elif payload.linkage is not None:
                    ident, data = "CookerHoodLinkage", {"CommandValue": "1" if payload.linkage else "0"}
                else:
                    ident, data = "CleaningMode", {"CommandValue": "1" if payload.cleaning_lock else "0"}

                await _invoke_ailink(config, self._last_device_id, self._last_profile, ident, data)
                await asyncio.sleep(0.8)
                ids = {"userId": config["user_id"], "familyId": config["family_id"]}
                started = time.time()
                fresh = await purifier._read_cloud("/appDevice/getDeviceCurrInfo", config, {"deviceId": self._last_device_id, **ids})
                updated = self._snapshot(entry, fresh)
                self._cache = (time.monotonic(), dict(updated))
                _observe_readback("hood", fresh, updated, started)
                return updated
            except AuthorizationExpired as exc:
                raise KitchenApplianceError("AI-LiNK 授权已过期，请在净水机页重新登录") from exc
            except PurifierError as exc:
                raise KitchenApplianceError(str(exc)) from exc


class SteamOvenController:
    """Controller for A.O. Smith AI-LiNK Steam Oven (KZQ45-M1Wi)."""

    CACHE_TTL = 4.0

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._last_profile: dict[str, Any] = {}
        self._last_device_id: str = ""
        self._last_raw: dict[str, Any] = {}

    def _base(self, *, configured: bool, online: bool, state: str, error: str | None = None) -> dict[str, Any]:
        return {
            "id": "aosmith-oven",
            "name": "史密斯蒸烤箱",
            "model": OVEN_MODEL,
            "room": "厨房",
            "configured": configured,
            "online": online,
            "state": state,
            "power": False,
            "device_status": 0,
            "status_label": "待机",
            "work_model": 0,
            "work_model_name": "未选择",
            "temperature": 0,
            "remaining_minutes": 0,
            "light": False,
            "door_open": False,
            "water_tank_open": False,
            "hot_warning": False,
            "descaling_needed": False,
            "modes": list(OVEN_MODES.values()),
            "faults": [],
            "reported_at": None,
            "can_write": False,
            "error": error,
        }

    def _snapshot(self, entry: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
        profile, out, faults = _parse_status_info(detail)
        if not out:
            p2, out2, f2 = _parse_status_info(entry)
            profile = profile or p2
            out = out2
            faults = faults or f2

        dev_state = detail.get("devState", entry.get("devState"))
        online = _to_int(dev_state, 0) == 1
        power = _to_int(out.get("powerStatus"), 0) == 1
        dev_status = _to_int(out.get("deviceStatus"), 0)
        work_model = _to_int(out.get("workModel"), 0)
        mode_name = OVEN_WORK_MODELS[work_model] if 0 <= work_model < len(OVEN_WORK_MODELS) and OVEN_WORK_MODELS[work_model] else "待机"
        # Only the two documented states attest the interlock; missing is not closed.
        door_open = {"0": False, "1": True}.get(str(out.get("doorStatus")).strip())
        tank_open = _to_int(out.get("waterTankOnOff"), 0) == 1
        err_code = str(out.get("errorCode") or "0")
        has_error = err_code not in ("0", "") or _to_int(out.get("errorStatus"), 0) != 0 or bool(faults)
        can_write = online and not has_error

        self._last_device_id = readings.text(detail.get("deviceId") or entry.get("deviceId"))
        self._last_profile = {
            "deviceId": self._last_device_id,
            "productType": readings.text(detail.get("productMajorClassCode") or entry.get("deviceCategory") or profile.get("productType") or OVEN_CATEGORY),
            "deviceType": readings.text(detail.get("productModel") or profile.get("deviceType") or OVEN_MODEL),
        }
        self._last_raw = dict(out)

        return {
            "id": "aosmith-oven",
            "device_id": self._last_device_id,
            "name": readings.text((detail.get("appSpaceDeviceMappingEntity") or {}).get("deviceName")) or "史密斯蒸烤箱",
            "model": readings.text(detail.get("productModel") or profile.get("deviceType")) or OVEN_MODEL,
            "room": readings.text((detail.get("appSpaceDeviceMappingEntity") or {}).get("roomName") or entry.get("roomName")) or "厨房",
            "configured": True,
            "online": online,
            "state": "connected" if online else "offline",
            "power": power or dev_status in (1, 2),
            "device_status": dev_status,
            "status_label": OVEN_STATUS_LABELS.get(dev_status, f"状态 {dev_status}"),
            "work_model": work_model,
            "work_model_name": mode_name,
            "temperature": _to_int(out.get("temperature"), 0),
            "remaining_minutes": _to_int(out.get("remainingTime"), 0),
            "light": _to_int(out.get("lightStatus"), 0) == 1,
            "door_open": door_open,
            "water_tank_open": tank_open,
            "hot_warning": _to_int(out.get("hotStatus"), 0) == 1,
            "descaling_needed": _to_int(out.get("descalingStatus"), 0) == 1,
            "modes": list(OVEN_MODES.values()),
            "faults": faults,
            "reported_at": readings.text(profile.get("eventTime")) or None,
            "can_write": can_write,
            "error": None if can_write else ("蒸烤箱离线" if not online else f"设备存在故障 ({err_code})"),
        }

    def _build_set_payload(self, overrides: dict[str, str]) -> dict[str, str]:
        raw = self._last_raw
        base = {
            "powerStatus": str(_to_int(raw.get("powerStatus"), 0)),
            "deviceStatus": str(_to_int(raw.get("deviceStatus"), 0)),
            "lightStatus": str(_to_int(raw.get("lightStatus"), 0)),
            "waterTankOnOff": str(_to_int(raw.get("waterTankOnOff"), 0)),
            "humidifyStatus": str(_to_int(raw.get("humidifyStatus"), 0)),
            "linkStatus": str(_to_int(raw.get("linkStatus"), 0)),
            "workModel": str(_to_int(raw.get("workModel"), 0)),
            "temperature": str(_to_int(raw.get("temperature"), 0)),
            "remainingTime": str(_to_int(raw.get("remainingTime"), 0)),
            "subscribeEndTime": str(_to_int(raw.get("subscribeEndTime"), 0)),
            "menuNumber": str(raw.get("menuNumber") or "0"),
            "waterAutoStatus": str(_to_int(raw.get("waterAutoStatus"), 0)),
        }
        base.update(overrides)
        return base

    async def status(self, refresh: bool = False) -> dict[str, Any]:
        config = purifier._load_config()
        if not all(config.get(k) for k in ("user_id", "family_id", "token")):
            return self._base(configured=False, online=False, state="unconfigured", error="请先在净水机页面完成 AI-LiNK 家庭授权")
        async with self.lock:
            if not refresh and self._cache and (time.monotonic() - self._cache[0]) < self.CACHE_TTL:
                return dict(self._cache[1])
            started = time.time()
            try:
                entry, detail = await _find_ailink_device(config, OVEN_CATEGORY, OVEN_MODEL)
                if not entry or not detail:
                    return self._base(configured=True, online=False, state="not_found", error="AI-LiNK 家庭中未发现蒸烤箱")
                snap = self._snapshot(entry, detail)
                self._cache = (time.monotonic(), dict(snap))
                _observe_readback("oven", detail, snap, started)
                return snap
            except AuthorizationExpired:
                return self._base(configured=True, online=False, state="auth_expired", error="AI-LiNK 授权已过期，请在净水机页重新登录")
            except (PurifierError, KitchenApplianceError, OSError, ValueError) as exc:
                return self._base(configured=True, online=False, state="unavailable", error=str(exc))

    async def command(self, payload: SteamOvenCommand) -> dict[str, Any]:
        config = purifier._load_config()
        if not all(config.get(k) for k in ("user_id", "family_id", "token")):
            raise KitchenApplianceError("请先在净水机页面完成 AI-LiNK 家庭授权")
        async with self.lock:
            self._cache = None
            try:
                entry, detail = await _find_ailink_device(config, OVEN_CATEGORY, OVEN_MODEL)
                if not entry or not detail:
                    raise KitchenApplianceError("未发现史密斯蒸烤箱")
                snap = self._snapshot(entry, detail)
                if not snap["can_write"]:
                    raise KitchenApplianceError(snap["error"] or "蒸烤箱当前不可远程操作")

                action = payload.action
                if action in ("start", "resume") and snap["door_open"] is not False:
                    raise KitchenApplianceError("蒸烤箱炉门未关闭，安全策略禁止远程启动烹饪")

                if action == "power_off":
                    overrides = {
                        "powerStatus": "0",
                        "deviceStatus": "0",
                        "lightStatus": "0",
                        "humidifyStatus": "0",
                        "linkStatus": "0",
                        "workModel": "0",
                        "temperature": "0",
                        "remainingTime": "0",
                        "subscribeEndTime": "0",
                        "menuNumber": "0",
                    }
                elif action == "power_on":
                    overrides = {
                        "powerStatus": "1",
                        "deviceStatus": "0",
                        "subscribeEndTime": "0",
                        "menuNumber": "0",
                    }
                elif action == "light_on":
                    overrides = {"powerStatus": "1", "lightStatus": "1"}
                elif action == "light_off":
                    overrides = {"lightStatus": "0"}
                elif action == "pause":
                    overrides = {"powerStatus": "1", "deviceStatus": "2"}
                elif action == "resume":
                    overrides = {"powerStatus": "1", "deviceStatus": "1"}
                elif action == "stop":
                    overrides = {
                        "powerStatus": "1",
                        "deviceStatus": "0",
                        "workModel": "0",
                        "remainingTime": "0",
                        "subscribeEndTime": "0",
                        "menuNumber": "0",
                    }
                else:  # start
                    overrides = {
                        "powerStatus": "1",
                        "deviceStatus": "1",
                        "lightStatus": "1",
                        "humidifyStatus": "1" if payload.humidify else "0",
                        "workModel": str(payload.work_model),
                        "temperature": str(payload.temperature),
                        "remainingTime": str(payload.minutes),
                        "subscribeEndTime": "0",
                        "menuNumber": "0",
                    }

                input_data = self._build_set_payload(overrides)
                await _invoke_ailink(config, self._last_device_id, self._last_profile, "SetSteamOven", input_data)
                await asyncio.sleep(0.8)
                ids = {"userId": config["user_id"], "familyId": config["family_id"]}
                started = time.time()
                fresh = await purifier._read_cloud("/appDevice/getDeviceCurrInfo", config, {"deviceId": self._last_device_id, **ids})
                updated = self._snapshot(entry, fresh)
                self._cache = (time.monotonic(), dict(updated))
                _observe_readback("oven", fresh, updated, started)
                return updated
            except AuthorizationExpired as exc:
                raise KitchenApplianceError("AI-LiNK 授权已过期，请在净水机页重新登录") from exc
            except PurifierError as exc:
                raise KitchenApplianceError(str(exc)) from exc


range_hood = RangeHoodController()
steam_oven = SteamOvenController()
