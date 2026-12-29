"""Desktop reporting must not initialize the scheduler or disclose execution payloads."""
from datetime import datetime
from unittest.mock import patch

from tests._t05_asgi import RouteCase
from app.automation.store import AutomationStore
from app.core.container import container


class DesktopActivityTests(RouteCase):
    path = "/api/automations/activity"

    def setUp(self):
        super().setUp()
        self.store = AutomationStore(self.root / "pc.db")
        self.enterContext(patch.object(container.automation_engine, "store", self.store))

    async def test_auth_and_missing_store(self):
        await self.api("GET", self.path, headers={}, status=401)
        await self.api("GET", self.path, headers=self.session(), status=503)
        self.assertFalse(self.store.db_path.exists())

    async def test_empty_store_and_cache(self):
        with self.store._connect():
            pass
        headers, _ = await self.request("GET", self.path, headers=self.session())
        self.assertIn("no-store", headers["cache-control"])
        result = await self.api("GET", self.path)
        self.assertEqual((result["days"], result["hours"], result["recent"]), ([], {}, []))

    def test_beijing_boundaries_and_projection(self):
        with self.store._connect() as conn:
            aid = conn.execute("SELECT automation_id FROM automations LIMIT 1").fetchone()[0]
            for i, time in enumerate(["12T15:59:59", "12T16:00:00", "18T15:59:59", "18T16:00:00", "18T16:00:02"]):
                conn.execute(
                    """INSERT INTO automation_executions
                    (execution_id, automation_id, execution_version, started_at, status, error_message, finished_at)
                    VALUES (?, ?, 1, ?, 'completed', 'private', ?)""",
                    (str(i), aid, f"2026-04-{time}+00:00", f"2026-04-{time}.150+00:00"),
                )
        result = self.store.activity(datetime.fromisoformat("2026-04-19T00:00:01+08:00"))
        self.assertEqual(result["hours"], {"2026-04-13 00": 1, "2026-04-18 23": 1, "2026-04-19 00": 1})
        self.assertEqual(result["days"][-1], {"day": "2026-04-19", "counts": {"completed": 1}})
        self.assertEqual(len(result["recent"]), 4)
        self.assertEqual(result["recent"][0]["duration_ms"], 150)
        self.assertEqual(set(result["recent"][0]), {"name", "started_at", "status", "duration_ms"})
        self.assertNotIn("private", str(result))



class DesktopWorkspaceTests(RouteCase):
    async def test_admin_deep_links_use_only_admin_shell(self):
        for url in ("/admin", "/admin/devices/tv", "/admin/video", "/admin/rules/new"):
            with self.subTest(url=url):
                headers, raw = await self.request("GET", url, headers={})
                self.assertIn("no-store", headers["cache-control"])
                self.assertIn(b"/static/admin/shell.js", raw)
                self.assertNotIn(b"/desktop", raw)
                self.assertNotIn(b"<iframe", raw)

    async def test_connectivity_is_authenticated_cached_only(self):
        url = "/api/system/connectivity"
        with (
            patch.object(container.alert_monitor, "cached_connectivity", return_value={"tv": False}) as read,
            patch.object(container.registry, "cached", return_value=[
                {"id": "a", "online": True}, {"id": "b", "online": None}
            ]) as cached,
        ):
            await self.api("GET", url, headers={}, status=401)
            read.assert_not_called()
            cached.assert_not_called()
            self.assertEqual(await self.api("GET", url, headers=self.session()), {"tv": False, "ac:a": True})
            cached.assert_called_once_with()
            read.assert_called_once_with()
