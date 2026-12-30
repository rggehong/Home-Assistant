"""G4/G6/G7 governance tests: manual_command EventBus, _device_action CC guard, and run_periodic idle backoff."""
from __future__ import annotations

import ast
import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel

from app.automation.ownership import manual_command
from app.domain.events import DomainEvent, event_bus
from app.scheduling import run_periodic


class _DummyPayload(BaseModel):
    power: bool | None = None


class G4G6G7GovernanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_g4_manual_command_publishes_action_executed_event(self):
        captured: list[DomainEvent] = []

        def _on_event(ev: DomainEvent):
            captured.append(ev)

        event_bus.subscribe("action_executed", _on_event)
        try:
            async def _fake_fn(payload):
                return {"ok": True, "power": payload.power}

            services = SimpleNamespace(automation_engine=None)
            res = await manual_command(services, "opple", _fake_fn, _DummyPayload(power=True))
            self.assertEqual(res, {"ok": True, "power": True})
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0].device_id, "opple")
            self.assertEqual(captured[0].source, "manual")
            self.assertTrue(captured[0].payload["ok"])
            self.assertEqual(captured[0].payload["fields"], ["power"])
            self.assertIn("duration_ms", captured[0].payload)
        finally:
            event_bus.unsubscribe("action_executed", _on_event)

    def test_g6_device_action_cyclomatic_complexity_reduced(self):
        src = (Path(__file__).resolve().parents[1] / "app" / "automation" / "engine.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_device_action":
                cc = 1
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension)):
                        cc += 1
                    elif isinstance(sub, ast.BoolOp):
                        cc += len(sub.values) - 1
                self.assertLessEqual(cc, 32, f"_device_action CC too high: {cc}")
                return
        self.fail("_device_action not found")

    async def test_g7_run_periodic_skips_tick_when_idle(self):
        ticks = 0

        async def _tick():
            nonlocal ticks
            ticks += 1

        task = asyncio.create_task(
            run_periodic("empty_test", _tick, interval=0.02, is_idle=lambda: True, idle_interval=0.1)
        )
        await asyncio.sleep(0.06)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self.assertEqual(ticks, 0)


if __name__ == "__main__":
    unittest.main()
