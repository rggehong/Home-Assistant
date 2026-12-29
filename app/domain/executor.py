"""Unified DeviceExecutor providing consistent timeout, bounded retry, offline guard, and event emission."""
from __future__ import annotations

import asyncio
import time

from app.core.errors import SmartHomeError
from app.core.logging import get_logger
from app.domain.adapter import AdapterRegistry, adapter_registry
from app.domain.events import DomainEvent, EventBus, event_bus
from app.domain.models import ActionCommand, ActionResult

logger = get_logger("domain.executor")


class DeviceExecutor:
    """Single execution entry point for manual UI, quick cards, timers, and automations."""

    def __init__(
        self,
        registry: AdapterRegistry = adapter_registry,
        bus: EventBus = event_bus,
    ) -> None:
        self.registry = registry
        self.bus = bus

    async def execute(
        self,
        command: ActionCommand,
        *,
        timeout: float = 15.0,
        max_retries: int = 1,
    ) -> ActionResult:
        t0 = time.monotonic()
        adapter = self.registry.resolve(command.device_id)
        if adapter is None:
            return ActionResult(
                ok=False,
                confirmed=False,
                device_id=command.device_id,
                code="ADAPTER_NOT_FOUND",
                error=f"未找到设备 {command.device_id} 对应的适配器",
                duration_ms=int((time.monotonic() - t0) * 1000),
            )

        attempts = max(1, int(max_retries) + 1)
        last_res: ActionResult | None = None
        for attempt in range(1, attempts + 1):
            try:
                state = await asyncio.wait_for(
                    adapter.read_state(command.device_id, force=(attempt > 1)),
                    timeout=min(timeout, 8.0),
                )
                if state.online is False:
                    last_res = ActionResult(
                        ok=False,
                        confirmed=False,
                        device_id=command.device_id,
                        code="DEVICE_OFFLINE",
                        error=f"设备 {command.device_id} 当前离线",
                        offline=True,
                        retryable=False,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                    )
                    break

                res = await asyncio.wait_for(adapter.execute(command), timeout=timeout)
                res.duration_ms = int((time.monotonic() - t0) * 1000)
                last_res = res
                if res.ok or not res.retryable:
                    break
            except asyncio.TimeoutError:
                last_res = ActionResult(
                    ok=False,
                    confirmed=False,
                    device_id=command.device_id,
                    code="COMMAND_TIMEOUT",
                    error=f"设备 {command.device_id} 控制超时 ({timeout:.0f}s)",
                    retryable=True,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            except SmartHomeError as exc:
                last_res = ActionResult(
                    ok=False,
                    confirmed=False,
                    device_id=command.device_id,
                    code=exc.code,
                    error=exc.message,
                    offline=(exc.code == "DEVICE_OFFLINE"),
                    retryable=exc.retryable,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
                if not exc.retryable:
                    break
            except Exception as exc:
                logger.warning("executor unexpected error device=%s attempt=%d err=%s", command.device_id, attempt, exc)
                last_res = ActionResult(
                    ok=False,
                    confirmed=False,
                    device_id=command.device_id,
                    code="EXECUTION_ERROR",
                    error=str(exc) or type(exc).__name__,
                    retryable=True,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            if attempt < attempts:
                await asyncio.sleep(0.3)

        final = last_res or ActionResult(
            ok=False, confirmed=False, device_id=command.device_id, code="UNKNOWN_ERROR", error="未知执行错误"
        )
        await self.bus.publish(
            DomainEvent(
                event_type="action_executed",
                device_id=command.device_id,
                source=command.source,
                payload={
                    "action_type": command.action_type,
                    "property": command.property,
                    "ok": final.ok,
                    "confirmed": final.confirmed,
                    "code": final.code,
                },
            )
        )
        return final


device_executor = DeviceExecutor()
