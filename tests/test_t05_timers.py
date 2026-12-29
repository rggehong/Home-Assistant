"""Timer HTTP contracts through the real SQLite store, with device I/O replaced."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

from tests._t05_asgi import RouteCase
from app import main
from app.routers import timers
from app.timers import TimerCenter


class TimerRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.db = self.root / "timers.db"
        self.enterContext(patch.object(timers, "timer_center", TimerCenter(self.db)))
        self.execute = self.enterContext(patch("app.timers.execute_device_action", new_callable=AsyncMock))
        self.execute.return_value = {"ok": True, "confirmed": True}
        self.enterContext(patch.object(main.plug, "command", side_effect=AssertionError("unexpected I/O")))
        self.payload = {
            "name": "晚间关闭插座", "schedule_kind": "daily", "time_of_day": "21:00",
            "actions": [{"device_id": "plug", "action_type": "device_off"}],
        }

    async def test_session_and_origin_before_write(self):
        await self.api("GET", "/api/timers", headers={}, status=401)
        await self.api("POST", "/api/timers", self.payload, headers={}, status=401)
        await self.api("POST", "/api/timers", self.payload, headers=self.session("cross-site"), status=403)
        self.assertEqual(TimerCenter(self.db).list_timers(), [])
        created = await self.api("POST", "/api/timers", self.payload, headers=self.session())
        self.assertEqual(TimerCenter(self.db).get_timer(created["id"])["name"], self.payload["name"])
        self.execute.assert_not_awaited()

    async def test_catalog_crud_filters_and_summary(self):
        catalog = await self.api("GET", "/api/timers/catalog")
        devices = {d["device_id"] for d in catalog["devices"]}
        self.assertIn("plug", devices)
        self.assertTrue(devices.isdisjoint({"ezviz", "xiaomi-scale"}))
        created = await self.api("POST", "/api/timers", self.payload)
        path = "/api/timers/" + created["id"]
        changed = await self.api("PUT", path, dict(self.payload, time_of_day="21:30"))
        self.assertEqual(changed["time_of_day"], "21:30")
        copy = await self.api("POST", path + "/duplicate")
        self.assertNotEqual(copy["id"], created["id"])
        self.assertFalse(copy["enabled"])
        selected = await self.api("GET", "/api/timers?device_id=plug&enabled=true")
        self.assertEqual([row["id"] for row in selected], [created["id"]])
        summary = await self.api("GET", "/api/timers/summary")
        self.assertEqual((summary["total_count"], summary["enabled_count"]), (2, 1))
        toggled = await self.api("POST", path + "/toggle", {"enabled": False})
        self.assertFalse(toggled["enabled"])
        self.assertEqual(await self.api("DELETE", path), {"deleted": True})
        self.assertIsNone(TimerCenter(self.db).get_timer(created["id"]))
        self.execute.assert_not_awaited()

    async def test_invalid_time_and_unsafe_actions_never_persist(self):
        unsafe = {"device_id": "oven", "action_type": "device_set_mode", "property": "action", "value": "power_on"}
        for changes in ({"time_of_day": "25:00"}, {"actions": [unsafe]},
                        {"followup": {"delay_minutes": 5, "action": unsafe}}):
            with self.subTest(changes=changes):
                await self.api("POST", "/api/timers", self.payload | changes, status=422)
        self.assertEqual(await self.api("GET", "/api/timers"), [])
        timer = await self.api("POST", "/api/timers", self.payload)
        await self.api("PUT", "/api/timers/" + timer["id"], dict(self.payload, actions=[unsafe]), status=422)
        self.assertEqual(TimerCenter(self.db).get_timer(timer["id"])["actions"], timer["actions"])
        self.execute.assert_not_awaited()

    async def test_missing_records_and_query_limits(self):
        for method, path, body in (
            ("PUT", "missing", self.payload), ("POST", "missing/toggle", {"enabled": True}),
            ("POST", "missing/duplicate", None), ("POST", "missing/run", None),
            ("DELETE", "missing", None), ("POST", "runs/missing/retry", None),
            ("DELETE", "followups/missing", None), ("DELETE", "checkpoints/missing", None),
        ):
            with self.subTest(path=path, method=method):
                await self.api(method, "/api/timers/" + path, body, status=404)
        for limit in (0, 201):
            await self.api("GET", f"/api/timers/runs?limit={limit}", status=422)
        self.execute.assert_not_awaited()

    async def test_failed_run_retry_and_cancel_followup(self):
        self.execute.side_effect = [
            {"ok": False, "confirmed": False, "offline": True, "error": "offline"},
            {"ok": True, "confirmed": True},
        ]
        payload = dict(self.payload, followup={"delay_minutes": 5, "action": self.payload["actions"][0]})
        timer = await self.api("POST", "/api/timers", payload)
        run = await self.api("POST", f"/api/timers/{timer['id']}/run")
        self.assertEqual((run["source"], run["status"]), ("manual_run", "failed"))
        self.assertFalse(run["confirmed"])
        self.assertTrue(run["results"][0]["offline"])
        self.assertEqual(await self.api("GET", "/api/timers/followups"), [])
        retry = await self.api("POST", f"/api/timers/runs/{run['id']}/retry")
        self.assertEqual((retry["source"], retry["status"], retry["retry_count"]), ("retry", "success", 1))
        self.assertTrue(retry["confirmed"])
        history = await self.api("GET", f"/api/timers/runs?timer_id={timer['id']}&status=failed")
        self.assertEqual([item["id"] for item in history], [run["id"]])
        pending, = await self.api("GET", "/api/timers/followups")
        self.assertEqual(pending["run_id"], retry["id"])
        path = "/api/timers/followups/" + pending["id"]
        self.assertEqual(await self.api("DELETE", path), {"cancelled": True})
        await self.api("DELETE", path, status=404)
        self.assertEqual(TimerCenter(self.db).summary()["pending_followups_count"], 0)
        self.assertEqual(self.execute.await_count, 2)

    async def test_cancel_workflow_checkpoint_without_executing_delayed_action(self):
        payload = dict(self.payload, actions=[], workflow_nodes=[
            {"type": "delay", "amount": 5, "unit": "minutes"},
            {"type": "device_action", **self.payload["actions"][0]},
        ])
        timer = await self.api("POST", "/api/timers", payload)
        with patch("app.timer_workflow.execute_device_action", new_callable=AsyncMock) as action:
            run = await self.api("POST", f"/api/timers/{timer['id']}/run")
            self.assertEqual(run["status"], "waiting_delay")
            pending, = await self.api("GET", "/api/timers/checkpoints")
            self.assertEqual(pending["run_id"], run["id"])
            path = "/api/timers/checkpoints/" + pending["id"]
            self.assertEqual(await self.api("DELETE", path), {"cancelled": True})
            self.assertEqual(TimerCenter(self.db).list_checkpoints(), [])
            action.assert_not_awaited()
