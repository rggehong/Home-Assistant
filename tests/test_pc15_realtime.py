"""PC-15: authorization, cache evidence and recovery without device IO."""
from collections import deque
import json
import secrets
import time
from unittest.mock import patch

from starlette.requests import Request

from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity, realtime as bus, telemetry
from app.core import auth
from app.routers import realtime as api


class Realtime(RouteCase):
    def setUp(self):
        super().setUp()
        for name, value in (("_revision", 0), ("DEVICES", {}), ("JOURNAL", deque(maxlen=5)),
                            ("_reachability", {})):
            self.enterContext(patch.object(bus, name, value))
        admin_db.migrate(admin_db.database())

    def test_order_cache_and_receipts(self):
        now = time.time()
        bus.observe("plug", {"online": True, "on": False, "electric_power": 0}, at=now-1)
        bus.observe("plug", {"online": False}, started=now-2)
        bus.observe("plug", {"on": True}, cached=True)
        bus.emit("device.command_updated", "plug", status="accepted", power=True)
        snap = bus.snapshot(lambda _: True)["devices"]["plug"]
        self.assertEqual(snap["quality"], "reported")
        self.assertEqual(snap["state"], {"on": False, "electric_power": 0})
        self.assertTrue(snap["online"])
        self.assertEqual(snap["revision"], 1)
        bus.observe("plug", {"online": True, "on": False, "electric_power": 0})
        self.assertEqual(bus.since(0)[0], 2)
        bus.observe("plug", {"online": False})
        bus.observe("plug", {"online": None})
        self.assertEqual([e["event_type"] for e in bus.since(2)[1]],
                         ["device.offline", "device.status_unknown"])

    def test_projection_and_ttl(self):
        key = secrets.token_urlsafe()
        telemetry.observe("purifier", {"control": {"heating": False}, "online": True,
                           "metrics": [{"key": "clean_tds", "value": 0}, {"key": "untrusted", "value": key}],
                           "token": key, "credentials": {"password": key}, "input_title": "rtsp://" + key})
        bus.observe("tv", {"volume": 2}, at=time.time()-1000)
        bus.observe("ac:office", {"power": 1}, cached=True)
        snap = bus.snapshot(lambda _: True)
        self.assertNotIn(key, json.dumps(snap))
        self.assertEqual(snap["devices"]["purifier"]["state"], {"heating": False, "clean_tds": 0})
        self.assertEqual(snap["devices"]["tv"]["quality"], "stale")
        self.assertEqual(snap["devices"]["ac:office"]["quality"], "cached")
        bus.emit("device.state_changed", "tv", token=key, password=key, cookie=key, params={"key": key})
        self.assertNotIn(key, json.dumps(bus.since(0)))

    def test_ring_recovery(self):
        for _ in range(8):
            bus.emit("automation.step", "rule", step=3)
        self.assertEqual(bus.since(3)[0], 8)
        self.assertEqual([e["revision"] for e in bus.since(3)[1]], [4, 5, 6, 7, 8])
        self.assertIsNone(bus.since(2)[1])
        self.assertIsNone(bus.since(9)[1])
        self.assertEqual(bus.since(8)[1], [])
        self.assertIsNone(api._cursor("previous:5"))
        self.assertEqual(api._cursor(bus.STREAM + ":4"), 4)

    async def test_denied_anonymous(self):
        for route in ("snapshot", "events"):
            await self.request("GET", "/api/realtime/" + route, headers={}, status=401)

    async def test_permissions_and_revoke(self):
        password = secrets.token_hex(18) + "Uu!"
        uid = (await self.api("POST", "/api/admin/users", dict(
            name="验收只读", role="viewer", username="viewer", devices=["plug"], password=password)))["id"]
        actor, cookie, _ = admin_identity.login("viewer", password, 900)
        header = f"{auth.SESSION_COOKIE}={cookie}"
        request = Request({"type": "http", "headers": [(b"cookie", header.encode())],
                           "state": {"principal": actor, "allowed_devices": {"plug"}}})
        rev = bus.since(None)[0]
        bus.observe("tv", {"online": True, "volume": 15})
        bus.observe("plug", {"online": True, "on": False})
        bus.emit("audit.created")
        bus.emit("alert.created", "private")
        bus.emit("system.metrics_updated")
        events = api.frames(request, bus.STREAM + ":" + str(rev))
        frame = json.loads((await anext(events)).split("data: ")[1])
        self.assertEqual([event["resource_id"] for event in frame["events"]], ["plug"])
        data = await self.api("GET", "/api/realtime/snapshot", headers={"Cookie": header})
        self.assertEqual(set(data), {"stream_id", "revision", "devices", "audience"})
        self.assertEqual(set(data["devices"]), {"plug"})
        await self.api("PATCH", "/api/admin/users/" + uid, {"enabled": False})
        self.assertIn("auth.changed", await anext(events))
        with self.assertRaises(StopAsyncIteration):
            await anext(events)

    async def test_camera_ack_and_lan_separation(self):
        bus.observe("ezviz:cam", {"cloud_online": True, "privacy_mask": True})
        telemetry.observe("ezviz:cam", {"online": False, "privacy_mask": False})
        with patch.object(api.container.alert_monitor, "cached_connectivity", return_value={"ezviz:cam": False}):
            result = await self.api("GET", "/api/realtime/snapshot")
        cam = result["devices"]["ezviz:cam"]
        self.assertIs(cam["online"], False)
        self.assertEqual(cam["state"], {"privacy_mask": True, "cloud_online": True})
        bus.observe("ezviz:cam", {"privacy_mask": None})
        self.assertIsNone(bus.snapshot(lambda _: True)["devices"]["ezviz:cam"]["state"]["privacy_mask"])
        viewer = api.Audience({"permissions": ["device.view"], "scenes": [], "role": "viewer", "id": "v"}, None)
        self.assertFalse(viewer.device("ezviz:cam"))
        self.assertFalse(viewer.device("xiaomi-scale"))

    async def test_rebuild_after_restart_and_heartbeat(self):
        req = Request({"type": "http", "headers": [(b"x-api-token", self.api_headers["X-Api-Token"].encode())],
                       "state": {"principal": admin_identity.load_principal("legacy"), "allowed_devices": None}})
        for value, kind in [("previous:0", "reset"), (bus.STREAM + ":0", "heartbeat")]:
            response = await api.events(req, value)
            self.assertEqual(response.headers["X-Accel-Buffering"], "no")
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertIn(kind, await anext(response.body_iterator))
            await response.body_iterator.aclose()
