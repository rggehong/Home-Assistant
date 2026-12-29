"""Phase P12 observability tests: /health, authenticated /api/system/diagnostics, and stability monitor."""
from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from app import main
from scripts.monitor_stability import summarize_samples
from tests.test_p9_fixes_and_integration import _asgi_request


class TestP12Observability(unittest.IsolatedAsyncioTestCase):
    async def test_public_health_returns_minimal_non_sensitive_fields(self):
        status, _, raw = await _asgi_request(main.app, "GET", "/health")
        self.assertEqual(status, 200)
        body = json.loads(raw)
        self.assertTrue(body["ok"])
        self.assertEqual(body["version"], main.app.version)
        self.assertIn("uptime_seconds", body)
        self.assertGreaterEqual(body["adapter_count"], 12)
        self.assertNotIn("runtime", body)
        self.assertNotIn("databases", body)

    async def test_system_diagnostics_requires_auth_and_returns_sre_snapshot(self):
        with patch.dict(os.environ, {"SMARTHOME_API_TOKEN": "p12-diag-token"}, clear=False):
            st_unauth, _, _ = await _asgi_request(main.app, "GET", "/api/system/diagnostics")
            self.assertEqual(st_unauth, 401)

            st_ok, _, raw = await _asgi_request(
                main.app,
                "GET",
                "/api/system/diagnostics",
                headers={"X-Api-Token": "p12-diag-token"},
            )
            self.assertEqual(st_ok, 200)
            body = json.loads(raw)
            self.assertTrue(body["ok"])
            self.assertGreater(body["runtime"]["pid"], 0)
            self.assertGreaterEqual(body["runtime"]["thread_count"], 1)
            self.assertGreaterEqual(body["runtime"]["asyncio_task_count"], 1)
            self.assertGreaterEqual(body["adapters"]["count"], 12)
            self.assertIn("schedulers", body)
            self.assertIn("databases", body)

    def test_stability_monitor_trend_summarization(self):
        samples = [
            {"ts": "2026-12-29T01:00:00Z", "process": {"fd_count": 18, "rss_mb": 84.8}, "http": {"ok": True}},
            {"ts": "2026-12-29T01:05:00Z", "process": {"fd_count": 20, "rss_mb": 86.2}, "http": {"ok": True}},
            {"ts": "2026-12-29T01:10:00Z", "process": {"fd_count": 19, "rss_mb": 85.1}, "http": {"ok": False}},
        ]
        summary = summarize_samples(samples)
        self.assertEqual(summary["count"], 3)
        self.assertEqual(summary["fd_min"], 18)
        self.assertEqual(summary["fd_max"], 20)
        self.assertEqual(summary["rss_mb_max"], 86.2)
        self.assertEqual(summary["http_ok_rate_pct"], 66.7)


if __name__ == "__main__":
    unittest.main()
