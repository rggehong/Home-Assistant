"""Clean-room KiwiOT smart lock device settings catalog, ability-gated view, and CMDCACHE payload builder (V2-P4)."""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Any

from app.smart_lock.models import SmartLockError

CMD_CMDCACHE = 0x1606  # 5638
CMDCACHE_TTL_SEC = 86400


@dataclass(frozen=True)
class LockSettingSpec:
    key: str
    code: int
    label: str
    category: str  # audio | security | alert | peephole
    value_type: str  # bool | enum | smart_mute
    options: tuple[Any, ...] = ()
    lkset_bit: int | None = None
    cmrfunc_bit: int | None = None
    security_sensitive: bool = False
    byte_width: int = 1  # 1, 2, or 4


LOCK_SETTING_SPECS: tuple[LockSettingSpec, ...] = (
    LockSettingSpec(
        key="volume",
        code=4108,
        label="门锁语音音量",
        category="audio",
        value_type="enum",
        options=(0, 1, 2, 3),
        lkset_bit=1,
        security_sensitive=False,
        byte_width=1,
    ),
    LockSettingSpec(
        key="smart_mute",
        code=4623,
        label="智能静音时段",
        category="audio",
        value_type="smart_mute",
        options=(),
        lkset_bit=15,
        security_sensitive=False,
        byte_width=4,
    ),
    LockSettingSpec(
        key="delay_auto_lock",
        code=4373,
        label="延迟自动上锁（秒）",
        category="security",
        value_type="enum",
        options=(0, 5, 10, 15, 20, 25, 30),
        lkset_bit=8,
        security_sensitive=True,
        byte_width=2,
    ),
    LockSettingSpec(
        key="tamper_alarm",
        code=2071,
        label="防撬告警开关",
        category="security",
        value_type="bool",
        options=(False, True),
        lkset_bit=10,
        security_sensitive=True,
        byte_width=1,
    ),
    LockSettingSpec(
        key="two_factor",
        code=2070,
        label="双重验证开锁",
        category="security",
        value_type="bool",
        options=(False, True),
        lkset_bit=4,
        security_sensitive=True,
        byte_width=1,
    ),
    LockSettingSpec(
        key="away_guard",
        code=2072,
        label="离家布防模式",
        category="security",
        value_type="bool",
        options=(False, True),
        lkset_bit=20,
        security_sensitive=True,
        byte_width=1,
    ),
    LockSettingSpec(
        key="child_lock",
        code=2052,
        label="童锁保护开关",
        category="security",
        value_type="bool",
        options=(False, True),
        lkset_bit=0,
        security_sensitive=False,
        byte_width=1,
    ),
    LockSettingSpec(
        key="door_unclosed_alert",
        code=4383,
        label="门未关告警延时（秒）",
        category="alert",
        value_type="enum",
        options=(0, 5, 10, 15, 20, 25, 30),
        lkset_bit=14,
        security_sensitive=True,
        byte_width=2,
    ),
    LockSettingSpec(
        key="wandering_alert",
        code=4382,
        label="门前徘徊告警延时（秒）",
        category="alert",
        value_type="enum",
        options=(0, 5, 10, 15, 20, 25, 30),
        lkset_bit=13,
        security_sensitive=False,
        byte_width=2,
    ),
    LockSettingSpec(
        key="human_detect_time",
        code=4371,
        label="人形逗留检测时长（秒）",
        category="peephole",
        value_type="enum",
        options=(0, 8, 16, 24, 30),
        lkset_bit=5,
        security_sensitive=False,
        byte_width=2,
    ),
    LockSettingSpec(
        key="human_detect_interval",
        code=4372,
        label="人形检测触发间隔（秒）",
        category="peephole",
        value_type="enum",
        options=(0, 15, 30, 45),
        lkset_bit=7,
        security_sensitive=False,
        byte_width=2,
    ),
    LockSettingSpec(
        key="human_detect_distance",
        code=4105,
        label="人体侦测距离（0.1米）",
        category="peephole",
        value_type="enum",
        options=(0, 10, 20, 30, 40, 50),
        cmrfunc_bit=1,
        security_sensitive=False,
        byte_width=1,
    ),
    LockSettingSpec(
        key="video_resolution",
        code=3085,
        label="猫眼视频清晰度",
        category="peephole",
        value_type="enum",
        options=(1, 2, 3),
        cmrfunc_bit=2,
        security_sensitive=False,
        byte_width=1,
    ),
)

LOCK_SETTING_BY_KEY: dict[str, LockSettingSpec] = {s.key: s for s in LOCK_SETTING_SPECS}

_SECURITY_LOWERING_KEYS = frozenset(
    {"tamper_alarm", "two_factor", "away_guard", "door_unclosed_alert", "delay_auto_lock"}
)


def _safe_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(round(val))
    try:
        return int(float(str(val).strip()))
    except (TypeError, ValueError):
        return None


def _decode_current_value(spec: LockSettingSpec, raw_val: Any) -> Any:
    if raw_val is None or raw_val == {}:
        return None
    num = _safe_int(raw_val)
    if num is None:
        return None

    if spec.value_type == "bool":
        return bool(num)

    if spec.key == "volume":
        return max(0, min(3, int(math.floor(3 * num / 100))))

    if spec.key in ("door_unclosed_alert", "wandering_alert"):
        return 0 if num >= 65535 else num

    if spec.value_type == "smart_mute":
        if num >= 0xFFFFFFFF or num < 0:
            return {"enabled": False, "start_minute": 0, "end_minute": 0}
        start_min = (num >> 16) & 0xFFFF
        end_min = num & 0xFFFF
        return {"enabled": True, "start_minute": start_min, "end_minute": end_min}

    return num


def _is_setting_supported(
    spec: LockSettingSpec,
    *,
    abilities: dict[str, Any],
    lkset_mask: int | None,
    cmrfunc_mask: int | None,
) -> tuple[bool, str]:
    code_str = str(spec.code)
    if code_str in abilities:
        return True, ""
    if spec.lkset_bit is not None and lkset_mask is not None and lkset_mask >= 0:
        if (lkset_mask >> spec.lkset_bit) & 1:
            return True, ""
        return False, "当前门锁固件未启用该设置能力位"
    if spec.cmrfunc_bit is not None and cmrfunc_mask is not None and cmrfunc_mask >= 0:
        if (cmrfunc_mask >> spec.cmrfunc_bit) & 1:
            return True, ""
        return False, "当前猫眼固件未启用该视频/侦测能力位"
    if not abilities and lkset_mask is None:
        return False, "尚未同步到门锁能力集，请确保门锁在线后手动同步"
    return False, "当前门锁型号未上报该设置能力，暂不支持远程修改"


def build_device_settings_view(device: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ability-gated device settings catalog with honest supported/unsupported flags."""
    abilities = device.get("abilities") if isinstance(device.get("abilities"), dict) else {}
    lkset_mask = _safe_int(device.get("lkset_mask"))
    cmrfunc_mask = _safe_int(abilities.get("4364"))

    items: list[dict[str, Any]] = []
    for spec in LOCK_SETTING_SPECS:
        supported, reason = _is_setting_supported(
            spec,
            abilities=abilities,
            lkset_mask=lkset_mask,
            cmrfunc_mask=cmrfunc_mask,
        )
        raw_val = abilities.get(str(spec.code))
        items.append(
            {
                "key": spec.key,
                "code": spec.code,
                "label": spec.label,
                "category": spec.category,
                "value_type": spec.value_type,
                "supported": supported,
                "current_value": _decode_current_value(spec, raw_val) if supported else None,
                "options": list(spec.options),
                "security_sensitive": spec.security_sensitive,
                "unsupported_reason": reason,
            }
        )
    return items


def is_security_lowering_change(setting_key: str, new_value: Any) -> bool:
    """Return True when a setting write disables a physical security protection."""
    if setting_key not in _SECURITY_LOWERING_KEYS:
        return False
    if setting_key in ("tamper_alarm", "two_factor", "away_guard"):
        return not bool(new_value)
    if setting_key == "door_unclosed_alert":
        if isinstance(new_value, bool):
            return not new_value
        num = _safe_int(new_value)
        return num in (None, 0, 65535)
    if setting_key == "delay_auto_lock":
        if isinstance(new_value, bool):
            return not new_value
        num = _safe_int(new_value)
        return num in (None, 0)
    return False


def _encode_setting_value(spec: LockSettingSpec, value: Any) -> tuple[bytes, Any]:
    if spec.value_type == "bool":
        if not isinstance(value, bool) and value not in (0, 1):
            raise SmartLockError(f"设置项 {spec.key} 必须为布尔值", code="INVALID_SETTING_VALUE", status_code=400)
        bval = 1 if bool(value) else 0
        return bytes([bval]), bval

    if spec.value_type == "smart_mute":
        if not isinstance(value, dict):
            raise SmartLockError("smart_mute 需要对象参数 {enabled, start_minute, end_minute}", code="INVALID_SETTING_VALUE", status_code=400)
        if not bool(value.get("enabled")):
            packed = 0xFFFFFFFF
            return struct.pack(">I", packed), packed
        start_min = _safe_int(value.get("start_minute"))
        end_min = _safe_int(value.get("end_minute"))
        if start_min is None or end_min is None or not (0 <= start_min < 1440) or not (0 <= end_min < 1440):
            raise SmartLockError("静音时段分钟数必须在 0..1439 之间", code="INVALID_SETTING_VALUE", status_code=400)
        packed = ((start_min & 0xFFFF) << 16) | (end_min & 0xFFFF)
        return struct.pack(">I", packed), packed

    num = _safe_int(value)
    if num is None:
        raise SmartLockError(f"设置项 {spec.key} 数值无效", code="INVALID_SETTING_VALUE", status_code=400)
    if spec.options and num not in spec.options:
        raise SmartLockError(
            f"设置项 {spec.key} 仅支持取值 {list(spec.options)}",
            code="INVALID_SETTING_VALUE",
            status_code=400,
        )

    if spec.key == "volume":
        wire_val = int(math.ceil(100 * num / 3))
        return bytes([wire_val]), wire_val

    if spec.key in ("door_unclosed_alert", "wandering_alert"):
        wire_val = 65535 if num == 0 else num
        return struct.pack(">H", wire_val), wire_val

    if spec.byte_width == 2:
        return struct.pack(">H", num), num
    return bytes([num & 0xFF]), num & 0xFF


def build_setting_ctrl_payload(product_key: str, setting_key: str, value: Any) -> tuple[bytes, int, Any]:
    """Build clean-room KiwiOT setting write frame (CMDCACHE-wrapped for sleeping ``1002*`` locks).

    Returns ``(payload_bytes, opcode, stored_ability_value)``.
    """
    spec = LOCK_SETTING_BY_KEY.get(str(setting_key or "").strip())
    if spec is None:
        raise SmartLockError(f"未知的门锁设置项: {setting_key}", code="UNKNOWN_SETTING", status_code=400)

    val_bytes, stored_val = _encode_setting_value(spec, value)
    inner = struct.pack(">H", spec.code) + val_bytes

    clean_pk = str(product_key or "").strip()
    if clean_pk.startswith("1002"):
        # Wrap inside CMD_CMDCACHE (5638) with 24h TTL so sleeping locks apply on next wake
        payload = struct.pack(">HHIH", CMD_CMDCACHE, 8 + len(val_bytes), CMDCACHE_TTL_SEC, len(inner)) + inner
        return payload, spec.code, stored_val

    return inner, spec.code, stored_val
