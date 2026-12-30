"""A.O. Smith gas water heater integration via Huawei SmartHome cloud protocol.

Protocol/auth/MQTT layer in ``app/huawei_cloud`` is adapted from
https://github.com/duanyudan86/ha-huawei-smarthome (GPL-3.0).
Passwords are never written to disk or returned by any API.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import hashlib
import json
import os
import secrets
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, StrictBool, StrictInt, model_validator

from app import realtime
from app.huawei_cloud.api.client import SmartHomeDiscoveryApi
from app.huawei_cloud.api.errors import AuthExpiredError, SmartHomeApiError
from app.huawei_cloud.auth.huawei import HuaweiSmartHomeAuthProvider
from app.huawei_cloud.const import (
    OBSERVED_MQTT_FILTER,
    OBSERVED_MQTT_PORT,
    OBSERVED_MQTT_SUBSCRIPTION_QOS,
    PROFILE_CDN_BASE_URL,
    PROFILE_CDN_PATH,
)
from app.huawei_cloud.domain.models import (
    AuthSession,
    ConnectionState,
    MqttConnectionSettings,
    RemoteDeviceDescriptor,
)
from app.huawei_cloud.errors import HuaweiSmartHomeError
from app.huawei_cloud.mqtt.commands import HuaweiCommandGateway, HuaweiCommandRejectedError
from app.huawei_cloud.mqtt.protocol import decode_message
from app.huawei_cloud.mqtt_client import HuaweiMqttClient
from app.core.logging import get_logger

logger = get_logger("water_heater")

WATER_HEATER_IP = os.getenv("WATER_HEATER_IP", "192.168.0.108")
WATER_HEATER_MODEL = os.getenv("WATER_HEATER_MODEL", "JSQ31-VJSAi")
WATER_HEATER_NAME = "A.O.史密斯燃气热水器"

MIN_SAFE_TEMP = 35
MAX_SAFE_TEMP = 60


class WaterHeaterError(RuntimeError):
    """User-facing Huawei SmartHome / water heater error."""


class HuaweiAuthBeginRequest(BaseModel):
    account: str = Field(min_length=3, max_length=128)
    password: str = Field(min_length=1, max_length=128)


class HuaweiAuthSendCodeRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=128)
    channel_key: str = Field(min_length=1, max_length=256)


class HuaweiAuthVerifyRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=128)
    code: str = Field(min_length=4, max_length=16)


class WaterHeaterSelectRequest(BaseModel):
    dev_id: str = Field(min_length=1, max_length=128)


MODE_LABELS: dict[int, str] = {
    0: "标准模式",
    1: "厨房模式",
    2: "夏季淋浴",
    3: "冬季泡澡",
}


class WaterHeaterCommand(BaseModel):
    power: StrictBool | None = None
    target_temperature: StrictInt | None = Field(default=None, ge=MIN_SAFE_TEMP, le=MAX_SAFE_TEMP)
    preheat: StrictBool | None = None
    boost: StrictBool | None = None
    mode: StrictInt | None = Field(default=None, ge=0, le=3)
    auto_off_minutes: StrictInt | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def validate_single_field(self) -> "WaterHeaterCommand":
        provided = [
            name for name in ("power", "target_temperature", "preheat", "boost", "mode")
            if getattr(self, name) is not None
        ]
        if len(provided) != 1:
            raise ValueError("每次只允许修改一项燃气热水器设置")
        if self.auto_off_minutes is not None and self.preheat is not True:
            raise ValueError("自动关闭时长仅支持在开启一键零冷水时设置")
        return self


def _data_dir() -> Path:
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError as fallback_error:
            logger.debug("temporary file cleanup: %s", type(fallback_error).__name__)
        raise


def _parse_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _session_to_dict(session: AuthSession) -> dict[str, Any]:
    return {
        "account": session.account,
        "user_id": session.user_id,
        "service_token": session.service_token,
        "hms_access_token": session.hms_access_token,
        "hms_refresh_token": session.hms_refresh_token,
        "hms_expires_at": session.hms_expires_at.isoformat() if session.hms_expires_at else None,
        "oauth_access_token": session.oauth_access_token,
        "oauth_expires_at": session.oauth_expires_at.isoformat() if session.oauth_expires_at else None,
        "device_id": session.device_id,
        "device_name": session.device_name,
        "pushtmid": session.pushtmid,
        "identity_fingerprint": session.identity_fingerprint,
        "app_id": session.app_id,
        "base_url": session.base_url,
        "home_zone": session.home_zone,
        "oauth_domain": session.oauth_domain,
        "site_domain": session.site_domain,
        "generation": session.generation,
    }


def _session_from_dict(data: dict[str, Any]) -> AuthSession | None:
    if not data.get("user_id") or not data.get("service_token"):
        return None
    return AuthSession(
        account=str(data.get("account") or ""),
        user_id=str(data["user_id"]),
        service_token=str(data["service_token"]),
        hms_access_token=data.get("hms_access_token"),
        hms_refresh_token=data.get("hms_refresh_token"),
        hms_expires_at=_parse_iso(data.get("hms_expires_at")),
        oauth_access_token=data.get("oauth_access_token"),
        oauth_expires_at=_parse_iso(data.get("oauth_expires_at")),
        device_id=str(data.get("device_id") or ""),
        device_name=str(data.get("device_name") or "gree-home"),
        pushtmid=data.get("pushtmid"),
        identity_fingerprint=data.get("identity_fingerprint"),
        app_id=str(data.get("app_id") or "com.huawei.smarthome-ios"),
        base_url=str(data.get("base_url") or "https://smarthome.hicloud.com"),
        home_zone=data.get("home_zone"),
        oauth_domain=data.get("oauth_domain"),
        site_domain=data.get("site_domain"),
        generation=int(data.get("generation") or 0),
    )


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("0", "1", "true", "false"):
        return value.strip().lower() in ("1", "true")
    return None


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _parse_services(services: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Extract normalized water heater state and exact (sid, key) control mappings."""
    power: bool | None = None
    power_map: tuple[str, str, Any, Any] | None = None
    target_temp: int | None = None
    target_temp_map: tuple[str, str] | None = None
    current_temp: float | None = None
    preheat: bool | None = None
    preheat_map: tuple[str, str, Any, Any] | None = None
    fault_code: Any = None
    work_status: Any = None

    power_sids = ("switch", "power", "mainSwitch", "waterHeaterSwitch", "powerSwitch")
    power_keys = ("on", "switch", "power", "powerStatus", "switchStatus")
    target_temp_keys = ("target", "targetTemperature", "setTemperature", "tempSet", "waterTempSet", "temperature", "setTemp")
    cur_temp_keys = ("inlet", "currentTemperature", "curTemp", "outWaterTemp", "waterTemperature", "inWaterTemp", "realTemperature")
    preheat_keys = ("preheat", "zeroColdWater", "on", "enable", "status", "preHeatSwitch", "waterPreheat")
    fault_keys = ("faultCode", "errorCode", "fault", "alarm", "errCode", "code")
    work_keys = ("workStatus", "heatingStatus", "burnStatus", "state", "runState")

    for sid, data in services.items():
        if not isinstance(data, dict):
            continue
        sid_low = sid.lower()
        for key, raw in data.items():
            key_low = key.lower()
            if power is None and (
                sid in power_sids
                or sid_low in ("switch", "power", "mainswitch")
                or (key in power_keys and "preheat" not in sid_low and "cold" not in sid_low and "light" not in sid_low)
            ):
                if key in power_keys or key_low in ("on", "switch", "power", "powerstatus"):
                    b = _as_bool(raw)
                    if b is not None:
                        power = b
                        on_v, off_v = (True, False) if isinstance(raw, bool) else (1, 0)
                        power_map = (sid, key, on_v, off_v)
            if preheat is None and (
                any(tag in sid_low for tag in ("preheat", "cold", "cruise", "recycle"))
                or any(tag in key_low for tag in ("preheat", "zerocold", "coldwater"))
            ):
                if key in preheat_keys or key_low in ("on", "enable", "preheat", "zerocoldwater", "status"):
                    b = _as_bool(raw)
                    if b is not None:
                        preheat = b
                        on_v, off_v = (True, False) if isinstance(raw, bool) else (1, 0)
                        preheat_map = (sid, key, on_v, off_v)
            if current_temp is None and (key in cur_temp_keys or key_low in {k.lower() for k in cur_temp_keys}):
                num = _as_number(raw)
                if num is not None and 0 <= num <= 100:
                    current_temp = int(num) if num.is_integer() else round(num, 1)
            if target_temp is None and ((key in target_temp_keys or key_low in {k.lower() for k in target_temp_keys}) and (key_low != "target" or "temp" in sid_low)):
                if key_low == "temperature" and "current" in sid_low:
                    continue
                num = _as_number(raw)
                if num is not None and 25 <= num <= 75:
                    target_temp = int(round(num))
                    target_temp_map = (sid, key)
            if fault_code is None and ((key in fault_keys and (key_low != "code" or "fault" in sid_low or "err" in sid_low)) or (key_low in {k.lower() for k in fault_keys} and (key_low != "code" or "fault" in sid_low or "err" in sid_low))):
                if str(raw).strip() not in ("", "0", "0.0", "None", "False", "false"):
                    fault_code = raw
            if work_status is None and (key in work_keys or key_low in {k.lower() for k in work_keys}):
                if "switch" not in sid_low and "preheat" not in sid_low:
                    work_status = raw

    # Explicit A.O. Smith 130O service mappings (boost, mode, burning, loop, safety)
    boost: bool | None = None
    boost_map: tuple[str, str, Any, Any] | None = None
    if isinstance(services.get("boost"), dict) and "on" in services["boost"]:
        b = _as_bool(services["boost"]["on"])
        if b is not None:
            boost = b
            on_v, off_v = (True, False) if isinstance(services["boost"]["on"], bool) else (1, 0)
            boost_map = ("boost", "on", on_v, off_v)

    mode_val: int | None = None
    mode_map: tuple[str, str] | None = None
    if isinstance(services.get("mode"), dict) and "mode" in services["mode"]:
        n = _as_number(services["mode"]["mode"])
        if n is not None and 0 <= int(n) <= 3:
            mode_val = int(n)
            mode_map = ("mode", "mode")

    burning = _as_bool((services.get("burningStatus") or {}).get("on"))
    looping = _as_bool((services.get("loopStatus") or {}).get("on"))
    gas_unsafe = _as_bool((services.get("gasSafeStatus") or {}).get("status"))
    machine_fault = _as_bool((services.get("machineSafeStatus") or {}).get("status"))
    if gas_unsafe is True:
        fault_code = "燃气安全告警"
    elif machine_fault is True:
        fault_code = fault_code or "整机故障"

    return {
        "power": power,
        "power_map": power_map,
        "target_temperature": target_temp,
        "target_temp_map": target_temp_map,
        "current_temperature": current_temp,
        "preheat": preheat,
        "preheat_map": preheat_map,
        "boost": boost,
        "boost_map": boost_map,
        "mode": mode_val,
        "mode_map": mode_map,
        "burning": burning,
        "looping": looping,
        "gas_safe": None if gas_unsafe is None else (not gas_unsafe),
        "machine_safe": None if machine_fault is None else (not machine_fault),
        "fault_code": fault_code,
        "work_status": work_status,
    }


def _match_water_heater(
    devices: tuple[RemoteDeviceDescriptor, ...],
    selected_dev_id: str | None,
) -> RemoteDeviceDescriptor | None:
    if not devices:
        return None
    if selected_dev_id:
        for dev in devices:
            if dev.dev_id == selected_dev_id:
                return dev
    wanted_model = WATER_HEATER_MODEL.upper()
    for dev in devices:
        haystack = " ".join(filter(None, (dev.model, dev.name, dev.manufacturer))).upper()
        if wanted_model in haystack or "JSQ31" in haystack or "JSQ" in haystack:
            return dev
    for dev in devices:
        haystack = " ".join(filter(None, (dev.model, dev.name, dev.manufacturer))).lower()
        if "热水器" in haystack or "water" in haystack or "heater" in haystack or "史密斯" in haystack:
            return dev
    if len(devices) == 1:
        return devices[0]
    return None


class WaterHeaterController:
    """Huawei SmartHome cloud controller for the A.O. Smith gas water heater."""

    CACHE_SECONDS = 5.0
    SNAPSHOT_TTL_SECONDS = 300.0
    READBACK_RETRY_DELAYS = (0.6, 0.9, 1.2, 1.5, 1.8)
    LOGIN_TTL_SECONDS = 600.0
    DEDUP_MAX_SIZE = 512
    DEDUP_TTL_SECONDS = 300.0
    DEDUP_FINGERPRINT_TTL_SECONDS = 2.0
    TS_RESET_BACK_SECONDS = 3600.0
    SEQ_RESET_DROP_THRESHOLD = 1000

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self._api = SmartHomeDiscoveryApi(timeout=20.0)
        def connection_changed(_state):
            realtime.emit("system.metrics_updated", "mqtt")

        self._mqtt = HuaweiMqttClient(connect_timeout=20.0, on_state_changed=connection_changed)
        self._gateway = HuaweiCommandGateway(self._mqtt, timeout=12.0)
        self._mqtt.set_message_handler(self._handle_mqtt_message)
        self._mqtt.set_message_meta_handler(self._handle_mqtt_message_meta)
        self._pending_logins: dict[str, dict[str, Any]] = {}
        self._cache: dict[str, Any] | None = None
        self._cache_until = 0.0
        self._last_device: RemoteDeviceDescriptor | None = None
        self._last_discovered: list[dict[str, Any]] = []
        self._last_services: dict[str, dict[str, Any]] = {}
        self._last_mqtt_ts: dict[tuple[str, str], float] = {}
        self._last_mqtt_seq: dict[tuple[str, str], int] = {}
        self._live_state_seen: set[tuple[str, str]] = set()
        self._last_sid_fingerprint: dict[tuple[str, str], tuple[str, float]] = {}
        self._dedup_cache: OrderedDict[str, float] = OrderedDict()
        self._mqtt_stats: dict[str, Any] = {
            "duplicate_count": 0,
            "out_of_order_count": 0,
            "retained_ignored_count": 0,
            "restart_reset_count": 0,
            "command_ack_count": 0,
            "last_message_at": None,
            "last_state_update_at": None,
            "last_command_confirmed_at": None,
            "last_event_kind": None,
            "last_command_phase": None,
        }
        self._last_online: bool = False
        self._last_parsed: dict[str, Any] = {}
        self._snapshot_at: float = 0.0
        self._state_event: asyncio.Event | None = None
        self._state_loop: asyncio.AbstractEventLoop | None = None
        self._auto_off_task: asyncio.Task[None] | None = None
        self._auto_off_deadline: float | None = None
        self._auto_off_armed_at: float = 0.0

    def cancel_auto_off(self) -> None:
        task = self._auto_off_task
        self._auto_off_task = None
        self._auto_off_deadline = None
        self._auto_off_armed_at = 0.0
        if task is not None and not task.done():
            try:
                cur = asyncio.current_task()
            except RuntimeError:
                cur = None
            if task is not cur:
                task.cancel()

    def _schedule_auto_off(self, minutes: int) -> None:
        self.cancel_auto_off()
        now_epoch = time.time()
        deadline = now_epoch + int(minutes) * 60
        self._auto_off_deadline = deadline
        self._auto_off_armed_at = now_epoch
        self._auto_off_task = asyncio.create_task(self._run_auto_off(deadline))

    async def _run_auto_off(self, deadline: float) -> None:
        try:
            delay = max(0.0, deadline - time.time())
            await asyncio.sleep(delay)
            if self._auto_off_deadline != deadline:
                return
            self._auto_off_deadline = None
            self._auto_off_armed_at = 0.0
            self._auto_off_task = None
            try:
                cur = await self.status(force=True)
                if cur.get("preheat") is False:
                    logger.info("water heater auto-off skipped: preheat already off")
                    return
                await self.command(WaterHeaterCommand(preheat=False))
                logger.info("water heater auto-off executed: preheat turned off after countdown")
            except Exception as exc:
                logger.warning("water heater auto-off failed: %s", exc)
        except asyncio.CancelledError:
            return

    def _with_auto_off_meta(self, payload: dict[str, Any], *, from_live_poll: bool = False) -> dict[str, Any]:
        deadline = self._auto_off_deadline
        if deadline is not None:
            now_epoch = time.time()
            if from_live_poll and payload.get("preheat") is False and (now_epoch - self._auto_off_armed_at) > 15.0:
                self.cancel_auto_off()
                deadline = None
            elif deadline <= now_epoch:
                deadline = None
        if deadline is not None:
            remaining = max(0, int(round(deadline - time.time())))
            iso_at = datetime.fromtimestamp(deadline, tz=timezone.utc).isoformat()
            return {
                **payload,
                "preheat_auto_off_at": iso_at,
                "preheat_auto_off_remaining": remaining,
                "mqtt_diagnostics": self.mqtt_diagnostics(),
            }
        return {
            **payload,
            "preheat_auto_off_at": None,
            "preheat_auto_off_remaining": None,
            "mqtt_diagnostics": self.mqtt_diagnostics(),
        }

    def mqtt_diagnostics(self) -> dict[str, Any]:
        """Return sanitized Huawei MQTT connection and reliability diagnostics."""

        base = self._mqtt.diagnostics()
        return {
            **base,
            "last_message_at": self._mqtt_stats["last_message_at"] or base.get("last_message_at"),
            "last_state_update_at": self._mqtt_stats["last_state_update_at"],
            "last_command_confirmed_at": self._mqtt_stats["last_command_confirmed_at"],
            "last_event_kind": self._mqtt_stats["last_event_kind"],
            "last_command_phase": self._mqtt_stats["last_command_phase"],
            "command_ack_count": self._mqtt_stats["command_ack_count"],
            "duplicate_count": self._mqtt_stats["duplicate_count"],
            "out_of_order_count": self._mqtt_stats["out_of_order_count"],
            "retained_ignored_count": self._mqtt_stats["retained_ignored_count"],
            "restart_reset_count": self._mqtt_stats["restart_reset_count"],
            "dedup_cache_size": len(self._dedup_cache),
            "tracked_services": len(self._live_state_seen),
        }

    def _prune_dedup_cache(self, now_mono: float) -> None:
        expired = [k for k, exp in self._dedup_cache.items() if exp <= now_mono]
        for k in expired:
            self._dedup_cache.pop(k, None)
        while len(self._dedup_cache) >= self.DEDUP_MAX_SIZE:
            self._dedup_cache.popitem(last=False)

    def _check_and_record_dedup(
        self,
        dev_id: str,
        msg: Any,
        updates: dict[str, dict[str, Any]],
        now_mono: float,
    ) -> bool:
        """Return True when message is a duplicate and should be skipped."""

        self._prune_dedup_cache(now_mono)
        explicit_key: str | None = None
        ttl = self.DEDUP_TTL_SECONDS
        if msg.message_id:
            explicit_key = f"mid:{dev_id}:{msg.message_id}"
        elif msg.request_id and msg.notify_type:
            explicit_key = f"req:{dev_id}:{msg.notify_type}:{msg.request_id}"
        elif msg.timestamp_seconds is not None or msg.sequence is not None:
            raw = json.dumps(
                {
                    "dev": dev_id,
                    "nt": msg.notify_type,
                    "ts": msg.timestamp_seconds,
                    "seq": msg.sequence,
                    "updates": updates,
                },
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
            explicit_key = f"fp:{dev_id}:{hashlib.sha256(raw).hexdigest()[:24]}"

        if explicit_key is not None:
            exp = self._dedup_cache.get(explicit_key)
            if exp is not None and exp > now_mono:
                self._dedup_cache.move_to_end(explicit_key)
                return True
            self._dedup_cache[explicit_key] = now_mono + ttl
            self._dedup_cache.move_to_end(explicit_key)
            return False

        # No messageId/requestId/timestamp/seq: suppress only consecutive identical
        # bursts per (dev_id, sid) within a short window so on->off->on is preserved.
        all_dup = True
        for sid, data in updates.items():
            key = (dev_id, sid)
            digest = hashlib.sha256(
                json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
            ).hexdigest()[:16]
            prev = self._last_sid_fingerprint.get(key)
            if prev is not None and prev[0] == digest and (now_mono - prev[1]) <= self.DEDUP_FINGERPRINT_TTL_SECONDS:
                continue
            all_dup = False
            self._last_sid_fingerprint[key] = (digest, now_mono)
        return all_dup

    def _handle_mqtt_message_meta(
        self,
        topic: str,
        payload: bytes,
        retained: bool = False,
    ) -> None:
        self._handle_mqtt_message(topic, payload, retained=retained)

    def _handle_mqtt_message(
        self,
        _topic: str,
        payload: bytes,
        *,
        retained: bool = False,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        now_mono = time.monotonic()
        self._mqtt_stats["last_message_at"] = now_iso

        msg = decode_message(payload)
        if msg is None:
            return
        self._mqtt_stats["last_event_kind"] = msg.event_kind

        if msg.event_kind == "command_ack":
            if self._gateway.handle_message(payload):
                self._mqtt_stats["command_ack_count"] += 1
                self._mqtt_stats["last_command_phase"] = "gateway_acked"
            return

        device = self._last_device
        if device is None:
            return
        updates: dict[str, dict[str, Any]] = {}
        src = msg.header.get("from")
        if isinstance(src, str) and f"/devices/{device.dev_id}/services/" in src:
            sid = src.rsplit("/services/", 1)[-1].split("/", 1)[0].strip()
            if sid and "errcode" not in msg.body:
                data = msg.body.get("data") if isinstance(msg.body.get("data"), dict) else dict(msg.body)
                if isinstance(data, dict) and data:
                    updates[sid] = dict(data)
        body_dev = msg.body.get("devId") or msg.header.get("devId")
        if not updates and (body_dev is None or body_dev == device.dev_id):
            raw_svcs = msg.body.get("services")
            if isinstance(raw_svcs, list):
                for item in raw_svcs:
                    if not isinstance(item, dict):
                        continue
                    sid = str(item.get("sid") or item.get("serviceId") or "").strip()
                    data = item.get("data")
                    if sid and isinstance(data, dict):
                        updates[sid] = dict(data)
            elif isinstance(raw_svcs, dict):
                for sid, data in raw_svcs.items():
                    if isinstance(sid, str) and isinstance(data, dict):
                        updates[sid] = dict(data)
        if not updates:
            return

        if self._check_and_record_dedup(device.dev_id, msg, updates, now_mono):
            self._mqtt_stats["duplicate_count"] += 1
            return

        msg_ts = msg.timestamp_seconds
        msg_seq = msg.sequence
        fresh_updates: dict[str, dict[str, Any]] = {}
        for sid, data in updates.items():
            key = (device.dev_id, sid)
            prev_ts = self._last_mqtt_ts.get(key)
            prev_seq = self._last_mqtt_seq.get(key)

            # Retain guard: broker-retained snapshots may initialize cold state,
            # but must not overwrite newer live state already observed.
            if retained and key in self._live_state_seen:
                if not (msg_ts is not None and prev_ts is not None and msg_ts > prev_ts):
                    self._mqtt_stats["retained_ignored_count"] += 1
                    continue

            restarted = False
            if msg_seq is not None and prev_seq is not None:
                if msg_seq < prev_seq:
                    if (prev_seq - msg_seq) >= self.SEQ_RESET_DROP_THRESHOLD:
                        restarted = True
                        self._mqtt_stats["restart_reset_count"] += 1
                    else:
                        self._mqtt_stats["out_of_order_count"] += 1
                        continue
                elif msg_seq == prev_seq and (
                    msg_ts is None or (prev_ts is not None and msg_ts <= prev_ts)
                ):
                    self._mqtt_stats["duplicate_count"] += 1
                    continue

            if not restarted and msg_ts is not None and prev_ts is not None and msg_ts < prev_ts:
                if (prev_ts - msg_ts) >= self.TS_RESET_BACK_SECONDS and (
                    msg_seq is None or prev_seq is None or msg_seq <= 5
                ):
                    restarted = True
                    self._mqtt_stats["restart_reset_count"] += 1
                else:
                    self._mqtt_stats["out_of_order_count"] += 1
                    continue

            if msg_seq is not None:
                self._last_mqtt_seq[key] = msg_seq
            if msg_ts is not None:
                self._last_mqtt_ts[key] = msg_ts
            elif restarted:
                self._last_mqtt_ts.pop(key, None)
            if not retained:
                self._live_state_seen.add(key)
            fresh_updates[sid] = data

        if not fresh_updates:
            return
        updates = fresh_updates

        merged = {sid: dict(vals) for sid, vals in self._last_services.items()}
        for sid, data in updates.items():
            cur = dict(merged.get(sid) or {})
            cur.update(data)
            merged[sid] = cur
        self._last_services = merged
        self._last_online = True
        self._mqtt_stats["last_state_update_at"] = now_iso
        rebuilt = self._build_status(device, True, merged, self._last_discovered)
        self._cache = rebuilt
        self._cache_until = time.monotonic() + self.CACHE_SECONDS
        try:
            from app.automation.engine import automation_engine
            loop_ref = self._state_loop
            if loop_ref is not None and not loop_ref.is_closed():
                from app.telemetry import observe
                loop_ref.call_soon_threadsafe(observe, "water-heater", rebuilt, "cache" if retained else "event")
                loop_ref.call_soon_threadsafe(
                    lambda r=rebuilt: asyncio.create_task(
                        automation_engine.on_device_state_event("water-heater", r, source="mqtt")
                    )
                )
        except Exception as fallback_error:
            logger.debug("automation notification: %s", type(fallback_error).__name__)
        event = self._state_event
        loop = self._state_loop
        if event is not None and loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError as fallback_error:
                logger.debug("MQTT event notification: %s", type(fallback_error).__name__)

    def _store_path(self) -> Path:
        return _data_dir() / "huawei_water_heater.json"

    def _load_store(self) -> dict[str, Any]:
        try:
            data = json.loads(self._store_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}

    def _save_store(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self._store_path(), data)

    def _ensure_identity(self, store: dict[str, Any]) -> tuple[str, str, str]:
        ident = store.setdefault("identity", {})
        if not ident.get("device_id"):
            ident["device_id"] = uuid.uuid4().hex + uuid.uuid4().hex
        if not ident.get("pushtmid"):
            ident["pushtmid"] = secrets.token_hex(32)
        if not ident.get("device_name"):
            ident["device_name"] = "gree-home"
        return str(ident["device_id"]), str(ident["pushtmid"]), str(ident["device_name"])

    def _make_provider(self, store: dict[str, Any]) -> HuaweiSmartHomeAuthProvider:
        device_id, pushtmid, device_name = self._ensure_identity(store)
        return HuaweiSmartHomeAuthProvider(
            device_id=device_id,
            device_name=device_name,
            pushtmid=pushtmid,
            timeout=20.0,
        )

    def _prune_pending_logins(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._pending_logins.items() if now > v["expires_at"]]
        for k in expired:
            self._pending_logins.pop(k, None)

    async def begin_auth(self, payload: HuaweiAuthBeginRequest) -> dict[str, Any]:
        self._prune_pending_logins()
        store = self._load_store()
        provider = self._make_provider(store)
        self._save_store(store)
        try:
            result = await provider.async_begin_login(payload.account.strip(), payload.password)
        except HuaweiSmartHomeError as exc:
            raise WaterHeaterError(self._friendly_auth_error(exc)) from exc

        if result.session is not None:
            await self._save_authenticated_session(store, result.session)
            status = await self.status(force=True)
            return {"status": "authenticated", "water_heater": status}

        if result.challenge is None:
            raise WaterHeaterError("华为云端未返回会话或验证方式，请稍后重试")

        session_id = secrets.token_urlsafe(24)
        self._pending_logins[session_id] = {
            "provider": provider,
            "challenge": result.challenge,
            "expires_at": time.monotonic() + self.LOGIN_TTL_SECONDS,
        }
        return {
            "status": "challenge",
            "session_id": session_id,
            "prompt": result.challenge.prompt,
            "channels": [
                {"key": ch.key, "name": ch.name, "kind": ch.kind, "sent": ch.sent}
                for ch in result.challenge.channels
            ],
        }

    async def send_auth_code(self, payload: HuaweiAuthSendCodeRequest) -> dict[str, Any]:
        self._prune_pending_logins()
        entry = self._pending_logins.get(payload.session_id)
        if not entry:
            raise WaterHeaterError("验证会话已过期，请重新输入华为账号和密码")
        provider: HuaweiSmartHomeAuthProvider = entry["provider"]
        challenge = entry["challenge"]
        matched = next((ch for ch in challenge.channels if ch.key == payload.channel_key), None)
        if matched is None:
            raise WaterHeaterError("无效的验证方式")
        try:
            updated = await provider.async_select_challenge_channel(matched)
        except HuaweiSmartHomeError as exc:
            raise WaterHeaterError(self._friendly_auth_error(exc)) from exc
        entry["challenge"] = updated
        return {
            "sent": True,
            "prompt": updated.prompt,
            "channels": [
                {"key": ch.key, "name": ch.name, "kind": ch.kind, "sent": ch.sent}
                for ch in updated.channels
            ],
        }

    async def verify_auth_code(self, payload: HuaweiAuthVerifyRequest) -> dict[str, Any]:
        self._prune_pending_logins()
        entry = self._pending_logins.get(payload.session_id)
        if not entry:
            raise WaterHeaterError("验证会话已过期，请重新登录")
        provider: HuaweiSmartHomeAuthProvider = entry["provider"]
        try:
            session = await provider.async_complete_challenge(payload.code.strip())
        except HuaweiSmartHomeError as exc:
            raise WaterHeaterError(self._friendly_auth_error(exc)) from exc
        self._pending_logins.pop(payload.session_id, None)
        store = self._load_store()
        await self._save_authenticated_session(store, session)
        status = await self.status(force=True)
        return {"status": "authenticated", "water_heater": status}

    async def logout(self) -> dict[str, Any]:
        async with self.lock:
            store = self._load_store()
            store.pop("session", None)
            store.pop("selected_dev_id", None)
            self._save_store(store)
            self._cache = None
            self._cache_until = 0.0
            self._last_device = None
            self._last_discovered = []
            self._last_services = {}
            self._last_online = False
            self._last_parsed = {}
            self._snapshot_at = 0.0
            self.cancel_auto_off()
            try:
                await self._mqtt.async_stop()
            except Exception as fallback_error:
                logger.debug("MQTT logout cleanup: %s", type(fallback_error).__name__)
        return await self.status(force=True)

    async def select_device(self, dev_id: str) -> dict[str, Any]:
        async with self.lock:
            store = self._load_store()
            store["selected_dev_id"] = dev_id.strip()
            self._save_store(store)
            self._cache = None
            self._cache_until = 0.0
            self._last_device = None
            self._last_services = {}
            self._snapshot_at = 0.0
            self.cancel_auto_off()
        return await self.status(force=True)

    async def _save_authenticated_session(self, store: dict[str, Any], session: AuthSession) -> None:
        device_id, pushtmid, device_name = self._ensure_identity(store)
        enriched = replace(
            session,
            device_id=session.device_id or device_id,
            pushtmid=session.pushtmid or pushtmid,
            device_name=session.device_name or device_name,
        )
        store["session"] = _session_to_dict(enriched)
        self._save_store(store)
        self._cache = None
        self._cache_until = 0.0

    @staticmethod
    def _friendly_auth_error(exc: Exception) -> str:
        ui = getattr(exc, "ui_error", None)
        mapping = {
            "account_not_found": "华为账号不存在，请检查手机号或邮箱",
            "invalid_credentials": "华为账号密码或验证码不正确",
            "code_dispatch_failed": "验证码发送失败，请稍后重试或换用其他验证方式",
            "risk_control": "触发华为安全风控，请先在华为智慧生活 App 确认登录状态后再试",
            "rate_limited": "华为登录尝试过于频繁，请稍后再试",
            "region_not_supported": "暂仅支持中国大陆华为账号",
            "account_verification_required": "需要完成华为账号二次验证",
        }
        if ui in mapping:
            return mapping[ui]
        desc = getattr(exc, "remote_description", None)
        return str(desc or exc)

    async def _ensure_session(self, store: dict[str, Any], *, need_oauth: bool = False) -> AuthSession:
        session = _session_from_dict(store.get("session") or {})
        if session is None:
            raise WaterHeaterError("尚未授权华为智慧生活账号")
        provider = self._make_provider(store)
        changed = False
        if not session.is_hms_valid(margin_seconds=60):
            session = await provider.async_refresh_hms_lite(session)
            changed = True
        if need_oauth and not session.is_oauth_valid(margin_seconds=60):
            session = await provider.async_refresh_oauth(session)
            changed = True
        if changed:
            store["session"] = _session_to_dict(session)
            self._save_store(store)
        return session

    def _fetch_profile_sync(self, prod_id: str) -> dict[str, Any]:
        if not prod_id:
            return {}
        cache_file = _data_dir() / "huawei_profiles" / f"{prod_id}.json"
        try:
            if cache_file.is_file():
                return json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as fallback_error:
            logger.debug("profile cache decode: %s", type(fallback_error).__name__)
        url = f"{PROFILE_CDN_BASE_URL}{PROFILE_CDN_PATH.format(prod_id=prod_id)}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SmartHome/1.0.842"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            if isinstance(data, dict):
                _atomic_write_json(cache_file, data)
                return data
        except Exception as fallback_error:
            logger.debug("profile lookup: %s", type(fallback_error).__name__)
        return {}

    def _base_unconfigured(self, *, error: str | None = None, auth_expired: bool = False) -> dict[str, Any]:
        return {
            "id": "aosmith-gas-water-heater",
            "name": WATER_HEATER_NAME,
            "model": WATER_HEATER_MODEL,
            "ip": WATER_HEATER_IP,
            "platform": "华为智慧生活",
            "reachable": False,
            "cloud_authorized": False,
            "auth_expired": auth_expired,
            "control_ready": False,
            "online": False,
            "capabilities": [],
            "connection": "华为智慧生活云端",
            "status_text": "华为授权已过期，请重新登录" if auth_expired else "等待华为智慧生活账号授权",
            "notice": error or "使用华为智慧生活账号授权后，即可同步燃气热水器状态并远程控制开关与温度。",
            "error": error,
            "discovered_devices": [],
            "control": None,
        }

    async def status(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._cache is not None and now < self._cache_until:
            return self._with_auto_off_meta(self._cache)
        async with self.lock:
            now = time.monotonic()
            if not force and self._cache is not None and now < self._cache_until:
                return self._with_auto_off_meta(self._cache)
            store = self._load_store()
            if not store.get("session"):
                result = self._base_unconfigured()
                self._cache = result
                self._cache_until = now + 5.0
                return result
            try:
                if (
                    self._last_device is not None
                    and (now - self._snapshot_at) < self.SNAPSHOT_TTL_SECONDS
                ):
                    result = await self._poll_dynamic_locked(store)
                else:
                    result = await self._sync_locked(store)
            except (AuthExpiredError, HuaweiSmartHomeError) as exc:
                if isinstance(exc, AuthExpiredError):
                    result = self._base_unconfigured(error="华为智慧生活会话已过期，请重新授权", auth_expired=True)
                else:
                    result = self._base_unconfigured(error=self._friendly_auth_error(exc), auth_expired=False)
                self._cache = result
                self._cache_until = now + 10.0
                return result
            except (SmartHomeApiError, WaterHeaterError, OSError, ValueError) as exc:
                result = {
                    **self._base_unconfigured(error=str(exc)),
                    "cloud_authorized": True,
                    "status_text": "华为云端同步暂时不可用",
                }
                self._cache = result
                self._cache_until = now + 10.0
                return result
            result = self._with_auto_off_meta(result, from_live_poll=True)
            realtime.observe("water-heater", result, started=time.time() - (time.monotonic() - now))
            self._cache = result
            self._cache_until = now + self.CACHE_SECONDS
            return result

    async def _sync_locked(self, store: dict[str, Any]) -> dict[str, Any]:
        session = await self._ensure_session(store, need_oauth=False)
        try:
            snapshot = await self._api.async_get_snapshot(session)
        except AuthExpiredError:
            provider = self._make_provider(store)
            session = await provider.async_refresh_hms_lite(session)
            store["session"] = _session_to_dict(session)
            self._save_store(store)
            snapshot = await self._api.async_get_snapshot(session)

        selected_id = store.get("selected_dev_id")
        device = _match_water_heater(snapshot.devices, selected_id)
        discovered = [
            {
                "dev_id": d.dev_id,
                "name": d.name,
                "model": d.model or "",
                "prod_id": d.prod_id or "",
                "manufacturer": d.manufacturer or "",
                "online": d.online,
                "room": d.room_name or "",
            }
            for d in snapshot.devices
        ]

        if device is None:
            return {
                "id": "aosmith-gas-water-heater",
                "name": WATER_HEATER_NAME,
                "model": WATER_HEATER_MODEL,
                "ip": WATER_HEATER_IP,
                "platform": "华为智慧生活",
                "reachable": False,
                "cloud_authorized": True,
                "auth_expired": False,
                "control_ready": False,
                "online": False,
                "capabilities": [],
                "connection": "华为智慧生活云端",
                "status_text": "已授权华为账号，请选择燃气热水器设备" if discovered else "已授权华为账号，但未发现设备",
                "notice": "若设备名称不含“热水器”或型号，请在下方设备列表中手动绑定一次。",
                "discovered_devices": discovered,
                "control": None,
            }

        services: dict[str, dict[str, Any]] = {
            sid: dict(svc.data) for sid, svc in device.service_states.items()
        }
        online = device.online
        try:
            dyn_list = await self._api.async_get_dynamic_states(
                session, [device.dev_id], home_id=device.home_id
            )
            if dyn_list:
                dyn = dyn_list[0]
                if dyn.online is not None:
                    online = dyn.online
                for sid, svc in dyn.services.items():
                    services[sid] = dict(svc.data)
        except Exception as exc:
            logger.debug("Huawei dynamic state fetch skipped: %s", exc)

        if device.prod_id:
            await asyncio.to_thread(self._fetch_profile_sync, device.prod_id)

        self._last_device = device
        self._last_discovered = discovered
        self._last_services = {sid: dict(vals) for sid, vals in services.items()}
        self._last_online = bool(online)
        self._snapshot_at = time.monotonic()
        return self._build_status(device, bool(online), self._last_services, discovered)

    def _build_status(
        self,
        device: RemoteDeviceDescriptor,
        online: bool,
        services: dict[str, dict[str, Any]],
        discovered: list[dict[str, Any]],
    ) -> dict[str, Any]:
        parsed = _parse_services(services)
        self._last_parsed = parsed

        capabilities = []
        if parsed["power_map"]:
            capabilities.append("power")
        if parsed["target_temp_map"]:
            capabilities.append("target_temperature")
        if parsed["preheat_map"]:
            capabilities.append("preheat")
        if parsed["boost_map"]:
            capabilities.append("boost")
        if parsed["mode_map"]:
            capabilities.append("mode")

        is_online = bool(online)
        has_fault = parsed["fault_code"] is not None
        control_ready = is_online and bool(capabilities) and not has_fault
        block_reason = ""
        if not is_online:
            block_reason = "燃气热水器当前离线，暂不可远程控制"
        elif has_fault:
            block_reason = f"设备存在故障码 ({parsed['fault_code']})，请在设备端检查"
        elif not capabilities:
            block_reason = "已读取设备状态，但尚未识别到可写控制属性"

        return {
            "id": "aosmith-gas-water-heater",
            "dev_id": device.dev_id,
            "prod_id": device.prod_id,
            "name": device.name or WATER_HEATER_NAME,
            "model": device.model or WATER_HEATER_MODEL,
            "room": device.room_name or "",
            "ip": WATER_HEATER_IP,
            "platform": "华为智慧生活",
            "reachable": is_online,
            "cloud_authorized": True,
            "auth_expired": False,
            "online": is_online,
            "control_ready": control_ready,
            "capabilities": capabilities,
            "connection": "华为智慧生活云端",
            "status_text": "华为云端在线" if is_online else "华为云端离线",
            "notice": block_reason or "已接入华为智慧生活云端，支持远程安全控制。",
            "power": parsed["power"],
            "target_temperature": parsed["target_temperature"],
            "current_temperature": parsed["current_temperature"],
            "preheat": parsed["preheat"],
            "boost": parsed["boost"],
            "mode": parsed["mode"],
            "mode_label": MODE_LABELS.get(parsed["mode"], "") if parsed["mode"] is not None else "",
            "burning": parsed["burning"],
            "looping": parsed["looping"],
            "gas_safe": parsed["gas_safe"],
            "machine_safe": parsed["machine_safe"],
            "work_status": parsed["work_status"],
            "fault_code": parsed["fault_code"],
            "min_temperature": MIN_SAFE_TEMP,
            "max_temperature": MAX_SAFE_TEMP,
            "services": {sid: dict(vals) for sid, vals in services.items()},
            "discovered_devices": discovered,
            "control": {
                "can_write": control_ready,
                "reason": block_reason,
                "power": parsed["power"],
                "target_temperature": parsed["target_temperature"],
                "preheat": parsed["preheat"],
                "boost": parsed["boost"],
                "mode": parsed["mode"],
            },
            "mqtt_diagnostics": self.mqtt_diagnostics(),
        }

    async def _poll_dynamic_locked(
        self,
        store: dict[str, Any],
        session: AuthSession | None = None,
    ) -> dict[str, Any]:
        device = self._last_device
        if device is None:
            return await self._sync_locked(store)
        if session is None:
            session = await self._ensure_session(store, need_oauth=False)
        try:
            dyn_list = await self._api.async_get_dynamic_states(
                session, [device.dev_id], home_id=device.home_id
            )
        except AuthExpiredError:
            provider = self._make_provider(store)
            session = await provider.async_refresh_hms_lite(session)
            store["session"] = _session_to_dict(session)
            self._save_store(store)
            dyn_list = await self._api.async_get_dynamic_states(
                session, [device.dev_id], home_id=device.home_id
            )
        except Exception as exc:
            logger.debug("Huawei fast dynamic poll failed, falling back to full sync: %s", exc)
            return await self._sync_locked(store)
        if not dyn_list or not dyn_list[0].services:
            return await self._sync_locked(store)
        dyn = dyn_list[0]
        online = self._last_online if dyn.online is None else bool(dyn.online)
        services = {sid: dict(vals) for sid, vals in self._last_services.items()}
        for sid, svc in dyn.services.items():
            services[sid] = dict(svc.data)
        self._last_services = services
        self._last_online = online
        return self._build_status(device, online, services, self._last_discovered)

    async def _ensure_mqtt_connected(self, session: AuthSession) -> None:
        if self._mqtt.state is ConnectionState.RUNNING:
            return
        await self._api.async_login_message_center(session)
        route = await self._api.async_select_cloud_route(session)
        settings = MqttConnectionSettings(
            broker_host=route.smart_home_host,
            broker_port=OBSERVED_MQTT_PORT,
            client_id=str(uuid.uuid4()).upper(),
            subscription_filters=(OBSERVED_MQTT_FILTER,),
            subscription_qos=OBSERVED_MQTT_SUBSCRIPTION_QOS,
            username=session.user_id,
            password=session.oauth_access_token,
            control_source=session.device_name or "gree-home",
            use_tls=True,
            keepalive=60,
            clean_session=True,
        )
        await self._mqtt.async_start(settings)

    async def start_mqtt_if_authorized(self) -> bool:
        """Start Huawei MQTT push subscription on startup when an OAuth session exists."""
        try:
            async with self.lock:
                store = self._load_store()
                if not store.get("session") and not store.get("oauth_access_token"):
                    return False
                session = await self._ensure_session(store, need_oauth=True)
                await self._ensure_mqtt_connected(session)
                logger.info("Huawei water heater MQTT push connected on startup")
                return True
        except Exception as exc:
            logger.warning("Huawei water heater MQTT startup deferred: %s", exc)
            return False

    async def stop_mqtt(self) -> None:
        try:
            await self._mqtt.async_stop()
        except Exception as exc:
            logger.debug("Huawei water heater MQTT stop ignored: %s", exc)

    async def command(self, payload: WaterHeaterCommand) -> dict[str, Any]:
        async with self.lock:
            store = self._load_store()
            session = await self._ensure_session(store, need_oauth=True)
            if (
                self._last_device is not None
                and (time.monotonic() - self._snapshot_at) < self.SNAPSHOT_TTL_SECONDS
            ):
                current = await self._poll_dynamic_locked(store, session)
            else:
                current = await self._sync_locked(store)
            if not current.get("online") or not self._last_device:
                raise WaterHeaterError("燃气热水器离线或未匹配，未发送指令")
            if current.get("fault_code") is not None:
                raise WaterHeaterError(f"设备存在故障 ({current['fault_code']})，拒绝远程操作")

            sid = ""
            body: dict[str, Any] = {}
            expected_field = ""
            expected_value: Any = None
            if payload.power is not None:
                pmap = self._last_parsed.get("power_map")
                if not pmap:
                    raise WaterHeaterError("未识别到燃气热水器开关属性")
                sid, key, on_v, off_v = pmap
                body = {key: on_v if payload.power else off_v}
                expected_field, expected_value = "power", payload.power
            elif payload.target_temperature is not None:
                tmap = self._last_parsed.get("target_temp_map")
                if not tmap:
                    raise WaterHeaterError("未识别到燃气热水器温度设定属性")
                sid, key = tmap
                body = {key: int(payload.target_temperature)}
                expected_field, expected_value = "target_temperature", int(payload.target_temperature)
            elif payload.preheat is not None:
                hmap = self._last_parsed.get("preheat_map")
                if not hmap:
                    raise WaterHeaterError("该机型未上报零冷水/预热开关属性")
                sid, key, on_v, off_v = hmap
                body = {key: on_v if payload.preheat else off_v}
                expected_field, expected_value = "preheat", payload.preheat
            elif payload.boost is not None:
                bmap = self._last_parsed.get("boost_map")
                if not bmap:
                    raise WaterHeaterError("该机型未上报增压模式属性")
                sid, key, on_v, off_v = bmap
                body = {key: on_v if payload.boost else off_v}
                expected_field, expected_value = "boost", payload.boost
            elif payload.mode is not None:
                mmap = self._last_parsed.get("mode_map")
                if not mmap:
                    raise WaterHeaterError("该机型未上报运行模式属性")
                sid, key = mmap
                body = {key: int(payload.mode)}
                expected_field, expected_value = "mode", int(payload.mode)

            state_event = asyncio.Event()
            self._state_event = state_event
            self._state_loop = asyncio.get_running_loop()
            self._cache = None
            self._cache_until = 0.0
            try:
                try:
                    await self._ensure_mqtt_connected(session)
                    self._mqtt_stats["last_command_phase"] = "published"
                    await self._gateway.async_send(
                        device_id=self._last_device.dev_id,
                        sid=sid,
                        body=body,
                    )
                    self._mqtt_stats["last_command_phase"] = "gateway_acked"
                except HuaweiCommandRejectedError as exc:
                    self._mqtt_stats["last_command_phase"] = "rejected"
                    raise WaterHeaterError(f"华为云端拒绝指令：{exc}") from exc
                except Exception as exc:
                    self._mqtt_stats["last_command_phase"] = "failed"
                    try:
                        await self._mqtt.async_stop()
                    except Exception as fallback_error:
                        logger.debug("MQTT command cleanup: %s", type(fallback_error).__name__)
                    detail = "等待华为云端确认超时" if isinstance(exc, TimeoutError) else (str(exc) or type(exc).__name__)
                    raise WaterHeaterError(f"指令发送失败：{detail}") from exc

                if payload.preheat is True:
                    if payload.auto_off_minutes is not None:
                        self._schedule_auto_off(int(payload.auto_off_minutes))
                    else:
                        self.cancel_auto_off()
                elif payload.preheat is False or payload.power is False:
                    self.cancel_auto_off()

                updated = current
                confirmed = False
                read_started = time.time()
                for delay in self.READBACK_RETRY_DELAYS:
                    if not state_event.is_set():
                        wait_task = asyncio.create_task(state_event.wait())
                        sleep_task = asyncio.create_task(asyncio.sleep(delay))
                        done, pending = await asyncio.wait(
                            {wait_task, sleep_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for task in pending:
                            task.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
                    if state_event.is_set():
                        state_event.clear()
                        if self._cache is not None and self._cache.get(expected_field) == expected_value:
                            updated = self._cache
                            confirmed = True
                            break
                    read_started = time.time()
                    updated = await self._poll_dynamic_locked(store, session)
                    if updated.get(expected_field) == expected_value:
                        confirmed = True
                        break
            finally:
                self._state_event = None
                self._state_loop = None

            if confirmed:
                self._mqtt_stats["last_command_confirmed_at"] = datetime.now(timezone.utc).isoformat()
                self._mqtt_stats["last_command_phase"] = "state_confirmed"
            else:
                self._mqtt_stats["last_command_phase"] = "unconfirmed"
            result = self._with_auto_off_meta({**updated, "command_confirmed": confirmed})
            if confirmed:
                self._cache = result
                self._cache_until = time.monotonic() + self.CACHE_SECONDS
                realtime.observe("water-heater", result, started=read_started)
            else:
                self._cache = None
                self._cache_until = 0.0
            return result


water_heater = WaterHeaterController()
