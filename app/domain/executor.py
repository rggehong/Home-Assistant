"""Unified DeviceExecutor providing consistent timeout, bounded retry, offline guard, and event emission."""
from __future__ import annotations

import asyncio
import time

from app.core.errors import SmartHomeError
from app.core.logging import get_logger
from app.control_context import audit_context, audit_refs
from app.domain.adapter import AdapterRegistry, adapter_registry
from app.domain.events import DomainEvent, EventBus, event_bus
from app.domain.models import ActionCommand, ActionResult, ClaimedScheduleCommand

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
        self.automation_engine = None

    async def execute(
        self,
        command: ActionCommand,
        *,
        timeout: float = 15.0,
        max_retries: int = 1,
    ) -> ActionResult:
        from app.admin_audit import record_execution

        with audit_context(native_command_id="", before={}) as context:
            if "request_state" in context:
                context["request_state"]["executor_used"] = True
            start = time.monotonic()
            try:
                from app.automation.ownership import command_reservation
                async with command_reservation(self.automation_engine, command) as allowed:
                    if allowed:
                        result = await self._execute(command, timeout=timeout, max_retries=max_retries)
                    else:
                        result = ActionResult(ok=False, confirmed=False, device_id=command.device_id,
                                              code="MISSING_OWNER", error="缺少有效的隐私恢复授权")
            except asyncio.CancelledError:
                await asyncio.to_thread(record_execution, command, None, int((time.monotonic() - start) * 1000))
                raise
            await asyncio.to_thread(record_execution, command, result, result.duration_ms)
            return result

    async def _execute(self, command: ActionCommand, *, timeout: float, max_retries: int) -> ActionResult:
        t0 = time.monotonic()
        adapter = self.registry.resolve(command.device_id)
        if adapter is None:
            final = ActionResult(
                ok=False, confirmed=False, device_id=command.device_id,
                code="ADAPTER_NOT_FOUND", error=f"未找到设备 {command.device_id} 对应的适配器",
            )
        else:
            # Claimed jobs use their driver's own guard/readback: a cached offline TV
            # must still wake, and an overdue protective OFF must still be attempted.
            claimed = isinstance(command, ClaimedScheduleCommand)
            attempts = max(1, int(max_retries) + 1) if adapter.retry_writes and not claimed else 1
            for attempt in range(1, attempts + 1):
                if not claimed:
                    try:
                        state = await asyncio.wait_for(
                            adapter.read_state(command.device_id, force=(attempt > 1)),
                            timeout=min(timeout, 8.0),
                        )
                    except Exception as exc:
                        # An unavailable preflight was historically an offline result, never a write.
                        logger.debug("device read failed device=%s type=%s", command.device_id, type(exc).__name__)
                        state = None
                    if state is None or state.online is not True:
                        final = ActionResult(
                            ok=False, confirmed=False, device_id=command.device_id,
                            code="DEVICE_OFFLINE", error=f"设备 {command.device_id} 当前离线",
                            offline=True, state={"online": False},
                        )
                        break
                    if attempt == 1:
                        audit_refs()["before"] = getattr(state, "reported", {})

                if not claimed:
                    from app.admin_policy import permit_action
                    if not permit_action(command.device_id, command.action_type, command.property, command.value):
                        final = ActionResult(ok=False, confirmed=False, device_id=command.device_id,
                                             code="PERMISSION_REVOKED", error="设备执行授权已失效")
                        break
                try:
                    from app.automation.ownership import dispatch_allowed
                    if not dispatch_allowed():
                        final = ActionResult(ok=False, confirmed=False, device_id=command.device_id,
                                             code="STALE_ACTION", error="操作已被接管或规则已失效")
                        break
                    final = await asyncio.wait_for(adapter.execute(command), timeout=timeout)
                except asyncio.TimeoutError:
                    final = ActionResult(
                        ok=False, confirmed=False, device_id=command.device_id,
                        code="COMMAND_TIMEOUT", error=f"设备 {command.device_id} 控制超时 ({timeout:g}s)",
                        retryable=True,
                    )
                except SmartHomeError as exc:
                    final = ActionResult(
                        ok=False, confirmed=False, device_id=command.device_id, code=exc.code,
                        error=exc.message, offline=exc.code == "DEVICE_OFFLINE", retryable=exc.retryable,
                    )
                except Exception as exc:
                    logger.warning("executor error device=%s type=%s", command.device_id, type(exc).__name__)
                    final = ActionResult(
                        ok=False, confirmed=False, device_id=command.device_id,
                        code="EXECUTION_ERROR", error=type(exc).__name__, retryable=isinstance(exc, OSError),
                    )
                if final.ok or final.offline or not final.retryable or attempt == attempts:
                    break
                await asyncio.sleep(0.4)
            final.attempts = attempt

        final.duration_ms = int((time.monotonic() - t0) * 1000)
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
                    "attempts": final.attempts,
                    "offline": final.offline,
                },
            )
        )
        return final


device_executor = DeviceExecutor()
