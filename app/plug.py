from __future__ import annotations

import asyncio
import time
import json
import os
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app import realtime
from app.aupu import AupuController
from app.miio_identity import AupuError, reachable_ip, read_properties, select_device
from app.core.logging import get_logger

logger = get_logger("plug")


PLUG_IP = os.getenv("MIJIA_PLUG_IP", "192.168.0.145")
PLUG_MAC = os.getenv("MIJIA_PLUG_MAC", "8c:d0:b2:ba:70:fe").lower()
PLUG_MODEL = "cuco.plug.v3"
PLUG_NAME = "米家智能插座 3"

PROPERTIES = {
    "on": {"did": "switch:on", "siid": 2, "piid": 1},
    "default_power_state": {
        "did": "switch:default-power-on-state",
        "siid": 2,
        "piid": 2,
    },
    "fault": {"did": "switch:fault", "siid": 2, "piid": 3},
    "physical_lock": {
        "did": "physical-controls-locked",
        "siid": 7,
        "piid": 1,
    },
    "energy_raw": {
        "did": "power-consumption:power-consumption",
        "siid": 11,
        "piid": 1,
    },
    "electric_power": {
        "did": "power-consumption:electric-power",
        "siid": 11,
        "piid": 2,
    },
    "on_off_count": {"did": "on-off-count:on-off-count", "siid": 12, "piid": 1},
    "temperature": {"did": "on-off-count:temperature", "siid": 12, "piid": 2},
    "indicator_light": {
        "did": "indicator-light:on",
        "siid": 13,
        "piid": 1,
    },
    "charging_protection": {
        "did": "charging-protection:on",
        "siid": 4,
        "piid": 1,
    },
    "max_power_limit": {
        "did": "max-power-limit:on",
        "siid": 9,
        "piid": 1,
    },
    "max_power": {
        "did": "max-power-limit:power",
        "siid": 9,
        "piid": 2,
    },
}

FAULT_LABELS = {0: "正常", 1: "过温", 2: "过载"}
DEFAULT_POWER_LABELS = {0: "恢复断电前状态", 1: "上电打开", 2: "上电关闭"}


class PlugCommand(BaseModel):
    on: bool | None = None
    default_power_state: int | None = Field(default=None, ge=0, le=2)
    physical_lock: bool | None = None
    indicator_light: bool | None = None
    charging_protection: bool | None = None
    max_power_limit: bool | None = None
    max_power: int | None = Field(default=None, ge=1500, le=2500, multiple_of=100)


class PlugController:
    def __init__(self) -> None:
        data_dir = Path(
            (os.getenv("SMARTHOME_DATA_DIR") or os.getenv(
                "GREE_DATA_DIR",
                str(Path(__file__).resolve().parent.parent / "data"),
            ))
        )
        self.path = data_dir / "plug.json"
        self.lock = asyncio.Lock()
        self._status_cache: tuple[float, dict[str, Any]] | None = None

    def _load_config(self) -> dict[str, Any]:
        token = os.getenv("MIJIA_PLUG_TOKEN", "").strip()
        if token:
            return {"token": token, "ip": PLUG_IP, "model": PLUG_MODEL}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_config(self, device: dict[str, Any]) -> None:
        raw_token = device.get("token")
        token = raw_token.hex() if isinstance(raw_token, bytes) else str(raw_token or "")
        if len(token) != 32:
            raise AupuError("米家未返回智能插座的有效本地令牌")
        payload = {
            "ip": PLUG_IP,
            "mac": PLUG_MAC,
            "model": str(device.get("model") or PLUG_MODEL),
            "did": str(device.get("did") or ""),
            "token": token,
            "locale": str(device.get("locale") or "cn"),
            "bound_at": int(time.time()),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            os.chmod(temporary, 0o600)
        except OSError as fallback_error:
            logger.debug("temporary file permissions: %s", type(fallback_error).__name__)
        temporary.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError as fallback_error:
            logger.debug("saved file permissions: %s", type(fallback_error).__name__)

    def bind_from_cloud(self, devices: Any, locale: str) -> bool:
        selected = select_device(devices, locale, PLUG_MAC, PLUG_MODEL, self._load_config())
        if selected is None:
            return False
        self._save_config(selected)
        return True

    @staticmethod
    def _base(configured: bool, online: bool, ip: str = PLUG_IP) -> dict[str, Any]:
        return {
            "configured": configured,
            "online": online,
            "ip": ip,
            "name": PLUG_NAME,
            "model": "智能插座 3",
            "miot_model": PLUG_MODEL,
        }

    def _read(self, config: dict[str, Any]) -> dict[str, Any]:
        try:
            result = AupuController._miio_send(
                PLUG_IP,
                config,
                "get_properties",
                [dict(value) for value in PROPERTIES.values()],
                mac=PLUG_MAC,
                model=PLUG_MODEL,
            )
        except AupuError as exc:
            raise AupuError("智能插座暂时无法响应，请稍后重试") from exc
        if not isinstance(result, list):
            raise AupuError("智能插座返回了无法识别的状态")
        values = read_properties(PROPERTIES, result)
        if values.get("on") not in (False, True):
            raise AupuError("插座未返回有效的开关状态")
        fault = int(values.get("fault", 0))
        default_state = int(values.get("default_power_state", 0))
        energy_raw = values.get("energy_raw")
        return {
            **self._base(True, True, config["_verified_ip"]),
            "capabilities": list(values),
            "on": bool(values["on"]),
            "default_power_state": default_state,
            "default_power_state_name": DEFAULT_POWER_LABELS.get(
                default_state,
                str(default_state),
            ),
            "fault": fault,
            "fault_name": FAULT_LABELS.get(fault, f"故障 {fault}"),
            "energy_kwh": (
                round(float(energy_raw) * 0.01, 2)
                if energy_raw is not None
                else None
            ),
            "electric_power": values.get("electric_power"),
            "temperature": values.get("temperature"),
            "on_off_count": values.get("on_off_count"),
            "physical_lock": values.get("physical_lock"),
            "indicator_light": values.get("indicator_light"),
            "charging_protection": values.get("charging_protection"),
            "max_power_limit": values.get("max_power_limit"),
            "max_power": values.get("max_power"),
        }

    async def status(self) -> dict[str, Any]:
        config = self._load_config()
        if not config.get("token"):
            ip = await asyncio.to_thread(reachable_ip, PLUG_MAC, PLUG_IP, PLUG_MODEL)
            return {
                **self._base(False, bool(ip), ip or PLUG_IP),
                "capabilities": [],
                "on": None,
                "fault": None,
                "fault_name": "等待连接米家",
            }
        try:
            async with self.lock:
                if self._status_cache and (time.monotonic() - self._status_cache[0]) < 3.0:
                    return dict(self._status_cache[1])
                try:
                    state = await asyncio.to_thread(self._read, config)
                except AupuError:
                    await asyncio.sleep(0.15)
                    state = await asyncio.to_thread(self._read, config)
                self._status_cache = (time.monotonic(), dict(state))
                return state
        except AupuError as exc:
            return {
                **self._base(True, False),
                "capabilities": [],
                "on": None,
                "fault": None,
                "fault_name": "离线",
                "error": str(exc),
            }

    def _set(self, config: dict[str, Any], payload: PlugCommand) -> None:
        updates = []
        for name in (
            "on",
            "default_power_state",
            "physical_lock",
            "indicator_light",
            "charging_protection",
            "max_power_limit",
            "max_power",
        ):
            value = getattr(payload, name)
            if value is not None:
                updates.append({**PROPERTIES[name], "value": value})
        if not updates:
            raise AupuError("没有可执行的插座操作")
        result = AupuController._miio_send(
            PLUG_IP,
            config,
            "set_properties",
            updates,
            mac=PLUG_MAC,
            model=PLUG_MODEL,
        )
        if not isinstance(result, list) or len(result) != len(updates) or any(
            not isinstance(item, dict) or item.get("code") != 0
            for item in result
        ):
            raise AupuError("智能插座拒绝了本次设置")

    async def command(self, payload: PlugCommand) -> dict[str, Any]:
        async with self.lock:
            self._status_cache = None
            config = self._load_config()
            if not config.get("token"):
                raise AupuError("请先扫码连接米家以获取智能插座本地令牌")
            await asyncio.to_thread(self._set, config, payload)
            requested = payload.model_dump(exclude_none=True)
            # A successful set ACK is not proof the relay switched. Re-read
            # once after a slow transition but never duplicate the write.
            for delay in (0.2, 0.6):
                await asyncio.sleep(delay)
                started = time.time()
                try:
                    state = await asyncio.to_thread(self._read, config)
                except AupuError:
                    continue
                if all(key in state["capabilities"] and state.get(key) == value
                       for key, value in requested.items()):
                    realtime.observe("plug", state, started=started)
                    return state
            raise AupuError("未确认插座已切换到目标状态，请检查实际状态")


plug = PlugController()
