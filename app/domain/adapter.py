"""Abstract BaseDeviceAdapter contract and thread-safe AdapterRegistry."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.domain.models import ActionCommand, ActionResult, DeviceStateSnapshot, UnifiedDevice


class BaseDeviceAdapter(ABC):
    """Standard interface every brand/protocol adapter implements to join the platform."""

    adapter_id: str = ""
    brand: str = ""
    protocol: str = ""
    # An ambiguous timeout must never replay a relative or multi-stage operation.
    retry_writes: bool = True

    @abstractmethod
    async def list_devices(self) -> list[UnifiedDevice]:
        """Return all devices managed by this adapter with normalized capabilities."""

    @abstractmethod
    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        """Read current device state (distinguishing reported vs cached vs unknown)."""

    async def refresh_capabilities(self) -> bool:
        """Return True if a cold dynamic capability catalog can be checked again."""
        return False

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        """Project observed values onto the rule engine's stable field names, never desired values."""
        return {**snapshot.cached, **snapshot.reported, "online": snapshot.online is True}

    @abstractmethod
    async def execute(self, command: ActionCommand) -> ActionResult:
        """Execute a control command and verify real device readback when supported."""

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None


class AdapterRegistry:
    """Central registry mapping device_ids / prefixes to their owning BaseDeviceAdapter."""

    def __init__(self) -> None:
        self._adapters: dict[str, BaseDeviceAdapter] = {}
        self._device_map: dict[str, str] = {}
        self._prefix_map: dict[str, str] = {}

    def register(
        self,
        adapter: BaseDeviceAdapter,
        *,
        device_ids: tuple[str, ...] = (),
        prefixes: tuple[str, ...] = (),
    ) -> None:
        aid = adapter.adapter_id or adapter.__class__.__name__
        self._adapters[aid] = adapter
        for did in device_ids:
            self._device_map[did] = aid
        for pfx in prefixes:
            self._prefix_map[pfx] = aid

    def unregister(self, adapter_id: str) -> None:
        self._adapters.pop(adapter_id, None)
        self._device_map = {k: v for k, v in self._device_map.items() if v != adapter_id}
        self._prefix_map = {k: v for k, v in self._prefix_map.items() if v != adapter_id}

    def resolve(self, device_id: str) -> BaseDeviceAdapter | None:
        aid = self._device_map.get(device_id)
        if aid and aid in self._adapters:
            return self._adapters[aid]
        for pfx, paid in self._prefix_map.items():
            if device_id.startswith(pfx) and paid in self._adapters:
                return self._adapters[paid]
        return None

    def registered_device_ids(self, *, exclude: BaseDeviceAdapter | None = None) -> set[str]:
        """Explicit IDs only; prefixes and adapter counts are not device counts."""
        return {key for key, aid in self._device_map.items() if self._adapters.get(aid) is not exclude}

    def list_adapters(self) -> list[dict[str, Any]]:
        return [
            {
                "adapter_id": aid,
                "brand": ad.brand,
                "protocol": ad.protocol,
            }
            for aid, ad in self._adapters.items()
        ]


adapter_registry = AdapterRegistry()
