"""Unified DeviceHub adapter reusing existing controllers with zero protocol duplication."""
from __future__ import annotations

import asyncio
import inspect
from typing import Any

from app.core.logging import get_logger
from app.domain.models import ActionCommand
from app.automation.capabilities import (
    STATIC_DEVICE_SPECS,
    DREAME_ACTIONS,
    HORIZONTAL_SWING_LABELS,
    OVEN_ACTIONS,
    VERTICAL_SWING_LABELS,
    get_device_spec,
    is_timer_action_allowed,
    build_capability_registry,
    list_flat_capabilities,
    validate_action_against_registry,
)

logger = get_logger("automation.hub")
_MISSING = object()

# Local LAN devices can be polled briskly; cloud devices use gentler intervals or MQTT push.
LAN_DEVICE_IDS = {"aupu", "opple", "plug", "tv"}


def is_lan_device(device_id: str) -> bool:
    return device_id in LAN_DEVICE_IDS or device_id.startswith("ac:")


def resource_key_for(device_id: str, prop: str | None, action_type: str) -> str:
    if action_type in ("device_on", "device_off"):
        for spec in STATIC_DEVICE_SPECS:
            if spec.device_id == device_id and spec.switch_property != "power":
                return f"{device_id}:{spec.switch_property}"
        return f"{device_id}:power"
    if prop:
        return f"{device_id}:{prop}"
    if action_type == "device_set_mode":
        return f"{device_id}:mode"
    return f"{device_id}:state"


def list_capabilities(main_module: Any) -> list[dict[str, Any]]:
    """Return dynamic device capability catalog for the visual automation editor."""
    return [spec.to_legacy_device_dict() for spec in build_capability_registry(main_module)]


def get_capability_registry(main_module: Any) -> list[dict[str, Any]]:
    """Return full flat A6-3 capability descriptors across all registered devices."""
    return list_flat_capabilities(main_module)


def _executor(services: Any):
    # A controller-only namespace predating AppContainer must not hit the global registry.
    if inspect.getattr_static(services, "device_executor", _MISSING) is not _MISSING:
        return services.device_executor
    if inspect.getattr_static(services, "container", None) is not None:
        return services.container.device_executor
    from app.adapters.platform import isolated_executor

    return isolated_executor(services)


async def read_device_state(
    device_id: str,
    main_module: Any,
    *,
    force: bool = False,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Read one normalized rule snapshot through the same registry used for writes."""
    try:
        executor = _executor(main_module)
        adapter = executor.registry.resolve(device_id) if executor is not None else None
        if adapter is None:
            return {"online": False, "error": f"unknown device {device_id}"}
        snap = await asyncio.wait_for(adapter.read_state(device_id, force=force), timeout=timeout)
        if getattr(snap, "reported", None) and not device_id.startswith("ezviz:"):
            from app.realtime import observe
            observe(device_id, snap.reported)
        state = adapter.automation_state(device_id, snap)
        if force and (not snap.reported or snap.reported.get("stale") or snap.reported.get("cached") is True):
            return {**state, "_unverified": True}
        return state
    except Exception as exc:
        logger.debug("read_device_state failed device=%s type=%s", device_id, type(exc).__name__)
        return {"online": False, "error": str(exc)}


def _rejected(code: str, reason: str) -> dict[str, Any]:
    return {
        "ok": False, "confirmed": False, "offline": False, "state": {},
        "code": code, "error": reason, "attempts": 0, "duration_ms": 0,
    }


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
    source: str = "automation",
) -> dict[str, Any]:
    """Validate the rule once. Only DeviceExecutor may retry or dispatch it."""
    if isinstance(device_id, str) and (device_id.strip().lower() == "lock" or device_id.strip().lower().startswith("lock:")):
        raise PermissionError("安全红线：智能门锁严禁通过自动化或定时任务执行任何控制或开锁指令")
    from app.admin_policy import permit_action
    if not permit_action(device_id, action_type, prop, value):
        return _rejected("PERMISSION_REVOKED", "任务授权失效或设备已停用")
    spec = get_device_spec(device_id, main_module)
    if spec is None:
        return _rejected("UNKNOWN_DEVICE", f"未识别的设备 {device_id}")
    # Older rules may omit the property on mode/action commands.
    if not prop and action_type == "device_set_mode":
        prop = "mode" if spec.get_capability("mode") else "action"
    if prop == "action" and value is None:
        value = params.get("action")
    executor = _executor(main_module)
    if executor is None:
        return _rejected("EXECUTOR_UNAVAILABLE", "DeviceExecutor未初始化")
    if prop and not spec.get_capability(prop) and action_type not in ("device_on", "device_off"):
        # Some devices populate writable capabilities only after their first cloud sync.
        adapter = executor.registry.resolve(device_id)
        try:
            if adapter and await asyncio.wait_for(adapter.refresh_capabilities(), timeout=min(timeout, 8.0)):
                spec = get_device_spec(device_id, main_module)
                if spec is None:
                    return _rejected("UNKNOWN_DEVICE", f"未识别的设备 {device_id}")
        except Exception:
            return _rejected("CAPABILITY_UNAVAILABLE", "无法确认当前设备能力，未执行指令")
    validate = is_timer_action_allowed if source == "timer" else validate_action_against_registry
    valid, reason = validate(device_id, action_type, prop, value, main_module, spec=spec)
    if not valid:
        return _rejected("INVALID_ACTION", reason)
    if not spec.actions:
        return _rejected("READ_ONLY", f"设备 {spec.name} 为只读或未验证设备，不支持控制")
    if action_type in ("device_on", "device_off"):
        if prop and prop != spec.switch_property and not (
            spec.switch_property == "mode" and prop == "power" and action_type == "device_off"
        ):
            return _rejected("INVALID_ACTION", "设备开关与目标属性不匹配")
        if action_type not in spec.actions:
            return _rejected("INVALID_ACTION", f"设备 {spec.name} 不支持该开关操作")
    else:
        cap = spec.get_capability(prop) if prop else None
        if cap is None or not cap.writable or not cap.action_supported:
            return _rejected("UNSUPPORTED_PROPERTY", f"设备 {spec.name} 不支持属性 {prop}")
        if value is None or (cap.data_type == "bool" and value not in (True, False)):
            return _rejected("INVALID_VALUE", f"设备 {spec.name} 属性 {prop} 的值无效")
    res = await executor.execute(
        ActionCommand(
            device_id=device_id, action_type=action_type, property=prop, value=value,
            params=dict(params or {}), source=source,
        ),
        timeout=timeout, max_retries=max_retries,
    )
    return {
        "ok": res.ok, "confirmed": res.confirmed, "offline": res.offline,
        "state": res.state, "error": res.error, "code": res.code,
        "duration_ms": res.duration_ms, "attempts": res.attempts,
    }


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
    """Backward-compatible bridge; use the same validation as scheduled calls."""
    from app.core.container import container

    return await execute_device_action(
        device_id=device_id, action_type=action_type, prop=prop, value=value,
        params=params or {}, main_module=container, source=source,
        timeout=timeout, max_retries=max_retries,
    )
