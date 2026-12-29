"""Unified DeviceHub adapter reusing existing controllers with zero protocol duplication."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger("gree_home.automation.hub")

# Local LAN devices can be polled briskly; cloud devices use gentler intervals or MQTT push.
LAN_DEVICE_IDS = {"aupu", "opple", "plug", "tv"}

from app.automation.capabilities import (
    DREAME_ACTIONS,
    HORIZONTAL_SWING_LABELS,
    OVEN_ACTIONS,
    VERTICAL_SWING_LABELS,
    allowed_option_values,
    build_capability_registry,
    list_flat_capabilities,
    validate_ac_mode_constraints,
    validate_action_against_registry,
)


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
    return [spec.to_legacy_device_dict() for spec in build_capability_registry(main_module)]


def get_capability_registry(main_module: Any) -> list[dict[str, Any]]:
    """Return full flat A6-3 capability descriptors across all registered devices."""
    return list_flat_capabilities(main_module)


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
            ctrl = raw.get("control") if isinstance(raw.get("control"), dict) else {}
            metrics = raw.get("metrics")
            tds_val = None
            water_temp = None
            if isinstance(metrics, list):
                for m in metrics:
                    if not isinstance(m, dict):
                        continue
                    k = str(m.get("key") or "")
                    if k in ("clean_tds", "tds") and tds_val is None:
                        tds_val = m.get("value")
                    elif k == "hot_water_temperature" and water_temp is None:
                        water_temp = m.get("value")
            elif isinstance(metrics, dict):
                tds = metrics.get("clean_tds", metrics.get("tds"))
                tds_val = tds.get("value") if isinstance(tds, dict) else tds
                wt = metrics.get("hot_water_temperature")
                water_temp = wt.get("value") if isinstance(wt, dict) else wt
            kw = ctrl.get("keep_warm")
            rf = ctrl.get("refill")
            return {
                "online": bool(raw.get("online")),
                "heating": ctrl.get("heating"),
                "power": ctrl.get("heating"),
                "keep_warm": kw.get("value") if isinstance(kw, dict) else kw,
                "refill": rf.get("value") if isinstance(rf, dict) else rf,
                "tds": tds_val,
                "hot_water_temperature": water_temp,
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
            is_on = raw.get("on") if "on" in raw else raw.get("power")
            power_w = raw.get("electric_power")
            if power_w is None:
                power_w = raw.get("power_w") if raw.get("power_w") is not None else raw.get("power_watts")
            return {
                "online": bool(raw.get("online")),
                "on": is_on,
                "power": is_on,
                "power_w": power_w,
                "electric_power": power_w,
            }
        if device_id == "tv":
            raw = await asyncio.wait_for(main_module.sony_tv.status(), timeout=timeout)
            return {
                "online": bool(raw.get("online") or raw.get("reachable")),
                "power": bool(raw.get("power")),
                "volume": raw.get("volume"),
                "mute": raw.get("mute"),
                "input_uri": raw.get("input_uri"),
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
        if device_id == "hotata":
            # Keep force=False to avoid aggressive polling that conflicts with the official App
            raw = await asyncio.wait_for(main_module.hotata.status(force=False), timeout=timeout)
            return {
                "online": bool(raw.get("online")),
                "light": raw.get("light"),
                "disinfection": raw.get("disinfection"),
                "motor_mode": raw.get("motor_mode"),
            }
        if device_id == "ezviz":
            raw = await asyncio.wait_for(main_module.ezviz.status(), timeout=timeout)
            cams = raw.get("cameras") if isinstance(raw.get("cameras"), list) else []
            total = len(cams)
            online_cnt = sum(1 for c in cams if isinstance(c, dict) and c.get("online"))
            return {
                "online": bool(raw.get("configured")),
                "online_count": online_cnt,
                "total_count": total,
                "all_online": total > 0 and online_cnt == total,
            }
        if device_id.startswith("ezviz:"):
            cam_id = device_id.split(":", 1)[1]
            raw = await asyncio.wait_for(main_module.ezviz.status(force_cloud=force), timeout=timeout)
            cams = raw.get("cameras") if isinstance(raw.get("cameras"), list) else []
            target = next((c for c in cams if isinstance(c, dict) and c.get("id") == cam_id), None)
            if not target:
                return {"online": False}
            evs = main_module.ezviz.cloud.store.list_events(camera_id=cam_id, limit=1)
            last_ev_type = evs[0].get("event_type") if evs else None
            return {
                "online": bool(target.get("online")),
                "privacy_mask": target.get("privacy_mask"),
                "defence": target.get("defence"),
                "indicator_light": target.get("indicator_light"),
                "sd_card_ok": target.get("sd_card_ok"),
                "last_event_type": last_ev_type,
            }
        if device_id == "xiaomi-scale":
            raw = main_module.xiaomi_scale.summary()
            return {
                "online": True,
                "latest_kg": raw.get("latest_kg"),
                "count": raw.get("count", 0),
                "latest_at": raw.get("latest_at"),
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
                        "xfan": d.get("xfan"),
                        "health": d.get("health"),
                        "auxiliary_heat_mode": d.get("auxiliary_heat_mode"),
                        "steady_heat": d.get("steady_heat"),
                        "defrost": d.get("defrost"),
                        "auto_clean": d.get("auto_clean"),
                        "mode_constraints": bool((d.get("capabilities") or {}).get("mode_constraints")),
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
            valid, reason = validate_action_against_registry(device_id, action_type, prop, value, main_module)
            if not valid:
                return {
                    "ok": False,
                    "confirmed": False,
                    "offline": False,
                    "state": {},
                    "error": reason,
                }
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
                expected_val: Any = None
                if field == "heating" or action_type in ("device_on", "device_off"):
                    expected_val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                    res = await asyncio.wait_for(main_module.purifier.set_heating(expected_val), timeout=timeout)
                elif field == "keep_warm":
                    expected_val = int(value)
                    res = await asyncio.wait_for(main_module.purifier.set_control(PurifierCommand(keep_warm=expected_val)), timeout=timeout)
                elif field == "refill":
                    expected_val = str(value)
                    res = await asyncio.wait_for(main_module.purifier.set_control(PurifierCommand(refill=expected_val)), timeout=timeout)
                else:
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"净水机不支持属性 {field}"}
                status = res.get("status") if isinstance(res, dict) else {}
                r_code = res.get("result") if isinstance(res, dict) else None
                ok = r_code in ("confirmed", "unchanged")
                # AUD-01 FIX: align with purifier_schedules.py — on unconfirmed, do a fresh force=True cloud readback of nested control.*
                if not ok and r_code == "unconfirmed" and hasattr(main_module.purifier, "status"):
                    import inspect as _inspect
                    await asyncio.sleep(3.0)
                    st_fn = main_module.purifier.status
                    if "force" in _inspect.signature(st_fn).parameters:
                        latest = await asyncio.wait_for(st_fn(refresh=True, force=True), timeout=min(timeout, 8.0))
                    else:
                        latest = await asyncio.wait_for(st_fn(refresh=True), timeout=min(timeout, 8.0))
                    if isinstance(latest, dict):
                        status = latest
                        ctrl = latest.get("control") if isinstance(latest.get("control"), dict) else {}
                        if field == "heating" or action_type in ("device_on", "device_off"):
                            obs = ctrl.get("heating") if "heating" in ctrl else latest.get("heating")
                            ok = obs is expected_val
                        elif field in ("keep_warm", "refill"):
                            sub = ctrl.get(field)
                            obs = sub.get("value") if isinstance(sub, dict) else sub
                            ok = _matches_expected(obs, expected_val)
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
                res = await asyncio.wait_for(main_module.plug.command(PlugCommand(on=val)), timeout=timeout)
                observed = res.get("on") if isinstance(res, dict) and "on" in res else (res.get("power") if isinstance(res, dict) else None)
                ok = observed is not None and bool(observed) == val
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "插座回读不匹配"}

            if device_id == "tv":
                from app.sony import TVCommand
                if action_type in ("device_on", "device_off") or prop == "power":
                    val = True if action_type == "device_on" else (False if action_type == "device_off" else bool(value))
                    res = await asyncio.wait_for(main_module.sony_tv.set_power_verified(val), timeout=timeout)
                    ok = isinstance(res, dict) and _matches_expected(res.get("power"), val)
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "电视电源回读未确认"}
                if prop == "volume":
                    vol = int(value)
                    res = await asyncio.wait_for(main_module.sony_tv.command(TVCommand(volume=vol)), timeout=timeout)
                    ok = isinstance(res, dict) and (res.get("volume") is None or _matches_expected(res.get("volume"), vol))
                    return {"ok": ok, "confirmed": isinstance(res, dict) and _matches_expected(res.get("volume"), vol), "offline": False, "state": res, "error": "" if ok else "电视音量回读未确认"}
                if prop == "mute":
                    muted = bool(value)
                    res = await asyncio.wait_for(main_module.sony_tv.command(TVCommand(mute=muted)), timeout=timeout)
                    ok = isinstance(res, dict) and (res.get("mute") is None or _matches_expected(res.get("mute"), muted))
                    return {"ok": ok, "confirmed": isinstance(res, dict) and _matches_expected(res.get("mute"), muted), "offline": False, "state": res, "error": "" if ok else "电视静音回读未确认"}
                if prop == "remote":
                    key = _norm_enum_val(value)
                    res = await asyncio.wait_for(main_module.sony_tv.command(TVCommand(remote=key)), timeout=timeout)
                    ok = isinstance(res, dict) and not res.get("error")
                    return {"ok": ok, "confirmed": False, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if ok else "电视遥控指令失败"}
                if prop == "launch_app":
                    app_id = _norm_enum_val(value)
                    res = await asyncio.wait_for(main_module.sony_tv.launch_app(app_id), timeout=timeout)
                    ok = isinstance(res, dict) and not res.get("error")
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if ok else "电视启动应用失败"}
                if prop == "input_uri":
                    uri = str(value or "").strip()
                    res = await asyncio.wait_for(main_module.sony_tv.command(TVCommand(input_uri=uri)), timeout=timeout)
                    ok = isinstance(res, dict) and not res.get("error")
                    confirmed = ok and (res.get("input_uri") == uri if res.get("input_uri") else False)
                    return {"ok": ok, "confirmed": confirmed, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if ok else "电视切换信号源失败"}
                return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"电视不支持属性 {prop}"}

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
                if act not in allowed_option_values("oven", "action", main_module):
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

            if device_id == "hotata":
                from app.hotata import HotataCommand
                if prop in ("light", "disinfection"):
                    enabled = bool(value)
                    res = await asyncio.wait_for(
                        main_module.hotata.command(HotataCommand(action=prop, enabled=enabled)),
                        timeout=timeout,
                    )
                    ok = isinstance(res, dict) and not res.get("error")
                    confirmed = ok and _matches_expected(res.get(prop), enabled)
                    return {"ok": confirmed, "confirmed": confirmed, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if confirmed else "晾衣机回读未确认"}
                act = _norm_enum_val(value or params.get("action"))
                if act not in allowed_option_values("hotata", "action", main_module):
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"晾衣机不支持动作 {act}"}
                res = await asyncio.wait_for(
                    main_module.hotata.command(HotataCommand(action=act)),
                    timeout=timeout,
                )
                ok = isinstance(res, dict) and not res.get("error")
                return {"ok": ok, "confirmed": ok, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if ok else "晾衣机指令失败"}

            if device_id.startswith("ezviz:"):
                cam_id = device_id.split(":", 1)[1]
                cam = main_module.ezviz._get_camera(cam_id)
                await main_module.ezviz.cloud.sync(main_module.ezviz.cameras, force=False)
                field = prop or ""
                if field == "privacy_mask":
                    res = await asyncio.wait_for(
                        main_module.ezviz.cloud.set_privacy(cam_id, cam.name, bool(value)),
                        timeout=timeout,
                    )
                    ok = bool(res.get("ok"))
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "镜头遮蔽设置失败"}
                if field == "defence":
                    res = await asyncio.wait_for(
                        main_module.ezviz.cloud.set_defence(cam_id, cam.name, bool(value)),
                        timeout=timeout,
                    )
                    ok = bool(res.get("ok"))
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "布撤防设置失败"}
                if field == "indicator_light":
                    res = await asyncio.wait_for(
                        main_module.ezviz.cloud.set_indicator_light(cam_id, bool(value)),
                        timeout=timeout,
                    )
                    ok = bool(res.get("ok"))
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "指示灯设置失败"}
                if field == "preset_index":
                    res = await asyncio.wait_for(
                        main_module.ezviz.cloud.move_preset(cam_id, int(value)),
                        timeout=timeout,
                    )
                    ok = bool(res.get("ok"))
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res, "error": "" if ok else "云台预置点调用失败"}
                if field == "capture":
                    res = await asyncio.wait_for(
                        main_module.ezviz.capture_and_save(cam_id, quality="hd", note="自动化/定时抓拍"),
                        timeout=timeout,
                    )
                    ok = isinstance(res, dict) and bool(res.get("id"))
                    return {"ok": ok, "confirmed": ok, "offline": False, "state": res if isinstance(res, dict) else {}, "error": "" if ok else "抓拍失败"}
                return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"摄像头不支持属性 {field}"}

            if device_id in ("ezviz", "xiaomi-scale"):
                return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"设备 {device_id} 为只读监测设备，不支持控制指令"}

            if device_id == "ais-light":
                return {"ok": False, "confirmed": False, "offline": False, "state": {}, "error": "蓝牙灯具(ais-light)尚未完成实机绑定验证，暂不开放自动化控制"}

            if device_id.startswith("ac:"):
                from app.adapters.gree.ac import Command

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
                    # BUG-2 FIX: Command uses `target_temperature`, not `temperature`
                    kwargs["target_temperature"] = float(value)
                elif prop in ("fan_speed", "vertical_swing", "horizontal_swing", "auxiliary_heat_mode"):
                    kwargs[prop] = _norm_enum_val(value)
                elif prop in ("power", "sleep", "light", "quiet", "lower_outlet", "anti_direct", "turbo", "xfan", "health"):
                    kwargs[prop] = bool(value)
                else:
                    return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": f"空调不支持属性 {prop}"}
                if state.get("mode_constraints") and prop:
                    ok_m, err_m = validate_ac_mode_constraints(state.get("mode"), prop, kwargs.get(prop, value))
                    if not ok_m:
                        return {"ok": False, "confirmed": False, "offline": False, "state": state, "error": err_m}
                res = await asyncio.wait_for(
                    main_module.registry.command(ac_id, Command(**kwargs)),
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


async def execute_via_domain_executor(
    *,
    device_id: str,
    action_type: str,
    prop: str | None = None,
    value: Any = None,
    params: dict[str, Any] | None = None,
    source: str = "automation",
    timeout: float = 15.0,
    max_retries: int = 1,
) -> dict[str, Any]:
    """Unified execution bridge delegating directly to ``container.device_executor``."""
    from app.core.container import container
    from app.domain.models import ActionCommand

    if container.device_executor is None:
        return {"ok": False, "confirmed": False, "offline": False, "state": {}, "error": "DeviceExecutor未初始化"}
    res = await container.device_executor.execute(
        ActionCommand(
            device_id=device_id,
            action_type=action_type,
            property=prop,
            value=value,
            params=dict(params or {}),
            source=source,
        ),
        timeout=timeout,
        max_retries=max_retries,
    )
    return {
        "ok": res.ok,
        "confirmed": res.confirmed,
        "offline": res.offline,
        "state": res.state,
        "error": res.error,
        "code": res.code,
        "duration_ms": res.duration_ms,
    }
