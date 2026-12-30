"""G0 governance baseline tests: admin.db WAL mode & H5/PC automation cross-edit integrity."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app import admin_db
from app.automation.models import (
    ActionSpec,
    AutomationRuleCreate,
    AutomationRuleUpdate,
    ExecutionPolicy,
    TriggerSpec,
)
from app.automation.store import AutomationStore


class G0BaselineTests(unittest.TestCase):
    def test_admin_db_opens_in_wal_mode_with_busy_timeout(self):
        with tempfile.TemporaryDirectory(prefix="g0_admindb_") as td:
            db_file = Path(td) / "admin.db"
            with admin_db.open_db(db_file, "rwc") as conn:
                jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
                bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(jm.lower(), "delete")
                self.assertGreaterEqual(bt, 5000)

    def test_cross_edit_rule_rename_preserves_ownership_and_exit_config(self):
        with tempfile.TemporaryDirectory(prefix="g0_crossedit_") as td:
            store = AutomationStore(Path(td) / "automations.db")
            created = store.create_rule(
                AutomationRuleCreate(
                    automation_id="cross_edit_cam",
                    name="回家隐私保护",
                    enabled=True,
                    triggers=[TriggerSpec(type="device_state", device_id="opple", property="power", operator="EQ", value=True, on_enter_only=True)],
                    actions=[ActionSpec(type="device_set_value", device_id="ezviz:cam-living", property="privacy_mask", value=True, skip_if_already_active=True, claim_ownership=True)],
                    exit_conditions={
                        "enabled": True,
                        "triggers": [{"type": "device_state", "device_id": "opple", "property": "power", "operator": "EQ", "value": False, "on_enter_only": True}],
                        "verify_real_state": True,
                        "cancel_delayed_tasks": True,
                        "actions": [{"type": "device_set_value", "device_id": "ezviz:cam-living", "property": "privacy_mask", "value": False, "require_ownership": True}],
                    },
                    execution_policy=ExecutionPolicy(ownership_tracking=True, respect_manual_override=True),
                )
            )
            # Simulate PC/H5 editing only the name/description -> exit_conditions & ownership flags MUST stay intact
            updated = store.update_rule("cross_edit_cam", AutomationRuleUpdate(name="回家隐私保护（重命名）"))
            self.assertEqual(updated["version"], created["version"])
            self.assertTrue(updated["actions"][0]["claim_ownership"])
            self.assertTrue(updated["exit_conditions"]["enabled"])
            self.assertTrue(updated["exit_conditions"]["actions"][0]["require_ownership"])


if __name__ == "__main__":
    unittest.main()
