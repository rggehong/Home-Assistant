"""Unified BaseDeviceAdapter wrappers for all non-Gree smart home device brands.

Phase P4 wraps every existing vendor controller into the standardized
``BaseDeviceAdapter`` contract without duplicating any underlying protocol logic.
All adapters enforce honest readback confirmation, never mask unconfirmed writes
as confirmed, and cleanly separate reported vs cached vs unknown state.
"""
from __future__ import annotations

import asyncio
import inspect
import time
from typing import Any

from app.adapters.purifier_readback import verify_scheduled_heating
from app.automation.capabilities import allowed_option_values
from app.domain.adapter import BaseDeviceAdapter
from app.domain.models import (
    ActionCommand,
    ActionResult,
    ClaimedScheduleCommand,
    DeviceStateSnapshot,
    StateSource,
    UnifiedDevice,
    matches_readback,
)


def _norm(val: Any) -> str:
    return str(val or "").strip().lower()


def _err_result(device_id: str, exc: Exception, started: float, *, offline: bool = False) -> ActionResult:
    return ActionResult(
        ok=False,
        confirmed=False,
        device_id=device_id,
        code=type(exc).__name__,
        error=str(exc) or type(exc).__name__,
        offline=offline,
        retryable=isinstance(exc, (TimeoutError, asyncio.TimeoutError, OSError)),
        duration_ms=int((time.monotonic() - started) * 1000),
    )


class HuaweiWaterHeaterAdapter(BaseDeviceAdapter):
    adapter_id = "huawei_water_heater"
    brand = "huawei"
    protocol = "huawei_hilink_mqtt"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("water-heater", force=False)
        return [
            UnifiedDevice(
                device_id="water-heater",
                name="燃气热水器",
                device_type="water_heater",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status(force=force)
        online = bool(raw.get("online"))
        src = StateSource.REPORTED if force and online else (StateSource.CACHED if online else StateSource.UNKNOWN)
        return DeviceStateSnapshot(
            online=online,
            reported=raw if src == StateSource.REPORTED else {},
            cached=raw if src != StateSource.REPORTED else {},
            source=src,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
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

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.water_heater import WaterHeaterCommand

        field = command.property or ("power" if command.action_type in ("device_on", "device_off") else "preheat")
        val = True if command.action_type == "device_on" else (False if command.action_type == "device_off" else command.value)
        if field in ("power", "preheat", "boost"):
            val = bool(val)
        elif field in ("target_temperature", "mode"):
            val = int(val)
        try:
            res = await self.controller.command(WaterHeaterCommand(**{field: val}))
            confirmed = bool(res.get("command_confirmed", True)) and matches_readback(res.get(field), val)
            return ActionResult(
                ok=confirmed,
                confirmed=confirmed,
                device_id=command.device_id,
                code="OK" if confirmed else "UNCONFIRMED",
                error="" if confirmed else "热水器回读未确认目标状态",
                state=res if isinstance(res, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class AOSmithPurifierAdapter(BaseDeviceAdapter):
    retry_writes = False
    adapter_id = "aosmith_purifier"
    brand = "aosmith"
    protocol = "aosmith_cloud_http"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("purifier", force=False)
        return [
            UnifiedDevice(
                device_id="purifier",
                name="史密斯净水机",
                device_type="purifier",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        st_fn = self.controller.status
        if force and "force" in inspect.signature(st_fn).parameters:
            raw = await st_fn(refresh=True, force=True)
        else:
            raw = await st_fn()
        online = bool(raw.get("online"))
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
        norm = {
            "online": online,
            "heating": ctrl.get("heating"),
            "power": raw.get("power") if type(raw.get("power")) is bool else None,
            "heater_running": None,
            "keep_warm": kw.get("value") if isinstance(kw, dict) else kw,
            "refill": rf.get("value") if isinstance(rf, dict) else rf,
            "tds": tds_val,
            "hot_water_temperature": water_temp,
        }
        src = StateSource.REPORTED if force and online else (StateSource.CACHED if online else StateSource.UNKNOWN)
        return DeviceStateSnapshot(
            online=online,
            reported=norm if src == StateSource.REPORTED else {},
            cached=norm if src != StateSource.REPORTED else {},
            source=src,
            error=raw.get("error"),
        )

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.purifier import PurifierCommand

        field = command.property or "heating"
        expected_val: Any = None
        try:
            if field == "heating" or command.action_type in ("device_on", "device_off"):
                # Legacy on/off actions are heater aliases, never whole-unit power.
                if command.action_type in ("device_on", "device_off"):
                    expected_val = command.action_type == "device_on"
                elif command.action_type == "device_set_value" and type(command.value) is bool:
                    expected_val = command.value
                else:
                    return ActionResult(False, False, command.device_id, code="INVALID_VALUE",
                                        error="加热开关需要明确的布尔值")
                res = await self.controller.set_heating(expected_val)
                if isinstance(command, ClaimedScheduleCommand):
                    return await verify_scheduled_heating(self.controller, command.device_id, expected_val, res)
            elif field == "keep_warm":
                expected_val = int(command.value)
                res = await self.controller.set_control(PurifierCommand(keep_warm=expected_val))
            elif field == "refill":
                expected_val = str(command.value)
                res = await self.controller.set_control(PurifierCommand(refill=expected_val))
            else:
                return ActionResult(
                    ok=False,
                    confirmed=False,
                    device_id=command.device_id,
                    code="UNSUPPORTED_PROPERTY",
                    error=f"净水机不支持属性 {field}",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )

            status = res.get("status") if isinstance(res, dict) else {}
            r_code = res.get("result") if isinstance(res, dict) else None
            ok = r_code in ("confirmed", "unchanged")
            if not ok and r_code == "unconfirmed" and hasattr(self.controller, "status"):
                await asyncio.sleep(3.0)
                st_fn = self.controller.status
                if "force" in inspect.signature(st_fn).parameters:
                    latest = await st_fn(refresh=True, force=True)
                else:
                    latest = await st_fn(refresh=True)
                if isinstance(latest, dict):
                    status = latest
                    ctrl = latest.get("control") if isinstance(latest.get("control"), dict) else {}
                    if field == "heating" or command.action_type in ("device_on", "device_off"):
                        obs = ctrl.get("heating") if "heating" in ctrl else latest.get("heating")
                        ok = obs is expected_val and not latest.get("stale") and latest.get("online") is not False
                        if ok and res.get("command_id"):
                            ok = self.controller.verify_heating(res["command_id"], latest)
                    elif field in ("keep_warm", "refill"):
                        sub = ctrl.get(field)
                        obs = sub.get("value") if isinstance(sub, dict) else sub
                        ok = matches_readback(obs, expected_val)
            return ActionResult(
                ok=ok,
                confirmed=ok,
                device_id=command.device_id,
                code="OK" if ok else "UNCONFIRMED",
                error="" if ok else "净水机回读未确认",
                state=status if isinstance(status, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class AupuBathHeaterAdapter(BaseDeviceAdapter):
    adapter_id = "aupu_bath_heater"
    brand = "aupu"
    protocol = "aupu_lan_tcp"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("aupu", force=False)
        return [
            UnifiedDevice(
                device_id="aupu",
                name="奥普浴霸",
                device_type="bath_heater",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status()
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(
            online=online,
            reported=raw if online else {},
            cached={} if online else raw,
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": bool(raw.get("online")),
            "mode": raw.get("mode"),
            "mode_name": raw.get("mode_name"),
            "light": raw.get("light"),
            "external_light": raw.get("external_light"),
            "power": raw.get("mode") not in (None, 0),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.aupu import AupuCommand

        try:
            if command.action_type == "device_off":
                cmd = AupuCommand(mode=0)
                expect_k, expect_v = "mode", 0
            elif command.action_type == "device_set_mode" or command.property == "mode":
                cmd = AupuCommand(mode=int(command.value))
                expect_k, expect_v = "mode", int(command.value)
            elif command.property in ("light", "external_light"):
                cmd = AupuCommand(**{command.property: bool(command.value)})
                expect_k, expect_v = command.property, bool(command.value)
            else:
                mode_v = 2 if command.action_type == "device_on" else 0
                cmd = AupuCommand(mode=mode_v)
                expect_k, expect_v = "mode", mode_v
            res = await self.controller.command(cmd)
            ok = isinstance(res, dict) and matches_readback(res.get(expect_k), expect_v)
            return ActionResult(
                ok=ok,
                confirmed=ok,
                device_id=command.device_id,
                code="OK" if ok else "UNCONFIRMED",
                error="" if ok else "浴霸回读不匹配",
                state=res if isinstance(res, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class OppleLightAdapter(BaseDeviceAdapter):
    adapter_id = "opple_light"
    brand = "opple"
    protocol = "opple_lan_udp"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("opple", force=False)
        return [
            UnifiedDevice(
                device_id="opple",
                name="欧普智能照明",
                device_type="light",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status()
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(
            online=online,
            reported=raw if online else {},
            cached={} if online else raw,
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": bool(raw.get("online")),
            "power": raw.get("power"),
            "brightness": raw.get("brightness"),
            "color_temperature": raw.get("color_temperature"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.opple import OppleCommand

        try:
            if command.action_type == "device_on":
                field, v = "power", True
            elif command.action_type == "device_off":
                field, v = "power", False
            else:
                field = command.property or "power"
                v = bool(command.value) if field == "power" else int(command.value)
            res = await self.controller.command(OppleCommand(**{field: v}))
            ok = isinstance(res, dict) and matches_readback(res.get(field), v)
            return ActionResult(
                ok=ok,
                confirmed=ok,
                device_id=command.device_id,
                code="OK" if ok else "UNCONFIRMED",
                error="" if ok else "欧普灯具回读未确认",
                state=res if isinstance(res, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class MijiaPlugAdapter(BaseDeviceAdapter):
    adapter_id = "mijia_plug"
    brand = "xiaomi"
    protocol = "miio_lan_udp"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("plug", force=False)
        return [
            UnifiedDevice(
                device_id="plug",
                name="米家智能插座",
                device_type="plug",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status()
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(
            online=online,
            reported=raw if online else {},
            cached={} if online else raw,
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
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

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.plug import PlugCommand

        try:
            val = (
                True
                if command.action_type == "device_on"
                else (False if command.action_type == "device_off" else bool(command.value))
            )
            res = await self.controller.command(PlugCommand(on=val))
            observed = res.get("on") if isinstance(res, dict) and "on" in res else (res.get("power") if isinstance(res, dict) else None)
            ok = matches_readback(observed, val)
            return ActionResult(
                ok=ok,
                confirmed=ok,
                device_id=command.device_id,
                code="OK" if ok else "UNCONFIRMED",
                error="" if ok else "插座回读不匹配",
                state=res if isinstance(res, dict) else {},
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class SonyTVAdapter(BaseDeviceAdapter):
    retry_writes = False
    adapter_id = "sony_tv"
    brand = "sony"
    protocol = "bravia_ip_http"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("tv", force=False)
        return [
            UnifiedDevice(
                device_id="tv",
                name="索尼电视",
                device_type="tv",
                brand=self.brand,
                protocol=self.protocol,
                state=snap,
            )
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status()
        online = bool(raw.get("online") or raw.get("reachable"))
        return DeviceStateSnapshot(
            online=online,
            reported=raw if online else {},
            cached={} if online else raw,
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": bool(raw.get("online") or raw.get("reachable")),
            "power": bool(raw.get("power")),
            "volume": raw.get("volume"),
            "mute": raw.get("mute"),
            "input_uri": raw.get("input_uri"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.sony import TVCommand

        prop = command.property
        try:
            if command.action_type in ("device_on", "device_off") or prop == "power":
                val = True if command.action_type == "device_on" else (False if command.action_type == "device_off" else bool(command.value))
                res = await self.controller.set_power_verified(val)
                ok = isinstance(res, dict) and matches_readback(res.get("power"), val)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视电源回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "volume":
                vol = int(command.value)
                res = await self.controller.command(TVCommand(volume=vol))
                confirmed = isinstance(res, dict) and matches_readback(res.get("volume"), vol)
                ok = isinstance(res, dict) and (res.get("volume") is None or confirmed)
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视音量回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "mute":
                muted = bool(command.value)
                res = await self.controller.command(TVCommand(mute=muted))
                confirmed = isinstance(res, dict) and matches_readback(res.get("mute"), muted)
                ok = isinstance(res, dict) and (res.get("mute") is None or confirmed)
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视静音回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "launch_app":
                res = await self.controller.launch_app(_norm(command.value))
                ok = isinstance(res, dict) and not res.get("error")
                foreground = res.get("foreground") if ok else None
                confirmed = bool(ok and res.get("package") and isinstance(foreground, dict)
                                 and foreground.get("package") == res["package"])
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "电视启动应用失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "input_uri":
                uri = str(command.value or "").strip()
                res = await self.controller.command(TVCommand(input_uri=uri))
                ok = isinstance(res, dict) and not res.get("error")
                confirmed = ok and (res.get("input_uri") == uri if res.get("input_uri") else False)
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "电视切换信号源失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "remote":
                res = await self.controller.command(TVCommand(remote=_norm(command.value)))
                ok = isinstance(res, dict) and not res.get("error")
                return ActionResult(ok=ok, confirmed=False, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "电视遥控指令失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="UNSUPPORTED_PROPERTY", error=f"电视不支持属性 {prop}", duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class AilinkKitchenAdapter(BaseDeviceAdapter):
    retry_writes = False
    adapter_id = "ailink_kitchen"
    brand = "aosmith_ailink"
    protocol = "ailink_cloud_http"

    def __init__(self, range_hood: Any, steam_oven: Any) -> None:
        self.range_hood = range_hood
        self.steam_oven = steam_oven

    async def list_devices(self) -> list[UnifiedDevice]:
        hood_snap = await self.read_state("hood", force=False)
        oven_snap = await self.read_state("oven", force=False)
        return [
            UnifiedDevice(device_id="hood", name="油烟机", device_type="range_hood", brand=self.brand, protocol=self.protocol, state=hood_snap),
            UnifiedDevice(device_id="oven", name="蒸烤箱", device_type="steam_oven", brand=self.brand, protocol=self.protocol, state=oven_snap),
        ]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        ctrl = self.range_hood if device_id == "hood" else self.steam_oven
        raw = await ctrl.status()
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(
            online=online,
            cached=raw,
            source=StateSource.CACHED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        if device_id == "hood":
            return {
                "online": bool(raw.get("online")),
                "power": bool(raw.get("power")),
                "light": bool(raw.get("light")),
                "wind_speed": raw.get("wind_speed") if raw.get("wind_speed") is not None else raw.get("fan_speed"),
                "delay_minutes": raw.get("delay_minutes"),
                "linkage": raw.get("linkage"),
                "cleaning_lock": raw.get("cleaning_lock"),
            }
        return {
            "online": bool(raw.get("online")),
            "power": bool(raw.get("power")),
            "door_open": bool(raw.get("door_open")),
            "device_status": raw.get("device_status"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.ailink_kitchen import RangeHoodCommand, SteamOvenCommand

        try:
            if command.device_id == "hood":
                if command.action_type == "device_on":
                    field, v = "power", True
                elif command.action_type == "device_off":
                    field, v = "power", False
                else:
                    field = command.property or "power"
                    v = bool(command.value) if field in ("power", "light", "linkage", "cleaning_lock") else int(command.value)
                res = await self.range_hood.command(RangeHoodCommand(**{field: v}))
                ok = isinstance(res, dict) and matches_readback(res.get(field), v)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "油烟机回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if command.device_id == "oven":
                # Never expose scheduled cooking through the generic automation action list.
                if isinstance(command, ClaimedScheduleCommand) and command.action_type == "scheduled_cook":
                    p = command.params
                    cmd = SteamOvenCommand(action="start", work_model=p["work_model"],
                                           temperature=p["temperature"], minutes=p["minutes"])
                    res = await self.steam_oven.command(cmd)
                    ok = (_command_accepted(res) and not res.get("door_open")
                          and matches_readback(res.get("device_status"), 1)
                          and ("work_model" not in res or matches_readback(res["work_model"], cmd.work_model)))
                    return ActionResult(ok, ok, command.device_id, code="OK" if ok else "UNCONFIRMED",
                                        error="" if ok else "蒸烤箱回读未确认启动")
                act = "power_off" if command.action_type == "device_off" else str(command.value or (command.params or {}).get("action") or "")
                if act not in allowed_option_values("oven", "action"):
                    return ActionResult(False, False, command.device_id, code="UNSUPPORTED_ACTION", error=f"蒸烤箱不支持动作 {act}")
                res = await self.steam_oven.command(SteamOvenCommand(action=act))
                field, expected = {
                    "power_off": ("power", False), "power_on": ("power", True),
                    "light_on": ("light", True), "light_off": ("light", False),
                    "pause": ("device_status", 2), "resume": ("device_status", 1),
                    "stop": ("device_status", 0),
                }[act]
                confirmed = (isinstance(res, dict) and res.get("online") is not False
                             and matches_readback(res.get(field), expected))
                return ActionResult(ok=confirmed, confirmed=confirmed, device_id=command.device_id, code="OK" if confirmed else "UNCONFIRMED", error="" if confirmed else "蒸烤箱回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="UNKNOWN_DEVICE", error=f"未知厨电设备 {command.device_id}", duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


def _command_accepted(response: Any) -> bool:
    return (isinstance(response, dict) and bool(response) and not response.get("error")
            and response.get("ok") is not False and response.get("online") is not False)


class DreameVacuumAdapter(BaseDeviceAdapter):
    # Status codes reported by app.dreame.STATE_NAMES. Transient actions may have no readback.
    _target_states = {
        "start": (1, 7, 12, "cleaning"), "pause": (3,), "charge": (5, 6, 13),
        "stop": (2,), "auto_empty": (22,), "wash_mop": (9,), "dry_mop": (8,),
    }
    retry_writes = False
    adapter_id = "dreame_vacuum"
    brand = "dreame"
    protocol = "dreame_cloud_http"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("dreame", force=False)
        return [UnifiedDevice(device_id="dreame", name="追觅扫地机器人", device_type="vacuum", brand=self.brand, protocol=self.protocol, state=snap)]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status()
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(online=online, cached=raw, source=StateSource.CACHED if online else StateSource.UNKNOWN, error=raw.get("error"))

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": bool(raw.get("online")),
            "state": raw.get("state") or raw.get("status_text"),
            "battery": raw.get("battery"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.dreame import DreameCommand

        try:
            act = str(command.value or (command.params or {}).get("action") or "charge")
            res = await self.controller.command(DreameCommand(action=act))
            ok = _command_accepted(res)
            confirmed = ok and res.get("state") in self._target_states.get(act, ())
            return ActionResult(
                ok=ok, confirmed=confirmed, device_id=command.device_id,
                code="OK" if ok else "ERROR", error="" if ok else "追觅指令失败",
                state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class HotataDryerAdapter(BaseDeviceAdapter):
    retry_writes = False
    adapter_id = "hotata_dryer"
    brand = "hotata"
    protocol = "hotata_cloud_http"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("hotata", force=False)
        return [UnifiedDevice(device_id="hotata", name="好太太晾衣机", device_type="dryer", brand=self.brand, protocol=self.protocol, state=snap)]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status(force=False)
        online = bool(raw.get("online"))
        return DeviceStateSnapshot(online=online, cached=raw, source=StateSource.CACHED if online else StateSource.UNKNOWN, error=raw.get("error"))

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": bool(raw.get("online")),
            "light": raw.get("light"),
            "disinfection": raw.get("disinfection"),
            "motor_mode": raw.get("motor_mode"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.hotata import HotataCommand

        try:
            if command.property in ("light", "disinfection"):
                enabled = bool(command.value)
                res = await self.controller.command(HotataCommand(action=command.property, enabled=enabled))
                ok = _command_accepted(res) and matches_readback(res.get(command.property), enabled)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "晾衣机回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            act = _norm(command.value or (command.params or {}).get("action"))
            if act not in allowed_option_values("hotata", "action"):
                return ActionResult(False, False, command.device_id, code="UNSUPPORTED_ACTION", error=f"晾衣机不支持动作 {act}")
            res = await self.controller.command(HotataCommand(action=act))
            ok = _command_accepted(res)
            target = {"stop": 0, "up": 1, "down": 2}.get(act)
            confirmed = ok and target is not None and matches_readback(res.get("motor_mode"), target)
            return ActionResult(
                ok=ok, confirmed=confirmed, device_id=command.device_id,
                code="OK" if ok else "ERROR", error="" if ok else "晾衣机指令失败",
                state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class EzvizCameraAdapter(BaseDeviceAdapter):
    retry_writes = False
    adapter_id = "ezviz_camera"
    brand = "ezviz"
    protocol = "ezviz_hybrid_rtsp_cloud"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        raw = await self.controller.status()
        cams = raw.get("cameras") if isinstance(raw.get("cameras"), list) else []
        out: list[UnifiedDevice] = []
        for c in cams:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            cid = str(c["id"])
            out.append(
                UnifiedDevice(
                    device_id=f"ezviz:{cid}",
                    name=str(c.get("name") or cid),
                    device_type="camera",
                    brand=self.brand,
                    model=str(c.get("model") or ""),
                    vendor_device_id=str(c.get("device_serial") or cid),
                    protocol=self.protocol,
                    capabilities=dict(c.get("capabilities") or {}),
                    state=DeviceStateSnapshot(
                        online=bool(c.get("online")),
                        cached=c,
                        source=StateSource.CACHED,
                    ),
                )
            )
        return out

    async def refresh_capabilities(self) -> bool:
        await self.controller.cloud.sync(self.controller.cameras, force=False)
        return True

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = await self.controller.status(force_cloud=force)
        cams = raw.get("cameras") if isinstance(raw.get("cameras"), list) else []
        if device_id == "ezviz":
            online_cnt = sum(1 for c in cams if isinstance(c, dict) and c.get("online"))
            return DeviceStateSnapshot(
                online=bool(raw.get("configured")),
                cached={"online_count": online_cnt, "total_count": len(cams)},
                source=StateSource.CACHED,
            )
        cam_id = device_id.split(":", 1)[1] if ":" in device_id else device_id
        target = next((c for c in cams if isinstance(c, dict) and c.get("id") == cam_id), None)
        if not target:
            return DeviceStateSnapshot(online=False, source=StateSource.UNKNOWN)
        if force and (target.get("online") is not True or target.get("cloud_online") is not True
                      or any(target.get(key) for key in ("stale", "cached", "from_cache"))
                      or type(target.get("privacy_revision")) is not int or type(target.get("privacy_mask")) is not bool):
            # Local reachability or a cached cloud payload is not privacy evidence.
            return DeviceStateSnapshot(
                online=target.get("online") is True,
                cached={**target, "privacy_mask": None, "privacy_revision": None},
                source=StateSource.UNKNOWN,
            )
        return DeviceStateSnapshot(
            online=bool(target.get("online")),
            reported=target if force else {},
            cached=target if not force else {},
            source=StateSource.REPORTED if force else StateSource.CACHED,
        )

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        if device_id == "ezviz":
            total = raw["total_count"]
            return {**raw, "all_online": total > 0 and raw["online_count"] == total}
        if not snapshot.reported and not snapshot.cached:
            return {"online": False}
        events = self.controller.cloud.store.list_events(camera_id=device_id.split(":", 1)[1], limit=1)
        return {
            "online": raw["online"],
            "cloud_online": raw.get("cloud_online"),
            "privacy_mask": raw.get("privacy_mask"),
            "privacy_revision": snapshot.reported.get("privacy_revision"),
            "defence": raw.get("defence"),
            "indicator_light": raw.get("indicator_light"),
            "sd_card_ok": raw.get("sd_card_ok"),
            "last_event_type": events[0].get("event_type") if events else None,
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        if command.device_id == "ezviz":
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="READ_ONLY", error="聚合节点不支持控制，请指定具体摄像头", duration_ms=0)
        cam_id = command.device_id.split(":", 1)[1] if ":" in command.device_id else command.device_id
        field = command.property or ""
        try:
            cam = self.controller._get_camera(cam_id)
            await self.controller.cloud.sync(self.controller.cameras, force=False)
            if field in ("preset_index", "capture") and (
                self.controller.cloud.is_privacy_enabled(cam_id)
                or self.controller.cloud.camera_cloud_info(cam_id).get("privacy_mask") is True
            ):
                return ActionResult(False, False, command.device_id, code="PRIVACY_LOCKED", error="镜头遮蔽中，禁止抓拍或移动云台")
            if field == "privacy_mask":
                from app.automation.ownership import dispatch_allowed

                if type(command.value) is not bool:
                    return ActionResult(False, False, command.device_id, code="INVALID_VALUE", error="隐私遮蔽必须为布尔值")
                if not dispatch_allowed():
                    return ActionResult(False, False, command.device_id, code="STALE_ACTION", error="操作已被接管或作废")
                ack = await self.controller.cloud.set_privacy(cam_id, cam.name, command.value)
                ok = isinstance(ack, dict) and ack.get("ok") is True
                state = {"privacy_mask": None, "privacy_revision": None}
                confirm = getattr(self.controller, "confirm_privacy", None)
                if ok and confirm is not None:
                    state = await confirm(cam_id, command.value, ack)
                confirmed = (ok and state.get("confirmed") is True and state.get("privacy_mask") is command.value
                             and state.get("online") is True and state.get("cloud_online") is True
                             and type(state.get("privacy_revision")) is int)
                return ActionResult(
                    ok, confirmed, command.device_id, code="OK" if confirmed else ("UNCONFIRMED" if ok else "ERROR"),
                    error="" if confirmed else ("隐私遮蔽状态未确认" if ok else "隐私遮蔽设置失败"),
                    state=state, duration_ms=int((time.monotonic() - started) * 1000),
                )
            elif field == "defence":
                res = await self.controller.cloud.set_defence(cam_id, cam.name, bool(command.value))
            elif field == "indicator_light":
                res = await self.controller.cloud.set_indicator_light(cam_id, bool(command.value))
            elif field == "preset_index":
                res = await self.controller.cloud.move_preset(cam_id, int(command.value))
            elif field == "capture":
                res = await self.controller.capture_and_save(cam_id, quality="hd", note="自动化/定时抓拍")
                ok = isinstance(res, dict) and bool(res.get("id"))
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "抓拍失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            else:
                return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="UNSUPPORTED_PROPERTY", error=f"摄像头不支持属性 {field}", duration_ms=int((time.monotonic() - started) * 1000))
            ok = bool(res.get("ok")) if isinstance(res, dict) else False
            return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else f"摄像头设置 {field} 失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            if getattr(exc, "code", None) == "STALE_ACTION":
                return ActionResult(False, False, command.device_id, code="STALE_ACTION", error="操作已被接管或作废")
            return _err_result(command.device_id, exc, started)


class XiaomiScaleAdapter(BaseDeviceAdapter):
    adapter_id = "xiaomi_scale"
    brand = "xiaomi"
    protocol = "ble_passive_scan"

    def __init__(self, controller: Any) -> None:
        self.controller = controller

    async def list_devices(self) -> list[UnifiedDevice]:
        snap = await self.read_state("xiaomi-scale", force=False)
        return [UnifiedDevice(device_id="xiaomi-scale", name="小米体脂秤", device_type="scale", brand=self.brand, protocol=self.protocol, state=snap)]

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        raw = self.controller.summary()
        return DeviceStateSnapshot(online=True, cached=raw, source=StateSource.CACHED)

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": True,
            "latest_kg": raw.get("latest_kg"),
            "count": raw.get("count", 0),
            "latest_at": raw.get("latest_at"),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        return ActionResult(
            ok=False,
            confirmed=False,
            device_id=command.device_id,
            code="READ_ONLY",
            error="小米体脂秤为只读传感器设备，不支持控制指令",
            duration_ms=0,
        )


def register_platform_adapters(container: Any, *, controllers: Any = None) -> None:
    """Instantiate and register all brand adapters into ``container.adapter_registry``."""
    reg = container.adapter_registry
    services = container if controllers is None else controllers
    if (ctrl := getattr(services, "water_heater", None)) is not None:
        reg.register(HuaweiWaterHeaterAdapter(ctrl), device_ids=("water-heater",))
    if (ctrl := getattr(services, "purifier", None)) is not None:
        reg.register(AOSmithPurifierAdapter(ctrl), device_ids=("purifier",))
    if (ctrl := getattr(services, "aupu", None)) is not None:
        reg.register(AupuBathHeaterAdapter(ctrl), device_ids=("aupu",))
    if (ctrl := getattr(services, "opple_light", None) or getattr(services, "opple", None)) is not None:
        reg.register(OppleLightAdapter(ctrl), device_ids=("opple",))
    if (ctrl := getattr(services, "plug", None)) is not None:
        reg.register(MijiaPlugAdapter(ctrl), device_ids=("plug",))
    if (ctrl := getattr(services, "sony_tv", None)) is not None:
        reg.register(SonyTVAdapter(ctrl), device_ids=("tv",))
    hood = getattr(services, "range_hood", None)
    oven = getattr(services, "steam_oven", None)
    if hood is not None or oven is not None:
        reg.register(AilinkKitchenAdapter(hood, oven), device_ids=("hood", "oven"))
    if (ctrl := getattr(services, "dreame", None)) is not None:
        reg.register(DreameVacuumAdapter(ctrl), device_ids=("dreame",))
    if (ctrl := getattr(services, "hotata", None)) is not None:
        reg.register(HotataDryerAdapter(ctrl), device_ids=("hotata",))
    if (ctrl := getattr(services, "ezviz", None)) is not None:
        reg.register(EzvizCameraAdapter(ctrl), device_ids=("ezviz",), prefixes=("ezviz:",))
    if (ctrl := getattr(services, "xiaomi_scale", None)) is not None:
        reg.register(XiaomiScaleAdapter(ctrl), device_ids=("xiaomi-scale",))
    if (ctrl := getattr(services, "smart_lock", None)) is not None:
        from app.smart_lock.adapter import SmartLockAdapter
        reg.register(SmartLockAdapter(ctrl), device_ids=("lock",), prefixes=("lock:",))


def platform_health(container: Any, ac_total: int, ac_online: int) -> dict[str, int]:
    """Count registered endpoints, not adapters. No polling or vendor payloads."""
    keys = container.adapter_registry.registered_device_ids(exclude=container.gree_adapter)
    if "ezviz" in keys:
        keys.remove("ezviz")
        keys.update(f"ezviz:{cam.camera_id}" for cam in container.ezviz.cameras)
    if container.range_hood is None:
        keys.discard("hood")
    if container.steam_oven is None:
        keys.discard("oven")
    samples = container.alert_monitor.cached_connectivity()
    online = ac_online + sum(samples.get(key) is True for key in keys)
    offline = ac_total - ac_online + sum(samples.get(key) is False for key in keys)
    total = ac_total + len(keys)
    return {"device_count": total, "online_count": online, "offline_count": offline,
            "unknown_count": total - online - offline}


def isolated_executor(controllers: Any):
    """Compatibility for callers supplying just controllers; never use live singletons."""
    from app.adapters.gree.ac import GreeACAdapter
    from app.core.container import AppContainer

    isolated = AppContainer()
    if (registry := getattr(controllers, "registry", None)) is not None:
        isolated.adapter_registry.register(GreeACAdapter(registry), prefixes=("ac:",))
    register_platform_adapters(isolated, controllers=controllers)
    return isolated.device_executor
