"""G5 tests: single-flight 3s overview caching, bundled snapshots, and reduced collect_overview complexity."""
from __future__ import annotations

import ast
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.alerts import AlertMonitor


def _fake_main():
    calls = {"count": 0}

    def _svc(payload):
        async def status(**kw):
            calls["count"] += 1
            await asyncio.sleep(0.02)
            return dict(payload)
        return SimpleNamespace(status=status)

    main = SimpleNamespace(
        registry=SimpleNamespace(cached=lambda: [{"id": "ac1", "room": "卧室", "online": True, "power": False}]),
        sony_tv=_svc({"online": True, "power": False}),
        aupu=_svc({"configured": True, "online": True, "mode": 0}),
        plug=_svc({"configured": True, "online": True, "on": False}),
        opple_light=_svc({"online": True, "power": True}),
        purifier=_svc({"configured": True, "online": True, "metrics": []}),
        water_heater=_svc({"online": True, "preheat": False}),
        range_hood=_svc({"online": True, "power": False}),
        steam_oven=_svc({"online": True, "device_status": 0}),
        dreame=_svc({"online": True, "battery": 100}),
        ezviz=_svc({"cameras": [{"id": "cam-living", "online": True}]}),
    )
    return main, calls


class G5OverviewAndCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_flight_and_3s_cache_dedup_concurrent_calls(self):
        with tempfile.TemporaryDirectory(prefix="g5_alerts_") as td:
            mon = AlertMonitor()
            mon.path = Path(td) / "alerts.json"
            main, calls = _fake_main()
            # 3 concurrent callers -> must execute only 1 gather (10 services for include_snapshots=True)
            r1, r2, r3 = await asyncio.gather(
                mon.collect_overview(main, include_snapshots=True),
                mon.collect_overview(main, include_snapshots=True),
                mon.collect_overview(main, include_snapshots=True),
            )
            self.assertEqual(calls["count"], 10)
            self.assertIn("snapshots", r1)
            self.assertEqual(r1["snapshots"]["opple"]["power"], True)
            self.assertEqual(r2["snapshots"]["dreame"]["battery"], 100)
            self.assertEqual(len(r3["devices"]), 9)

            # Immediate follow-up within 3s hits warm cache -> 0 new calls
            r4 = await mon.collect_overview(main, include_snapshots=True)
            self.assertEqual(calls["count"], 10)
            self.assertEqual(r4["summary"]["ac_online"], 1)

            # force=True bypasses cache
            await mon.collect_overview(main, include_snapshots=True, force=True)
            self.assertEqual(calls["count"], 20)

    def test_collect_overview_cyclomatic_complexity_reduced(self):
        src = (Path(__file__).resolve().parents[1] / "app" / "alerts.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "collect_overview":
                cc = 1
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension)):
                        cc += 1
                    elif isinstance(sub, ast.BoolOp):
                        cc += len(sub.values) - 1
                self.assertLessEqual(cc, 20, f"collect_overview CC too high: {cc}")
                return
        self.fail("collect_overview not found")


if __name__ == "__main__":
    unittest.main()
