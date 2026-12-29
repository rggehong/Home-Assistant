"""Unified SmartHome device domain models, adapter contract, executor, and event bus."""
from app.domain.adapter import AdapterRegistry, BaseDeviceAdapter, adapter_registry
from app.domain.events import DomainEvent, EventBus, event_bus
from app.domain.executor import DeviceExecutor, device_executor
from app.domain.models import ActionCommand, ActionResult, DeviceStateSnapshot, StateSource, UnifiedDevice

__all__ = [
    "StateSource",
    "DeviceStateSnapshot",
    "UnifiedDevice",
    "ActionCommand",
    "ActionResult",
    "BaseDeviceAdapter",
    "AdapterRegistry",
    "adapter_registry",
    "DomainEvent",
    "EventBus",
    "event_bus",
    "DeviceExecutor",
    "device_executor",
]
