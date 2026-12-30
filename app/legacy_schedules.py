"""Shared contracts for legacy schedules and coordinated bath heater operations."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.aupu import MODE_LABELS, AupuCommand, AupuError
from app.core.container import container
from app.domain.models import ClaimedScheduleCommand

SONY_TV_DEVICE_ID = "sony-living-tv"
MIJIA_PLUG_DEVICE_ID = "mijia-plug-3"
AUPU_DEVICE_ID = "aupu-q360a-pro"


class ScheduleCreate(BaseModel):
    device_id: str
    action: Literal["on", "off"]
    run_at: datetime
    label: str | None = Field(default=None, max_length=60)
    command: dict[str, Any] | None = None


class AupuTimedMode(BaseModel):
    mode: int = Field(strict=True, ge=1, le=6)
    minutes: int = Field(default=30, strict=True, ge=5, le=120)
    light: bool | None = None


def _standby_command(action: str, command: dict[str, Any] | None) -> AupuCommand:
    # Legacy H5 supplied only "off". Never turn an empty or contradictory
    # schedule into a heating command, including after a restart.
    if action != "off" or (command and command != {"mode": 0}):
        raise ValueError("浴霸仅支持定时关机，请在浴霸面板选择具体模式开启")
    return AupuCommand(mode=0)


def power_command(item: dict[str, Any]) -> ClaimedScheduleCommand:
    target, action = item["device_id"], item["action"]
    if action not in ("on", "off") or not target:
        raise ValueError("无效的设备或定时开关动作")
    if target == AUPU_DEVICE_ID:
        _standby_command(action, item.get("command"))
    # Unknown legacy IDs are AC keys, never arbitrary platform devices.
    device_id = {AUPU_DEVICE_ID: "aupu", MIJIA_PLUG_DEVICE_ID: "plug",
                 SONY_TV_DEVICE_ID: "tv"}.get(target, f"ac:{target}")
    return ClaimedScheduleCommand(device_id, f"device_{action}")


async def change_aupu(payload: AupuCommand, *, timed: bool = False, minutes: int = 30) -> dict[str, Any]:
    if payload.mode is None:
        return await container.aupu.command(payload)
    async with container.aupu_mode_lock:
        from app.admin_policy import check, may_replace_legacy_timer
        replace_timer = may_replace_legacy_timer()
        if timed:
            check(replace_timer)
        timer = None
        if timed:
            status = await container.aupu.status()
            if not status.get("configured") or not status.get("online"):
                raise AupuError("浴霸未连接，未启动定时模式")
            # Persist the shutoff BEFORE sending the start command. A lost
            # acknowledgement must not remove this or the previous safeguard.
            try:
                mins = max(5, min(120, int(minutes or 30)))
                timer = container.schedules.add(ScheduleCreate(
                    device_id=AUPU_DEVICE_ID,
                    action="off",
                    run_at=datetime.now(timezone.utc) + timedelta(minutes=mins),
                    label=f"浴霸{MODE_LABELS[payload.mode]} {mins}分钟后自动关闭 · 模式{payload.mode}",
                ))
            except OSError as exc:
                raise AupuError("自动关闭任务保存失败，未启动浴霸") from exc
        try:
            result = await container.aupu.command(payload)
        except AupuError as exc:
            if timer:
                raise AupuError("未确认浴霸是否启动，已保留自动关闭任务，请检查实际状态") from exc
            raise
        try:
            if replace_timer:
                container.schedules.cancel_aupu_timers(keep=timer["id"] if timer else None)
        except OSError as exc:
            raise AupuError("浴霸模式已切换，但旧定时未能取消，请检查定时任务") from exc
        return {"device": result, "schedule": timer} if timer else result
