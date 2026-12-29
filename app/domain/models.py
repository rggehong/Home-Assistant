"""Brand-agnostic unified device domain models."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def matches_readback(observed: Any, expected: Any) -> bool:
    if observed is None or expected is None:
        return False
    if isinstance(expected, bool):
        return observed in (0, 1) and bool(observed) is expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return float(observed) == float(expected)
        except (TypeError, ValueError):
            return False
    return str(observed).strip().lower() == str(expected).strip().lower()


class StateSource(str, Enum):
    REPORTED = "reported"  # Confirmed live readback from device/cloud
    CACHED = "cached"      # In-memory/local cache (may lag live state)
    DESIRED = "desired"    # Requested target state awaiting confirmation
    UNKNOWN = "unknown"    # Unreachable or never reported


@dataclass
class DeviceStateSnapshot:
    """Explicitly separates desired, reported, cached, and unknown device states."""

    online: bool | None = None
    reported: dict[str, Any] = field(default_factory=dict)
    desired: dict[str, Any] = field(default_factory=dict)
    cached: dict[str, Any] = field(default_factory=dict)
    source: StateSource = StateSource.UNKNOWN
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    error: str | None = None

    def effective_value(self, prop: str) -> tuple[Any, StateSource]:
        if prop in self.reported:
            return self.reported[prop], StateSource.REPORTED
        if prop in self.cached:
            return self.cached[prop], StateSource.CACHED
        return None, StateSource.UNKNOWN


@dataclass
class UnifiedDevice:
    """Unified platform representation for any smart home device regardless of brand."""

    device_id: str
    name: str
    device_type: str
    brand: str
    model: str = ""
    room: str = ""
    vendor_device_id: str = ""
    protocol: str = ""
    capabilities: dict[str, Any] = field(default_factory=dict)
    actions: tuple[str, ...] = ()
    events: tuple[str, ...] = ()
    state: DeviceStateSnapshot = field(default_factory=DeviceStateSnapshot)


@dataclass
class ActionCommand:
    """Standardized control command shared across manual UI, schedules, timers, and automations."""

    device_id: str
    action_type: str  # device_on | device_off | device_set_value | device_set_mode | custom
    property: str | None = None
    value: Any = None
    params: dict[str, Any] = field(default_factory=dict)
    source: str = "api"  # manual | home_quick | schedule | timer | automation | api


@dataclass
class ClaimedScheduleCommand(ActionCommand):
    """Internal, already checkpointed job. Never selected by a user-supplied source or params."""

    source: str = field(default="schedule", init=False)


@dataclass
class ActionResult:
    """Honest, standardized execution outcome (never masks unconfirmed writes as confirmed)."""

    ok: bool
    confirmed: bool
    device_id: str
    code: str = "OK"
    error: str = ""
    offline: bool = False
    retryable: bool = False
    state: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0
    attempts: int = 0
