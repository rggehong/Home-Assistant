import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tests._env
from app import admin_db, telemetry
from app.domain.events import DomainEvent, event_bus


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict("os.environ", {"SMARTHOME_DATA_DIR": tmp.name}))
        self.assertEqual(admin_db.database().parent, self.root)
        admin_db.migrate(admin_db.database())

    async def test_events_stop_dedup_and_cache(self):
        task = telemetry.start()
        self.assertIsNone(telemetry.start())
        try:
            await event_bus.publish(DomainEvent("device_online", "plug"))
            for _ in range(2):
                telemetry.observe("plug", {"electric_power": 15, "token": "not-saved"})
            telemetry.observe("plug", {"electric_power": 99, "stale": True})
            telemetry.observe("ezviz:1", {"power": True})
            telemetry.observe("xiaomi-scale", {"temperature": 30})
        finally:
            await telemetry.stop(task)
        self.assertIsNone(telemetry._queue)
        with admin_db.connection() as db:
            rows = db.execute("SELECT capability,value FROM samples WHERE quality='measured'").fetchall()
            self.assertCountEqual([tuple(r) for r in rows], [("online", "true"), ("electric_power", "15")])
            self.assertEqual(db.execute("SELECT count(*) FROM rollups").fetchone()[0], 4)

    def test_no_heater_inference_telemetry_window(self):
        raw = {"control": {"heating": True}, "metrics": [{"key":"hot_water_temperature", "value": 51}]}
        rows = telemetry.extract("purifier", raw, "cloud", 133)
        self.assertCountEqual([r[1] for r in rows], ["hot_water_temperature", "heating_enabled"])
        telemetry.persist(rows)
        telemetry.persist(telemetry.extract("purifier", raw, "cloud", 300))
        telemetry.persist(telemetry.extract("purifier", raw, "cloud", 434))
        with admin_db.connection(write=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 4)
            db.execute("UPDATE retention_state SET raw_before=100")
        telemetry.persist(telemetry.extract("plug", {"electric_power":19}, "event", 101, 99))
        with admin_db.connection() as db:
            self.assertEqual(db.execute("SELECT min(observed_at) FROM samples").fetchone()[0], 133)

    def test_operation_scopes(self):
        with admin_db.open_db(self.root/"timers.db", "rwc") as db:
            db.executescript("""CREATE TABLE timer_runs(started_at, confirmed, results_json);
            INSERT INTO timer_runs VALUES ('1970-01-01T00:00:20Z',0,'[{"device_id":"plug"}]'),
              ('1970-01-01T00:00:20Z',1,'[{"device_id":"plug"},{"device_id":"lamp"}]');""")
        self.assertIsNone(telemetry.operations(set(), 0, 40)["timer_count"])
        self.assertEqual(telemetry.operations({"plug"}, 0, 40)["timer_success_rate"], 0)
        self.assertEqual(telemetry.operations({"plug","lamp"}, 0, 40)["timer_success_rate"], 50)
