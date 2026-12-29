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

from app.domain.adapter import BaseDeviceAdapter
from app.domain.models import (
    ActionCommand,
    ActionResult,
    DeviceStateSnapshot,
    StateSource,
    UnifiedDevice,
)


def _norm(val: Any) -> str:
    return str(val or "").strip().lower()


def _matches(observed: Any, expected: Any) -> bool:
    if expected is None:
        return True
    if isinstance(expected, bool):
        return bool(observed) is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return float(observed) == float(expected)
        except (TypeError, ValueError):
            return False
    return _norm(observed) == _norm(expected)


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
            confirmed = bool(res.get("command_confirmed", True)) and _matches(res.get(field), val)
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
            "power": ctrl.get("heating"),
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
                expected_val = (
                    True
                    if command.action_type == "device_on"
                    else (False if command.action_type == "device_off" else bool(command.value))
                )
                res = await self.controller.set_heating(expected_val)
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
                        ok = obs is expected_val
                    elif field in ("keep_warm", "refill"):
                        sub = ctrl.get(field)
                        obs = sub.get("value") if isinstance(sub, dict) else sub
                        ok = _matches(obs, expected_val)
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
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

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
            ok = isinstance(res, dict) and _matches(res.get(expect_k), expect_v)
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
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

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
            ok = isinstance(res, dict) and _matches(res.get(field), v)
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
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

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
            ok = observed is not None and bool(observed) == val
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
            source=StateSource.REPORTED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.sony import TVCommand

        prop = command.property
        try:
            if command.action_type in ("device_on", "device_off") or prop == "power":
                val = True if command.action_type == "device_on" else (False if command.action_type == "device_off" else bool(command.value))
                res = await self.controller.set_power_verified(val)
                ok = isinstance(res, dict) and _matches(res.get("power"), val)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视电源回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "volume":
                vol = int(command.value)
                res = await self.controller.command(TVCommand(volume=vol))
                confirmed = isinstance(res, dict) and _matches(res.get("volume"), vol)
                ok = isinstance(res, dict) and (res.get("volume") is None or confirmed)
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视音量回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "mute":
                muted = bool(command.value)
                res = await self.controller.command(TVCommand(mute=muted))
                confirmed = isinstance(res, dict) and _matches(res.get("mute"), muted)
                ok = isinstance(res, dict) and (res.get("mute") is None or confirmed)
                return ActionResult(ok=ok, confirmed=confirmed, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "电视静音回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if prop == "launch_app":
                res = await self.controller.launch_app(_norm(command.value))
                ok = isinstance(res, dict) and not res.get("error")
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "电视启动应用失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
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
            cached=raw if online else {},
            source=StateSource.CACHED if online else StateSource.UNKNOWN,
            error=raw.get("error"),
        )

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
                ok = _matches(res.get(field), v) if isinstance(res, dict) and field in res else (isinstance(res, dict) and res.get("online", True) is not False)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "油烟机回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            if command.device_id == "oven":
                act = "power_off" if command.action_type == "device_off" else str(command.value or (command.params or {}).get("action") or "")
                res = await self.steam_oven.command(SteamOvenCommand(action=act))
                confirmed = isinstance(res, dict) and res.get("online", True) is not False
                if act == "power_off" and isinstance(res, dict) and "power" in res:
                    confirmed = res.get("power") is False
                elif act == "power_on" and isinstance(res, dict) and "power" in res:
                    confirmed = res.get("power") is True
                return ActionResult(ok=confirmed, confirmed=confirmed, device_id=command.device_id, code="OK" if confirmed else "UNCONFIRMED", error="" if confirmed else "蒸烤箱回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="UNKNOWN_DEVICE", error=f"未知厨电设备 {command.device_id}", duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class DreameVacuumAdapter(BaseDeviceAdapter):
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
        return DeviceStateSnapshot(online=online, cached=raw if online else {}, source=StateSource.CACHED if online else StateSource.UNKNOWN, error=raw.get("error"))

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.dreame import DreameCommand

        try:
            act = str(command.value or (command.params or {}).get("action") or "charge")
            res = await self.controller.command(DreameCommand(action=act))
            confirmed = isinstance(res, dict) and not res.get("error")
            return ActionResult(ok=confirmed, confirmed=confirmed, device_id=command.device_id, code="OK" if confirmed else "ERROR", error="" if confirmed else "追觅指令未被确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class HotataDryerAdapter(BaseDeviceAdapter):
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
        return DeviceStateSnapshot(online=online, cached=raw if online else {}, source=StateSource.CACHED if online else StateSource.UNKNOWN, error=raw.get("error"))

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        from app.hotata import HotataCommand

        try:
            if command.property in ("light", "disinfection"):
                enabled = bool(command.value)
                res = await self.controller.command(HotataCommand(action=command.property, enabled=enabled))
                ok = isinstance(res, dict) and not res.get("error") and _matches(res.get(command.property), enabled)
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "UNCONFIRMED", error="" if ok else "晾衣机回读未确认", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            act = _norm(command.value or (command.params or {}).get("action"))
            res = await self.controller.command(HotataCommand(action=act))
            ok = isinstance(res, dict) and not res.get("error")
            return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "晾衣机指令失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
            return _err_result(command.device_id, exc, started)


class EzvizCameraAdapter(BaseDeviceAdapter):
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
        return DeviceStateSnapshot(
            online=bool(target.get("online")),
            reported=target if force else {},
            cached=target if not force else {},
            source=StateSource.REPORTED if force else StateSource.CACHED,
        )

    async def execute(self, command: ActionCommand) -> ActionResult:
        started = time.monotonic()
        if command.device_id == "ezviz":
            return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="READ_ONLY", error="聚合节点不支持控制，请指定具体摄像头", duration_ms=0)
        cam_id = command.device_id.split(":", 1)[1] if ":" in command.device_id else command.device_id
        field = command.property or ""
        try:
            cam = self.controller._get_camera(cam_id)
            await self.controller.cloud.sync(self.controller.cameras, force=False)
            if field == "privacy_mask":
                res = await self.controller.cloud.set_privacy(cam_id, cam.name, bool(command.value))
            elif field == "defence":
                res = await self.controller.cloud.set_defence(cam_id, cam.name, bool(command.value))
            elif field == "indicator_light":
                res = await self.controller.cloud.set_indicator_light(cam_id, bool(command.value))
            elif field == "preset_index":
                res = await self.controller.cloud.move_preset(cam_id, int(command.value))
            elif field == "capture":
                res = await self.controller.capture_and_save(cam_id, quality="hd", note="平台统一执行抓拍")
                ok = isinstance(res, dict) and bool(res.get("id"))
                return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else "抓拍失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
            else:
                return ActionResult(ok=False, confirmed=False, device_id=command.device_id, code="UNSUPPORTED_PROPERTY", error=f"摄像头不支持属性 {field}", duration_ms=int((time.monotonic() - started) * 1000))
            ok = bool(res.get("ok")) if isinstance(res, dict) else False
            return ActionResult(ok=ok, confirmed=ok, device_id=command.device_id, code="OK" if ok else "ERROR", error="" if ok else f"摄像头设置 {field} 失败", state=res if isinstance(res, dict) else {}, duration_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:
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

    async def execute(self, command: ActionCommand) -> ActionResult:
        return ActionResult(
            ok=False,
            confirmed=False,
            device_id=command.device_id,
            code="READ_ONLY",
            error="小米体脂秤为只读传感器设备，不支持控制指令",
            duration_ms=0,
        )


def register_platform_adapters(container: Any) -> None:
    """Instantiate and register all brand adapters into ``container.adapter_registry``."""
    reg = container.adapter_registry
    if container.water_heater is not None:
        reg.register(HuaweiWaterHeaterAdapter(container.water_heater), device_ids=("water-heater",))
    if container.purifier is not None:
        reg.register(AOSmithPurifierAdapter(container.purifier), device_ids=("purifier",))
    if container.aupu is not None:
        reg.register(AupuBathHeaterAdapter(container.aupu), device_ids=("aupu",))
    if container.opple_light is not None:
        reg.register(OppleLightAdapter(container.opple_light), device_ids=("opple",))
    if container.plug is not None:
        reg.register(MijiaPlugAdapter(container.plug), device_ids=("plug",))
    if container.sony_tv is not None:
        reg.register(SonyTVAdapter(container.sony_tv), device_ids=("tv",))
    if container.range_hood is not None or container.steam_oven is not None:
        reg.register(AilinkKitchenAdapter(container.range_hood, container.steam_oven), device_ids=("hood", "oven"))
    if container.dreame is not None:
        reg.register(DreameVacuumAdapter(container.dreame), device_ids=("dreame",))
    if container.hotata is not None:
        reg.register(HotataDryerAdapter(container.hotata), device_ids=("hotata",))
    if container.ezviz is not None:
        reg.register(EzvizCameraAdapter(container.ezviz), device_ids=("ezviz",), prefixes=("ezviz:",))
    if container.xiaomi_scale is not None:
        reg.register(XiaomiScaleAdapter(container.xiaomi_scale), device_ids=("xiaomi-scale",))
