"""Isolated analytics queries against production schema + offline ingestion."""
import csv
import io
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from app import admin_db, admin_resources, analytics as a, telemetry
from app.core.container import AppContainer
from app.routers import analytics as api


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "admin.db"
        self.enterContext(patch.object(admin_db, "database", return_value=path))
        ctx = AppContainer(registry=SimpleNamespace(cached=lambda: []))
        self.enterContext(patch.object(admin_resources, "container", ctx))
        admin_db.migrate(path)
        self.day = int(datetime(2026, 12, 7, tzinfo=a.ZONE).timestamp())  # Monday
        self.now = self.day + 3600
        self.enterContext(patch.object(a.time, "time", return_value=self.now))

    def feed(self, cap, pairs, device="plug"):
        batch = []
        for at, value, *quality in pairs:
            stamp = self.day + at
            batch.append((device, cap, json.dumps(value), telemetry.UNITS[cap], stamp,
                          stamp, "lan", quality[0] if quality else "measured"))
        telemetry.persist(batch)

    def test_raw_latest_paging_and_scope(self):
        self.feed("power", [(0, False), (300, True), (600, True, "cached")])
        self.feed("power", [(0, True)], "tv")
        visible = {"plug"}
        self.assertEqual(["power"], a.catalog(visible)["capabilities"])
        page = a.history(visible, limit=2)
        self.assertTrue(page["more"])
        self.assertEqual([False, True], [r["value"] for r in page["items"]])
        self.assertEqual(a.history(visible, offset=2)["items"], a.latest(visible)["items"])
        self.assertEqual([], a.latest(set())["items"])
        with self.assertRaises(HTTPException):
            a.history(visible, device_ids="plug,tv")
        with self.assertRaises(HTTPException):
            a.window(100, 100)

    def test_rollup_boundary_and_weight(self):
        self.feed("temperature", [(-5, 9), (0, 10), (300, 15), (600, 70, "cached"), (86400, 20)])
        end = self.day + 2 * a.DAY
        for grain, n_rows in (("hour", 2), ("day", 2), ("week", 1), ("month", 1)):
            items = a.history(None, grain=grain, start=self.day, end=end)["items"]
            self.assertEqual(n_rows, len(items))
            self.assertEqual(3, sum(i["n"] for i in items))
            self.assertEqual(15 if n_rows == 1 else 12.5, items[0]["value"])
        items = a.history(None, grain="day", start=self.day + 1, end=self.day + 3600)["items"]
        self.assertEqual([15], [i["value"] for i in items])
        self.feed("power", [(0, True), (300, False)])
        item = a.history(None, capability="power", grain="week")["items"][0]
        self.assertIsNone(item["average"])
        self.assertIs(item["value"], False)
        self.assertTrue(item["first_value"])

    def test_csv_quoting_and_timezone(self):
        self.feed("mode", [(30, "  =SUM(2,3)")])
        exported = a.export(None, capability="mode")
        first = next(csv.DictReader(io.StringIO(exported.lstrip("\ufeff"))))
        self.assertEqual("'  =SUM(2,3)", first["value"])
        self.assertEqual("2026-12-07T00:00:30+08:00", first["observed_at"])

    def test_enum_codes_and_cross_month_aggregates(self):
        self.feed("mode", [(0, 1), (300, 4)])
        item = a.history(None, grain="hour")["items"][0]
        self.assertEqual(4, item["value"])
        self.assertIsNone(item["average"])
        self.feed("temperature", [(-7 * a.DAY, 10), (0, 11)])
        items = a.history(None, capability="temperature", grain="month",
                          start=self.day - 8 * a.DAY, end=self.day + a.DAY)["items"]
        self.assertEqual([10, 11], [i["value"] for i in items])

    def test_two_devices_single_count_and_daily_reconciliation(self):
        self.feed("energy_kwh", [(-600, 0), (-300, .1), (30, .2)])
        self.feed("electric_power", [(-600, 100), (0, 100)], "tv")
        cfg = dict(price=.8, raw_days=90, hour_days=365, day_days=1095, excluded=[])
        a.save_config(cfg)
        both = a.energy(None)
        self.assertEqual("mixed", both["selected"]["quality"])
        self.assertAlmostEqual(both["selected"]["kwh"], sum(m["kwh"] or 0 for m in both["trend"]))
        a.save_config({**cfg, "excluded": ["tv"]})
        only = a.energy(None)
        self.assertAlmostEqual(.16, only["selected"]["cost"])
        self.assertEqual(["plug"], [d["device_id"] for d in only["devices"]])

    def test_config_is_strict_and_never_prunes(self):
        self.feed("electric_power", [(0, 300)])
        payload = dict(price=0.6, raw_days=1, hour_days=2, day_days=3, excluded=["plug", "plug"])
        with self.assertRaises(ValidationError):
            api.Config(**{**payload, "hour_days": 4})
        with patch.object(api, "scope", return_value=set()):
            with self.assertRaises(HTTPException):
                api.save_config(None, api.Config(**payload))
        saved = a.save_config(payload)
        self.assertEqual(["plug"], saved["excluded"])
        self.assertEqual([], a.energy(None)["devices"])
        self.assertEqual([], a.energy(set())["excluded"])
        self.assertEqual(1, len(a.history(None)["items"]))
        with self.assertRaises(HTTPException):
            a.save_config({**payload, "excluded": ["invented"]})

    def test_meter_counter_first_reset_and_partial(self):
        self.feed("energy_kwh", [(0, 10), (300, 10.2), (600, 0), (900, .1), (3500, 8)])
        self.feed("electric_power", [(0, 1000), (300, 1000)])
        result = a.energy(None)
        measured = result["today"]
        self.assertEqual(1, measured["resets"])
        self.assertEqual(1, measured["gaps"])
        self.assertAlmostEqual(.3, measured["measured_kwh"])
        self.assertIsNone(measured["estimated_kwh"])
        self.assertIsNone(result["current_w"])
        self.assertIsNone(result["yesterday"]["kwh"])
        self.assertTrue(measured["partial"])

    def test_integral_interpolation_standby_and_missing(self):
        self.feed("power", [(2700, False)])
        self.feed("electric_power", [(2700, 0), (3300, 600)])
        start, end = self.day + 3000, self.day + 3300
        result = a.energy({"plug"}, start=start, end=end)
        self.assertEqual("estimated", result["selected"]["quality"])
        self.assertAlmostEqual(450 * 300 / 3600000, result["selected"]["kwh"])
        self.assertEqual(600, result["current_w"])
        self.assertIsNone(result["devices"][0]["standby_w"])  # end is exclusive
        self.assertEqual(300, a.energy(None)["devices"][0]["standby_w"])
        self.assertIsNone(a.energy({"tv"})["current_w"])
        self.assertEqual(.001, a._number(1, "Wh", "energy_kwh"))
        self.assertIsNone(a._number(1, "W", "energy_kwh"))

    def test_no_bridge_over_cached_or_offline(self):
        self.feed("electric_power", [(0, 11), (200, 12, "cached"), (400, 10), (650, 9), (900, 8)])
        self.feed("online", [(500, False), (800, True)])
        self.assertIsNone(a.energy(None)["selected"]["kwh"])

    def test_split_duration_transitions_last_seen_and_scope(self):
        self.feed("power", [(-150, True), (150, False), (300, True), (2200, False)])
        self.feed("online", [(-300, True), (400, False), (500, True)])
        self.feed("fault", [(600, False), (900, True)])
        with patch.object(telemetry, "operations", return_value={}, create=True) as operations:
            result = a.performance({"plug"}, start=self.day - 300, end=self.now)
        operations.assert_called_once_with({"plug"}, self.day - 300, self.now)
        row = result["devices"][0]
        self.assertEqual((300, 2, 1, 1, self.day + 500),
                         tuple(row[k] for k in ("runtime_seconds", "switches", "offline_count",
                                               "fault_count", "last_online")))
        self.assertEqual([150, 150], [d["runtime_seconds"] for d in result["daily"]])
