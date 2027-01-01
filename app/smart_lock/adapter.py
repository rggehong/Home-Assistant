"""Unified BaseDeviceAdapter wrapper for KiwiOT Smart Locks (generic executor permanently READ_ONLY)."""
from __future__ import annotations

from typing import Any

from app.domain.adapter import BaseDeviceAdapter
from app.domain.models import (
    ActionCommand,
    ActionResult,
    DeviceStateSnapshot,
    StateSource,
    UnifiedDevice,
)
from app.smart_lock.models import ConnectionState, compute_control_mode
from app.smart_lock.service import SmartLockService

LOCK_DOMAIN_EVENTS: tuple[str, ...] = (
    "lock.unlocked",
    "lock.locked",
    "lock.doorbell_ring",
    "lock.wandering",
    "lock.alarm",
    "lock.battery_low",
    "lock.active_monitor",
)


class SmartLockAdapter(BaseDeviceAdapter):
    """Read-only BaseDeviceAdapter for Xingyueshen / KiwiOT smart locks.

    SECURITY INVARIANT: `execute()` unconditionally refuses all commands in P2
    and NEVER executes remote unlock through the generic device executor.
    """

    adapter_id = "kiwiot_smart_lock"
    brand = "xingyueshen_kiwiot"
    protocol = "kiwiot_cloud_ws"
    retry_writes = False

    def __init__(self, service: SmartLockService) -> None:
        self.service = service

    def _resolve_device_dict(self, device_id: str) -> dict[str, Any] | None:
        if device_id == "lock":
            devices = self.service.list_devices()
            return devices[0] if devices else None
        return self.service.store.get_device(device_id, include_vendor_did=False)

    @staticmethod
    def _to_snapshot(
        dev: dict[str, Any] | None,
        *,
        ws_connected: bool,
        policy: dict[str, Any] | None = None,
    ) -> DeviceStateSnapshot:
        if dev is None:
            return DeviceStateSnapshot(online=None, source=StateSource.UNKNOWN, error="smart_lock_unconfigured")

        conn_state = str(dev.get("connection_state") or ConnectionState.UNKNOWN.value)
        # CRITICAL: sleeping low-power locks are healthy/reachable, NEVER offline!
        if conn_state in (ConnectionState.ONLINE.value, ConnectionState.SLEEPING.value):
            online: bool | None = True
        elif conn_state == ConnectionState.OFFLINE.value:
            online = False
        else:
            online = True if ws_connected else None

        control_mode, read_only = compute_control_mode(policy)
        payload: dict[str, Any] = {
            "device_id": dev["device_id"],
            "name": dev["name"],
            "connection_state": conn_state,
            "lock_state": dev.get("lock_state", "unknown"),
            "lock_state_source": dev.get("lock_state_source", "event_inferred"),
            "door_state": dev.get("door_state", "unknown"),
            "battery_pct": dev.get("battery_pct"),
            "battery_peephole_pct": dev.get("battery_peephole_pct"),
            "low_battery": dev.get("low_battery"),
            "wifi_rssi": dev.get("wifi_rssi"),
            "lkset_mask": dev.get("lkset_mask"),
            "ulkway_mask": dev.get("ulkway_mask"),
            "lkset_features": dev.get("lkset_features") or [],
            "supports_door_sensor": bool(dev.get("supports_door_sensor")),
            "last_event_at": dev.get("last_event_at"),
            "last_event_type": dev.get("last_event_type"),
            "last_auth_method": dev.get("last_auth_method"),
            "last_direction": dev.get("last_direction"),
            "ws_connected": ws_connected,
            "read_only": read_only,
            "control_mode": control_mode,
            "executor_read_only": True,
        }
        has_live = bool(ws_connected and dev.get("last_live_event_at"))
        src = StateSource.REPORTED if has_live else StateSource.CACHED
        return DeviceStateSnapshot(
            online=online,
            reported=payload if src == StateSource.REPORTED else {},
            cached=payload if src != StateSource.REPORTED else {},
            source=src,
            updated_at=str(dev.get("updated_at") or ""),
        )

    async def list_devices(self) -> list[UnifiedDevice]:
        ws_connected = self.service.ws_client.connected
        policy = self.service.store.get_unlock_policy()
        control_mode, read_only = compute_control_mode(policy)
        result: list[UnifiedDevice] = []
        for dev in self.service.list_devices():
            snap = self._to_snapshot(dev, ws_connected=ws_connected, policy=policy)
            result.append(
                UnifiedDevice(
                    device_id=dev["device_id"],
                    name=dev["name"],
                    device_type="smart_lock",
                    brand=self.brand,
                    model=dev.get("model") or dev.get("product_id") or "",
                    room=dev.get("group_name") or "",
                    vendor_device_id="",  # Never expose raw vendor DID in unified listing
                    protocol=self.protocol,
                    capabilities={
                        **(dev.get("capabilities") or {}),
                        "read_only": read_only,
                        "control_mode": control_mode,
                        "remote_unlock_enabled": not read_only,
                        "executor_read_only": True,
                    },
                    actions=(),
                    events=LOCK_DOMAIN_EVENTS,
                    state=snap,
                )
            )
        return result

    async def read_state(self, device_id: str, *, force: bool = False) -> DeviceStateSnapshot:
        if force and self.service.is_authorized():
            await self.service.sync(source="adapter_read", bypass_cooldown=False)
        dev = self._resolve_device_dict(device_id)
        policy = self.service.store.get_unlock_policy()
        return self._to_snapshot(dev, ws_connected=self.service.ws_client.connected, policy=policy)

    def automation_state(self, device_id: str, snapshot: DeviceStateSnapshot) -> dict[str, Any]:
        raw = super().automation_state(device_id, snapshot)
        return {
            "online": snapshot.online is True,
            "connection_state": raw.get("connection_state", ConnectionState.UNKNOWN.value),
            "lock_state": raw.get("lock_state", "unknown"),
            "lock_state_source": raw.get("lock_state_source", "event_inferred"),
            "door_state": raw.get("door_state", "unknown"),
            "battery_pct": raw.get("battery_pct"),
            "low_battery": raw.get("low_battery"),
            "last_event_type": raw.get("last_event_type"),
            "last_auth_method": raw.get("last_auth_method"),
            "last_direction": raw.get("last_direction"),
            "last_event_at": raw.get("last_event_at"),
            "ws_connected": bool(raw.get("ws_connected")),
        }

    async def execute(self, command: ActionCommand) -> ActionResult:
        return ActionResult(
            ok=False,
            confirmed=False,
            device_id=command.device_id,
            code="READ_ONLY",
            error="智能门锁P2阶段为只读接入，且严禁通过通用执行器执行开锁",
            retryable=False,
            duration_ms=0,
        )

    async def start(self) -> None:
        await self.service.start()

    async def stop(self) -> None:
        await self.service.stop()
