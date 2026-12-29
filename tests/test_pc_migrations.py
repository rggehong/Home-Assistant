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
