"""Unified DeviceHub adapter reusing existing controllers with zero protocol duplication."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger("gree_home.automation.hub")

# Local LAN devices can be polled briskly; cloud devices use gentler intervals or MQTT push.
LAN_DEVICE_IDS = {"aupu", "opple", "plug", "tv"}

VERTICAL_SWING_LABELS = {
    "full": "自动扫风",
    "upper": "上方定格",
    "upper_middle": "偏上定格",
    "middle": "中间定格",
    "lower_middle": "偏下定格",
    "lower": "下方定格",
}

HORIZONTAL_SWING_LABELS = {
    "full": "自动扫风",
    "left": "左侧定格",
    "left_center": "偏左定格",
    "center": "中间定格",
    "right_center": "偏右定格",
    "right": "右侧定格",
}

DREAME_ACTIONS = [
    {"value": "start", "label": "开始清扫"},
    {"value": "pause", "label": "暂停清扫"},
    {"value": "charge", "label": "回充"},
    {"value": "stop", "label": "停止"},
    {"value": "auto_empty", "label": "自动集尘"},
    {"value": "wash_mop", "label": "清洗拖布"},
    {"value": "stop_washing", "label": "停止洗布"},
    {"value": "dry_mop", "label": "烘干拖布"},
    {"value": "stop_drying", "label": "停止烘干"},
    {"value": "locate", "label": "定位发声"},
]

OVEN_ACTIONS = [
    {"value": "power_on", "label": "开机"},
    {"value": "power_off", "label": "关机"},
    {"value": "light_on", "label": "打开炉灯"},
    {"value": "light_off", "label": "关闭炉灯"},
    {"value": "pause", "label": "暂停烹饪"},
    {"value": "resume", "label": "继续烹饪"},
    {"value": "stop", "label": "停止烹饪"},
]


def is_lan_device(device_id: str) -> bool:
    return device_id in LAN_DEVICE_IDS or device_id.startswith("ac:")


def resource_key_for(device_id: str, prop: str | None, action_type: str) -> str:
    if prop:
        return f"{device_id}:{prop}"
    if action_type in ("device_on", "device_off"):
        return f"{device_id}:power"
    if action_type == "device_set_mode":
        return f"{device_id}:mode"
    return f"{device_id}:state"


def _norm_enum_val(val: Any) -> str:
    return str(val or "").strip().lower()


def _matches_expected(observed: Any, expected: Any) -> bool:
    if expected is None:
        return True
    if isinstance(expected, bool):
        return bool(observed) is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return float(observed) == float(expected)
        except (TypeError, ValueError):
            return False
    return _norm_enum_val(observed) == _norm_enum_val(expected)


def list_capabilities(main_module: Any) -> list[dict[str, Any]]:
    """Return dynamic device capability catalog for the visual automation editor."""
    caps: list[dict[str, Any]] = [
        {
            "device_id": "aupu",
            "name": "奥普浴霸",
            "room": "厨卫",
            "protocol": "miIO LAN",
            "properties": [
                {
                    "key": "mode",
                    "label": "运行模式",
                    "type": "enum",
                    "writable": True,
                    "options": [
                        {"value": 0, "label": "待机"},
                        {"value": 1, "label": "弱暖风"},
                        {"value": 2, "label": "强暖风"},
                        {"value": 3, "label": "吹风"},
                        {"value": 4, "label": "换气"},
                        {"value": 5, "label": "干燥"},
                        {"value": 6, "label": "杀菌除臭"},
                    ],
                },
                {"key": "light", "label": "主照明", "type": "bool", "writable": True},
                {"key": "external_light", "label": "外部灯光", "type": "bool", "writable": True},
            ],
            "actions": ["device_set_mode", "device_set_value", "device_off"],
        },
        {
            "device_id": "water-heater",
            "name": "燃气热水器",
            "room": "厨卫",
            "protocol": "华为智慧生活 MQTT",
            "properties": [
                {"key": "preheat", "label": "一键零冷水", "type": "bool", "writable": True},
                {"key": "power", "label": "电源开关", "type": "bool", "writable": True},
                {"key": "boost", "label": "增压模式", "type": "bool", "writable": True},
                {"key": "target_temperature", "label": "设定水温(℃)", "type": "number", "min": 35, "max": 60, "writable": True},
                {"key": "current_temperature", "label": "进水温度(℃)", "type": "number", "writable": False},
                {"key": "burning", "label": "燃烧状态", "type": "bool", "writable": False},
                {
                    "key": "mode",
                    "label": "用水模式",
                    "type": "enum",
                    "writable": True,
                    "options": [
                        {"value": 0, "label": "标准模式"},
                        {"value": 1, "label": "厨房模式"},
                        {"value": 2, "label": "夏季淋浴"},
                        {"value": 3, "label": "冬季泡澡"},
                    ],
                },
            ],
            "actions": ["device_set_value", "device_set_mode", "device_on", "device_off"],
        },
        {
            "device_id": "purifier",
            "name": "史密斯净水机",
            "room": "厨卫",
            "protocol": "AI-LiNK",
            "properties": [
                {"key": "heating", "label": "加热开关", "type": "bool", "writable": True},
                {"key": "keep_warm", "label": "保温温度(℃)", "type": "number", "min": 45, "max": 98, "writable": True},
                {
                    "key": "refill",
                    "label": "补水模式",
                    "type": "enum",
                    "writable": True,
                    "options": [
                        {"value": "smart", "label": "智能补水"},
                        {"value": "empty_tank", "label": "排空后补水"},
                    ],
                },
                {"key": "tds", "label": "净水 TDS", "type": "number", "writable": False},
            ],
            "actions": ["device_set_value", "device_on", "device_off"],
        },
        {
            "device_id": "opple",
            "name": "欧普照明",
            "room": "客厅",
            "protocol": "LAN",
            "properties": [
                {"key": "power", "label": "开关", "type": "bool", "writable": True},
                {"key": "brightness", "label": "亮度(%)", "type": "number", "min": 4, "max": 100, "writable": True},
                {"key": "color_temperature", "label": "色温(K)", "type": "number", "min": 2700, "max": 6500, "writable": True},
            ],
            "actions": ["device_on", "device_off", "device_set_value"],
        },
        {
            "device_id": "plug",
            "name": "米家智能插座",
            "room": "客厅",
            "protocol": "miIO LAN",
            "properties": [
                {"key": "power", "label": "通电开关", "type": "bool", "writable": True},
                {"key": "power_w", "label": "实时功率(W)", "type": "number", "writable": False},
            ],
            "actions": ["device_on", "device_off"],
        },
        {
            "device_id": "tv",
            "name": "索尼电视",
            "room": "客厅",
            "protocol": "BRAVIA LAN",
            "properties": [
                {"key": "power", "label": "电源状态", "type": "bool", "writable": True},
            ],
            "actions": ["device_on", "device_off"],
        },
        {
            "device_id": "hood",
            "name": "史密斯油烟机",
            "room": "厨卫",
            "protocol": "AI-LiNK",
            "properties": [
                {"key": "power", "label": "电源开关", "type": "bool", "writable": True},
                {"key": "light", "label": "灶台照明", "type": "bool", "writable": True},
                {"key": "wind_speed", "label": "风速档位(0-4)", "type": "number", "min": 0, "max": 4, "writable": True},
                {"key": "delay_minutes", "label": "延时关机(分钟)", "type": "number", "min": 0, "max": 3, "writable": True},
                {"key": "linkage", "label": "烟灶联动", "type": "bool", "writable": True},
                {"key": "cleaning_lock", "label": "清洁锁屏", "type": "bool", "writable": True},
            ],
            "actions": ["device_on", "device_off", "device_set_value"],
        },
        {
            "device_id": "oven",
            "name": "史密斯蒸烤箱",
            "room": "厨卫",
            "protocol": "AI-LiNK",
            "properties": [
                {"key": "power", "label": "电源状态", "type": "bool", "writable": False},
                {"key": "door_open", "label": "炉门状态", "type": "bool", "writable": False},
                {"key": "device_status", "label": "工作状态", "type": "string", "writable": False},
                {
                    "key": "action",
                    "label": "控制指令",
                    "type": "enum",
                    "writable": True,
                    "options": OVEN_ACTIONS,
                },
            ],
            "actions": ["device_set_mode", "device_off"],
        },
        {
            "device_id": "dreame",
            "name": "追觅扫地机",
            "room": "阳台",
            "protocol": "Dreamehome",
            "properties": [
                {"key": "state", "label": "工作状态", "type": "string", "writable": False},
                {"key": "battery", "label": "电量(%)", "type": "number", "writable": False},
                {
                    "key": "action",
                    "label": "执行动作",
                    "type": "enum",
                    "writable": True,
                    "options": DREAME_ACTIONS,
                },
            ],
            "actions": ["device_set_mode"],
        },
    ]

    # Dynamically append all discovered Gree ACs with capability-matched properties
    try:
        for dev in main_module.registry.cached():
            did = f"ac:{dev['id']}"
            dcaps = dev.get("capabilities") or {}
            props: list[dict[str, Any]] = [
                {"key": "power", "label": "电源开关", "type": "bool", "writable": True},
                {
                    "key": "mode",
                    "label": "运行模式",
                    "type": "enum",
                    "writable": True,
                    "options": [
                        {"value": "auto", "label": "自动"},
                        {"value": "cool", "label": "制冷"},
                        {"value": "dry", "label": "除湿"},
                        {"value": "fan", "label": "送风"},
                        {"value": "heat", "label": "制热"},
                    ],
                },
                {"key": "target_temperature", "label": "目标温度(℃)", "type": "number", "min": 16, "max": 30, "writable": True},
                {"key": "current_temperature", "label": "当前室温(℃)", "type": "number", "writable": False},
                {
                    "key": "fan_speed",
                    "label": "风速",
                    "type": "enum",
                    "writable": True,
                    "options": [
                        {"value": "auto", "label": "自动风"},
                        {"value": "low", "label": "低风"},
                        {"value": "medium_low", "label": "中低风"},
                        {"value": "medium", "label": "中风"},
                        {"value": "medium_high", "label": "中高风"},
                        {"value": "high", "label": "高风"},
                    ],
                },
            ]
            v_opts = dcaps.get("vertical_swing") or []
            if v_opts:
                props.append({
                    "key": "vertical_swing",
                    "label": "上下风向",
                    "type": "enum",
                    "writable": True,
                    "options": [{"value": v, "label": VERTICAL_SWING_LABELS.get(v, v)} for v in v_opts],
                })
            h_opts = dcaps.get("horizontal_swing") or []
            if h_opts:
                props.append({
                    "key": "horizontal_swing",
                    "label": "左右风向",
                    "type": "enum",
                    "writable": True,
                    "options": [{"value": v, "label": HORIZONTAL_SWING_LABELS.get(v, v)} for v in h_opts],
                })
            for flag, label in (
                ("sleep", "睡眠模式"),
                ("light", "屏显灯光"),
                ("quiet", "静音模式"),
                ("lower_outlet", "下出风"),
                ("anti_direct", "防直吹"),
                ("turbo", "强劲模式"),
                ("health", "健康净化"),
            ):
                if dcaps.get(flag):
                    props.append({"key": flag, "label": label, "type": "bool", "writable": True})

            caps.append(
                {
                    "device_id": did,
                    "name": f"{dev.get('room') or dev['id']}空调",
                    "room": dev.get("room") or "空调",
                    "protocol": "Gree UDP",
                    "properties": props,
                    "actions": ["device_on", "device_off", "device_set_mode", "device_set_value"],
                }
            )
    except Exception:
        pass
    return caps


async def read_device_state(
    device_id: str,
    main_module: Any,
    *,
    force: bool = False,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Read normalized device state from existing controller."""
    try:
        if device_id == "aupu":
            raw = await asyncio.wait_for(main_module.aupu.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "mode": raw.get("mode"),
                "mode_name": raw.get("mode_name"),
                "light": raw.get("light"),
                "external_light": raw.get("external_light"),
                "power": raw.get("mode") not in (None, 0),
            }
        if device_id == "water-heater":
            raw = await asyncio.wait_for(main_module.water_heater.status(force=force), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "power": raw.get("power"),
                "preheat": raw.get("preheat"),
                "boost": raw.get("boost"),
                "burning": raw.get("burning"),
                "target_temperature": raw.get("target_temperature"),
                "current_temperature": raw.get("current_temperature"),
                "mode": raw.get("mode"),
                "mode_name": raw.get("mode_name"),
                "fault_code": raw.get("fault_code"),
            }
        if device_id == "purifier":
            raw = await asyncio.wait_for(main_module.purifier.status(), timeout=timeout)
            ctrl = raw.get("control") or {}
            metrics = raw.get("metrics") or {}
            tds = metrics.get("tds")
            return {
                "online": bool(raw.get("online")),
                "heating": ctrl.get("heating"),
                "power": ctrl.get("heating"),
                "keep_warm": ctrl.get("keep_warm"),
                "refill": ctrl.get("refill"),
                "tds": tds.get("value") if isinstance(tds, dict) else tds,
            }
        if device_id == "opple":
            # BUG-1 FIX: controller in app.main is `opple_light` (not `opple`)
            ctrl = getattr(main_module, "opple_light", None) or getattr(main_module, "opple")
            raw = await asyncio.wait_for(ctrl.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "power": raw.get("power"),
                "brightness": raw.get("brightness"),
                "color_temperature": raw.get("color_temperature"),
            }
        if device_id == "plug":
            raw = await asyncio.wait_for(main_module.plug.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "power": raw.get("power"),
                "power_w": raw.get("power_w") or raw.get("power_watts"),
            }
        if device_id == "tv":
            raw = await asyncio.wait_for(main_module.sony_tv.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online") or raw.get("reachable")),
                "power": bool(raw.get("power")),
            }
        if device_id == "hood":
            raw = await asyncio.wait_for(main_module.range_hood.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "power": bool(raw.get("power")),
                "light": bool(raw.get("light")),
                "wind_speed": raw.get("wind_speed") if raw.get("wind_speed") is not None else raw.get("fan_speed"),
                "delay_minutes": raw.get("delay_minutes"),
                "linkage": raw.get("linkage"),
                "cleaning_lock": raw.get("cleaning_lock"),
            }
        if device_id == "oven":
            raw = await asyncio.wait_for(main_module.steam_oven.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "power": bool(raw.get("power")),
                "door_open": bool(raw.get("door_open")),
                "device_status": raw.get("device_status"),
            }
        if device_id == "dreame":
            raw = await asyncio.wait_for(main_module.dreame.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "state": raw.get("state") or raw.get("status_text"),
                "battery": raw.get("battery"),
            }
        if device_id.startswith("ac:"):
            ac_id = device_id.split(":", 1)[1]
            for d in main_module.registry.cached():
                if d.get("id") == ac_id:
                    return {
                        "online": d.get("online") is not False,
                        "power": bool(d.get("power")),
                        "mode": _norm_enum_val(d.get("mode")),
                        "target_temperature": d.get("target_temperature"),
                        "current_temperature": d.get("current_temperature"),
                        "fan_speed": _norm_enum_val(d.get("fan_speed")),
                        "vertical_swing": _norm_enum_val(d.get("vertical_swing")),
                        "horizontal_swing": _norm_enum_val(d.get("horizontal_swing")),
                        "sleep": d.get("sleep"),
                        "light": d.get("light"),
                        "quiet": d.get("quiet"),
                        "lower_outlet": d.get("lower_outlet"),
                        "anti_direct": d.get("anti_direct"),
                        "turbo": d.get("turbo"),
                        "health": d.get("health"),
                    }
            return {"online": False}
    except Exception as exc:
        logger.debug("read_device_state failed device=%s err=%s", device_id, exc)
        return {"online": False, "error": str(exc)}
    return {"online": False, "error": f"unknown device {device_id}"}


async def execute_device_action(
    *,
    device_id: str,
    action_type: str,
    prop: str | None,
    value: Any,
    params: dict[str, Any],
    main_module: Any,
    timeout: float = 15.0,
    max_retries: int = 1,
) -> dict[str, Any]:
    """Execute one device action via existing controller with bounded retry & honest readback."""
    attempts = max(1, int(max_retries) + 1)
    last_error = ""

    for attempt in range(1, attempts + 1):
        try:
            state = await read_device_state(device_id, main_module, force=(attempt > 1), timeout=min(timeout, 8.0))
            if not state.get("online"):
                return {
                    "ok": False,
                    "confirmed": False,
                    "offline": True,
                    "state": state,
                    "error": f"设备 {device_id} 当前离线",
                }

            if device_id == "water-heater":
                from app.water_heater import WaterHeaterCommand
                field = prop or ("power" if action_type in ("device_on", "device_off") else "preheat")
                val = True if action_type == "device_on" else (False if action_type == "device_off" else value)
                if field in ("power", "preheat", "boost"):
                    val = bool(val)
                elif field in ("target_temperature", "mode"):
                    val = int(val)
                res = await asyncio.wait_for(
                    main_module.water_heater.command(WaterHeaterCommand(**{field: val})),
                    timeout=timeout,
                )
                # BUG-3 FIX: never mask unconfirmed write with cached field value
                confirmed = bool(res.get("command_confirmed", True)) and _matches_expected(res.get(field), val)
                return {
                    "ok": confirmed,
                    "confirmed": confirmed,
                    "offline": False,
                    "state": res,
                    "error": "" if confirmed else "热水器回读未确认目标状态",
                }

            if device_id == "aupu":
                from app.aupu import AupuCommand
                if action_type == "device_off":
                    cmd = AupuCommand(mode=0)
                    expect_k, expect_v = "mode", 0
                elif action_type == "device_set_mode" or prop == "mode":
                    cmd = AupuCommand(mode=int(value))
                    expect_k, expect_v = "mode", int(value)
                elif prop in ("light", "external_light"):
                    cmd = AupuCommand(**{prop: bool(value)})
                    expect_k, expect_v = prop, bool(value)
                else:
                    cmd = AupuCommand(mode=2 if action_type == "device_on" else 0)
                    expect_k, expect_v = "mode", 2 if action_type == "device_on" else 0
                res = await asyncio.wait_for(main_module.aupu.command(cmd), timeout=timeout)
                ok = _matches_expected(res.get(expect_k), expect_v)
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "浴霸回读不匹配"}

            if device_id == "purifier":
                from app.purifier import PurifierCommand
                field = prop or "heating"
                if field == "heating" or action_type in ("device_on", "device_off"):
                    val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                    res = await asyncio.wait_for(main_module.purifier.set_heating(val), timeout=timeout)
                elif field == "keep_warm":
                    res = await asyncio.wait_for(main_module.purifier.set_control(PurifierCommand(keep_warm=int(value))), timeout=timeout)
                elif field == "refill":
                    res = await asyncio.wait_for(main_module.purifier.set_control(PurifierCommand(refill=str(value))), timeout=timeout)
                else:
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"净水机不支持属性 {field}"}
                status = res.get("status") if isinstance(res, dict) else {}
                ok = (res.get("result") in ("confirmed", "unchanged")) if isinstance(res, dict) else False
                return {"ok": ok, "confirmed": ok, "offline": False, "state": status, "error": "" if ok else "净水机回读未确认"}

            if device_id == "opple":
                from app.opple import OppleCommand
                # BUG-1 FIX: controller in app.main is `opple_light` (not `opple`)
                ctrl = getattr(main_module, "opple_light", None) or getattr(main_module, "opple")
                if action_type == "device_on":
                    field, v = "power", True
                elif action_type == "device_off":
                    field, v = "power", False
                else:
                    field = prop or "power"
                    v = bool(value) if field == "power" else int(value)
                res = await asyncio.wait_for(ctrl.command(OppleCommand(**{field: v})), timeout=timeout)
                ok = isinstance(res, dict) and _matches_expected(res.get(field), v)
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "欧普灯具回读未确认"}

            if device_id == "plug":
                from app.plug import PlugCommand
                val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                res = await asyncio.wait_for(main_module.plug.command(PlugCommand(power=val)), timeout=timeout)
                ok = bool(res.get("power")) == val
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "插座回读不匹配"}

            if device_id == "tv":
                val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                res = await asyncio.wait_for(main_module.sony_tv.set_power_verified(val), timeout=timeout)
                ok = isinstance(res, dict) and _matches_expected(res.get("power"), val)
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "电视电源回读未确认"}

            if device_id == "hood":
                from app.ailink_kitchen import RangeHoodCommand
                if action_type == "device_on":
                    field, v = "power", True
                elif action_type == "device_off":
                    field, v = "power", False
                else:
                    field = prop or "power"
                    if field in ("power", "light", "linkage", "cleaning_lock"):
                        v = bool(value)
                    elif field in ("wind_speed", "delay_minutes"):
                        v = int(value)
                    else:
                        return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"油烟机不支持属性 {field}"}
                res = await asyncio.wait_for(main_module.range_hood.command(RangeHoodCommand(**{field: v})), timeout=timeout)
                if isinstance(res, dict) and field in res:
                    ok = _matches_expected(res.get(field), v)
                else:
                    ok = isinstance(res, dict) and res.get("online", True) is not False
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "油烟机回读未确认"}

            if device_id == "oven":
                from app.ailink_kitchen import SteamOvenCommand
                act = "power_off" if action_type == "device_off" else str(value or params.get("action") or "")
                if act not in {o["value"] for o in OVEN_ACTIONS}:
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"蒸烤箱不支持动作 {act}"}
                res = await asyncio.wait_for(main_module.steam_oven.command(SteamOvenCommand(action=act)), timeout=timeout)
                confirmed = isinstance(res, dict) and res.get("online", True) is not False
                if act == "power_off" and isinstance(res, dict) and "power" in res:
                    confirmed = res.get("power") is False
                elif act == "power_on" and isinstance(res, dict) and "power" in res:
                    confirmed = res.get("power") is True
                return {"ok": confirmed, "confirmed": confirmed, "offline": False, "state": res, "error": "" if confirmed else "蒸烤箱回读未确认"}

            if device_id == "dreame":
                from app.dreame import DreameCommand
                act = str(value or params.get("action") or "charge")
                res = await asyncio.wait_for(main_module.dreame.command(DreameCommand(action=act)), timeout=timeout)
                # Dreame cloud returns accepted status/state; require non-error response
                confirmed = isinstance(res, dict) and not res.get("error")
                return {"ok": confirmed, "confirmed": confirmed, "offline": False, "state": res, "error": "" if confirmed else "追觅指令未被确认"}

            if device_id.startswith("ac:"):
                ac_id = device_id.split(":", 1)[1]
                kwargs: dict[str, Any] = {}
                if action_type == "device_on":
                    kwargs["power"] = True
                elif action_type == "device_off":
                    kwargs["power"] = False
                elif action_type == "device_set_mode" or prop == "mode":
                    kwargs["power"] = True
                    kwargs["mode"] = _norm_enum_val(value)
                elif prop == "target_temperature":
                    # BUG-2 FIX: main.Command uses `target_temperature`, not `temperature`
                    kwargs["target_temperature"] = float(value)
                elif prop in ("fan_speed", "vertical_swing", "horizontal_swing"):
                    kwargs[prop] = _norm_enum_val(value)
                elif prop in ("power", "sleep", "light", "quiet", "lower_outlet", "anti_direct", "turbo", "health"):
                    kwargs[prop] = bool(value)
                else:
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"空调不支持属性 {prop}"}
                res = await asyncio.wait_for(
                    main_module.registry.command(ac_id, main_module.Command(**kwargs)),
                    timeout=timeout,
                )
                # BUG-3 FIX: verify readback matches every requested field
                confirmed = isinstance(res, dict) and all(_matches_expected(res.get(k), v) for k, v in kwargs.items())
                return {"ok": confirmed, "confirmed": confirmed, "offline": False, "state": res, "error": "" if confirmed else "空调回读与目标不一致"}

            return {"ok": False, "confirmed": False, "offline": False, "state": {}, "error": f"不支持的设备 {device_id}"}
        except asyncio.TimeoutError:
            last_error = f"设备 {device_id} 控制超时 ({timeout}s)"
        except Exception as exc:
            last_error = str(exc) or exc.__class__.__name__
        if attempt < attempts:
            await asyncio.sleep(0.4)

    return {"ok": False, "confirmed": False, "offline": False, "state": {}, "error": last_error or "执行失败"}
