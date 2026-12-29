"""Internal async EventBus decoupling device adapters from automations, alerts, and logs."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.core.logging import get_logger

logger = get_logger("domain.events")


@dataclass
class DomainEvent:
    event_type: str  # device_state_changed | device_offline | device_online | alarm | action_executed
    device_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = "system"
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


EventHandler = Callable[[DomainEvent], Awaitable[None] | None]


class EventBus:
    """Lightweight in-process pub/sub bus with isolated error handling per subscriber."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = {}

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        lst = self._subscribers.setdefault(event_type, [])
        if handler not in lst:
            lst.append(handler)

    def unsubscribe(self, event_type: str, handler: EventHandler) -> None:
        lst = self._subscribers.get(event_type)
        if lst and handler in lst:
            lst.remove(handler)

    async def publish(self, event: DomainEvent) -> int:
        handlers = list(self._subscribers.get(event.event_type, ())) + list(self._subscribers.get("*", ()))
        delivered = 0
        for h in handlers:
            try:
                ret = h(event)
                if asyncio.iscoroutine(ret) or isinstance(ret, Awaitable):
                    await ret
                delivered += 1
            except Exception as exc:
                logger.warning("event subscriber failed type=%s device=%s error=%s", event.event_type, event.device_id, exc)
        return delivered


event_bus = EventBus()
