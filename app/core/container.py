"""Central dependency container for the SmartHome Platform.

Holds references to all device controllers, vendor adapters, domain services,
and application orchestrators so routers and services can depend on
``app.core.container`` instead of creating circular imports on ``app.main``.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.domain.adapter import AdapterRegistry
from app.domain.events import EventBus, event_bus as default_event_bus
from app.domain.executor import DeviceExecutor


@dataclass
class AppContainer:
    """Platform-wide service and adapter registry."""

    adapter_registry: AdapterRegistry = field(default_factory=AdapterRegistry)
    event_bus: EventBus = field(default_factory=lambda: default_event_bus)
    device_executor: DeviceExecutor | None = None

    # Device controllers / singletons (wired at bootstrap)
    registry: Any = None
    gree_adapter: Any = None
    aupu: Any = None
    aupu_mode_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    plug: Any = None
    opple_light: Any = None
    purifier: Any = None
    sony_tv: Any = None
    water_heater: Any = None
    range_hood: Any = None
    steam_oven: Any = None
    dreame: Any = None
    hotata: Any = None
    ezviz: Any = None
    xiaomi_scale: Any = None
    ais_light: Any = None

    # Application services / orchestrators
    app_version: str = ""
    static_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parents[1] / "static")
    aligenie_oauth: Any = None
    tmall_status: Any = None
    change_aupu: Any = None
    schedules: Any = None
    scene_manager: Any = None
    alert_monitor: Any = None
    automation_engine: Any = None
    timer_center: Any = None
    energy: Any = None
    smart_lock: Any = None
    zero_cold_schedules: Any = None
    purifier_schedules: Any = None
    oven_schedules: Any = None

    def __post_init__(self) -> None:
        if self.device_executor is None:
            self.device_executor = DeviceExecutor(
                registry=self.adapter_registry,
                bus=self.event_bus,
            )
        if self.automation_engine is not None and isinstance(self.device_executor, DeviceExecutor):
            self.device_executor.automation_engine = self.automation_engine

    def bind_platform_services(
        self,
        *,
        registry: Any,
        gree_adapter: Any,
        aupu: Any,
        aupu_mode_lock: asyncio.Lock,
        plug: Any,
        opple_light: Any,
        purifier: Any,
        sony_tv: Any,
        water_heater: Any,
        range_hood: Any,
        steam_oven: Any,
        dreame: Any,
        hotata: Any,
        ezviz: Any,
        xiaomi_scale: Any,
        ais_light: Any,
        schedules: Any,
        scene_manager: Any,
        alert_monitor: Any,
        automation_engine: Any,
        timer_center: Any,
        energy: Any = None,
        smart_lock: Any = None,
        zero_cold_schedules: Any,
        purifier_schedules: Any,
        oven_schedules: Any,
        aligenie_oauth: Any = None,
        tmall_status: Any = None,
        change_aupu: Any = None,
    ) -> "AppContainer":
        self.aligenie_oauth = aligenie_oauth
        self.tmall_status = tmall_status
        self.change_aupu = change_aupu
        self.registry = registry
        self.gree_adapter = gree_adapter
        self.aupu = aupu
        self.aupu_mode_lock = aupu_mode_lock
        self.plug = plug
        self.opple_light = opple_light
        self.purifier = purifier
        self.sony_tv = sony_tv
        self.water_heater = water_heater
        self.range_hood = range_hood
        self.steam_oven = steam_oven
        self.dreame = dreame
        self.hotata = hotata
        self.ezviz = ezviz
        self.xiaomi_scale = xiaomi_scale
        self.ais_light = ais_light
        self.schedules = schedules
        self.scene_manager = scene_manager
        self.alert_monitor = alert_monitor
        self.automation_engine = automation_engine
        if isinstance(self.device_executor, DeviceExecutor):
            self.device_executor.automation_engine = automation_engine
        self.timer_center = timer_center
        self.energy = energy
        self.smart_lock = smart_lock
        self.zero_cold_schedules = zero_cold_schedules
        self.purifier_schedules = purifier_schedules
        self.oven_schedules = oven_schedules
        if gree_adapter is not None:
            bound_ids = tuple(getattr(registry, "bound", {}).keys())
            self.adapter_registry.register(
                gree_adapter,
                device_ids=bound_ids,
                prefixes=("gree:", "ac:"),
            )
        from app.adapters.platform import register_platform_adapters

        register_platform_adapters(self)
        return self

    def summary(self) -> dict[str, Any]:
        return {
            "adapters": [item["adapter_id"] for item in self.adapter_registry.list_adapters()],
            "services": [
                name
                for name in (
                    "registry",
                    "aupu",
                    "plug",
                    "opple_light",
                    "purifier",
                    "sony_tv",
                    "water_heater",
                    "range_hood",
                    "steam_oven",
                    "dreame",
                    "hotata",
                    "ezviz",
                    "xiaomi_scale",
                    "ais_light",
                    "scene_manager",
                    "alert_monitor",
                    "automation_engine",
                    "timer_center",
                    "energy",
                )
                if getattr(self, name, None) is not None
            ],
        }


container = AppContainer()


def get_container() -> AppContainer:
    return container
