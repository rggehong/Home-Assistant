"""Exercise retention against freshly migrated temporary admin databases only."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import admin_db
from app.telemetry_retention import SHANGHAI, preview, prune, rebuild


class RetentionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        override = patch.dict(os.environ, {"SMARTHOME_DATA_DIR": str(self.root)})
        override.start()
        self.addCleanup(override.stop)
        self.db = self.root / "admin.db"
        self.save = self.root / "preserved.db"
        self.assertEqual(admin_db.database(), self.db)
        admin_db.migrate(self.db)
        self.today = datetime.now(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0)
        self.midnight = int(self.today.timestamp())

    @staticmethod
    def insert(db, stamps, capability="power", unit="W", quality="measured"):
        keys = set()
        for t, value in stamps:
            db.execute("""INSERT INTO samples(device_id,capability,value,unit,observed_at,received_at,source,quality)
                          VALUES ('test',?,?,?,?,?,'local',?)""",
                       (capability, json.dumps(value), unit, t, t + 15, quality))
            keys.add(("test", capability, t))
        rebuild(db, keys)
        return keys

    def test_late_arrivals_boundary_order_idempotency_and_quality(self):
        t = self.midnight
        with admin_db.connection(write=True) as db:
            keys = self.insert(db, [(t+3600, 12), (t+1, 4), (t-1, 5)])
            self.insert(db, [(t, 2)])
            for i, quality in enumerate(("estimated", "cached", "derived", "missing"), 1):
                self.insert(db, [(t+60*i, None if quality == "missing" else 900)], quality=quality)
            rebuild(db, keys)
            rows = db.execute("""SELECT bucket,n,minimum,maximum,total,first_value,last_value
                                 FROM rollups WHERE grain='day' ORDER BY bucket""")
            self.assertEqual([tuple(r) for r in rows], [(t-86400, 1, 5, 5, 5, "5", "5"), (t, 3, 2, 12, 18, "2", "12")])
            self.assertEqual(db.execute("SELECT count(*) FROM rollups WHERE grain='hour'").fetchone()[0], 3)
            db.execute("UPDATE samples SET quality='cached' WHERE observed_at=?", (t+3600,))
            rebuild(db, keys)
            self.assertEqual(db.execute("SELECT n FROM rollups WHERE grain='day' AND bucket=?", (t,)).fetchone()[0], 2)
            self.assertFalse(db.execute("SELECT 1 FROM rollups WHERE bucket=?", (t+3600,)).fetchone())

    def test_states_are_not_numbers_and_units_cannot_mix(self):
        t = self.midnight
        with admin_db.connection(write=True) as db:
            self.insert(db, [(t, True), (t+2, False)], "enabled", "")
            self.insert(db, [(t, "heat"), (t+4, "off")], "mode", "")
            self.insert(db, [(t, 0)])
            rows = db.execute("""SELECT n,minimum,maximum,total,first_value,last_value FROM rollups
                                 WHERE grain='day' AND unit='' ORDER BY capability""")
            self.assertEqual([tuple(r) for r in rows], [(2, None, None, None, "true", "false"),
                                                       (2, None, None, None, '"heat"', '"off"')])
        with self.assertRaises(ValueError), admin_db.connection(write=True) as db:
            self.insert(db, [(t+3600, 1)], unit="kW")
        with admin_db.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 5)

    def seed(self):
        with admin_db.connection(write=True) as db:
            for days in (90, 365, 1095):
                boundary = int((self.today - timedelta(days=days)).timestamp())
                self.insert(db, [(boundary-1, 1), (boundary, 2), (boundary+1, 3)])

    def apply(self, report):
        return prune(confirmation=report["confirmation"], offline_confirm=True, save=self.save)

    def test_retains_complete_days_verifies_backup_and_seals_old_buckets(self):
        self.seed()
        snap = self.db.read_bytes()
        report = preview()
        self.assertEqual(self.db.read_bytes(), snap)
        self.assertFalse(self.save.exists())
        self.assertEqual([report[k]["count"] for k in ("raw", "hour", "day")], [7, 3, 1])
        self.assertEqual(self.apply(report)["removed"], 11)
        self.assertEqual(admin_db.inspect(self.save)["tables"]["samples"], 9)
        self.assertEqual(admin_db.inspect(self.db)["tables"]["samples"], 2)
        for key in ("raw", "hour", "day"):
            self.assertEqual(preview()[key]["count"], 0)
        with self.assertRaises(ValueError), admin_db.connection(write=True) as db:
            self.insert(db, [(report["raw"]["cutoff"]-2, 100)])
        with admin_db.connection() as db:
            self.assertEqual(db.execute("SELECT raw_before FROM retention_state").fetchone()[0], report["raw"]["cutoff"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 2)

    def test_requires_approval_same_snapshot_backup_and_complete_rollups(self):
        self.seed()
        report = preview()
        with self.assertRaises(ValueError):
            prune(confirmation=report["confirmation"], offline_confirm=False, save=self.save)
        with admin_db.connection(write=True) as db:
            db.execute("UPDATE samples SET source='corrected'")
        with self.assertRaises(ValueError):
            self.apply(report)
        self.assertFalse(self.save.exists())
        self.save.touch()
        with self.assertRaises(FileExistsError):
            self.apply(preview())
        self.assertEqual(self.save.stat().st_size, 0)
        with admin_db.connection(write=True) as db:
            db.execute("DELETE FROM rollups WHERE grain='day'")
        with self.assertRaisesRegex(ValueError, "汇总"):
            self.apply(preview())
        self.assertEqual(admin_db.inspect(self.db)["tables"]["samples"], 9)

    def test_failure_during_prune_rolls_back_entire_transaction(self):
        self.seed()
        with admin_db.connection(write=True) as db:
            db.execute("""CREATE TRIGGER refuse BEFORE DELETE ON rollups
                          BEGIN SELECT RAISE(ABORT,'rollback test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(preview())
        self.assertEqual(admin_db.inspect(self.save), admin_db.inspect(self.db))
        self.assertEqual(admin_db.inspect(self.db)["tables"]["samples"], 9)

    def test_custom_horizon_cannot_drop_last_hourly_copy_without_day_rollup(self):
        self.seed()
        self.apply(preview())
        self.save = self.root / "next.db"
        with admin_db.connection(write=True) as db:
            db.execute("UPDATE analytics_config SET raw_days=7, hour_days=30, day_days=365")
            db.execute("DELETE FROM rollups WHERE grain='day' AND bucket=?",
                       (self.midnight - 91*86400,))
        report = preview()
        self.assertEqual(report["raw"]["days"], 7)
        before = admin_db.inspect(self.db)
        with self.assertRaisesRegex(ValueError, "汇总"):
            self.apply(report)
        self.assertFalse(self.save.exists())
        self.assertEqual(admin_db.inspect(self.db), before)

    def test_offline_cli_defaults_to_preview_refuses_missing_authorization(self):
        self.seed()
        script = Path(__file__).resolve().parents[1] / "scripts" / "telemetry_retention.py"

        def run(*args):
            return subprocess.run([sys.executable, "-B", str(script), *args], cwd=self.root,
                                  capture_output=True, timeout=15, encoding="utf-8",
                                  env={**os.environ, "PYTHONUTF8": "1", "SMARTHOME_DATA_DIR": str(self.root)})

        read = run()
        self.assertEqual(read.returncode, 0, read.stderr)
        confirmation = json.loads(read.stdout)["confirmation"]
        args = ("apply", "--confirm", confirmation, "--save", str(self.save))
        self.assertEqual(run(*args).returncode, 2)
        self.assertFalse(self.save.exists())
        result = run(*args, "--offline-confirm")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["backup_verified"])
        self.assertEqual(admin_db.inspect(self.db)["tables"]["samples"], 2)
