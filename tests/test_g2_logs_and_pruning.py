"""G2 governance tests: zero silent except:pass, unified diagnostics projection, and log pruning."""
from __future__ import annotations

import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.automation.store import AutomationStore, summarize_latest_logs


class G2LogsAndPruningTests(unittest.TestCase):
    def test_zero_bare_or_silent_except_pass_in_app(self):
        app_root = Path(__file__).resolve().parents[1] / "app"
        silent = []
        for p in app_root.rglob("*.py"):
            if "sgcc" in p.parts:
                continue
            tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if node.type is None:
                        silent.append(f"bare:{p.name}:{node.lineno}")
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        silent.append(f"pass:{p.name}:{node.lineno}")
        self.assertEqual(silent, [])

    def test_prune_old_records_preserves_running_and_recent(self):
        with tempfile.TemporaryDirectory(prefix="g2_prune_") as td:
            db = Path(td) / "automations.db"
            store = AutomationStore(db)
            store.add_log(automation_id="r1", automation_name="R1", phase="action", status="ok", summary="recent")
            # Insert an aged log & aged completed execution + aged running execution directly
            with sqlite3.connect(db) as conn:
                conn.execute(
                    "INSERT INTO automation_logs (automation_id, automation_name, phase, status, summary, created_at) VALUES (?,?,?,?,?,?)",
                    ("r1", "R1", "action", "ok", "old_log", "2020-01-01T00:00:00+00:00"),
                )
                conn.execute(
                    "INSERT INTO automation_executions (execution_id, automation_id, execution_version, trigger_device, trigger_state_json, trigger_reason, status, owned_resources_json, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    ("exec_old_done", "r1", 1, "aupu", "{}", "old", "completed", "[]", "2020-01-01T00:00:00+00:00"),
                )
                conn.execute(
                    "INSERT INTO automation_executions (execution_id, automation_id, execution_version, trigger_device, trigger_state_json, trigger_reason, status, owned_resources_json, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    ("exec_old_running", "r1", 1, "aupu", "{}", "active", "running", "[]", "2020-01-01T00:00:00+00:00"),
                )
                conn.commit()
            res = store.prune_old_records(keep_days=30, max_logs=100, max_executions=100)
            self.assertEqual(res["deleted_logs"], 1)
            self.assertEqual(res["deleted_executions"], 1)
            with sqlite3.connect(db) as conn:
                eids = {r[0] for r in conn.execute("SELECT execution_id FROM automation_executions")}
                self.assertNotIn("exec_old_done", eids)
                self.assertIn("exec_old_running", eids)

    def test_summarize_latest_logs_ignores_stale_skip_after_ok(self):
        logs = [
            {"phase": "readback", "status": "ok", "summary": "已确认", "detail": {}, "created_at": "2026-12-30T22:48:00+08:00"},
            {"phase": "action", "status": "skipped", "summary": "旧跳过", "detail": {"code": "already_active"}, "created_at": "2026-12-30T21:00:00+08:00"},
        ]
        s = summarize_latest_logs(logs)
        self.assertEqual(s["last_result_text"], "已确认")
        self.assertIsNone(s["skip_reason"])


if __name__ == "__main__":
    unittest.main()
