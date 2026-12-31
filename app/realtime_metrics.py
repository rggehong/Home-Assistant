"""Shared, local-only projections. Callers must authorize each section before reading it."""
from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core import get_logger, scrub_secrets, settings
from app.core.container import container

logger = get_logger("realtime_metrics")


class _Sample:
    """Single-flight per process/loop. A disconnected client cannot cancel a shared read."""

    def __init__(self, ttl: float):
        self.ttl = ttl
        self.deadline = 0.
        self.epoch = 0
        self.data = None
        self.pending = None

    def invalidate(self):
        self.epoch += 1
        self.deadline = 0.

    async def get(self, load):
        if time.monotonic() < self.deadline:
            return self.data
        if not self.pending:
            self.pending = asyncio.create_task(self._read(load))
        return await asyncio.shield(self.pending)

    async def _read(self, load):
        try:
            # A commit during a query needs a fresh projection, not a full TTL of old data.
            for _ in range(2):
                epoch = self.epoch
                try:
                    self.data = await load()
                except Exception as exc:
                    logger.debug("local projection unavailable: %s", type(exc).__name__)
                    self.data = None
                self.deadline = time.monotonic() + (self.ttl if self.data is not None else 3)
                if epoch == self.epoch:
                    break
                self.deadline = 0.
            return self.data
        finally:
            self.pending = None


_system = _Sample(10)
_activity = _Sample(30)
_config = _Sample(30)


def invalidate_metrics(kind: str) -> None:
    """Also callable from an event producer thread. Never read storage on the writer."""
    if kind.endswith((".step", ".progress", ".log")):
        return
    if kind.startswith(("automation.", "schedule.", "workflow.", "timer.")):
        _system.invalidate()
    if kind.startswith("automation."):
        _activity.invalidate()
    if kind == "notification.updated":
        _config.invalidate()
    if kind.startswith(("resource.", "system.")):
        _system.invalidate()


@contextmanager
def _readonly(path: Path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
    try:
        yield conn
    finally:
        conn.close()


def _timer_counts(center) -> dict[str, Any]:
    # TimerCenter.summary() may create a schema, loads action JSON and reads follow-ups.
    # Only the three projected fields below are needed for the dashboard.
    from app.timers import _parse_iso

    tz = settings.tz
    today = datetime.now(tz).date()
    total = enabled = pending = 0
    with _readonly(center.db_path) as conn:
        for active, raw, zone in conn.execute("SELECT enabled, next_run_at, timezone FROM timers"):
            total += 1
            if active:
                enabled += 1
                when = _parse_iso(raw, zone)
                if when and when.astimezone(tz).date() == today:
                    pending += 1
    return {"total_count": total, "enabled_count": enabled, "today_pending_count": pending}


def _local_metrics():
    pid = os.getpid()
    runtime = {"pid": pid, "thread_count": threading.active_count()}
    try:
        runtime["fd_count"] = len(os.listdir(f"/proc/{pid}/fd"))
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                runtime["rss_mb"] = round(int(line.split()[1]) / 1024, 2)
                break
    except (OSError, ValueError, IndexError) as exc:
        logger.debug("process stats unavailable: %s", type(exc).__name__)

    databases = []
    try:
        for path in sorted(settings.data_dir.glob("*.db")):
            databases.append({"name": path.name, "size_kb": round(path.stat().st_size / 1024, 1)})
    except OSError as exc:
        logger.debug("database sizes unavailable: %s", type(exc).__name__)

    timers = {"scheduler_running": getattr(container.timer_center, "_running", None)}
    schedulers = {"timers_v2": timers, "legacy_schedules": len(getattr(container.schedules, "items", ()))}
    try:
        timers.update(_timer_counts(container.timer_center))
    except (sqlite3.Error, OSError, AttributeError, ValueError, KeyError) as exc:
        logger.debug("timer counts unavailable: %s", type(exc).__name__)
    try:
        counts = container.automation_engine.store.rule_counts()
        schedulers.update(automation_rules=counts[0], automation_enabled=counts[1])
    except (sqlite3.Error, OSError, AttributeError) as exc:
        logger.debug("automation counts unavailable: %s", type(exc).__name__)
    return runtime, databases, schedulers


async def _sample_system():
    # Match the process/CPU baselines already displayed by /api/system/diagnostics.
    from app.routers.web_auth import _CPU_STARTED_AT, _PROCESS_STARTED_AT

    started = time.monotonic()
    runtime, databases, schedulers = await asyncio.to_thread(_local_metrics)
    uptime = max(0., time.monotonic() - _PROCESS_STARTED_AT)
    if uptime >= 1:
        runtime["cpu_mean_pct"] = round(100 * max(0., time.process_time() - _CPU_STARTED_AT) / uptime, 2)
    runtime["asyncio_task_count"] = len(asyncio.all_tasks())
    adapters = container.adapter_registry.list_adapters()
    mqtt = {}
    diagnostics = getattr(container.water_heater, "mqtt_diagnostics", None)
    if diagnostics:
        try:
            info = diagnostics()  # In-memory counters; never request a session or reconnect.
            for key in ("connected", "subscribed"):
                if isinstance(info.get(key), bool):
                    mqtt[key] = info[key]
        except Exception as exc:
            logger.debug("MQTT cache unavailable: %s", type(exc).__name__)
    return {"ok": True, "version": container.app_version, "uptime_seconds": int(uptime),
            "runtime": runtime, "databases": databases, "schedulers": schedulers, "mqtt": mqtt,
            "adapters": {"count": len(adapters), "items": adapters},
            "sample_ms": round((time.monotonic() - started) * 1000), "sampled_at": time.time()}


def _adapter_summary(devices: dict[str, Any]) -> dict[str, Any]:
    # Never cache a permission-filtered projection or merge unscoped device samples back in.
    # The UI joins its full, authorized catalogue: unobserved endpoints also count as unknown.
    states: dict[str, dict[str, int]] = {}
    for key, sample in devices.items():
        adapter = container.adapter_registry.resolve(key)
        if not adapter:
            continue
        row = states.setdefault(adapter.adapter_id, {"online": 0, "offline": 0, "unknown": 0})
        value = sample.get("online") if sample.get("quality") in ("reported", "cached") else None
        row["online" if value is True else "offline" if value is False else "unknown"] += 1
    ac = states.get(getattr(container.gree_adapter, "adapter_id", ""), {})
    return {"adapter_states": states, "ac_registry": ac}


def _text(value):
    value = scrub_secrets(str(value or ""))
    return re.sub(r"(?:https?|rtsp)://\S+|(?:\d{1,3}\.){3}\d{1,3}", "[已隐藏]", value, flags=re.I)[:300]


async def _sample_activity():
    data = await asyncio.to_thread(container.automation_engine.store.activity, datetime.now(timezone.utc))
    for item in data["recent"]:
        item["name"] = _text(item["name"])
    return data


async def _sample_config():
    cfg = await asyncio.to_thread(container.alert_monitor.public_config)
    keys = ("enabled", "webhook_configured", "secret_configured", "cooldown_minutes", "ac_max_hours",
            "aupu_max_minutes", "purifier_filter_min_pct", "notify_offline", "notify_recovery")
    return {key: cfg[key] for key in keys if key in cfg}


async def metrics_snapshot(
    *,
    system: bool = True,
    overview: bool = True,
    alerts: bool = True,
    devices: dict[str, Any] | None = None,
    principal_id: str | None = None,
) -> dict[str, Any]:
    """Never poll a controller, start a monitor, post a notification, or initialize a database."""
    reads = {}
    if system:
        reads["system"] = _system.get(_sample_system)
    if overview:
        reads["activity"] = _activity.get(_sample_activity)
    if alerts:
        reads["config"] = _config.get(_sample_config)
    data = dict(zip(reads, await asyncio.gather(*reads.values()), strict=True))
    result = {}
    if system:
        result["system"] = {**(data["system"] or {"ok": False}), **_adapter_summary(devices or {})}
    if overview:
        result["overview"] = {"activity": data["activity"]}
    if alerts:
        cached = container.alert_monitor.cached_alerts()
        config = dict(data["config"] or {}, last_push_at=cached["last_push_at"], last_push_error=cached["last_push_error"])
        fields = ("id", "severity", "device", "title", "detail")
        base_rows = [{key: _text(item.get(key)) for key in fields} for item in cached["alerts"]]
        decorated = container.alert_monitor.decorate_for_principal(
            base_rows,
            principal_id or "legacy",
            read_only=True,
        )
        rows = decorated["alerts"]
        unread_count = decorated["unread_count"] if cached["checked_at"] else None
        unack_count = decorated["unacknowledged_count"] if cached["checked_at"] else None
        result["alerts"] = {
            "alerts": rows,
            "checked_at": cached["checked_at"],
            "count": cached["count"],
            "unread_count": unread_count,
            "unacknowledged_count": unack_count,
            "config": config,
        }
    return result
