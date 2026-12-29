"""Phase P6 infrastructure tests: config.example.env and read-only SQLite health checker."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.health_check import check_sqlite_readonly

ROOT = Path(__file__).resolve().parent.parent


class TestP6InfraAndConfig(unittest.TestCase):
    def test_config_example_env_contains_smarthome_vars_and_no_real_secrets(self):
        env_path = ROOT / "config.example.env"
        self.assertTrue(env_path.exists(), "config.example.env must exist at repo root")
        text = env_path.read_text(encoding="utf-8")
        for key in (
            "SMARTHOME_API_TOKEN",
            "SMARTHOME_WEB_PASSWORD",
            "SMARTHOME_SESSION_SECRET",
            "SMARTHOME_DATA_DIR",
            "SMARTHOME_TIMEZONE",
            "SMARTHOME_PUBLIC_URL",
            "SMARTHOME_TRUSTED_ORIGINS",
            "SMARTHOME_TRUSTED_PROXIES",
        ):
            self.assertIn(key, text)
        self.assertNotIn("aedb4d48d8ed404fb7e1f14cc86b9736", text)
        self.assertNotIn("515c0554a5171ce175cd2bcd4cae1bb9", text)

    def test_docs_api_and_testing_exist(self):
        self.assertTrue((ROOT / "docs" / "api-standard.md").exists())
        self.assertTrue((ROOT / "docs" / "testing.md").exists())

    def test_readonly_sqlite_health_checker(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "sample.db"
            conn = sqlite3.connect(db)
            try:
                conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
                conn.execute("INSERT INTO t (name) VALUES ('ok')")
                conn.commit()
            finally:
                conn.close()
            res = check_sqlite_readonly(db)
            self.assertTrue(res["exists"])
            self.assertTrue(res["ok"])
            self.assertEqual(res["detail"].lower(), "ok")

            missing = check_sqlite_readonly(Path(tmp) / "missing.db")
            self.assertFalse(missing["exists"])
            self.assertFalse(missing["ok"])


if __name__ == "__main__":
    unittest.main()
