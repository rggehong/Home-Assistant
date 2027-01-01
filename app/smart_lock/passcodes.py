"""Clean-room KiwiOT temporary password codec & masking helpers (LOCK-V2-P5).

SECURITY INVARIANT: Plaintext PINs are NEVER persisted in SQLite or logged.
Only masked representations (e.g. ``****89``) are stored.
"""
from __future__ import annotations

import secrets
import struct
from typing import Any

from app.smart_lock.models import SmartLockError

CMD_GENPCD = 0x1409  # 5129
CMD_USRMNG = 0x1413  # 5139
CMD_CMDCACHE = 0x1606  # 5638
CMDCACHE_TTL_SEC = 86400

VALID_PASSCODE_TYPES = frozenset({"one_time", "timed", "periodic"})
_GENPCD_TYPE_CODE = {
    "one_time": 1,
    "timed": 2,
    "periodic": 3,
    "revoke": 4,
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
    """Check whether device abilities/ULKWAY indicate temporary password capability."""
    abilities = device.get("abilities") if isinstance(device.get("abilities"), dict) else {}
    ulkway = device.get("ulkway_mask")
    if isinstance(ulkway, int) and not isinstance(ulkway, bool) and (ulkway & 4):
        return True, ""
    if any(code in abilities for code in ("4361", "5129", "5139")):
        return True, ""
    return False, "当前门锁固件未上报临时密码能力位，请先同步门锁能力或在优智云家 App 中管理"


def _wrap_cmdcache_if_needed(product_key: str, inner: bytes) -> bytes:
    if str(product_key or "").strip().startswith("1002"):
        val_len = max(0, len(inner) - 2)
        return struct.pack(">HHIH", CMD_CMDCACHE, 8 + val_len, CMDCACHE_TTL_SEC, len(inner)) + inner
    return inner


def build_genpcd_payload(
    product_key: str,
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
    """Build clean-room ``CMD_GENPCD (5129)`` payload for one_time/timed/periodic/revoke."""
    t_code = _GENPCD_TYPE_CODE.get(str(passcode_type or "").strip().lower())
    if t_code is None:
        raise SmartLockError(f"不支持的临时密码类型: {passcode_type}", code="INVALID_PASSCODE_TYPE", status_code=400)
    safe_slot = max(0, min(65535, int(slot_id)))
    safe_week = max(0, min(127, int(weekdays_mask)))
    safe_sh = max(0, min(23, int(start_hour)))
    safe_eh = max(0, min(23, int(end_hour)))
    safe_uses = max(0, min(255, int(max_uses)))
    pin_bytes = str(pin or "").strip().encode("ascii", "ignore")[:16]

    body = (
        struct.pack(
            ">BHIIBBBB",
            t_code,
            safe_slot,
            max(0, int(valid_from_ts)) & 0xFFFFFFFF,
            max(0, int(valid_until_ts)) & 0xFFFFFFFF,
            safe_week,
            safe_sh,
            safe_eh,
            safe_uses,
        )
        + bytes([len(pin_bytes)])
        + pin_bytes
    )
    inner = struct.pack(">HB", CMD_GENPCD, len(body)) + body
    return _wrap_cmdcache_if_needed(product_key, inner)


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
