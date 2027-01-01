"""SmartHome Smart Lock Center (LOCK-P2 read-only KiwiOT adapter & real-time event service)."""
from __future__ import annotations

from app.smart_lock.adapter import LOCK_DOMAIN_EVENTS, SmartLockAdapter
from app.smart_lock.client import KiwiotReadOnlyClient
from app.smart_lock.models import (
    ConnectionState,
    DoorState,
    EventDirection,
    KiwiotTokenBundle,
    LockState,
    NormalizedLockEvent,
    SmartLockAuthError,
    SmartLockError,
    SmartLockNotFoundError,
    SmartLockRateLimitError,
    stable_device_id,
)
from app.smart_lock.service import SmartLockService
from app.smart_lock.store import SmartLockStore
from app.smart_lock.ws_client import KiwiotWebSocketClient

smart_lock_service = SmartLockService()

__all__ = [
    "ConnectionState",
    "DoorState",
    "EventDirection",
    "KiwiotReadOnlyClient",
    "KiwiotTokenBundle",
    "KiwiotWebSocketClient",
    "LOCK_DOMAIN_EVENTS",
    "LockState",
    "NormalizedLockEvent",
    "SmartLockAdapter",
    "SmartLockAuthError",
    "SmartLockError",
    "SmartLockNotFoundError",
    "SmartLockRateLimitError",
    "SmartLockService",
    "SmartLockStore",
    "smart_lock_service",
    "stable_device_id",
]
