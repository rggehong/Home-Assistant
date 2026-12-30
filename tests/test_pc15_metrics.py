"""Offline PC-15 checks: no lifespan, production stores, transport, or hardware."""
import asyncio
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, call, patch

import tests._env  # noqa: F401
from app import realtime_metrics as metrics
from app.alerts import AlertMonitor
from app.domain.adapter import AdapterRegistry


@contextmanager
def fixture_db(path):
    connection = sqlite3.connect(path)
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


class LiveMetricsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"SMARTHOME_DATA_DIR": tmp, "GREE_DATA_DIR": tmp}))
        self.path = Path(tmp) / "timers.db"
        self.alerts = AlertMonitor()
        self.alerts.public_config = Mock(return_value={"enabled": True, "webhook_preview": "private"})
        self.store = NS(rule_counts=Mock(return_value=(3, 2)), activity=Mock(return_value={
            "recent": [{"name": "测试 https://private.invalid/link"}], "days": [], "hours": [],
        }))
        adapter = NS(adapter_id="test", brand="test", protocol="mock")
        registry = AdapterRegistry()
        registry.register(adapter, prefixes=("ac:",))
        self.services = NS(
            app_version="test", adapter_registry=registry, gree_adapter=adapter,
            schedules=NS(items=[]), timer_center=NS(db_path=self.path, _running=True),
            alert_monitor=self.alerts, automation_engine=NS(store=self.store),
            water_heater=NS(mqtt_diagnostics=Mock(return_value={
                "connected": True, "subscribed": False, "last_disconnect_reason": "private",
            })),
        )
        self.enterContext(patch.object(metrics, "container", self.services))
        for key in ("_system", "_activity", "_config"):
            self.enterContext(patch.object(metrics, key, metrics._Sample(30)))

    async def test_shared_snapshot_per_source_not_per_user(self):
        with fixture_db(self.path) as db:
            db.execute("CREATE TABLE timers (enabled INT, next_run_at TEXT, timezone TEXT)")
            now = datetime.now(timezone.utc).isoformat()
            db.executemany("INSERT INTO timers VALUES (?, ?, 'Asia/Shanghai')", [(1, now), (0, now), (1, None)])
        rows = await asyncio.gather(*(metrics.metrics_snapshot() for _ in range(50)))
        self.assertTrue(all(row == rows[0] for row in rows))
        row = rows[0]
        self.assertIsNone(row["alerts"]["count"])
        self.assertEqual(row["system"]["schedulers"]["timers_v2"], {
            "scheduler_running": True, "total_count": 3, "enabled_count": 2, "today_pending_count": 1,
        })
        self.assertEqual(row["system"]["mqtt"], {"connected": True, "subscribed": False})
        self.assertNotIn("private", str(row))
        self.alerts.public_config.assert_called_once()
        self.store.rule_counts.assert_called_once()
        self.store.activity.assert_called_once()
        self.services.water_heater.mqtt_diagnostics.assert_called_once()
        metrics.invalidate_metrics("automation.step")
        metrics.invalidate_metrics("workflow.step")
        await metrics.metrics_snapshot()
        self.store.activity.assert_called_once()
        self.store.rule_counts.assert_called_once()
        metrics.invalidate_metrics("automation.finished")
        await metrics.metrics_snapshot()
        self.assertEqual(self.store.activity.call_count, 2)
        self.assertEqual(self.store.rule_counts.call_count, 2)

    async def test_no_unrequested_section_or_cross_account_adapter_counts(self):
        self.assertEqual(await metrics.metrics_snapshot(system=False, overview=False, alerts=False), {})
        self.alerts.public_config.assert_not_called()
        self.store.rule_counts.assert_not_called()
        self.store.activity.assert_not_called()
        samples = {"ac:a": {"quality": "cached", "online": True}, "ac:b": {"quality": "stale", "online": False}}
        subset = await metrics.metrics_snapshot(devices=samples, overview=False, alerts=False)
        self.assertEqual(subset["system"]["adapter_states"], {"test": {"online": 1, "offline": 0, "unknown": 1}})
        other = await metrics.metrics_snapshot(devices={}, overview=False, alerts=False)
        self.assertEqual(other["system"]["adapter_states"], {})
        self.assertNotIn("total_count", other["system"]["schedulers"]["timers_v2"])
        self.assertFalse(self.path.exists())

    async def test_cancellation_and_invalidation_during_read(self):
        slot, started, resume = metrics._Sample(30), asyncio.Event(), asyncio.Event()
        reads = []

        async def load():
            reads.append(True)
            started.set()
            await resume.wait()
            return len(reads)

        first = asyncio.create_task(slot.get(load))
        second = asyncio.create_task(slot.get(load))
        await asyncio.wait_for(started.wait(), 2)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        slot.invalidate()
        resume.set()
        self.assertEqual(await asyncio.wait_for(second, 2), 2)
        self.assertEqual(await slot.get(load), 2)
        self.assertEqual(len(reads), 2)

    async def test_cached_alerts_no_extra_probes_no_duplicate_edges(self):
        monitor = self.alerts
        app = NS(registry=NS(cached=lambda: []))
        for key in ("sony_tv", "aupu", "plug", "opple_light", "purifier"):
            setattr(app, key, NS(status=AsyncMock(return_value={})))
        app.purifier.status.return_value = {
            "configured": True, "metrics": [{"key": "filter1", "label": "A", "value": 1}],
        }
        cfg = {"enabled": False, "purifier_filter_min_pct": 10, "ac_max_hours": 8}
        with (
            patch.object(monitor, "_load_raw_config", return_value=cfg),
            patch.object(monitor, "observe_connectivity"),
            patch("app.realtime.emit") as emitter,
            patch("app.alerts._post_feishu_sync") as send,
        ):
            # Simulate two existing monitor runs; a desktop snapshot must not add another.
            await monitor.collect_overview(app)
            await monitor.evaluate_and_notify(app)
            row = await metrics.metrics_snapshot(system=False, overview=False)
            self.assertEqual(row["alerts"]["count"], 1)
            self.assertEqual(app.purifier.status.await_count, 2)
            app.purifier.status.return_value = {}
            await monitor.evaluate_and_notify(app)
            row = await metrics.metrics_snapshot(system=False, overview=False)
            self.assertEqual(row["alerts"]["count"], 0)
            self.assertEqual(emitter.call_args_list, [
                call("alert.created", "purifier_filter:filter1", severity="warning"),
                call("alert.resolved", "purifier_filter:filter1", severity="warning"),
            ])
            send.assert_not_called()

    async def test_notification_error_signal_contains_no_error_payload(self):
        with (
            patch.object(self.alerts, "_load_raw_config", return_value={"webhook_url": "mock"}),
            patch("app.alerts._post_feishu_sync", side_effect=RuntimeError("private")),
            patch("app.realtime.emit") as emitter,
        ):
            with self.assertRaises(RuntimeError):
                await self.alerts.send_test()
            emitter.assert_called_once_with("notification.created", "test", severity="error")
            row = await metrics.metrics_snapshot(system=False, overview=False)
            self.assertIs(row["alerts"]["config"]["last_push_error"], True)
            self.assertNotIn("private", str(row))
