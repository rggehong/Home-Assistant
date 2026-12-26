"""Unified DeviceHub adapter reusing existing controllers with zero protocol duplication."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger("gree_home.automation.hub")

# Local LAN devices can be polled briskly; cloud devices use gentler intervals or MQTT push.
LAN_DEVICE_IDS = {"aupu", "opple", "plug", "tv"}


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
            ],
            "actions": ["device_on", "device_off", "device_set_value"],
        },
        {
            "device_id": "dreame",
            "name": "追觅扫地机",
            "room": "阳台",
            "protocol": "Dreamehome",
            "properties": [
                {"key": "state", "label": "工作状态", "type": "string", "writable": False},
                {"key": "battery", "label": "电量(%)", "type": "number", "writable": False},
            ],
            "actions": ["device_set_mode"],
        },
    ]

    # Dynamically append all discovered Gree ACs
    try:
        for dev in main_module.registry.cached():
            did = f"ac:{dev['id']}"
            caps.append(
                {
                    "device_id": did,
                    "name": f"{dev.get('room') or dev['id']}空调",
                    "room": dev.get("room") or "空调",
                    "protocol": "Gree UDP",
                    "properties": [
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
                    ],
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
                "control_ready": bool(raw.get("control_ready")),
                "power": raw.get("power"),
                "preheat": raw.get("preheat"),
                "boost": raw.get("boost"),
                "mode": raw.get("mode"),
                "burning": raw.get("burning"),
                "looping": raw.get("looping"),
                "target_temperature": raw.get("target_temperature"),
                "current_temperature": raw.get("current_temperature"),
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
                "tds": tds.get("value") if isinstance(tds, dict) else tds,
            }
        if device_id == "opple":
            raw = await asyncio.wait_for(main_module.opple.status(), timeout=timeout)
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
                "fan_speed": raw.get("fan_speed"),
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
                        "mode": str(d.get("mode") or "").lower(),
                        "target_temperature": d.get("target_temperature"),
                        "current_temperature": d.get("current_temperature"),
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
    """Execute one device action via existing controller with bounded retry & readback."""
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
                confirmed = bool(res.get("command_confirmed", True)) and res.get(field) == val
                return {
                    "ok": confirmed or (res.get(field) == val),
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
                ok = res.get(expect_k) == expect_v
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "浴霸回读不匹配"}

            if device_id == "purifier":
                val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                res = await asyncio.wait_for(main_module.purifier.set_heating(val), timeout=timeout)
                status = res.get("status") if isinstance(res, dict) else {}
                ok = (res.get("result") in ("confirmed", "unchanged")) if isinstance(res, dict) else False
                return {"ok": ok, "confirmed": ok, "offline": False, "state": status, "error": "" if ok else "净水机回读未确认"}

            if device_id == "opple":
                from app.opple import OppleCommand
                if action_type == "device_on":
                    cmd = OppleCommand(power=True)
                elif action_type == "device_off":
                    cmd = OppleCommand(power=False)
                else:
                    field = prop or "power"
                    v = bool(value) if field == "power" else int(value)
                    cmd = OppleCommand(**{field: v})
                res = await asyncio.wait_for(main_module.opple.command(cmd), timeout=timeout)
                return {"ok": True, "confirmed": True, "offline": False, "state": res, "error": ""}

            if device_id == "plug":
                from app.plug import PlugCommand
                val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                res = await asyncio.wait_for(main_module.plug.command(PlugCommand(power=val)), timeout=timeout)
                ok = bool(res.get("power")) == val
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "插座回读不匹配"}

            if device_id == "tv":
                val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                res = await asyncio.wait_for(main_module.sony_tv.set_power_verified(val), timeout=timeout)
                return {"ok": True, "confirmed": True, "offline": False, "state": res, "error": ""}

            if device_id == "hood":
                from app.ailink_kitchen import RangeHoodCommand
                if action_type == "device_on":
                    cmd = RangeHoodCommand(power=True)
                elif action_type == "device_off":
                    cmd = RangeHoodCommand(power=False)
                else:
                    field = prop or "power"
                    cmd = RangeHoodCommand(**{field: bool(value) if field in ("power", "light") else value})
                res = await asyncio.wait_for(main_module.range_hood.command(cmd), timeout=timeout)
                return {"ok": True, "confirmed": True, "offline": False, "state": res, "error": ""}

            if device_id == "dreame":
                from app.dreame import DreameCommand
                act = str(value or params.get("action") or "charge")
                res = await asyncio.wait_for(main_module.dreame.command(DreameCommand(action=act)), timeout=timeout)
                return {"ok": True, "confirmed": True, "offline": False, "state": res, "error": ""}

            if device_id.startswith("ac:"):
                ac_id = device_id.split(":", 1)[1]
                kwargs: dict[str, Any] = {}
                if action_type == "device_on":
                    kwargs["power"] = True
                elif action_type == "device_off":
                    kwargs["power"] = False
                elif action_type == "device_set_mode" or prop == "mode":
                    kwargs["power"] = True
                    kwargs["mode"] = str(value).lower()
                elif prop == "target_temperature":
                    kwargs["temperature"] = float(value)
                elif prop == "power":
                    kwargs["power"] = bool(value)
                res = await asyncio.wait_for(
                    main_module.registry.command(ac_id, main_module.Command(**kwargs)),
                    timeout=timeout,
                )
                return {"ok": True, "confirmed": True, "offline": False, "state": res, "error": ""}

            return {"ok": False, "confirmed": False, "offline": False, "state": {}, "error": f"不支持的设备 {device_id}"}
        except asyncio.TimeoutError:
            last_error = f"设备 {device_id} 控制超时 ({timeout}s)"
        except Exception as exc:
            last_error = str(exc) or type(exc).__name__

        if attempt < attempts:
            await asyncio.sleep(0.8)

    return {
        "ok": False,
        "confirmed": False,
        "offline": False,
        "state": {},
        "error": last_error or "设备控制失败",
    }
