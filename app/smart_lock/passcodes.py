"""Clean-room KiwiOT temporary password codec & masking helpers (LOCK-V2-P5).

SECURITY INVARIANT: Plaintext PINs are NEVER persisted in SQLite or logged.
Only masked representations (e.g. ``****89``) are stored.

Protocol notes (KiwiOT ``CMD_GENPCD = 0x1409``):
- Sent directly via WS ``Iot.Device/Ctrl`` (NOT wrapped in ``CMDCACHE``) with MFA ``secureToken``.
- One-time (valid 6h): ``>HBBH`` (0x1409, len=3, mode=0, slot 1..30)
- Timed (start..end):  ``>HBBHII`` (0x1409, len=11, mode=3, slot, start_ts, end_ts)
- Periodic (hours):    ``>HBBHBBB`` (0x1409, len=6, mode=2, slot, start_hour, end_hour, cycle)
- Cloud returns ``CtrlResponse.payload.data`` (base64url) whose decoded bytes are
  ``>H`` (0x1409) + 2-byte header + digit bytes (each byte 0..9 -> decimal passcode string).
"""
from __future__ import annotations

import base64
import secrets
import struct
from typing import Any

from app.smart_lock.models import SmartLockError

CMD_GENPCD = 0x1409  # 5129
CMD_USRMNG = 0x1413  # 5139
CMD_CMDCACHE = 0x1606  # 5638
CMDCACHE_TTL_SEC = 86400

VALID_PASSCODE_TYPES = frozenset({"one_time", "timed", "periodic"})
_GENPCD_MODE = {
    "one_time": 0,
    "periodic": 2,
    "timed": 3,
}


def mask_passcode(pin: str | None) -> str:
    """Mask a PIN leaving only the last 2 digits (e.g. ``123489`` -> ``****89``)."""
    clean = str(pin or "").strip()
    if len(clean) <= 2:
        return "****"
    return ("*" * max(4, len(clean) - 2)) + clean[-2:]


def validate_or_generate_pin(pin: str | None = None, *, length: int = 6) -> str:
    """Validate user-supplied 6..10 digit PIN or generate a cryptographic random PIN."""
    if pin is not None and str(pin).strip() != "":
        clean = str(pin).strip()
        if not clean.isdigit() or not (6 <= len(clean) <= 10):
            raise SmartLockError("临时密码必须为 6 至 10 位纯数字", code="INVALID_PIN_FORMAT", status_code=400)
        if len(set(clean)) == 1:
            raise SmartLockError("临时密码过于简单，不能全部为相同数字", code="WEAK_PIN", status_code=400)
        return clean

    safe_len = max(6, min(10, int(length)))
    for _ in range(16):
        candidate = "".join(secrets.choice("0123456789") for _ in range(safe_len))
        if len(set(candidate)) > 1:
            return candidate
    return "102938"[:safe_len]


def supports_temp_passwords(device: dict[str, Any]) -> tuple[bool, str]:
    """Check whether device abilities/ULKWAY genuinely indicate cloud temporary password capability."""
    abilities = device.get("abilities") if isinstance(device.get("abilities"), dict) else {}
    ulkway = device.get("ulkway_mask")
    if isinstance(ulkway, int) and not isinstance(ulkway, bool) and (ulkway & 4):
        return True, ""
    for code in ("5129", "5139"):
        val = abilities.get(code)
        if val is not None and val != {} and val != "":
            return True, ""
    return False, "当前门锁固件不支持通过云端接口下发临时密码，请直接在原厂「优智云家 App」中生成临时密码"


def _wrap_cmdcache_if_needed(product_key: str, inner: bytes) -> bytes:
    if str(product_key or "").strip().startswith("1002"):
        val_len = max(0, len(inner) - 2)
        return struct.pack(">HHIH", CMD_CMDCACHE, 8 + val_len, CMDCACHE_TTL_SEC, len(inner)) + inner
    return inner


def build_genpcd_payload(
    product_key: str = "",
    *,
    passcode_type: str,
    pin: str = "",
    slot_id: int = 1,
    valid_from_ts: int = 0,
    valid_until_ts: int = 0,
    weekdays_mask: int = 127,
    start_hour: int = 0,
    end_hour: int = 23,
    max_uses: int = 1,
) -> bytes:
    """Build exact KiwiOT ``CMD_GENPCD (0x1409)`` frame (direct, never CMDCACHE-wrapped)."""
    _ = (product_key, pin, max_uses)
    ptype = str(passcode_type or "").strip().lower()
    if ptype not in _GENPCD_MODE:
        raise SmartLockError(f"不支持的临时密码类型: {passcode_type}", code="INVALID_PASSCODE_TYPE", status_code=400)
    safe_slot = max(1, min(30, int(slot_id)))
    if ptype == "one_time":
        return struct.pack(">HBBH", CMD_GENPCD, 3, 0, safe_slot)
    if ptype == "timed":
        return struct.pack(
            ">HBBHII",
            CMD_GENPCD,
            11,
            3,
            safe_slot,
            max(0, int(valid_from_ts)) & 0xFFFFFFFF,
            max(0, int(valid_until_ts)) & 0xFFFFFFFF,
        )
    # periodic: mode=2, [6, 2, slot_hi, slot_lo, start_hour, end_hour, cycle]
    safe_sh = max(0, min(23, int(start_hour)))
    safe_eh = max(0, min(23, int(end_hour)))
    # KiwiOT cycle enum: 0=every day, 1=weekdays, 2=weekends (fallback to 0)
    cycle = 0
    if weekdays_mask == 0b0111110:
        cycle = 1
    elif weekdays_mask == 0b1000001:
        cycle = 2
    return struct.pack(">HBBHBBB", CMD_GENPCD, 6, 2, safe_slot, safe_sh, safe_eh, cycle)


def parse_genpcd_response_data(data_b64: str | None) -> str | None:
    """Decode ``CtrlResponse.payload.data`` for ``CMD_GENPCD (0x1409)`` and return digit passcode."""
    raw_str = str(data_b64 or "").strip()
    if not raw_str:
        return None
    pad = "=" * ((4 - len(raw_str) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode(raw_str + pad)
    except Exception:
        try:
            raw = base64.b64decode(raw_str + pad)
        except Exception:
            return None
    if len(raw) < 5:
        return None
    cmd = struct.unpack(">H", raw[:2])[0]
    if cmd != CMD_GENPCD:
        return None
    body = raw[2:]
    if len(body) < 3:
        return None
    digits = body[2:]
    # Each byte is either numeric digit 0..9 or ASCII '0'..'9'
    chars: list[str] = []
    for b in digits:
        if 0 <= b <= 9:
            chars.append(str(b))
        elif 48 <= b <= 57:
            chars.append(chr(b))
        else:
            return None
    pin = "".join(chars)
    return pin if len(pin) >= 6 else None


def build_usrmng_payload(
    product_key: str,
    *,
    action: int,
    user_type: int = 9,
    slot_id: int = 1,
    pin: str = "",
    valid_from_ts: int = 0,
    valid_until_ts: int = 0xFFFFFFFF,
    weekdays_mask: int = 127,
    start_hour: int = 0,
    end_hour: int = 23,
    auth_flag: int = 0,
    times: int = 1,
) -> bytes:
    """Build clean-room ``CMD_USRMNG (5139)`` frame (action: 1=add/update, 2=delete/revoke)."""
    if action not in (1, 2):
        raise SmartLockError("USRMNG action 仅支持 1(新增) 或 2(撤销)", code="INVALID_USRMNG_ACTION", status_code=400)
    safe_slot = max(0, min(65535, int(slot_id)))
    schedule = struct.pack(
        ">IIBBBBB",
        max(0, int(valid_from_ts)) & 0xFFFFFFFF,
        max(0, int(valid_until_ts)) & 0xFFFFFFFF,
        max(0, min(127, int(weekdays_mask))),
        max(0, min(23, int(start_hour))),
        max(0, min(23, int(end_hour))),
        max(0, min(255, int(auth_flag))),
        max(0, min(255, int(times))),
    )
    extra = str(pin or "").strip().encode("ascii", "ignore")[:16]
    total_len = len(schedule) + len(extra) + 6
    body = (
        struct.pack(">BBBH", total_len & 0xFF, action, user_type & 0xFF, safe_slot)
        + bytes([len(schedule)])
        + schedule
        + bytes([len(extra)])
        + extra
    )
    inner = struct.pack(">H", CMD_USRMNG) + body
    return _wrap_cmdcache_if_needed(product_key, inner)
