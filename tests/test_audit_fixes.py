"""Regression tests reproducing and verifying bugs discovered in the 2026-12-29 full-project audit."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.automation.device_hub import execute_device_action
from app.automation.engine import AutomationEngine
from app.automation.store import AutomationStore


class _FakePurifierForHub:
    def __init__(self, final_heating: bool = True):
        self.final_heating = final_heating
        self.force_calls = 0

    async def status(self, refresh: bool = True, force: bool = False):
        if force:
            self.force_calls += 1
        return {
            "online": True,
            "state": "connected",
            "control": {"heating": self.final_heating, "keep_warm": {"value": 80}, "refill": {"value": "smart"}},
        }

    async def set_heating(self, enabled: bool):
        return {"result": "unconfirmed", "status": {"online": True, "control": {"heating": not enabled}}}


class AuditBugFixTests(unittest.TestCase):
    def test_aud01_purifier_device_hub_force_readback_confirms(self):
        async def _run():
            fake_purifier = _FakePurifierForHub(final_heating=True)
            fake_main = SimpleNamespace(purifier=fake_purifier, registry=SimpleNamespace(cached=lambda: []))
            with patch("app.automation.device_hub.asyncio.sleep", return_value=None):
                res = await execute_device_action(
                    device_id="purifier",
                    action_type="device_set_value",
                    prop="heating",
                    value=True,
                    params={},
                    main_module=fake_main,
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["confirmed"])
            self.assertGreaterEqual(fake_purifier.force_calls, 1)

        asyncio.run(_run())

    def test_aud02_recover_finalizes_stale_running_executions(self):
        from app.automation.models import AutomationRuleCreate
        with tempfile.TemporaryDirectory() as tmp:
            store = AutomationStore(db_path=Path(tmp) / "auto.db")
            rule = store.create_rule(AutomationRuleCreate(
                name="测试重启恢复规则",
                triggers=[{"type": "device_state", "device_id": "opple", "property": "power", "operator": "EQ", "value": True}],
                actions=[{"type": "device_off", "device_id": "tv"}],
            ))
            exec_id = store.create_execution(
                automation_id=rule["automation_id"],
                execution_version=1,
                trigger_device="opple",
                trigger_state={"power": True},
                trigger_reason="simulated crash mid-run",
            )
            eng = AutomationEngine(store=store)
            eng.recover_pending_tasks()
            with store._connect() as conn:
                row = conn.execute("SELECT status, error_message FROM automation_executions WHERE execution_id = ?", (exec_id,)).fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertIn("重启", row["error_message"])


if __name__ == "__main__":
    unittest.main()
