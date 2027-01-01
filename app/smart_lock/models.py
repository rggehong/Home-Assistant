"""Clean-room domain models, state separation, sanitization, and event normalization for KiwiOT smart locks."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Iterable
from urllib.parse import urlsplit

CST = timezone(timedelta(hours=8))

PHONE_RE = re.compile(r"(?:\+?86)?1[3-9]\d{9}")
ACCESS_TOKEN_QUERY_RE = re.compile(r"(access_token=)[^&\s'\"<>]+", re.IGNORECASE)
SECRET_KV_RE = re.compile(
    r"""((?:access_?token|refresh_?token|password|credential|client_secret|authorization|x-kiwik-client-id)["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:Bearer\s+|Basic\s+)?[^\s,&"'}]+)""",
    re.IGNORECASE,
)


class SmartLockError(RuntimeError):
    """Base error for smart lock subsystem with HTTP status mapping."""

    def __init__(self, message: str, *, code: str = "SMART_LOCK_ERROR", status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class SmartLockAuthError(SmartLockError):
    def __init__(self, message: str, *, code: str = "SMART_LOCK_AUTH_ERROR") -> None:
        super().__init__(message, code=code, status_code=401)


class SmartLockNotFoundError(SmartLockError):
    def __init__(self, message: str, *, code: str = "SMART_LOCK_NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=404)


class SmartLockRateLimitError(SmartLockError):
    def __init__(self, message: str, *, code: str = "SMART_LOCK_RATE_LIMITED") -> None:
        super().__init__(message, code=code, status_code=429)


class ConnectionState(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    SLEEPING = "sleeping"
    UNKNOWN = "unknown"


class LockState(str, Enum):
    LOCKED = "locked"
    UNLOCKED = "unlocked"
    DEADBOLTED = "deadbolted"
    UNKNOWN = "unknown"


class DoorState(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class EventDirection(str, Enum):
    INSIDE = "inside"
    OUTSIDE = "outside"
    REMOTE = "remote"
    UNKNOWN = "unknown"


USER_TYPE_MAP: dict[Any, str] = {
    0: "INDOOR",
    "0": "INDOOR",
    "INDOOR": "INDOOR",
    1: "FINGERPRINT",
    "1": "FINGERPRINT",
    "FINGERPRINT": "FINGERPRINT",
    2: "PASSWORD",
    "2": "PASSWORD",
    "PASSWORD": "PASSWORD",
    3: "CARD",
    "3": "CARD",
    "CARD": "CARD",
    4: "KEY",
    "4": "KEY",
    "KEY": "KEY",
    5: "REMOTE",
    "5": "REMOTE",
    "REMOTE": "REMOTE",
    6: "FACE",
    "6": "FACE",
    "FACE": "FACE",
    7: "PALM_VEIN",
    "7": "PALM_VEIN",
    "PALM_VEIN": "PALM_VEIN",
    9: "TEMP_PASSWORD",
    "9": "TEMP_PASSWORD",
    "TEMP_PASSWORD": "TEMP_PASSWORD",
    "DEFAULT": "DEFAULT",
    "PHONE": "PHONE",
}

OUTSIDE_AUTH_METHODS = frozenset({"FACE", "FINGERPRINT", "PASSWORD", "CARD", "PALM_VEIN", "TEMP_PASSWORD"})
DOORBELL_EVENT_NAMES = frozenset({"DOOR_BELL_RING", "DOORBELL_RING", "BELL_RING"})
INDOOR_UNLOCK_EVENT_NAMES = frozenset(
    {"LOCK_INDOOR_BUTTON_UNLOCK", "LOCK_INDOOR_LEVER_UNLOCK", "LOCK_INDOOR_HANDLE_UNLOCK"}
)
UNLOCK_EVENT_NAMES = frozenset(
    {
        "UNLOCKED",
        "LOCK_INDOOR_BUTTON_UNLOCK",
        "LOCK_INDOOR_LEVER_UNLOCK",
        "LOCK_INDOOR_HANDLE_UNLOCK",
        "LOCK_KEY_UNLOCK",
        "REMOTE_UNLOCK",
    }
)
LOCK_EVENT_NAMES = frozenset({"LOCKED", "AUTO_LOCKED", "LOCK_CLOSED"})
DEADBOLT_EVENT_NAMES = frozenset({"DEADBOLTED", "DOUBLE_LOCKED", "ANTI_LOCKED", "LOCK_DEADBOLT"})
DOOR_OPEN_EVENT_NAMES = frozenset({"DOOR_OPEN", "DOOR_OPENED", "DOOR_AJAR", "DOOR_NOT_CLOSED", "DOOR_UNCLOSED"})
DOOR_CLOSED_EVENT_NAMES = frozenset({"DOOR_CLOSED", "DOOR_CLOSE"})
ALARM_EVENT_NAMES = frozenset(
    {
        "TAMPER_ALARM",
        "LOCK_TAMPER",
        "PRY_ALARM",
        "TRY_AND_ERROR_ALARM",
        "WRONG_PASSWORD_ALARM",
        "HIJACK_ALARM",
        "DURESS_UNLOCK",
        "LOW_BATTERY",
        "BATTERY_LOW",
        "DOOR_AJAR",
        "DOOR_NOT_CLOSED",
    }
)

SENSITIVE_KEY_EXACT = frozenset(
    {
        "access_token",
        "refresh_token",
        "token",
        "securetoken",
        "secure_token",
        "authorization",
        "password",
        "credential",
        "secret",
        "phone",
        "mobile",
        "identifier",
        "email",
        "client_id",
        "x-kiwik-client-id",
        "cookie",
        "set-cookie",
        "openid",
        "unionid",
    }
)
IDENTIFIER_KEYS = frozenset(
    {"uid", "did", "gid", "user_id", "device_id", "group_id", "owner_uid", "mac", "sn", "serial", "imei"}
)
MEDIA_URL_KEYS = frozenset(
    {"uri", "url", "image_uri", "image_url", "video_url", "stream_url", "snapshot_url", "hls", "rtsp", "flv"}
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | None = None) -> str:
    return (dt or utc_now()).astimezone(timezone.utc).isoformat(timespec="milliseconds")


def parse_iso_dt(value: Any) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def stable_hash_tag(prefix: str, raw: Any, length: int = 8) -> str:
    text = str(raw or "").strip()
    if not text:
        return f"{prefix}#empty"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}#{digest}"


def stable_device_id(vendor_did: str) -> str:
    """Derive a stable, URL-safe, PII-free platform device_id (`lock:<12-hex>`)."""
    digest = hashlib.sha256(str(vendor_did).strip().encode("utf-8")).hexdigest()[:12]
    return f"lock:{digest}"


def mask_phone(phone: str | None) -> str:
    s = str(phone or "").strip()
    if not s:
        return ""
    if s.startswith("+86") and len(s) >= 10:
        return s[:6] + "****" + s[-4:]
    if len(s) >= 7:
        return s[:3] + "****" + s[-4:]
    return "****"


def mask_phone_in_text(text: str) -> str:
    return PHONE_RE.sub(lambda m: f"{m.group(0)[:3]}****{m.group(0)[-2:]}", text)


def scrub_text(text: Any, extra_secrets: Iterable[str] = ()) -> str:
    """Redact URL access_token params, secrets, and phone numbers from error/log strings."""
    out = str(text or "")
    out = ACCESS_TOKEN_QUERY_RE.sub(r"\1<REDACTED>", out)
    out = SECRET_KV_RE.sub(r"\1<REDACTED>", out)
    for secret in extra_secrets:
        if secret and len(secret) >= 4 and secret in out:
            out = out.replace(secret, "<REDACTED>")
    return mask_phone_in_text(out)


def redact_media_url(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    parsed = urlsplit(text)
    scheme = parsed.scheme or "unknown"
    ext = ""
    if "." in parsed.path:
        candidate = parsed.path.rsplit(".", 1)[-1].lower()
        if candidate.isalnum() and len(candidate) <= 6:
            ext = f" ext=.{candidate}"
    return f"<REDACTED_MEDIA_URL scheme={scheme}{ext}>"


def sanitize_vendor_payload(
    value: Any,
    *,
    key_hint: str = "",
    extra_secrets: Iterable[str] = (),
) -> Any:
    """Recursively sanitize vendor payloads so tokens, raw DIDs/UIDs, phones, and CDN URLs never leak."""
    k = key_hint.strip().lower()

    if isinstance(value, dict):
        return {
            str(sub_k): sanitize_vendor_payload(sub_v, key_hint=str(sub_k), extra_secrets=extra_secrets)
            for sub_k, sub_v in value.items()
        }
    if isinstance(value, list):
        return [sanitize_vendor_payload(item, key_hint=key_hint, extra_secrets=extra_secrets) for item in value]

    if k in SENSITIVE_KEY_EXACT or any(tok in k for tok in ("token", "secret", "password", "credential", "phone", "mobile")):
        return "<REDACTED>"

    if value is not None and not isinstance(value, bool):
        if k in IDENTIFIER_KEYS or any(
            tok in k for tok in ("uid", "did", "gid", "owner_uid", "user_id", "device_id", "group_id")
        ):
            prefix = k.split("_")[0] if "_" in k else k
            return stable_hash_tag(prefix, str(value), 8)

    if value is None or isinstance(value, (bool, int, float)):
        return value

    text = str(value)
    if k in MEDIA_URL_KEYS or text.startswith(("http://", "https://", "rtsp://", "rtmp://", "wss://", "ws://")):
        return redact_media_url(text)

    return scrub_text(text, extra_secrets=extra_secrets)


def infer_connection_state(device_info: dict[str, Any]) -> ConnectionState:
    """Map vendor connectivity fields to online | offline | sleeping | unknown.

    CRITICAL: Battery/low-power sleeping locks MUST NEVER be classified as offline.
    """
    for key in ("sleep", "is_sleep", "sleeping", "low_power_sleep", "dormant"):
        val = device_info.get(key)
        if (isinstance(val, bool) and val) or (isinstance(val, (int, float)) and val == 1):
            return ConnectionState.SLEEPING

    for key in ("connection_state", "conn_state", "net_state", "status", "state", "online_status", "work_mode"):
        val = device_info.get(key)
        if isinstance(val, str):
            norm = val.strip().lower()
            if norm in ("sleep", "sleeping", "standby", "dormant", "hibernating", "low_power", "wake_on_event"):
                return ConnectionState.SLEEPING
            if norm in ("online", "connected", "active", "normal"):
                return ConnectionState.ONLINE
            if norm in ("offline", "disconnected"):
                return ConnectionState.OFFLINE

    online_val = device_info.get("online")
    if online_val is True or online_val == 1:
        return ConnectionState.ONLINE
    if online_val is False or online_val == 0:
        if str(device_info.get("power_mode", "")).strip().lower() in ("battery", "low_power", "sleep"):
            return ConnectionState.SLEEPING
        return ConnectionState.OFFLINE

    return ConnectionState.UNKNOWN


def extract_battery_info(device_info: dict[str, Any]) -> tuple[int | None, bool | None]:
    """Extract battery percentage and low_battery flag honestly; never fabricate when absent."""
    battery_pct: int | None = None
    low_battery: bool | None = None

    for key in ("battery_pct", "battery_level", "battery", "electricity", "power_level"):
        val = device_info.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            pct = int(round(val))
            if 0 <= pct <= 100:
                battery_pct = pct
                break

    for key in ("low_battery", "low_power", "is_low_battery"):
        val = device_info.get(key)
        if isinstance(val, bool):
            low_battery = val
            break
        if isinstance(val, int) and val in (0, 1):
            low_battery = bool(val)
            break

    if low_battery is None and battery_pct is not None:
        low_battery = battery_pct <= 20

    return battery_pct, low_battery


LKSET_BITS: dict[int, str] = {
    0: "child_lock",
    1: "volume",
    2: "door_light",
    3: "disable_user",
    4: "two_factor",
    5: "human_detect_time",
    7: "human_detect_interval",
    8: "delay_auto_lock",
    9: "timed_lock",
    10: "tamper_alarm",
    12: "no_face",
    13: "wandering_alert",
    14: "door_unclosed_alert",
    15: "smart_mute",
    16: "indicator_mode",
    20: "away_guard",
    21: "language",
}


def decode_lkset_features(lkset_mask: int | None) -> list[str]:
    """Decode KiwiOT LKSET (4618) capability bitmask into sorted feature keys."""
    if lkset_mask is None or isinstance(lkset_mask, bool):
        return []
    try:
        mask = int(lkset_mask)
    except (TypeError, ValueError):
        return []
    if mask < 0:
        return []
    return [name for bit, name in LKSET_BITS.items() if (mask >> bit) & 1]


def compute_control_mode(policy: dict[str, Any] | None) -> tuple[str, bool]:
    """Return ``(control_mode, read_only)`` truthfully from live remote-unlock policy."""
    if not isinstance(policy, dict):
        return "monitor_only", True
    enabled = bool(policy.get("remote_unlock_enabled"))
    verified = bool(policy.get("hardware_verified"))
    if enabled and verified:
        return "remote_unlock_ready", False
    if enabled or verified:
        return "gates_pending", True
    return "monitor_only", True


def _coerce_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(round(val))
    text = str(val).strip()
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _clamp_pct(val: Any) -> int | None:
    num = _coerce_int(val)
    if num is None:
        return None
    return max(0, min(100, num))


KNOWN_ABILITY_CODES: dict[str, str] = {
    "2052": "child_lock",
    "2063": "door_password",
    "2065": "online_status",
    "2069": "live_power",
    "2070": "two_factor",
    "2071": "tamper_alarm",
    "2072": "away_guard",
    "3085": "video_resolution",
    "4102": "battery_main",
    "4103": "wifi_rssi",
    "4105": "human_detect_distance",
    "4106": "battery_peephole",
    "4108": "volume",
    "4361": "unlock_ways_mask",
    "4362": "wake_time",
    "4364": "camera_func_mask",
    "4366": "lock_ext_func",
    "4371": "human_detect_time",
    "4372": "human_detect_interval",
    "4373": "delay_auto_lock",
    "4382": "wandering_alert",
    "4383": "door_unclosed_alert",
    "4615": "low_power_mask",
    "4618": "lkset_mask",
    "4620": "geo_latitude",
    "4621": "geo_longitude",
    "4622": "geo_code",
    "4623": "smart_mute",
}


def _unwrap_ability_value(entry: Any) -> Any:
    if isinstance(entry, dict):
        for key in ("status", "value", "val", "data"):
            if key in entry and entry[key] is not None:
                return entry[key]
        # Preserve safe scalar nested fields if present; empty dict preserves advertised code presence
        safe_nested = {
            str(k): v
            for k, v in entry.items()
            if isinstance(v, (bool, int, float, str)) and len(str(v)) <= 128
        }
        return safe_nested
    return entry


def _extract_device_ability_map(raw_payload: Any, did: str) -> dict[str, Any]:
    """Extract ``{code_str: raw_val}`` for ``did`` across known KiwiOT response shapes."""
    if not raw_payload:
        return {}

    target = str(did or "").strip()
    node: Any = raw_payload

    if isinstance(node, dict):
        for wrapper in ("abilities", "devices", "data", "result", "items"):
            inner = node.get(wrapper)
            if isinstance(inner, (dict, list)):
                node = inner
                break

    if isinstance(node, list):
        matched: Any = None
        for item in node:
            if not isinstance(item, dict):
                continue
            item_did = str(item.get("did") or item.get("device_id") or "").strip()
            if item_did and item_did == target:
                matched = item
                break
        if matched is None and len(node) == 1 and isinstance(node[0], dict):
            # Single-item list without did match or list of {id/code, value}
            first = node[0]
            if any(k in first for k in ("id", "code", "cmd")):
                matched = node
            elif not first.get("did"):
                matched = first
        elif matched is None and all(isinstance(i, dict) and any(k in i for k in ("id", "code", "cmd")) for i in node):
            matched = node
        node = matched

    if isinstance(node, dict) and target and target in node and isinstance(node[target], (dict, list)):
        node = node[target]

    if isinstance(node, dict):
        for sub_key in ("ability", "abilities", "attrs", "properties", "status_map"):
            sub = node.get(sub_key)
            if isinstance(sub, (dict, list)):
                node = sub
                break

    out: dict[str, Any] = {}
    if isinstance(node, dict):
        for k, v in node.items():
            out[str(k).strip()] = _unwrap_ability_value(v)
    elif isinstance(node, list):
        for item in node:
            if not isinstance(item, dict):
                continue
            code = item.get("id")
            if code is None:
                code = item.get("code")
            if code is None:
                code = item.get("cmd")
            if code is None:
                continue
            out[str(code).strip()] = _unwrap_ability_value(item)
    return out


def parse_device_abilities(
    raw_payload: dict[str, Any] | list[Any],
    did: str,
    *,
    extra_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Parse KiwiOT ``GetDevicesAbility`` payload into battery, RSSI, LKSET, and ULKWAY fields."""
    amap = _extract_device_ability_map(raw_payload, did)
    sanitized: dict[str, Any] = {}
    for code, val in amap.items():
        if not code:
            continue
        sanitized[code] = sanitize_vendor_payload(val, key_hint=code, extra_secrets=extra_secrets)

    battery_pct = _clamp_pct(amap.get("4102"))
    battery_peephole_pct = _clamp_pct(amap.get("4106"))
    wifi_rssi = _coerce_int(amap.get("4103"))
    lkset_mask = _coerce_int(amap.get("4618"))
    ulkway_mask = _coerce_int(amap.get("4361"))
    cmrfunc_mask = _coerce_int(amap.get("4364"))
    lowpwr_mask = _coerce_int(amap.get("4615"))

    lkset_features = decode_lkset_features(lkset_mask)
    has_door_sensor_key = any(k.upper() == "DOOR_SENSOR" for k in amap)
    supports_door_sensor = bool(
        (lkset_mask is not None and lkset_mask >= 0 and ((lkset_mask >> 14) & 1)) or has_door_sensor_key
    )
    supports_peephole_snapshot = bool(
        (cmrfunc_mask is not None and cmrfunc_mask >= 0 and (cmrfunc_mask & 1))
    )
    decoded_abilities: dict[str, Any] = {}
    for code, val in sanitized.items():
        label = KNOWN_ABILITY_CODES.get(code)
        if label:
            decoded_abilities[label] = val

    return {
        "battery_pct": battery_pct,
        "battery_peephole_pct": battery_peephole_pct,
        "wifi_rssi": wifi_rssi,
        "lkset_mask": lkset_mask,
        "ulkway_mask": ulkway_mask,
        "cmrfunc_mask": cmrfunc_mask,
        "lowpwr_mask": lowpwr_mask,
        "supports_door_sensor": supports_door_sensor,
        "supports_peephole_snapshot": supports_peephole_snapshot,
        "lkset_features": lkset_features,
        "decoded_abilities": decoded_abilities,
        "sanitized_abilities": sanitized,
    }


def parse_device_info(
    raw_payload: dict[str, Any],
    *,
    extra_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Parse KiwiOT ``GetDeviceInfo`` payload into firmware version, model, and safe metadata."""
    if not isinstance(raw_payload, dict) or not raw_payload:
        return {"firmware_version": "", "model": "", "sanitized_info": {}}

    src: dict[str, Any] = raw_payload
    for wrapper in ("device", "info", "data", "result"):
        if isinstance(src.get(wrapper), dict):
            src = src[wrapper]
            break

    firmware_version = ""
    for key in ("fw_version", "firmware_version", "firmware", "version", "sw_version"):
        val = str(src.get(key) or "").strip()
        if val:
            firmware_version = val[:64]
            break

    if not firmware_version and src.get("sVer") is not None and str(src.get("sVer")).strip() != "":
        sver = str(src.get("sVer")).strip()
        hver = src.get("hVer")
        if hver is not None and str(hver).strip() != "":
            firmware_version = f"v{sver} (HW {str(hver).strip()})"[:64]
        else:
            firmware_version = f"v{sver}"[:64]

    model = ""
    for key in ("model", "product_model", "device_model", "product_name"):
        val = str(src.get(key) or "").strip()
        if val:
            model = val[:64]
            break

    sanitized_info = sanitize_vendor_payload(src, extra_secrets=extra_secrets)
    if not isinstance(sanitized_info, dict):
        sanitized_info = {}
    return {
        "firmware_version": firmware_version,
        "model": model,
        "sanitized_info": sanitized_info,
    }


def extract_safe_capabilities(device_info: dict[str, Any], *, extra_secrets: Iterable[str] = ()) -> dict[str, Any]:
    caps: dict[str, Any] = {
        "executor_read_only": True,
    }
    for key in (
        "type",
        "category",
        "model",
        "product_id",
        "pk",
        "verify",
        "version",
        "firmware_version",
        "fw_version",
        "support_video",
        "support_doorbell",
        "support_cat_eye",
        "support_door_sensor",
        "door_sensor",
    ):
        if key in device_info:
            caps[key] = sanitize_vendor_payload(device_info[key], key_hint=key, extra_secrets=extra_secrets)
    return caps


def normalize_auth_method_and_direction(
    vendor_event_name: str,
    lock_user: dict[str, Any],
) -> tuple[str, EventDirection]:
    """Normalize auth method & direction cleanly using real P1 device semantics."""
    raw_type = lock_user.get("type")

    if vendor_event_name == "LOCK_INDOOR_BUTTON_UNLOCK":
        return "INDOOR_BUTTON", EventDirection.INSIDE
    if vendor_event_name in ("LOCK_INDOOR_LEVER_UNLOCK", "LOCK_INDOOR_HANDLE_UNLOCK"):
        return "INDOOR_LEVER", EventDirection.INSIDE
    if vendor_event_name == "LOCK_KEY_UNLOCK":
        return "MECHANICAL_KEY", EventDirection.OUTSIDE

    # Numeric 0 in WS frames represents indoor unlock
    if raw_type == 0 or raw_type == "0":
        return "INDOOR", EventDirection.INSIDE

    if isinstance(raw_type, str):
        upper = raw_type.strip().upper()
        auth_method = USER_TYPE_MAP.get(upper, upper or "UNKNOWN")
    else:
        auth_method = USER_TYPE_MAP.get(raw_type, "UNKNOWN")

    if vendor_event_name == "ACTIVE_MONITOR":
        return auth_method, EventDirection.UNKNOWN

    if auth_method == "INDOOR":
        return auth_method, EventDirection.INSIDE
    if auth_method in OUTSIDE_AUTH_METHODS:
        return auth_method, EventDirection.OUTSIDE
    if auth_method == "REMOTE" or vendor_event_name == "REMOTE_UNLOCK":
        return ("REMOTE" if auth_method == "UNKNOWN" else auth_method), EventDirection.REMOTE
    if auth_method == "DEFAULT":
        # Empirical P1 finding: DEFAULT (id=0) must NOT be guessed as inside/outside.
        return "DEFAULT", EventDirection.UNKNOWN
    if auth_method == "PHONE":
        return "PHONE", EventDirection.REMOTE if vendor_event_name in UNLOCK_EVENT_NAMES else EventDirection.UNKNOWN

    return auth_method, EventDirection.UNKNOWN


def _canonical_dedup_user_type(raw_type: Any, uid: str) -> str:
    """Normalize WS numeric user types and REST string user types to a single canonical bucket."""
    if raw_type is None:
        return ""
    if isinstance(raw_type, str):
        upper = raw_type.strip().upper()
        norm = USER_TYPE_MAP.get(upper, upper)
    else:
        norm = USER_TYPE_MAP.get(raw_type, str(raw_type).strip().upper())
    # Empirical KiwiOT finding: WS sends {"type": 0, "id": 0} ("INDOOR") while REST sends
    # {"type": "DEFAULT", "id": 0} ("DEFAULT") for the exact same physical unlock event.
    if norm in ("INDOOR", "DEFAULT") and uid in ("", "0"):
        return "DEFAULT_OR_INDOOR"
    return norm


def build_dedup_key(raw_event: dict[str, Any]) -> tuple[str, str]:
    """Build deterministic semantic dedup key consistent across WS EventNotify and REST events.

    KiwiOT WS frames include a transport UUID ``id`` that REST ``/api/devices/{did}/events``
    omits, and WS encodes ``lock_user.type`` as an int while REST encodes it as a string.
    Using canonical UTC-second timestamp + event name + normalized user bucket + stream_id
    ensures a single physical lock event produces the exact same dedup_key on both paths.
    """
    vendor_id = raw_event.get("id") or raw_event.get("event_id") or raw_event.get("eventId")
    vid = str(vendor_id).strip() if vendor_id is not None and str(vendor_id).strip() else ""

    created_raw = raw_event.get("created_at") or raw_event.get("timestamp")
    created_dt = parse_iso_dt(created_raw)
    name = str(raw_event.get("name") or raw_event.get("event") or "UNKNOWN").strip().upper()
    data = raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {}
    lock_user = data.get("lock_user") if isinstance(data.get("lock_user"), dict) else {}
    raw_uid = lock_user.get("id")
    uid = "" if raw_uid in (None, "", "unknown", "UNKNOWN") else str(raw_uid).strip()
    utype = _canonical_dedup_user_type(lock_user.get("type"), uid)
    stream_id = str(data.get("stream_id") or "").strip()

    if created_dt is not None:
        ts_canon = created_dt.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        return f"ev:{ts_canon}|type:{name}|lu:{utype}:{uid}|s:{stream_id}", vid

    if vid:
        return f"vid:{vid}", vid

    created_txt = str(created_raw or "").strip()
    return f"ts:{created_txt}|type:{name}|lu:{utype}:{uid}|s:{stream_id}", ""


@dataclass
class NormalizedLockEvent:
    device_id: str
    dedup_key: str
    vendor_event_id: str
    vendor_event_name: str
    vendor_level: str
    normalized_type: str
    domain_event_type: str
    auth_method: str
    direction: str
    user_slot_id: str
    user_display_name: str
    event_created_at: str | None
    platform_received_at: str
    latency_ms: float | None
    is_backfill: bool
    is_out_of_order: bool
    has_image: bool
    has_media: bool
    stream_id: str
    state_delta: dict[str, str] = field(default_factory=dict)
    sanitized_payload: dict[str, Any] = field(default_factory=dict)


def normalize_vendor_event(
    *,
    device_id: str,
    raw_event: dict[str, Any],
    is_backfill: bool,
    received_at: datetime | None = None,
    ws_connected_at: datetime | None = None,
    stale_age_sec: float = 120.0,
    user_display_name: str = "",
    extra_secrets: Iterable[str] = (),
) -> NormalizedLockEvent:
    """Normalize a raw KiwiOT REST/WS event into platform schema with strict state separation."""
    recv_dt = received_at or utc_now()
    vendor_name = str(raw_event.get("name") or raw_event.get("event") or "UNKNOWN").strip().upper()
    vendor_level = str(raw_event.get("level") or "INFO").strip().upper()
    data = raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {}
    lock_user = data.get("lock_user") if isinstance(data.get("lock_user"), dict) else {}

    created_dt = parse_iso_dt(raw_event.get("created_at") or raw_event.get("timestamp"))
    created_iso = iso_utc(created_dt) if created_dt else None

    effective_backfill = bool(is_backfill)
    if not effective_backfill and created_dt is not None:
        if (recv_dt - created_dt).total_seconds() > stale_age_sec:
            effective_backfill = True
        elif ws_connected_at is not None and (ws_connected_at - created_dt).total_seconds() > 60.0:
            effective_backfill = True

    dedup_key, vendor_event_id = build_dedup_key(raw_event)
    auth_method, direction = normalize_auth_method_and_direction(vendor_name, lock_user)

    raw_slot = lock_user.get("id")
    user_slot_id = "" if raw_slot in (None, "", "unknown", "UNKNOWN") else str(raw_slot).strip()

    is_doorbell = vendor_name in DOORBELL_EVENT_NAMES or (
        vendor_name == "REMOTE_UNLOCK" and vendor_level == "CRITICAL" and not lock_user
    )

    normalized_type = "vendor_other"
    domain_event_type = "lock.event"
    state_delta: dict[str, str] = {}

    if is_doorbell:
        normalized_type = "doorbell_ring"
        domain_event_type = "lock.doorbell_ring"
    elif vendor_name == "ACTIVE_MONITOR":
        normalized_type = "active_monitor"
        domain_event_type = "lock.active_monitor"
    elif vendor_name == "HUMAN_WANDERING":
        normalized_type = "human_wandering"
        domain_event_type = "lock.wandering"
    elif vendor_name in DEADBOLT_EVENT_NAMES:
        normalized_type = "lock_deadbolted"
        domain_event_type = "lock.locked"
        state_delta["lock_state"] = LockState.DEADBOLTED.value
    elif vendor_name in LOCK_EVENT_NAMES:
        normalized_type = "lock_locked"
        domain_event_type = "lock.locked"
        state_delta["lock_state"] = LockState.LOCKED.value
    elif vendor_name in UNLOCK_EVENT_NAMES:
        normalized_type = "lock_unlocked"
        domain_event_type = "lock.unlocked"
        state_delta["lock_state"] = LockState.UNLOCKED.value
        # CRITICAL: NEVER infer door_state = "open" from an unlock event!
    elif vendor_name in DOOR_OPEN_EVENT_NAMES:
        normalized_type = "door_ajar" if ("AJAR" in vendor_name or "NOT_CLOSED" in vendor_name) else "door_open"
        domain_event_type = "lock.alarm" if normalized_type == "door_ajar" else "lock.event"
        state_delta["door_state"] = DoorState.OPEN.value
    elif vendor_name in DOOR_CLOSED_EVENT_NAMES:
        normalized_type = "door_closed"
        domain_event_type = "lock.event"
        state_delta["door_state"] = DoorState.CLOSED.value
    elif vendor_name in ("LOW_BATTERY", "BATTERY_LOW"):
        normalized_type = "alarm_low_battery"
        domain_event_type = "lock.battery_low"
    elif vendor_name in ALARM_EVENT_NAMES:
        normalized_type = f"alarm_{vendor_name.lower()}"
        domain_event_type = "lock.alarm"
    elif "OFFLINE" in vendor_name:
        normalized_type = "device_offline"
        domain_event_type = "device_offline"
        state_delta["connection_state"] = ConnectionState.OFFLINE.value
    elif "SLEEP" in vendor_name:
        normalized_type = "device_sleeping"
        domain_event_type = "lock.event"
        state_delta["connection_state"] = ConnectionState.SLEEPING.value
    elif "ONLINE" in vendor_name:
        normalized_type = "device_online"
        domain_event_type = "device_online"
        state_delta["connection_state"] = ConnectionState.ONLINE.value

    latency_ms: float | None = None
    if not effective_backfill and created_dt is not None:
        latency_ms = round((recv_dt - created_dt).total_seconds() * 1000.0, 1)

    has_image = bool(
        data.get("image_uri")
        or (isinstance(data.get("image"), dict) and data["image"].get("uri"))
    )
    raw_stream_id = str(data.get("stream_id") or "").strip()
    has_media = bool(data.get("media") or raw_stream_id)

    resolved_name = user_display_name or str(lock_user.get("alias") or "").strip()

    return NormalizedLockEvent(
        device_id=device_id,
        dedup_key=dedup_key,
        vendor_event_id=vendor_event_id,
        vendor_event_name=vendor_name,
        vendor_level=vendor_level,
        normalized_type=normalized_type,
        domain_event_type=domain_event_type,
        auth_method=auth_method,
        direction=direction.value,
        user_slot_id=user_slot_id,
        user_display_name=resolved_name,
        event_created_at=created_iso,
        platform_received_at=iso_utc(recv_dt),
        latency_ms=latency_ms,
        is_backfill=effective_backfill,
        is_out_of_order=False,
        has_image=has_image,
        has_media=has_media,
        stream_id=raw_stream_id,
        state_delta=state_delta,
        sanitized_payload=sanitize_vendor_payload(raw_event, extra_secrets=extra_secrets),
    )


@dataclass
class KiwiotTokenBundle:
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int
    expires_at: float
    client_id: str
