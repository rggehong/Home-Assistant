"""Bounded, read-only verification of a single scheduled heating command."""
from __future__ import annotations

import asyncio
import inspect
from typing import Any

from app.core.logging import get_logger
from app.domain.models import ActionResult

logger = get_logger("purifier.readback")


def _extract_heating(st_obj: Any) -> bool | None:
    """Extract heating boolean from either nested status['control']['heating'] or flat status['heating']."""
    if not isinstance(st_obj, dict):
        return None
    ctrl = st_obj.get("control")
    if isinstance(ctrl, dict) and isinstance(ctrl.get("heating"), bool):
        return ctrl["heating"]
    if isinstance(st_obj.get("heating"), bool):
        return st_obj["heating"]
    return None


async def _read_controller_status(controller: Any) -> dict[str, Any] | None:
    if not hasattr(controller, "status"):
        return None
    fn = controller.status
    try:
        sig = inspect.signature(fn)
        if "force" in sig.parameters:
            res = await fn(refresh=True, force=True)
        else:
            res = await fn(refresh=True)
        return res if isinstance(res, dict) else None
    except Exception as exc:
        logger.debug("heating readback failed type=%s", type(exc).__name__)
        return None


async def verify_scheduled_heating(controller: Any, device_id: str, want_on: bool, reply: Any) -> ActionResult:
    result = reply.get("result") if isinstance(reply, dict) else None
    status = reply.get("status") if isinstance(reply, dict) else None
    status = status if isinstance(status, dict) else {}
    last_observed = None
    # Check the initial reply before waiting. OFF can take up to +20s to propagate.
    waits = (0, 3, 4, 5) if want_on else (0, 3, 4, 6, 7)
    for delay in waits:
        if delay:
            await asyncio.sleep(delay)
            status = await _read_controller_status(controller) or {}
        if status.get("state") == "auth_expired":
            return ActionResult(False, False, device_id, code="AUTH_EXPIRED", error="AI-LiNK 授权已过期")
        if status.get("online") is False or status.get("state") == "offline":
            return ActionResult(False, False, device_id, code="DEVICE_OFFLINE", offline=True, error="净水机当前离线")
        if result == "rejected":
            return ActionResult(False, False, device_id, code="REJECTED", error="设备拒绝操作")
        observed = _extract_heating(status)
        matched = observed is want_on or (observed is None and not delay and result in ("confirmed", "unchanged"))
        if matched and not status.get("stale") and not status.get("report_delayed"):
            if result == "unconfirmed" and reply.get("command_id"):
                if not delay or not controller.verify_heating(reply["command_id"], status):
                    continue
            return ActionResult(True, True, device_id, state=status)
        if observed is not None:
            last_observed = observed
        if not hasattr(controller, "status"):
            break
    error = "指令已下发，等待设备上报确认"
    if last_observed is not None:
        error = f"指令已下发，回读仍为{'开启' if last_observed else '关闭'}"
    return ActionResult(False, False, device_id, code="UNCONFIRMED", error=error, state=status)
