"""Exercise upgrade and rollback using de-identified SQLite copies, no production data."""
import tempfile
import unittest
from pathlib import Path

from app.admin_db import VERSION, backup, inspect, migrate, open_db
from scripts.admin_db import rollback


class MigrationTests(unittest.TestCase):
    def test_preview_is_read_only_and_reload_keeps_id(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "admin.db"
            self.assertEqual(inspect(path)["version"], 0)
            self.assertFalse(path.exists())
            migrate(path)
            with open_db(path, "rw") as c:
                c.execute("INSERT INTO admin_rooms(id,name,icon,sort_order,notes,enabled) VALUES('r','客厅','home',0,'',1)")
                c.execute("INSERT INTO admin_categories VALUES('c','照明','light',0)")
                c.execute("INSERT INTO admin_devices VALUES('lamp:a','台灯','light','r','c',1,0,0,0,0,'','home')")
                c.commit()
            self.assertEqual(migrate(path)["version"], VERSION)
            dest = root / "copy.db"
            self.assertEqual(backup(path, dest), inspect(path))
            with self.assertRaises(FileExistsError):
                backup(path, dest)
            rollback(path, root / "preserved.db", dest)
            with open_db(path, "ro") as c:
                self.assertEqual(tuple(c.execute("SELECT device_id,room_id FROM admin_devices").fetchone()), ("lamp:a","r"))
            rollback(path, root / "offline.db")
            self.assertFalse(path.exists())
            self.assertEqual(inspect(root/"offline.db"), inspect(dest))

    def test_upgrade_backup_preserves_resources(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "admin.db"
            with patch("app.admin_db.VERSION", 11):
                migrate(path)
            with open_db(path, "rw") as db:
                db.execute("INSERT INTO admin_rooms(id,name,icon,sort_order,notes,enabled) VALUES ('r','测试','home',1,'',1)")
                db.commit()
            save = path.with_suffix(".v11")
            with self.assertRaises(ValueError):
                migrate(path)
            self.assertEqual(migrate(path, save)["version"], VERSION)
            self.assertEqual(inspect(save)["version"], 11)
            with open_db(path, "ro") as db:
                self.assertEqual(db.execute("SELECT name FROM admin_rooms").fetchone()[0], "测试")
                self.assertEqual(db.execute("SELECT raw_days FROM analytics_config").fetchone()[0], 90)

    def test_v12_to_v13_and_rollback_preserve_samples(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"admin.db"
            with patch("app.admin_db.VERSION", 12):
                migrate(path)
            with open_db(path,"rw") as db:
                db.execute("INSERT INTO samples VALUES(1,'plug','electric_power','12','W',6,7,'lan','measured')")
                db.commit()
            old = path.with_suffix(".v12")
            self.assertEqual(migrate(path, old)["version"], 13)
            with open_db(path,"ro") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM admin_users").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT value FROM samples").fetchone()[0], "12")
            rollback(path, path.with_suffix(".v13"), old)
            self.assertEqual(inspect(path)["version"], 12)
            self.assertEqual(inspect(path)["tables"]["samples"], 1)
