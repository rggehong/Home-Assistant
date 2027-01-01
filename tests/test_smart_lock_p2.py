"""LOCK-P2 Independent QA, Real-Schema Fidelity, Reliability, WS, Security & RBAC Tests.

Strictly offline/loopback: zero real cloud calls, zero writes to /opt/smarthome/data/*.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import sqlite3
import stat
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from aiohttp import web

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity, admin_policy
from app.alert_state import AlertStateStore, classify_alert, compute_fingerprint
from app.control_context import control_context
from app.core import auth
from app.core.container import container
from app.domain.events import DomainEvent
from app.domain.models import ActionCommand, StateSource
from app.smart_lock import (
    KiwiotReadOnlyClient,
    KiwiotWebSocketClient,
    SmartLockAdapter,
    SmartLockError,
    SmartLockRateLimitError,
    SmartLockService,
    SmartLockStore,
    smart_lock_service,
    stable_device_id,
)
from app.smart_lock import ws_client as ws_mod
from app.smart_lock.client import _assert_read_only_request, _validate_segment


class SmartLockSchemaAndSyncTests(unittest.IsolatedAsyncioTestCase):
    """P1 real-lock schema fidelity, HTTP 404 detail tolerance, local nicknames & 0600 Fernet vault."""

    async def asyncSetUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="lock_p2_schema_")
        self.root = Path(self._td.name)

        self.fake_phone = "+8613912345678"
        self.fake_phone_11 = "13912345678"
        self.fake_password = "SuperSecretLockPass!2027"
        self.fake_client_id = "KIWI_CLIENT_ID_AUDIT_77"
        self.fake_access_token = "ACCESS_TOKEN_DO_NOT_LEAK_9988"
        self.fake_refresh_token = "REFRESH_TOKEN_DO_NOT_LEAK_7766"
        self.fake_gid = "GRP_REAL_001"
        self.fake_did = "VENDOR_DID_100200001604_SECRET"
        self.fake_img_url = "https://cdn.kiwiot.invalid/snap/001.jpg?Signature=TOPSECRET_IMG_99"
        self.fake_vid_url = "https://cdn.kiwiot.invalid/clip/001.mp4?Token=TOPSECRET_VID_88"

        self.recorded_requests: list[tuple[str, str]] = []
        now = datetime.now(timezone.utc)

        async def handle_h5(request: web.Request) -> web.Response:
            self.recorded_requests.append((request.method, request.path))
            b64 = base64.b64encode(f"{self.fake_client_id}|meta".encode("utf-8")).decode("ascii")
            return web.Response(text=f'<html><meta name="apple-mobile-xclient" content="ABCD{b64}WXYZ"></html>')

        async def handle_login(request: web.Request) -> web.Response:
            self.recorded_requests.append((request.method, request.path))
            body = await request.json()
            assert body["identifier"] == self.fake_phone
            assert body["credential"] == self.fake_password
            assert request.headers.get("X-Kiwik-Client-Id") == self.fake_client_id
            return web.json_response(
                {
                    "access_token": self.fake_access_token,
                    "refresh_token": self.fake_refresh_token,
                    "token_type": "secure",
                    "expires_in": 7200,
                }
            )

        def require_token(request: web.Request) -> None:
            if request.query.get("access_token") != self.fake_access_token:
                raise web.HTTPUnauthorized()

        async def handle_groups(request: web.Request) -> web.Response:
            require_token(request)
            self.recorded_requests.append((request.method, request.path))
            return web.json_response([{"gid": self.fake_gid, "name": "我的家"}])

        async def handle_group_devices(request: web.Request) -> web.Response:
            require_token(request)
            self.recorded_requests.append((request.method, request.path))
            # Empirical P1 real-lock schema ("德川"): no battery fields, sleeping low-power lock
            return web.json_response(
                [
                    {
                        "did": self.fake_did,
                        "name": "德川",
                        "type": "LOCK",
                        "pk": "100200001604",
                        "product_id": 65316,
                        "verify": True,
                        "online": False,
                        "power_mode": "low_power",
                    }
                ]
            )

        async def handle_device_detail_404(request: web.Request) -> web.Response:
            require_token(request)
            self.recorded_requests.append((request.method, request.path))
            return web.Response(status=404, text="Not Found")

        async def handle_lock_users(request: web.Request) -> web.Response:
            require_token(request)
            self.recorded_requests.append((request.method, request.path))
            return web.json_response(
                [
                    {"id": 0, "number": 0, "type": "DEFAULT", "alias": "默认用户", "role": "member"},
                    {"id": 1, "number": 1, "type": "FACE", "alias": "人脸01", "role": "admin"},
                    {"id": 2, "number": 2, "type": "PASSWORD", "alias": "密码02", "role": "member"},
                    {"id": 3, "number": 3, "type": "CARD", "alias": "门卡03", "role": "member"},
                ]
            )

        async def handle_device_events(request: web.Request) -> web.Response:
            require_token(request)
            self.recorded_requests.append((request.method, request.path))
            return web.json_response(
                [
                    {
                        "id": "ev-hist-1",
                        "did": self.fake_did,
                        "name": "UNLOCKED",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=5)).isoformat(),
                        "data": {"lock_user": {"id": 1, "type": "FACE", "alias": "人脸01"}},
                    },
                    {
                        "id": "ev-hist-2",
                        "did": self.fake_did,
                        "name": "UNLOCKED",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=4, minutes=30)).isoformat(),
                        "data": {"lock_user": {"id": 0, "type": "DEFAULT", "alias": ""}},
                    },
                    {
                        "id": "ev-hist-3",
                        "did": self.fake_did,
                        "name": "LOCK_INDOOR_BUTTON_UNLOCK",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=4)).isoformat(),
                        "data": {},
                    },
                    {
                        "id": "ev-hist-4",
                        "did": self.fake_did,
                        "name": "LOCK_INDOOR_LEVER_UNLOCK",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=3, minutes=30)).isoformat(),
                        "data": {},
                    },
                    {
                        "id": "ev-hist-5",
                        "did": self.fake_did,
                        "name": "ACTIVE_MONITOR",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=3)).isoformat(),
                        "data": {
                            "image": {"uri": self.fake_img_url},
                            "media": {"uri": self.fake_vid_url},
                            "stream_id": "strm_active_01",
                            "phone": self.fake_phone,
                        },
                    },
                    {
                        "id": "ev-hist-6",
                        "did": self.fake_did,
                        "name": "DOOR_BELL_RING",
                        "level": "CRITICAL",
                        "created_at": (now - timedelta(hours=2, minutes=30)).isoformat(),
                        "data": {"image_uri": self.fake_img_url},
                    },
                    {
                        "id": "ev-hist-7",
                        "did": self.fake_did,
                        "name": "HUMAN_WANDERING",
                        "level": "WARN",
                        "created_at": (now - timedelta(hours=2)).isoformat(),
                        "data": {},
                    },
                    {
                        "id": "ev-hist-8",
                        "did": self.fake_did,
                        "name": "LOCKED",
                        "level": "INFO",
                        "created_at": (now - timedelta(hours=1)).isoformat(),
                        "data": {},
                    },
                ]
            )

        app = web.Application()
        app.router.add_get("/", handle_h5)
        app.router.add_post("/restapi/auth/tokens", handle_login)
        app.router.add_get("/restapi/groups", handle_groups)
        app.router.add_get("/restapi/groups/{gid}/devices", handle_group_devices)
        app.router.add_get("/api/devices/{did}", handle_device_detail_404)
        app.router.add_get("/api/locks/{did}/users", handle_lock_users)
        app.router.add_get("/api/devices/{did}/events", handle_device_events)

        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]

        self.client = KiwiotReadOnlyClient(base_url=f"http://127.0.0.1:{port}")
        self.service = SmartLockService(client=self.client, data_dir=self.root, bus=container.event_bus)

    async def asyncTearDown(self) -> None:
        await self.service.stop()
        await self.runner.cleanup()
        await asyncio.sleep(0.02)
        self._td.cleanup()

    async def test_p1_real_schema_404_graceful_users_events_redaction_and_vault(self) -> None:
        with self.assertLogs("smarthome", level=logging.DEBUG) as log_cap:
            res = await self.service.login(
                phone=self.fake_phone_11,
                password=self.fake_password,
                start_ws=False,
            )
        self.assertTrue(res["ok"])
        self.assertTrue(res["authorized"])
        self.assertEqual(res["sync"]["device_count"], 1)
        self.assertEqual(res["sync"]["user_count"], 4)
        self.assertEqual(res["sync"]["backfill_inserted"], 8)

        # Verify GET /api/devices/{did} 404 was called and tolerated gracefully
        self.assertIn(("GET", f"/api/devices/{self.fake_did}"), self.recorded_requests)
        # Verify strictly read-only verbs (only POST is /restapi/auth/tokens)
        for method, path in self.recorded_requests:
            if method != "GET":
                self.assertEqual((method, path), ("POST", "/restapi/auth/tokens"))

        device_id = stable_device_id(self.fake_did)
        devices = self.service.list_devices()
        self.assertEqual(len(devices), 1)
        dev = devices[0]
        self.assertEqual(dev["device_id"], device_id)
        self.assertEqual(dev["name"], "德川")
        self.assertEqual(dev["product_key"], "100200001604")
        self.assertEqual(dev["product_id"], "65316")
        self.assertIs(dev["verify"], True)
        self.assertIsNone(dev["battery_pct"])
        self.assertIsNone(dev["low_battery"])
        self.assertEqual(dev["lock_state_source"], "event_inferred")
        self.assertEqual(dev["connection_state"], "sleeping")
        self.assertEqual(dev["lock_state"], "locked")
        self.assertEqual(dev["door_state"], "unknown")
        self.assertNotIn("vendor_did", dev)

        # Verify 4 lock users and local-only nickname persistence across subsequent vendor syncs
        users = self.service.list_device_users(device_id)
        self.assertEqual({u["auth_method"] for u in users}, {"DEFAULT", "FACE", "PASSWORD", "CARD"})
        req_count_before = len(self.recorded_requests)
        updated = self.service.update_user_local_nickname(device_id, "FACE", "1", "爸爸")
        self.assertEqual(updated["local_nickname"], "爸爸")
        self.assertEqual(updated["display_name"], "爸爸")
        self.assertEqual(len(self.recorded_requests), req_count_before, "local_nickname must NEVER write to vendor cloud")

        # Re-sync from vendor and assert local_nickname is preserved
        resync = await self.service.sync(source="manual", bypass_cooldown=True)
        self.assertTrue(resync["ok"])
        self.assertEqual(resync["backfill_inserted"], 0, "re-sync must deduplicate all 8 historical events")
        users_after = {u["auth_method"]: u for u in self.service.list_device_users(device_id)}
        self.assertEqual(users_after["FACE"]["local_nickname"], "爸爸")
        self.assertEqual(users_after["FACE"]["display_name"], "爸爸")

        # Manual sync cooldown enforced when bypass_cooldown=False
        with self.assertRaises(SmartLockRateLimitError):
            await self.service.sync(source="manual", bypass_cooldown=False)

        # Inspect all 8 normalized events for P1 fidelity
        events = self.service.list_device_events(device_id, limit=50, include_backfill=True)
        self.assertEqual(len(events), 8)
        by_key = {(e["vendor_event_name"], e["auth_method"]): e for e in events}

        ev_face = by_key[("UNLOCKED", "FACE")]
        self.assertEqual(ev_face["direction"], "outside")
        self.assertEqual(ev_face["normalized_type"], "lock_unlocked")
        self.assertEqual(ev_face["state_delta"], {"lock_state": "unlocked"})

        ev_default = by_key[("UNLOCKED", "DEFAULT")]
        self.assertEqual(ev_default["direction"], "unknown")
        self.assertEqual(ev_default["user_slot_id"], "0")

        self.assertEqual(by_key[("LOCK_INDOOR_BUTTON_UNLOCK", "INDOOR_BUTTON")]["direction"], "inside")
        self.assertEqual(by_key[("LOCK_INDOOR_LEVER_UNLOCK", "INDOOR_LEVER")]["direction"], "inside")

        ev_mon = by_key[("ACTIVE_MONITOR", "UNKNOWN")]
        self.assertEqual(ev_mon["normalized_type"], "active_monitor")
        self.assertTrue(ev_mon["has_image"])
        self.assertTrue(ev_mon["has_media"])
        self.assertEqual(ev_mon["stream_id"], "strm_active_01")

        self.assertEqual(by_key[("DOOR_BELL_RING", "UNKNOWN")]["normalized_type"], "doorbell_ring")
        self.assertEqual(by_key[("HUMAN_WANDERING", "UNKNOWN")]["normalized_type"], "human_wandering")
        self.assertEqual(by_key[("LOCKED", "UNKNOWN")]["normalized_type"], "lock_locked")

        # Verify 0o600 permissions on DB, Fernet auth vault, and key file
        db_path = self.root / "smart_lock.db"
        auth_path = self.root / "smart_lock_auth.json"
        key_path = self.root / ".smart_lock.key"
        for fpath in (db_path, auth_path, key_path):
            self.assertTrue(fpath.is_file(), f"Missing {fpath.name}")
            self.assertEqual(stat.S_IMODE(os.stat(fpath).st_mode), 0o600, f"{fpath.name} must be 0600")

        # Verify Fernet vault round-trip & zero plaintext secrets on disk, API, or logs
        vault_raw = auth_path.read_bytes()
        for secret in (self.fake_password, self.fake_access_token, self.fake_refresh_token, self.fake_phone_11):
            self.assertNotIn(secret.encode("utf-8"), vault_raw)

        reloaded_svc = SmartLockService(client=self.client, data_dir=self.root, bus=container.event_bus)
        self.assertTrue(reloaded_svc.is_authorized())
        self.assertEqual(await reloaded_svc.ensure_access_token(), self.fake_access_token)

        api_dump = json.dumps(
            {
                "status": self.service.status_snapshot(),
                "detail": self.service.get_device_detail(device_id),
                "events": events,
                "users": users,
            },
            ensure_ascii=False,
        )
        db_events_text = ""
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute("SELECT sanitized_payload_json, state_delta_json FROM lock_events").fetchall()
            db_events_text = json.dumps(rows, ensure_ascii=False)
        finally:
            conn.close()

        logs_text = "\n".join(log_cap.output)
        for surface_name, text in (("API", api_dump), ("DB_EVENTS", db_events_text), ("LOGS", logs_text)):
            for forbidden in (
                self.fake_password,
                self.fake_access_token,
                self.fake_refresh_token,
                self.fake_phone,
                self.fake_phone_11,
                self.fake_img_url,
                self.fake_vid_url,
                "TOPSECRET_IMG_99",
                "TOPSECRET_VID_88",
                "cdn.kiwiot.invalid",
            ):
                self.assertNotIn(forbidden, text, f"Secret/URL leaked into {surface_name}: {forbidden}")
        # Raw vendor DID must never leak into API responses or event payloads
        self.assertNotIn(self.fake_did, api_dump)
        self.assertNotIn(self.fake_did, db_events_text)


class SmartLockStateReliabilityAndEventBusTests(unittest.IsolatedAsyncioTestCase):
    """State separation (sleeping!=offline, unlocked!=open), dedup, out-of-order, and EventBus backfill guard."""

    async def asyncSetUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="lock_p2_rel_")
        self.root = Path(self._td.name)
        self.service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.adapter = SmartLockAdapter(self.service)
        self.vendor_did = "DID_RELIABILITY_001"
        self.device_id = stable_device_id(self.vendor_did)
        self.service.store.upsert_device(
            device_id=self.device_id,
            vendor_did=self.vendor_did,
            group_id="g1",
            group_name="我的家",
            name="德川",
            connection_state="sleeping",
            battery_pct=None,
            low_battery=None,
        )

    async def asyncTearDown(self) -> None:
        await self.service.stop()
        self._td.cleanup()

    async def test_sleeping_not_offline_and_unlocked_not_open(self) -> None:
        # Sleeping lock -> online=True, zero offline alerts
        snap_sleep = await self.adapter.read_state(self.device_id)
        self.assertIs(snap_sleep.online, True)
        self.assertEqual(snap_sleep.source, StateSource.CACHED)
        alerts_sleep = self.service.evaluate_alerts()
        self.assertEqual([a for a in alerts_sleep if a["id"].startswith("lock_offline:")], [])

        # Live UNLOCKED -> lock_state='unlocked', door_state MUST remain 'unknown' (unlocked != open)
        now = datetime.now(timezone.utc)
        res = await self.service.ingest_event(
            device_id=self.device_id,
            raw_event={
                "id": "live-u-1",
                "did": self.vendor_did,
                "name": "UNLOCKED",
                "level": "INFO",
                "created_at": (now - timedelta(seconds=1)).isoformat(),
                "data": {"lock_user": {"id": 1, "type": "FACE"}},
            },
            is_backfill=False,
            received_at=now,
        )
        self.assertTrue(res["inserted"])
        self.assertTrue(res["published"])
        dev = self.service.store.get_device(self.device_id)
        self.assertEqual(dev["lock_state"], "unlocked")
        self.assertEqual(dev["door_state"], "unknown")

        # Explicit offline -> online=False and lock_offline:* alert emitted
        self.service.store.update_device_state(self.device_id, connection_state="offline")
        snap_off = await self.adapter.read_state(self.device_id)
        self.assertIs(snap_off.online, False)
        offline_alerts = [a for a in self.service.evaluate_alerts() if a["id"] == f"lock_offline:{self.device_id}"]
        self.assertEqual(len(offline_alerts), 1)

    async def test_dedup_ram_and_sqlite_and_out_of_order_guard(self) -> None:
        published: list[DomainEvent] = []

        async def _capture(ev: DomainEvent) -> None:
            if ev.device_id == self.device_id:
                published.append(ev)

        container.event_bus.subscribe("*", _capture)
        try:
            now = datetime.now(timezone.utc)
            ev_locked = {
                "id": "live-lock-100",
                "did": self.vendor_did,
                "name": "LOCKED",
                "level": "INFO",
                "created_at": (now - timedelta(seconds=2)).isoformat(),
                "data": {},
            }
            r1 = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_locked, is_backfill=False, received_at=now)
            self.assertTrue(r1["inserted"])
            self.assertTrue(r1["published"])
            self.assertEqual(len(published), 1)

            # 1) RAM dedup hit on same vendor_event_id
            r_dup_ram = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_locked, is_backfill=False, received_at=now)
            self.assertFalse(r_dup_ram["inserted"])
            self.assertTrue(r_dup_ram["duplicate"])
            self.assertEqual(len(published), 1)

            # 2) Clear RAM dedup cache -> SQLite UNIQUE(device_id, dedup_key) suppresses duplicate
            self.service._dedup.clear()
            r_dup_db = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_locked, is_backfill=False, received_at=now)
            self.assertFalse(r_dup_db["inserted"])
            self.assertTrue(r_dup_db["duplicate"])
            self.assertEqual(len(published), 1)

            # 3) Fallback dedup key (no vendor id) in RAM + SQLite
            ev_noid = {
                "did": self.vendor_did,
                "name": "HUMAN_WANDERING",
                "level": "WARN",
                "created_at": (now - timedelta(seconds=1)).isoformat(),
                "data": {},
            }
            r_fb1 = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_noid, is_backfill=False, received_at=now)
            self.assertTrue(r_fb1["inserted"])
            r_fb2 = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_noid, is_backfill=False, received_at=now)
            self.assertTrue(r_fb2["duplicate"])
            self.service._dedup.clear()
            r_fb3 = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_noid, is_backfill=False, received_at=now)
            self.assertTrue(r_fb3["duplicate"])
            self.assertEqual(len(published), 2)

            # 4) Out-of-order delayed UNLOCKED (older timestamp) -> stored with is_out_of_order=True,
            #    does NOT regress lock_state='locked' and does NOT publish to EventBus!
            ev_ooo = {
                "id": "live-ooo-50",
                "did": self.vendor_did,
                "name": "UNLOCKED",
                "level": "INFO",
                "created_at": (now - timedelta(seconds=40)).isoformat(),
                "data": {"lock_user": {"id": 1, "type": "FACE"}},
            }
            r_ooo = await self.service.ingest_event(device_id=self.device_id, raw_event=ev_ooo, is_backfill=False, received_at=now)
            self.assertTrue(r_ooo["inserted"])
            self.assertTrue(r_ooo["is_out_of_order"])
            self.assertFalse(r_ooo["published"])
            self.assertEqual(len(published), 2)
            self.assertEqual(self.service.store.get_device(self.device_id)["lock_state"], "locked")
        finally:
            container.event_bus.unsubscribe("*", _capture)

    async def test_backfill_and_stale_live_blocked_while_fresh_live_publishes_to_unified_bus(self) -> None:
        # Verify singleton service shares unified container.event_bus
        self.assertIs(smart_lock_service.bus, container.event_bus)
        self.assertIs(self.service.bus, container.event_bus)

        received: list[DomainEvent] = []

        async def _handler(ev: DomainEvent) -> None:
            if ev.device_id == self.device_id:
                received.append(ev)

        container.event_bus.subscribe("*", _handler)
        try:
            now = datetime.now(timezone.utc)
            # 1) Historical backfill -> NEVER publishes
            r_bf = await self.service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "bf-1",
                    "did": self.vendor_did,
                    "name": "UNLOCKED",
                    "level": "INFO",
                    "created_at": (now - timedelta(minutes=10)).isoformat(),
                    "data": {"lock_user": {"id": 1, "type": "FACE"}},
                },
                is_backfill=True,
                received_at=now,
            )
            self.assertTrue(r_bf["inserted"])
            self.assertFalse(r_bf["published"])

            # 2) Stale live event (age > 120s) -> auto-classified backfill, NEVER publishes
            r_stale = await self.service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "stale-1",
                    "did": self.vendor_did,
                    "name": "DOOR_BELL_RING",
                    "level": "CRITICAL",
                    "created_at": (now - timedelta(seconds=180)).isoformat(),
                    "data": {},
                },
                is_backfill=False,
                received_at=now,
            )
            self.assertTrue(r_stale["inserted"])
            self.assertTrue(r_stale["is_backfill"])
            self.assertFalse(r_stale["published"])
            self.assertEqual(len(received), 0)

            # 3) Fresh live UNLOCKED -> publishes lock.unlocked
            r_u = await self.service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "fresh-unlock-1",
                    "did": self.vendor_did,
                    "name": "UNLOCKED",
                    "level": "INFO",
                    "created_at": (now - timedelta(seconds=2)).isoformat(),
                    "data": {"lock_user": {"id": 1, "type": "FACE"}},
                },
                is_backfill=False,
                received_at=now,
            )
            self.assertTrue(r_u["published"])

            # 4) Fresh live DOOR_BELL_RING -> publishes lock.doorbell_ring
            r_b = await self.service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "fresh-bell-1",
                    "did": self.vendor_did,
                    "name": "DOOR_BELL_RING",
                    "level": "CRITICAL",
                    "created_at": (now - timedelta(seconds=1)).isoformat(),
                    "data": {},
                },
                is_backfill=False,
                received_at=now,
            )
            self.assertTrue(r_b["published"])
            self.assertEqual([e.event_type for e in received], ["lock.unlocked", "lock.doorbell_ring"])
            self.assertEqual(received[0].payload["direction"], "outside")
            self.assertFalse(received[0].payload["is_backfill"])
        finally:
            container.event_bus.unsubscribe("*", _handler)


class SmartLockWebSocketResilienceTests(unittest.IsolatedAsyncioTestCase):
    """Local mock WS server: Ping/Pong, EventNotify, CtrlResponse, malformed JSON, reconnect & clean stop()."""

    async def test_ws_lifecycle_frames_reconnect_and_zero_leaks(self) -> None:
        # Also verify real compute_backoff_seconds bounds
        for attempt in range(12):
            d = ws_mod.compute_backoff_seconds(attempt)
            self.assertGreaterEqual(d, 2.0)
            self.assertLessEqual(d, 61.0)

        with tempfile.TemporaryDirectory(prefix="lock_p2_ws_") as td:
            root = Path(td)
            vendor_did = "DID_WS_MOCK_001"
            device_id = stable_device_id(vendor_did)
            service = SmartLockService(data_dir=root, bus=container.event_bus)
            service.store.upsert_device(
                device_id=device_id,
                vendor_did=vendor_did,
                group_id="g1",
                group_name="我的家",
                name="德川",
                connection_state="sleeping",
            )

            conn_counter = 0
            client_sent_frames: list[dict] = []
            second_event_done = asyncio.Event()
            bus_events: list[DomainEvent] = []

            async def _on_bus(ev: DomainEvent) -> None:
                if ev.device_id == device_id:
                    bus_events.append(ev)
                    if len(bus_events) >= 2:
                        second_event_done.set()

            async def handle_ws(request: web.Request) -> web.WebSocketResponse:
                nonlocal conn_counter
                conn_counter += 1
                my_conn = conn_counter
                ws = web.WebSocketResponse()
                await ws.prepare(request)

                async def feed() -> None:
                    await asyncio.sleep(0.05)
                    t_now = datetime.now(timezone.utc)
                    if my_conn == 1:
                        # Malformed & non-dict frames must never crash listener
                        await ws.send_str("{bad")
                        await ws.send_str("[]")
                        # CtrlResponse recorded cleanly
                        await ws.send_json(
                            {
                                "header": {"namespace": "Iot.Device", "name": "CtrlResponse"},
                                "payload": {"status": "ok"},
                            }
                        )
                        # Live DOOR_BELL_RING
                        await ws.send_json(
                            {
                                "header": {"namespace": "Iot.Device", "name": "EventNotify"},
                                "payload": {
                                    "id": "ws-ev-1",
                                    "did": vendor_did,
                                    "name": "DOOR_BELL_RING",
                                    "level": "CRITICAL",
                                    "created_at": (t_now - timedelta(milliseconds=120)).isoformat(),
                                    "data": {},
                                },
                            }
                        )
                        await asyncio.sleep(0.08)
                        await ws.close(code=1012)
                    else:
                        await ws.send_json(
                            {
                                "header": {"namespace": "Iot.Device", "name": "EventNotify"},
                                "payload": {
                                    "id": "ws-ev-2",
                                    "did": vendor_did,
                                    "name": "UNLOCKED",
                                    "level": "INFO",
                                    "created_at": (t_now - timedelta(milliseconds=80)).isoformat(),
                                    "data": {"lock_user": {"id": 1, "type": "FACE"}},
                                },
                            }
                        )

                feeder = asyncio.create_task(feed())
                try:
                    async for msg in ws:
                        if msg.type == web.WSMsgType.TEXT:
                            frame = json.loads(msg.data)
                            client_sent_frames.append(frame)
                            if frame.get("header", {}).get("name") == "Ping":
                                await ws.send_json({"header": {"namespace": "Iot.Application", "name": "Pong"}})
                finally:
                    feeder.cancel()
                    await asyncio.gather(feeder, return_exceptions=True)
                return ws

            app = web.Application()
            app.router.add_get("/", handle_ws)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]

            async def fake_token_provider(_force: bool) -> str:
                return "MOCK_WS_TOKEN_123"

            ws_client = KiwiotWebSocketClient(
                token_provider=fake_token_provider,
                on_event=service.handle_ws_event,
                on_health=service._on_ws_health,
                on_connection_change=service._on_ws_connection_change,
                ws_url=f"ws://127.0.0.1:{port}",
            )
            service.ws_client = ws_client

            fd_before = len(os.listdir(f"/proc/{os.getpid()}/fd"))
            container.event_bus.subscribe("*", _on_bus)
            try:
                with patch.object(ws_mod, "compute_backoff_seconds", return_value=0.05):
                    ws_client.start()
                    await asyncio.wait_for(second_event_done.wait(), timeout=5.0)
                    await asyncio.sleep(0.05)
                    snap = ws_client.health_snapshot()
                    await service.stop()
            finally:
                container.event_bus.unsubscribe("*", _on_bus)
                await runner.cleanup()

            await asyncio.sleep(0.05)
            fd_after = len(os.listdir(f"/proc/{os.getpid()}/fd"))

            # Verify client ONLY sent read-only Ping / GetDeviceInfo / GetDevicesAbility (never Ctrl!)
            self.assertGreaterEqual(len(client_sent_frames), 1)
            allowed_ro = {
                ("Iot.Application", "Ping"),
                ("Iot.Device", "GetDeviceInfo"),
                ("Iot.Device", "GetDevicesAbility"),
            }
            for f in client_sent_frames:
                hdr = f.get("header", {})
                self.assertIn((hdr.get("namespace"), hdr.get("name")), allowed_ro)

            self.assertGreaterEqual(snap["connect_successes"], 2)
            self.assertGreaterEqual(snap["reconnect_count"], 1)
            self.assertGreaterEqual(snap["ping_sent"], 1)
            self.assertGreaterEqual(snap["pong_received"], 1)
            self.assertEqual(snap["ctrl_response_count"], 1)
            self.assertGreaterEqual(snap["event_notify_count"], 2)
            self.assertGreaterEqual(snap["other_frames"], 2)
            self.assertEqual([e.event_type for e in bus_events], ["lock.doorbell_ring", "lock.unlocked"])

            # Verify clean stop & zero leaked tasks / FDs
            self.assertFalse(ws_client.running)
            self.assertFalse(ws_client.connected)
            leaked_tasks = [t for t in asyncio.all_tasks() if t.get_name().startswith("smart-lock-ws") and not t.done()]
            self.assertEqual(leaked_tasks, [])
            self.assertLessEqual(fd_after - fd_before, 0, f"FD leak detected: before={fd_before}, after={fd_after}")

            health_rows = service.store.list_ws_health(limit=20)
            health_events = {r["event"] for r in health_rows}
            self.assertTrue({"connected", "disconnected", "reconnecting"}.issubset(health_events))


class SmartLockSecurityAndRbacAsgiTests(RouteCase):
    """Zero-unlock boundary (adapter/executor/policy), ASGI auth/CSRF, safe_validation, and RBAC."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "Lk!"
        self.lock_service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))
        lock_adapter = container.adapter_registry.resolve("lock")
        if lock_adapter is not None:
            self.enterContext(patch.object(lock_adapter, "service", self.lock_service))
        self.device_id = stable_device_id("DID_RBAC_TEST_01")
        self.lock_service.store.upsert_device(
            device_id=self.device_id,
            vendor_did="DID_RBAC_TEST_01",
            group_id="g1",
            group_name="我的家",
            name="德川",
            connection_state="sleeping",
        )
        self.lock_service.store.upsert_users(
            self.device_id,
            [{"auth_method": "FACE", "user_slot_id": "1", "vendor_alias": "人脸01", "role": "member"}],
        )

    async def _create_user(self, role: str, *, username: str, devices: list[str]) -> tuple[str, dict[str, str]]:
        payload: dict[str, object] = {
            "username": username,
            "name": f"测试-{username}",
            "role": role,
            "devices": devices,
            "scenes": [],
            "rooms": [],
            "password": self.secret,
        }
        if role == "guest":
            payload["expires_at"] = int(time.time()) + 3600
        uid = (await self.api("POST", "/api/admin/users", payload))["id"]
        _, cookie, _ = admin_identity.login(username, self.secret, 900)
        return uid, {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": "same-origin"}

    async def test_zero_unlock_boundary_adapter_executor_client_and_policy(self) -> None:
        from app.domain.models import ClaimedScheduleCommand

        adapter = SmartLockAdapter(self.lock_service)
        for did in ("lock", self.device_id, "lock:arbitrary123"):
            res_adapter = await adapter.execute(ActionCommand(device_id=did, action_type="device_on"))
            self.assertFalse(res_adapter.ok)
            self.assertFalse(res_adapter.confirmed)
            self.assertEqual(res_adapter.code, "READ_ONLY")

            # Layer 1 (policy): normal ActionCommand blocked before adapter (or offline if unknown id)
            res_exec = await container.device_executor.execute(ActionCommand(device_id=did, action_type="device_on"))
            self.assertFalse(res_exec.ok)
            self.assertFalse(res_exec.confirmed)
            if did in ("lock", self.device_id):
                self.assertEqual(res_exec.code, "PERMISSION_REVOKED")
            else:
                self.assertIn(res_exec.code, ("PERMISSION_REVOKED", "DEVICE_OFFLINE", "READ_ONLY"))

            # Layer 2 (adapter): even a ClaimedScheduleCommand bypassing Layer 1 is blocked with READ_ONLY
            res_claimed = await container.device_executor.execute(
                ClaimedScheduleCommand(device_id=did, action_type="device_on")
            )
            self.assertFalse(res_claimed.ok)
            self.assertFalse(res_claimed.confirmed)
            self.assertEqual(res_claimed.code, "READ_ONLY")

            # admin_policy.permit_action unconditionally False (even under recovery/automation_exit!)
            self.assertFalse(admin_policy.permit_action(did, "device_on", None, None))
            self.assertFalse(admin_policy.permit_action(did, "device_off", "power", False))
            with control_context("automation_exit", rule_id="r1"):
                self.assertFalse(admin_policy.permit_action(did, "device_off", "power", False))

        # Client-level read-only guards block unlock/mfa/alias/write/traversal
        for bad_path in ("/api/locks/123/unlock", "/restapi/users/u1/mfa", "/api/locks/123/users/1/alias"):
            with self.assertRaises(SmartLockError) as cm:
                _assert_read_only_request("GET", bad_path)
            self.assertEqual(cm.exception.code, "READ_ONLY_VIOLATION")
        with self.assertRaises(SmartLockError):
            _assert_read_only_request("POST", "/api/devices/123")
        for bad_seg in ("../unlock", "a/b", "abc?x=1", "a#b", ""):
            with self.assertRaises(SmartLockError):
                _validate_segment("did", bad_seg)

    async def test_asgi_auth_csrf_safe_validation_and_rbac_matrix(self) -> None:
        # 1) lock.remote_unlock MUST NOT be in DEFAULT for manager, member, guest, viewer
        for role in ("manager", "member", "guest", "viewer"):
            self.assertNotIn("lock.remote_unlock", admin_identity.DEFAULT[role])

        # 2) Unauthenticated -> 401
        await self.request("GET", "/api/lock/status", headers={}, status=401)
        await self.request("POST", "/api/lock/sync", payload={}, headers={}, status=401)

        # 3) Cookie CSRF guard -> cross-site POST/PUT blocked with 403
        bad_csrf = self.session(site="cross-site")
        await self.request("POST", "/api/lock/sync", payload={}, headers=bad_csrf, status=403)
        await self.request(
            "PUT",
            f"/api/lock/devices/{self.device_id}/users/FACE/1",
            payload={"local_nickname": "CSRF测试"},
            headers=bad_csrf,
            status=403,
        )

        # 4) Bad login payload -> 422 masked by safe_validation, password NEVER echoed
        secret_pw = "DoNotEchoPassword!8899"
        _, raw_422 = await self.request(
            "POST",
            "/api/lock/auth/login",
            payload={"phone": "123", "password": secret_pw},
            status=422,
        )
        body_422 = raw_422.decode("utf-8")
        self.assertNotIn(secret_pw, body_422)
        self.assertIn("账号信息或密码格式不符合要求", body_422)

        # 5) RBAC: guest denied GET /api/lock/status (403)
        _, guest_hdr = await self._create_user("guest", username="lockguest", devices=["plug"])
        await self.request("GET", "/api/lock/status", headers=guest_hdr, status=403)

        # 6) RBAC: member WITHOUT "lock" in scope denied GET /api/lock/status (403)
        _, member_nolock_hdr = await self._create_user("member", username="nolockmember", devices=["plug"])
        await self.request("GET", "/api/lock/status", headers=member_nolock_hdr, status=403)

        # 7) RBAC: manager allowed GET /api/lock/status & PUT local_nickname, denied /auth/login (needs system.manage)
        _, mgr_hdr = await self._create_user("manager", username="lockmgr", devices=[])
        await self.api("GET", "/api/lock/status", headers=mgr_hdr, status=200)
        await self.request(
            "POST",
            "/api/lock/auth/login",
            payload={"phone": "13912345678", "password": "Password123!"},
            headers=mgr_hdr,
            status=403,
        )
        nick_resp = await self.api(
            "PUT",
            f"/api/lock/devices/{self.device_id}/users/FACE/1",
            payload={"local_nickname": "妈妈"},
            headers=mgr_hdr,
            status=200,
        )
        self.assertEqual(nick_resp["user"]["local_nickname"], "妈妈")

        # 8) RBAC: member with ["lock"] allowed GET /api/lock/status (200), denied sync & auth/login (403)
        _, member_hdr = await self._create_user("member", username="lockmember", devices=["lock"])
        status_body = await self.api("GET", "/api/lock/status", headers=member_hdr, status=200)
        self.assertTrue(status_body["ok"])
        self.assertTrue(status_body["read_only"])
        await self.request("POST", "/api/lock/sync", payload={}, headers=member_hdr, status=403)
        await self.request(
            "POST",
            "/api/lock/auth/login",
            payload={"phone": "13912345678", "password": "Password123!"},
            headers=member_hdr,
            status=403,
        )
        await self.request(
            "PUT",
            f"/api/lock/devices/{self.device_id}/users/FACE/1",
            payload={"local_nickname": "成员越权"},
            headers=member_hdr,
            status=403,
        )


class SmartLockAlertStateIntegrationTests(unittest.IsolatedAsyncioTestCase):
    """AlertStateStore target mapping, low-battery severity stability, and doorbell per-event_id unread reset."""

    def test_classify_alert_and_fingerprint_unit_contracts(self) -> None:
        for aid, expected_cat in (
            ("lock_battery_low:lock:abc", "device"),
            ("lock_offline:lock:abc", "device"),
            ("lock_doorbell:lock:abc", "event"),
            ("lock_alarm:lock:abc:alarm_pry_alarm", "safety"),
            ("lock_wandering:lock:abc", "safety"),
        ):
            meta = classify_alert({"id": aid})
            self.assertEqual(meta["source"], "lock")
            self.assertEqual(meta["category"], expected_cat)
            self.assertEqual(meta["target_view"], "lock")
            self.assertEqual(meta["target_admin_path"], "/admin/locks")

        # Low battery warning stays identical fingerprint across percentage drop, changes on error escalation
        fp_w1 = compute_fingerprint(
            {"id": "lock_battery_low:lock:1", "severity": "warning", "title": "德川 电量偏低（18%）"},
            episode_key="ep1",
        )
        fp_w2 = compute_fingerprint(
            {"id": "lock_battery_low:lock:1", "severity": "warning", "title": "德川 电量偏低（15%）"},
            episode_key="ep1",
        )
        fp_err = compute_fingerprint(
            {"id": "lock_battery_low:lock:1", "severity": "error", "title": "德川 电量偏低（9%）"},
            episode_key="ep1",
        )
        self.assertEqual(fp_w1, fp_w2)
        self.assertNotEqual(fp_w2, fp_err)

        # Doorbell fingerprint resets on each new event_id
        fp_b1 = compute_fingerprint(
            {"id": "lock_doorbell:lock:1", "severity": "info", "event_id": "101"},
            episode_key="ep_bell",
        )
        fp_b2 = compute_fingerprint(
            {"id": "lock_doorbell:lock:1", "severity": "info", "event_id": "102"},
            episode_key="ep_bell",
        )
        self.assertNotEqual(fp_b1, fp_b2)

    async def test_service_evaluate_alerts_e2e_with_alert_state_store(self) -> None:
        """End-to-end contract: SmartLockService.evaluate_alerts() -> AlertStateStore read/unread lifecycle."""
        with tempfile.TemporaryDirectory(prefix="lock_p2_alert_") as td:
            root = Path(td)
            service = SmartLockService(data_dir=root, bus=container.event_bus)
            alert_store = AlertStateStore(root / "alerts_state.db")
            did = stable_device_id("DID_ALERT_E2E_1")
            service.store.upsert_device(
                device_id=did,
                vendor_did="DID_ALERT_E2E_1",
                group_id="g1",
                group_name="我的家",
                name="德川",
                connection_state="sleeping",
                battery_pct=18,
                low_battery=True,
            )

            # 1) Low battery 18% (warning) -> mark read -> drop to 15% (warning) -> MUST stay read!
            alerts_18 = service.evaluate_alerts()
            batt_alerts = [a for a in alerts_18 if "battery" in a["id"]]
            self.assertEqual(len(batt_alerts), 1)
            batt_id = batt_alerts[0]["id"]
            alert_store.sync_active_alerts(alerts_18, now_iso="2027-01-01T01:00:00+00:00")
            alert_store.mark_read("legacy", [batt_id])
            self.assertEqual(alert_store.decorate_alerts(alerts_18, "legacy")["unread_count"], 0)

            service.store.update_device_state(did, battery_pct=15, low_battery=True)
            alerts_15 = service.evaluate_alerts()
            alert_store.sync_active_alerts(alerts_15, now_iso="2027-01-01T01:05:00+00:00")
            self.assertEqual(
                alert_store.decorate_alerts(alerts_15, "legacy")["unread_count"],
                0,
                f"Low battery warning (18%->15%) should stay read until error escalation (alert_id={batt_id})",
            )

            # Escalate to 9% (error) -> MUST re-unread!
            service.store.update_device_state(did, battery_pct=9, low_battery=True)
            alerts_9 = service.evaluate_alerts()
            alert_store.sync_active_alerts(alerts_9, now_iso="2027-01-01T01:10:00+00:00")
            self.assertEqual(alert_store.decorate_alerts(alerts_9, "legacy")["unread_count"], 1)
            alert_store.mark_read("legacy", [batt_id])

            # 2) Doorbell ring #1 -> mark read -> Doorbell ring #2 10s later -> MUST re-unread!
            now = datetime.now(timezone.utc)
            await service.ingest_event(
                device_id=did,
                raw_event={
                    "id": "bell-e2e-1",
                    "did": "DID_ALERT_E2E_1",
                    "name": "DOOR_BELL_RING",
                    "level": "CRITICAL",
                    "created_at": (now - timedelta(seconds=15)).isoformat(),
                    "data": {},
                },
                is_backfill=False,
                received_at=now - timedelta(seconds=14),
            )
            a_bell1 = service.evaluate_alerts()
            bell_id = f"lock_doorbell:{did}"
            self.assertIn(bell_id, {a["id"] for a in a_bell1})
            alert_store.sync_active_alerts(a_bell1, now_iso=(now - timedelta(seconds=14)).isoformat())
            alert_store.mark_read("legacy", [bell_id])
            self.assertEqual(alert_store.decorate_alerts(a_bell1, "legacy")["unread_count"], 0)

            await service.ingest_event(
                device_id=did,
                raw_event={
                    "id": "bell-e2e-2",
                    "did": "DID_ALERT_E2E_1",
                    "name": "DOOR_BELL_RING",
                    "level": "CRITICAL",
                    "created_at": (now - timedelta(seconds=2)).isoformat(),
                    "data": {},
                },
                is_backfill=False,
                received_at=now - timedelta(seconds=1),
            )
            a_bell2 = service.evaluate_alerts()
            alert_store.sync_active_alerts(a_bell2, now_iso=now.isoformat())
            self.assertEqual(
                alert_store.decorate_alerts(a_bell2, "legacy")["unread_count"],
                1,
                "Second doorbell ring with a new event_id must reset unread state!",
            )


if __name__ == "__main__":
    unittest.main()
