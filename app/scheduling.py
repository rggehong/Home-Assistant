"""Lifecycle and dispatch shared by the existing schedule stores (no data migration)."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from app.core.logging import get_logger
from app.domain.models import ActionResult, ClaimedScheduleCommand

logger = get_logger("scheduling")


async def run_periodic(name: str, tick: Callable[[], Awaitable[Any]], *,
                       interval: float, delay: float = 0,
                       is_idle: Callable[[], bool] | None = None,
                       idle_interval: float = 60.0) -> None:
    """Fixed delay after completion; backs off cleanly when an optional store is idle/empty."""
    if delay:
        await asyncio.sleep(delay)
    while True:
        if is_idle is not None:
            try:
                if is_idle():
                    await asyncio.sleep(max(interval, idle_interval))
                    continue
            except Exception as exc:
                logger.debug("schedule idle check fallback store=%s type=%s", name, type(exc).__name__)
        try:
            await tick()
        except Exception as exc:
            logger.error("schedule tick failed store=%s type=%s", name, type(exc).__name__)
        await asyncio.sleep(interval)


class ScheduleCoordinator:
    """Single lifecycle owner. Independent lanes keep cloud reads off the shutdown path."""

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []

    def start(self, services: Any) -> None:
        if self._tasks:
            raise RuntimeError("schedule workers already running")
        executor = services.device_executor
        if executor is None:
            raise RuntimeError("schedule executor unavailable")
        self._tasks = [
            asyncio.create_task(services.schedules.run(executor=executor), name="schedule:power"),
            asyncio.create_task(services.zero_cold_schedules.run_loop(executor=executor), name="schedule:preheat"),
            asyncio.create_task(services.purifier_schedules.run_loop(executor=executor), name="schedule:heating"),
            asyncio.create_task(services.oven_schedules.run_loop(executor=executor), name="schedule:cooking"),
            asyncio.create_task(services.timer_center.run_loop(services), name="schedule:timers"),
        ]
        if getattr(services, "energy", None) is not None:
            self._tasks.append(asyncio.create_task(services.energy.run_loop(), name="schedule:energy"))

    async def stop(self) -> None:
        tasks = self._tasks
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._tasks is tasks:
            self._tasks = []


async def dispatch_claimed(executor: Any, command: ClaimedScheduleCommand, **controllers: Any) -> ActionResult:
    """Only standalone tick(controller) callers need an isolated adapter registry."""
    if executor is None:
        if not controllers or any(value is None for value in controllers.values()):
            raise RuntimeError("schedule executor unavailable")
        from app.adapters.platform import isolated_executor

        executor = isolated_executor(SimpleNamespace(**controllers))
    # Includes the driver's own verification and staged cloud readback. Never resend.
    return await executor.execute(command, timeout=120.0, max_retries=0)


def expired_start(day: datetime, hhmm: str, now: datetime) -> bool:
    """Recheck the original two-minute start window immediately before dispatch."""
    hour, minute = map(int, hhmm.split(":"))
    planned = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    # Store eligibility uses integer seconds (0..120 inclusive).
    return not 0 <= (now.replace(microsecond=0) - planned).total_seconds() <= 120


class ClaimBatch:
    """Merge only unchanged rows after an await. CRUD runs on the same event loop."""

    def __init__(self, store: Any, items: list[dict]) -> None:
        self.store = store
        # Failure here must still prevent a new start.
        store._save(items)
        self.snapshots = {item["id"]: dict(item) for item in items if item.get("id")}

    def current(self, item: dict) -> bool:
        claimed = self.snapshots.get(item.get("id"))
        return claimed is not None and claimed in self.store._load()

    def finish(self, item: dict) -> None:
        rows = self.store._load()
        claimed = self.snapshots[item["id"]]
        for index, row in enumerate(rows):
            if row != claimed:
                continue
            rows[index] = item
            try:
                self.store._save(rows)
            except OSError as exc:
                # Keep the durable claim. A later OFF in this batch must still run;
                # it can persist both outcomes without replaying the command.
                logger.error("schedule outcome save failed type=%s store=%s",
                             type(exc).__name__, type(self.store).__name__)
            else:
                self.snapshots[item["id"]] = dict(item)
            return
