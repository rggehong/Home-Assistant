"""LOCK-P4 Independent QA Tests: .mjif decryption, FFmpeg rotation, LockMediaManager, and ASGI media/call APIs.

Strictly offline/loopback: zero real cloud calls, zero writes to /opt/smarthome/data/*.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sqlite3
import stat
import struct
import subprocess
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from aiohttp import web
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity, realtime
from app.core import auth
from app.core.container import container
from app.smart_lock import (
    KiwiotReadOnlyClient,
    SmartLockError,
    SmartLockService,
    SmartLockStore,
    stable_device_id,
)
from app.smart_lock.media import (
    LockMediaManager,
    compute_upstream_hash,
    validate_media_url,
)
from app.smart_lock.mjif import (
    FFMPEG_BIN,
    MAX_MEDIA_BYTES,
    MjifDecodeError,
    _decrypt_scan_in_place,
    decode_mjif_keyframes,
    extract_first_keyframe,
    normalize_jpeg_with_ffmpeg,
    parse_jpeg_dimensions,
)
from app.smart_lock.models import iso_utc, utc_now


def _make_real_jpeg(width: int, height: int, color: str = "blue") -> bytes:
    """Generate a real valid JPEG via /usr/bin/ffmpeg so SOF0 and rotation tests are authentic."""
    proc = subprocess.run(
        [
            FFMPEG_BIN,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={width}x{height}:d=0.1",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=10,
    )
    assert proc.stdout.startswith(b"\xff\xd8") and proc.stdout.endswith(b"\xff\xd9")
    return proc.stdout


def _find_sos_data_offset(jpeg_bytes: bytes) -> int:
    """Locate the start of JPEG entropy-coded scan data right after the SOS header."""
    pos = 2
    total = len(jpeg_bytes)
    while pos + 4 <= total:
        assert jpeg_bytes[pos] == 0xFF
        marker = struct.unpack_from(">H", jpeg_bytes, pos)[0]
        seg_len = struct.unpack_from(">H", jpeg_bytes, pos + 2)[0]
        if marker == 0xFFDA:  # SOS
            return pos + 2 + seg_len
        pos += 2 + seg_len
    raise AssertionError("JPEG missing SOS marker")


def _wrap_mjif_packet(
    jpeg_bytes: bytes,
    *,
    secret_hex: str,
    frame_type: int = 1,
    crypt: int = 1,
    pts: int = 1000,
    utc: int = 1770000000,
    index: int = 0,
) -> bytes:
    """Build a KiwiOT .mjif packet with APP2 header and AES-128-ECB XORed JPEG scan data."""
    sos_off_in_orig = _find_sos_data_offset(jpeg_bytes)
    head_after_soi = jpeg_bytes[2:sos_off_in_orig]
    scan_data = bytearray(jpeg_bytes[sos_off_in_orig:])
    video_size = len(scan_data)

    # APP2 segment: 0xFFE2 + seg_len(34) + 32-byte payload
    # Header layout parsed by mjif.py:
    #   +2: length (u32), +6: index (u16), +12: type (u8), +15: crypt (u8),
    #   +16: pts (u32), +20: utc (u32), +24: video_size (u32), +28: audio_size (u32)
    app2_total = 2 + 2 + 32  # marker(2) + seg_len(2) + payload(32)
    packet_len = 2 + app2_total + len(head_after_soi) + video_size

    payload = bytearray(32)
    struct.pack_into(">I", payload, 2, packet_len)
    struct.pack_into(">H", payload, 6, index)
    payload[12] = frame_type
    payload[15] = crypt
    struct.pack_into(">I", payload, 16, pts)
    struct.pack_into(">I", payload, 20, utc)
    struct.pack_into(">I", payload, 24, video_size)
    struct.pack_into(">I", payload, 28, 0)

    app2 = struct.pack(">HH", 0xFFE2, 34) + bytes(payload)
    packet = bytearray(b"\xff\xd8" + app2 + head_after_soi + scan_data)
    rel_scan = 2 + len(app2) + len(head_after_soi)

    if crypt > 0:
        # XOR is symmetric: encrypting uses identical keystream to _decrypt_scan_in_place
        encryptor = Cipher(algorithms.AES(bytes.fromhex(secret_hex)), modes.ECB()).encryptor()
        _decrypt_scan_in_place(
            encryptor,
            packet,
            rel_scan,
            video_size,
            pts=pts,
            utc=utc,
            packet_length=packet_len,
            frame_index=index,
        )
    return bytes(packet)


class MjifAndFfmpegTests(unittest.IsolatedAsyncioTestCase):
    """Multi-frame .mjif AES-128-ECB decryption (pos slice fix), FFmpeg rotation, SOF parsing, and corrupt input."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.jpeg_80x60 = _make_real_jpeg(80, 60, color="blue")
        cls.jpeg_64x48 = _make_real_jpeg(64, 48, color="red")
        cls.jpeg_48x32 = _make_real_jpeg(48, 32, color="green")

    async def test_multiframe_mjif_decrypt_pos_slice_fix_and_bad_inputs(self) -> None:
        secret = "0123456789abcdef0123456789abcdef"
        pkt0 = _wrap_mjif_packet(self.jpeg_80x60, secret_hex=secret, frame_type=1, crypt=1, pts=100, utc=1770000001, index=0)
        pkt1 = _wrap_mjif_packet(self.jpeg_48x32, secret_hex=secret, frame_type=0, crypt=1, pts=200, utc=1770000002, index=1)
        pkt2 = _wrap_mjif_packet(self.jpeg_64x48, secret_hex=secret, frame_type=1, crypt=1, pts=300, utc=1770000003, index=2)
        container_bytes = pkt0 + pkt1 + pkt2

        frames = decode_mjif_keyframes(container_bytes, secret, max_frames=8)
        self.assertEqual(len(frames), 2, "Should extract both I-frames and skip P-frame type=0")

        # Verify 1st I-frame
        self.assertTrue(frames[0].startswith(b"\xff\xd8") and frames[0].endswith(b"\xff\xd9"))
        self.assertEqual(parse_jpeg_dimensions(frames[0]), (80, 60))

        # Verify 2nd I-frame (proves `pos` slice fix — NOT slicing from offset 0!)
        self.assertTrue(frames[1].startswith(b"\xff\xd8") and frames[1].endswith(b"\xff\xd9"))
        self.assertEqual(parse_jpeg_dimensions(frames[1]), (64, 48))
        self.assertLess(len(frames[1]), len(container_bytes), "2nd I-frame must NOT include 1st packet prefix")
        norm2, w2, h2 = await normalize_jpeg_with_ffmpeg(frames[1], rotation=0)
        self.assertTrue(norm2.startswith(b"\xff\xd8") and norm2.endswith(b"\xff\xd9"))
        self.assertEqual((w2, h2), (64, 48))

        # extract_first_keyframe returns first I-frame
        first = extract_first_keyframe(container_bytes, secret)
        self.assertEqual(first, frames[0])

        # Bad secret rejected
        for bad_secret in ("", "short", "zzzz" * 8, "0123" * 7):
            with self.assertRaises(MjifDecodeError) as cm:
                decode_mjif_keyframes(container_bytes, bad_secret)
            self.assertEqual(cm.exception.code, "MJIF_INVALID_SECRET")

        # Corrupt / empty / no-keyframe / oversized .mjif rejected
        with self.assertRaises(MjifDecodeError):
            decode_mjif_keyframes(b"", secret)
        with self.assertRaises(MjifDecodeError):
            decode_mjif_keyframes(b"not-a-mjif-stream-at-all", secret)
        with self.assertRaises(MjifDecodeError):
            decode_mjif_keyframes(pkt1, secret)  # only type=0 P-frame
        with self.assertRaises(MjifDecodeError) as cm_big:
            decode_mjif_keyframes(b"A" * (MAX_MEDIA_BYTES + 1), secret)
        self.assertEqual(cm_big.exception.status_code, 413)

    async def test_ffmpeg_rotations_0_90_180_270_and_sof_dimensions(self) -> None:
        self.assertEqual(parse_jpeg_dimensions(self.jpeg_80x60), (80, 60))
        self.assertEqual(parse_jpeg_dimensions(b"garbage"), (None, None))

        expected = {
            0: (80, 60),
            90: (60, 80),
            180: (80, 60),
            270: (60, 80),
        }
        for rot, (exp_w, exp_h) in expected.items():
            out, w, h = await normalize_jpeg_with_ffmpeg(self.jpeg_80x60, rotation=rot)
            self.assertTrue(out.startswith(b"\xff\xd8") and out.endswith(b"\xff\xd9"))
            self.assertEqual((w, h), (exp_w, exp_h), f"Rotation {rot} dimension mismatch")
            self.assertEqual(parse_jpeg_dimensions(out), (exp_w, exp_h))

        with self.assertRaises(ValueError):
            await normalize_jpeg_with_ffmpeg(self.jpeg_80x60, rotation=45)
        with self.assertRaises(MjifDecodeError):
            await normalize_jpeg_with_ffmpeg(b"not-jpeg", rotation=0)


class LockMediaManagerSecurityTests(unittest.IsolatedAsyncioTestCase):
    """SSRF HTTPS allowlist, 15MB download abort, path traversal, 0700/0600 perms, TTL+LRU, zero secret leak."""

    async def asyncSetUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="lock_p4_media_")
        self.root = Path(self._td.name)
        self.store = SmartLockStore(self.root / "smart_lock.db")
        self.device_id = stable_device_id("DID_MEDIA_SEC_01")
        self.store.upsert_device(
            device_id=self.device_id,
            vendor_did="DID_MEDIA_SEC_01",
            group_id="g1",
            group_name="我的家",
            name="德川",
            connection_state="sleeping",
        )
        self.mgr = LockMediaManager(self.store, media_dir=self.root / "lock_media")
        self.jpeg = _make_real_jpeg(64, 48, color="yellow")

    async def asyncTearDown(self) -> None:
        self._td.cleanup()

    def test_https_ssrf_allowlist_and_zero_url_leak_in_errors(self) -> None:
        # Allowed official/CDN HTTPS hosts (including real KiwiOT CDN ims/mms.kwicdn.com)
        for ok_url in (
            "https://ims.kwicdn.com/snap/001.jpg?Signature=SECRET_K",
            "https://mms.kwicdn.com/clip/002.mjif?Signature=SECRET_M",
            "https://cdn.kiwik.cn/snap/1.jpg?Signature=SECRET_A",
            "https://oss.kiwiot.com/clip/2.mjif",
            "https://bucket.oss-cn-shanghai.aliyuncs.com/a.jpg",
            "https://x.cos.ap-shanghai.myqcloud.com/b.jpg",
            "https://cdn.qcloud.com/c.jpg",
            "https://bj.bcebos.com/d.jpg",
        ):
            self.assertEqual(validate_media_url(ok_url), ok_url)

        # Forbidden: HTTP, raw IP, loopback, localhost, credentials, unauthorized host
        forbidden_urls = (
            "",
            "http://cdn.kiwik.cn/plain.jpg",
            "https://127.0.0.1/secret.jpg",
            "https://[::1]/secret.jpg",
            "https://192.168.1.10/cam.jpg",
            "https://169.254.169.254/latest/meta-data/",
            "https://localhost/internal.jpg",
            "https://evil-attacker.invalid/steal.jpg?tok=LEAK_ME",
            "https://notkiwik.cn/spoof.jpg",
            "https://user:pass@cdn.kiwik.cn/cred.jpg",
        )
        for bad_url in forbidden_urls:
            with self.assertRaises(SmartLockError) as cm:
                validate_media_url(bad_url)
            self.assertEqual(cm.exception.code, "MEDIA_URL_FORBIDDEN")
            self.assertEqual(cm.exception.status_code, 403)
            if bad_url:
                self.assertNotIn("evil-attacker.invalid", str(cm.exception))
                self.assertNotIn("LEAK_ME", str(cm.exception))
                self.assertNotIn("169.254.169.254", str(cm.exception))

    async def test_download_media_bytes_aborts_above_size_cap(self) -> None:
        async def handle_header_too_big(request: web.Request) -> web.Response:
            return web.Response(status=200, headers={"Content-Length": str(MAX_MEDIA_BYTES + 1024)}, body=b"x")

        async def handle_stream_too_big(request: web.Request) -> web.StreamResponse:
            resp = web.StreamResponse(status=200, headers={"Content-Type": "image/jpeg"})
            await resp.prepare(request)
            chunk = b"\x00" * 16384
            for _ in range(10):
                try:
                    await resp.write(chunk)
                except (ConnectionResetError, RuntimeError):
                    break
            return resp

        app = web.Application()
        app.router.add_get("/big-header", handle_header_too_big)
        app.router.add_get("/big-stream", handle_stream_too_big)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        client = KiwiotReadOnlyClient(base_url=f"http://127.0.0.1:{port}")
        try:
            # Patch validate_media_url solely to allow loopback mock server while testing size cap enforcement
            with patch("app.smart_lock.client.validate_media_url", side_effect=lambda u: u):
                with self.assertRaises(SmartLockError) as cm1:
                    await client.download_media_bytes(f"http://127.0.0.1:{port}/big-header", max_bytes=MAX_MEDIA_BYTES)
                self.assertEqual(cm1.exception.code, "MEDIA_TOO_LARGE")
                self.assertEqual(cm1.exception.status_code, 413)

                with self.assertRaises(SmartLockError) as cm2:
                    await client.download_media_bytes(f"http://127.0.0.1:{port}/big-stream", max_bytes=32768)
                self.assertEqual(cm2.exception.code, "MEDIA_TOO_LARGE")
                self.assertEqual(cm2.exception.status_code, 413)
        finally:
            await runner.cleanup()

    async def test_perms_traversal_retention_ttl_lru_and_zero_upstream_leak(self) -> None:
        # Path traversal & media_id regex rejection
        for bad_id in ("../etc/passwd", "abc", "Z" * 32, "a" * 32 + "/../x", "0123456789abcdef"):
            with self.assertRaises(SmartLockError) as cm:
                self.mgr.validate_media_id(bad_id)
            self.assertEqual(cm.exception.code, "INVALID_MEDIA_ID")
            self.assertIsNone(self.mgr.read_media_bytes(bad_id))
            self.assertFalse(self.mgr.delete_media(bad_id))

        for bad_rel in ("../smart_lock.db", "/etc/passwd", ".", "sub/../../escape.jpg"):
            with self.assertRaises(SmartLockError) as cm_p:
                self.mgr._resolve_safe_path(bad_rel)
            self.assertEqual(cm_p.exception.code, "INVALID_MEDIA_PATH")

        secret_url = "https://cdn.kiwik.cn/private/visitor_01.jpg?Signature=SUPER_SECRET_SIG_999"
        secret_key = "abcdef0123456789abcdef0123456789"
        mjif_bytes = _wrap_mjif_packet(self.jpeg, secret_hex=secret_key, frame_type=1, crypt=1)

        with self.assertLogs("smarthome", level=logging.DEBUG) as cap:
            logging.getLogger("smarthome.smart_lock.media").debug("probe-start")
            item1 = await self.mgr.ingest_mjif(
                device_id=self.device_id,
                raw_mjif=mjif_bytes,
                secret=secret_key,
                event_id="ev-1",
                event_type="doorbell_ring",
                event_title="有人按门铃",
                upstream_hash=compute_upstream_hash(self.device_id, secret_url),
            )
            item2 = await self.mgr.ingest_jpeg(
                device_id=self.device_id,
                raw_jpeg=self.jpeg,
                event_id="ev-2",
                event_type="active_monitor",
                event_title="主动查看猫眼",
                upstream_hash=compute_upstream_hash(self.device_id, "https://cdn.kiwik.cn/private/visitor_02.jpg"),
            )
            item3 = await self.mgr.ingest_jpeg(
                device_id=self.device_id,
                raw_jpeg=self.jpeg,
                event_id="ev-3",
                event_type="human_wandering",
                event_title="门口徘徊",
                upstream_hash=compute_upstream_hash(self.device_id, "https://cdn.kiwik.cn/private/visitor_03.jpg"),
            )

        # Verify 0o700 dir perms and 0o600 file perms
        self.assertEqual(stat.S_IMODE(os.stat(self.mgr.media_dir).st_mode), 0o700)
        row1 = self.store.get_media(item1["media_id"])
        file1 = self.mgr._resolve_safe_path(row1["file_relpath"])
        self.assertEqual(stat.S_IMODE(os.stat(file1.parent).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(file1).st_mode), 0o600)

        # Verify ZERO upstream URL or secret leaked in DB, API item, or logs
        conn = sqlite3.connect(self.store.db_path)
        try:
            db_dump = json.dumps(conn.execute("SELECT * FROM lock_media").fetchall(), ensure_ascii=False)
        finally:
            conn.close()
        item_dump = json.dumps([item1, item2, item3], ensure_ascii=False)
        log_dump = "\n".join(cap.output)
        for surface, blob in (("DB", db_dump), ("ITEM", item_dump), ("LOG", log_dump)):
            for forbidden in (secret_url, "SUPER_SECRET_SIG_999", "cdn.kiwik.cn", secret_key):
                self.assertNotIn(forbidden, blob, f"Leaked {forbidden} in {surface}")

        # Retention TTL test: backdate item1 created_at by 20 days (>14d) -> purged & unlinked
        old_iso = iso_utc(utc_now() - timedelta(days=20))
        conn = sqlite3.connect(self.store.db_path)
        try:
            conn.execute("UPDATE lock_media SET created_at = ? WHERE media_id = ?", (old_iso, item1["media_id"]))
            conn.commit()
        finally:
            conn.close()
        purged_ttl = self.mgr.enforce_retention(retention_days=14)
        self.assertEqual(purged_ttl, 1)
        self.assertIsNone(self.store.get_media(item1["media_id"]))
        self.assertFalse(file1.exists())

        # Retention LRU file count cap (max_files=1) -> purges older remaining file
        purged_count = self.mgr.enforce_retention(retention_days=14, max_files=1)
        self.assertEqual(purged_count, 1)
        remaining_rows, total = self.store.list_media(device_id=self.device_id)
        self.assertEqual(total, 1)
        self.assertEqual(remaining_rows[0]["media_id"], item3["media_id"])

        # Retention byte cap (max_bytes smaller than remaining file) -> purges last file
        purged_bytes = self.mgr.enforce_retention(retention_days=14, max_files=10, max_bytes=10)
        self.assertEqual(purged_bytes, 1)
        _, total_after = self.store.list_media(device_id=self.device_id)
        self.assertEqual(total_after, 0)


class LockP4MediaAndCallAsgiTests(RouteCase):
    """ASGI endpoints for visitor media, settings, delete RBAC, active doorbell call, and idempotent dismiss."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "P4!"
        self.lock_service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))
        self.vendor_did = "DID_P4_ASGI_01"
        self.device_id = stable_device_id(self.vendor_did)
        self.lock_service.store.upsert_device(
            device_id=self.device_id,
            vendor_did=self.vendor_did,
            group_id="g1",
            group_name="我的家",
            name="德川",
            connection_state="sleeping",
        )
        self.jpeg = _make_real_jpeg(64, 48, color="cyan")

    async def _create_user(self, role: str, *, username: str, devices: list[str]) -> dict[str, str]:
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
        await self.api("POST", "/api/admin/users", payload)
        _, cookie, _ = admin_identity.login(username, self.secret, 900)
        return {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": "same-origin"}

    async def test_media_and_call_endpoints_headers_rbac_and_dismiss_realtime(self) -> None:
        member_lock = await self._create_user("member", username="p4memlock", devices=["lock"])
        member_nolock = await self._create_user("member", username="p4memnolock", devices=["plug"])
        manager_hdr = await self._create_user("manager", username="p4mgr", devices=[])

        # Seed a cached visitor JPEG
        item = await self.lock_service.media.ingest_jpeg(
            device_id=self.device_id,
            raw_jpeg=self.jpeg,
            event_id="1",
            event_type="doorbell_ring",
            event_title="有人按门铃",
        )
        mid = item["media_id"]

        # GET /api/lock/media
        listed = await self.api("GET", "/api/lock/media", headers=member_lock)
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["media_id"], mid)
        await self.request("GET", "/api/lock/media", headers=member_nolock, status=403)

        # GET /api/lock/media/{id} -> Cache-Control: private, no-store & X-Content-Type-Options: nosniff
        hdrs, raw = await self.request("GET", f"/api/lock/media/{mid}", headers=member_lock, status=200)
        self.assertEqual(hdrs.get("cache-control"), "private, no-store")
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
        self.assertTrue(raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9"))

        # 404 on missing or traversal media_id
        await self.request("GET", "/api/lock/media/" + ("0" * 32), headers=member_lock, status=404)
        await self.request("GET", "/api/lock/media/bad_traversal_id", headers=member_lock, status=404)
        await self.request("GET", "/api/lock/media/..%2Fsmart_lock.db", headers=member_lock, status=404)

        # GET/PUT /api/lock/media/settings RBAC (V2 default retention_days=7)
        st_get = await self.api("GET", "/api/lock/media/settings", headers=member_lock)
        self.assertEqual(st_get["rotation"], 0)
        self.assertEqual(st_get["retention_days"], 7)
        self.assertEqual(st_get["allowed_retention_days"], [0, 7, 15, 30])
        await self.request("PUT", "/api/lock/media/settings", payload={"rotation": 90}, headers=member_lock, status=403)
        st_put = await self.api(
            "PUT",
            "/api/lock/media/settings",
            payload={"rotation": 90, "retention_days": 30},
            headers=manager_hdr,
            status=200,
        )
        self.assertEqual(st_put["rotation"], 90)
        self.assertEqual(st_put["retention_days"], 30)

        # GET /api/lock/media/{id}?thumb=1 serves compact 0600 thumbnail
        th_hdrs, th_raw = await self.request("GET", f"/api/lock/media/{mid}?thumb=1", headers=member_lock, status=200)
        self.assertEqual(th_hdrs.get("cache-control"), "private, no-store")
        self.assertEqual(th_hdrs.get("x-content-type-options"), "nosniff")
        self.assertTrue(th_raw.startswith(b"\xff\xd8") and th_raw.endswith(b"\xff\xd9"))

        # DELETE /api/lock/media/{id} RBAC: lock.view -> 403, lock.manage -> 200
        await self.request("DELETE", f"/api/lock/media/{mid}", headers=member_lock, status=403)
        del_res = await self.api("DELETE", f"/api/lock/media/{mid}", headers=manager_hdr, status=200)
        self.assertTrue(del_res["ok"])
        await self.request("GET", f"/api/lock/media/{mid}", headers=member_lock, status=404)
        await self.request("DELETE", f"/api/lock/media/{mid}", headers=manager_hdr, status=404)

        # Active doorbell call + dismiss (scoped lock.view member allowed, idempotent, emits lock.call_resolved)
        now = utc_now()
        ing = await self.lock_service.ingest_event(
            device_id=self.device_id,
            raw_event={
                "id": "p4-bell-live-1",
                "did": self.vendor_did,
                "name": "DOOR_BELL_RING",
                "level": "CRITICAL",
                "created_at": iso_utc(now - timedelta(seconds=1)),
                "data": {},
            },
            is_backfill=False,
            received_at=now,
        )
        self.assertIsNotNone(ing["call"])
        call_id = ing["call"]["call_id"]

        active = await self.api("GET", "/api/lock/calls/active", headers=member_lock)
        self.assertTrue(active["active"])
        self.assertEqual(active["call"]["call_id"], call_id)

        # Unscoped member cannot dismiss
        await self.request("POST", f"/api/lock/calls/{call_id}/dismiss", payload={}, headers=member_nolock, status=403)

        rev_before = realtime.since(None)[0]
        d1 = await self.api("POST", f"/api/lock/calls/{call_id}/dismiss", payload={}, headers=member_lock, status=200)
        self.assertTrue(d1["ok"])
        self.assertTrue(d1["changed"])
        self.assertEqual(d1["call"]["state"], "dismissed")

        # Verify realtime emitted lock.call_resolved
        _, emitted = realtime.since(rev_before)
        resolved_events = [e for e in emitted if e["event_type"] == "lock.call_resolved"]
        self.assertEqual(len(resolved_events), 1)
        self.assertEqual(resolved_events[0]["payload"]["call_id"], call_id)
        self.assertEqual(resolved_events[0]["payload"]["resolution"], "dismissed")

        # Second dismiss is idempotent (changed=False, no duplicate lock.call_resolved)
        rev_after_first = realtime.since(None)[0]
        d2 = await self.api("POST", f"/api/lock/calls/{call_id}/dismiss", payload={}, headers=member_lock, status=200)
        self.assertTrue(d2["ok"])
        self.assertFalse(d2["changed"])
        _, emitted2 = realtime.since(rev_after_first)
        self.assertEqual([e for e in emitted2 if e["event_type"] == "lock.call_resolved"], [])

        # Active call is now inactive
        active_after = await self.api("GET", "/api/lock/calls/active", headers=member_lock)
        self.assertFalse(active_after["active"])


class LockV2MediaBackhaulAndDedupTests(RouteCase):
    """LOCK-V2-P1 & V2-P2: kwicdn backhaul, WS/REST dedup, thumbnails, retries, filters, retention {0,7,15,30}."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "V2!"
        self.lock_service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.lock_service.MEDIA_RETRY_DELAYS = (0.05, 0.05)
        self._orig_lock = container.smart_lock
        container.smart_lock = self.lock_service
        self.vendor_did = "DID_LOCK_V2_REAL_01"
        self.device_id = stable_device_id(self.vendor_did)
        self.lock_service.store.upsert_device(
            device_id=self.device_id,
            vendor_did=self.vendor_did,
            group_id="g-v2",
            group_name="我的家",
            name="德川",
            connection_state="sleeping",
        )
        self.lock_service.store.upsert_users(
            self.device_id,
            [{"auth_method": "FACE", "user_slot_id": "2", "vendor_alias": "爸爸-爸爸", "role": "admin"}],
        )
        self.jpeg_lg = _make_real_jpeg(640, 480, color="green")
        self.jpeg_sm = _make_real_jpeg(160, 120, color="red")

    def tearDown(self) -> None:
        container.smart_lock = self._orig_lock
        super().tearDown()

    async def _create_manager_headers(self, username: str = "v2mgr") -> dict[str, str]:
        await self.api(
            "POST",
            "/api/admin/users",
            {
                "username": username,
                "name": "管理员",
                "role": "manager",
                "devices": [],
                "scenes": [],
                "rooms": [],
                "password": self.secret,
            },
        )
        _, cookie, _ = admin_identity.login(username, self.secret, 900)
        return {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": "same-origin"}

    async def test_ws_rest_canonical_dedup_for_all_real_event_pairs(self) -> None:
        now = utc_now().replace(microsecond=0)
        t_bell = iso_utc(now - timedelta(seconds=10))
        t_indoor = iso_utc(now - timedelta(seconds=30))
        t_face = iso_utc(now - timedelta(seconds=60))

        # 1) Doorbell: WS has id + data.image_uri + wss live media; REST has no id + data.image.uri
        ws_bell = {
            "id": "b390b341-05c5-11f2-a785-00163e0afb7a",
            "did": self.vendor_did,
            "name": "REMOTE_UNLOCK",
            "level": "CRITICAL",
            "created_at": t_bell,
            "data": {
                "image_uri": "https://ims.kwicdn.com/snap/bell_01.jpg?Signature=SIG_WS",
                "media": {"live": True, "uri": "wss://relay.kwicdn.com/live/1", "secret": "deadbeef"},
                "stream_id": "b3891c73-05c5-11f2-86a3-00163e09d9d0",
            },
        }
        rest_bell = {
            "device_id": self.vendor_did,
            "name": "REMOTE_UNLOCK",
            "level": "CRITICAL",
            "created_at": t_bell,
            "data": {
                "image": {"uri": "https://ims.kwicdn.com/snap/bell_01.jpg?Signature=SIG_REST"},
                "stream_id": "b3891c73-05c5-11f2-86a3-00163e09d9d0",
            },
        }

        # 2) Indoor/Default unlock: WS has id + type=0,id=0; REST has no id + type="DEFAULT",id=0
        ws_indoor = {
            "id": "a49c1846-05c5-11f2-a785-00163e0afb7a",
            "did": self.vendor_did,
            "name": "UNLOCKED",
            "level": "INFO",
            "created_at": t_indoor,
            "data": {"lock_user": {"type": 0, "id": 0}},
        }
        rest_indoor = {
            "device_id": self.vendor_did,
            "name": "UNLOCKED",
            "level": "INFO",
            "created_at": t_indoor,
            "data": {"lock_user": {"id": 0, "type": "DEFAULT"}},
        }

        # 3) Face unlock: WS has id + type=6,id=2; REST has no id + type="FACE",id=2
        ws_face = {
            "id": "ea52f69e-05c4-11f2-a781-00163e0afb7a",
            "did": self.vendor_did,
            "name": "UNLOCKED",
            "level": "INFO",
            "created_at": t_face,
            "data": {"lock_user": {"type": 6, "id": 2, "alias": "爸爸-爸爸"}},
        }
        rest_face = {
            "device_id": self.vendor_did,
            "name": "UNLOCKED",
            "level": "INFO",
            "created_at": t_face,
            "data": {"lock_user": {"id": 2, "type": "FACE", "alias": "爸爸-爸爸"}},
        }

        async def fake_dl(url: str, **kwargs):
            validate_media_url(url)
            return self.jpeg_lg, "image/jpeg"

        with patch.object(self.lock_service.client, "download_media_bytes", side_effect=fake_dl):
            r_b1 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=ws_bell, is_backfill=False, received_at=now)
            r_b2 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=rest_bell, is_backfill=True, received_at=now)
            r_i1 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=ws_indoor, is_backfill=False, received_at=now)
            r_i2 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=rest_indoor, is_backfill=True, received_at=now)
            r_f1 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=ws_face, is_backfill=False, received_at=now)
            r_f2 = await self.lock_service.ingest_event(device_id=self.device_id, raw_event=rest_face, is_backfill=True, received_at=now)

        self.assertTrue(r_b1["inserted"])
        self.assertTrue(r_b2["duplicate"])
        self.assertEqual(r_b2["row_id"], r_b1["row_id"])
        self.assertTrue(r_i1["inserted"])
        self.assertTrue(r_i2["duplicate"])
        self.assertTrue(r_f1["inserted"])
        self.assertTrue(r_f2["duplicate"])

        events = self.lock_service.list_device_events(self.device_id, limit=50)
        self.assertEqual(len(events), 3, "WS + REST pairs must deduplicate to exactly 3 events")
        bell_ev = next(e for e in events if e["normalized_type"] == "doorbell_ring")
        self.assertIsNotNone(bell_ev["media_id"])
        self.assertEqual(bell_ev["thumb_url"], f"/api/lock/media/{bell_ev['media_id']}?thumb=1")
        self.assertEqual(bell_ev["fetch_status"], "ready")
        await self.lock_service.stop()

    async def test_doorbell_bounded_retry_never_attaches_stale_photo_and_emits_media_ready(self) -> None:
        # Seed an older visitor snapshot first (must NEVER be attached to the new doorbell call!)
        old_item = await self.lock_service.media.ingest_jpeg(
            device_id=self.device_id,
            raw_jpeg=self.jpeg_sm,
            event_id="999",
            event_type="active_monitor",
            event_title="旧访客抓拍",
        )
        attempts = {"count": 0}

        async def flaky_download(url: str, **kwargs):
            validate_media_url(url)
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise SmartLockError("CDN 暂未就绪", code="MEDIA_HTTP_ERROR", status_code=502)
            return self.jpeg_lg, "image/jpeg"

        now = utc_now()
        rev_before = realtime.since(None)[0]
        with patch.object(self.lock_service.client, "download_media_bytes", side_effect=flaky_download):
            res = await self.lock_service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "v2-bell-retry-1",
                    "did": self.vendor_did,
                    "name": "REMOTE_UNLOCK",
                    "level": "CRITICAL",
                    "created_at": iso_utc(now - timedelta(seconds=1)),
                    "data": {
                        "image_uri": "https://ims.kwicdn.com/snap/retry_bell.jpg?Signature=AAA",
                        "stream_id": "strm-retry-1",
                    },
                },
                is_backfill=False,
                received_at=now,
            )
            self.assertIsNotNone(res["call"])
            call_id = res["call"]["call_id"]
            # Immediately after initial failure: status=pending, media_id=None (NEVER old_item!)
            self.assertIsNone(res["call"]["media_id"])
            self.assertNotEqual(res["call"]["media_id"], old_item["media_id"])
            self.assertEqual(res["call"]["snapshot_fetch_status"], "pending")

            # Wait briefly for bounded retry worker to succeed
            for _ in range(30):
                cur = self.lock_service.store.get_doorbell_call(call_id)
                if cur and cur.get("media_id"):
                    break
                await asyncio.sleep(0.05)

        updated_call = self.lock_service.store.get_doorbell_call(call_id)
        self.assertIsNotNone(updated_call["media_id"])
        self.assertNotEqual(updated_call["media_id"], old_item["media_id"])
        self.assertEqual(updated_call["media_fetch_status"], "ready")
        self.assertEqual(attempts["count"], 2)

        _, emitted = realtime.since(rev_before)
        ready_events = [e for e in emitted if e["event_type"] == "lock.media_ready"]
        self.assertEqual(len(ready_events), 1)
        self.assertEqual(ready_events[0]["payload"]["media_id"], updated_call["media_id"])
        self.assertEqual(ready_events[0]["payload"]["call_id"], call_id)
        await self.lock_service.stop()

    async def test_thumbnails_filtering_and_retention_zero_mode(self) -> None:
        admin_hdr = await self._create_manager_headers("v2admin")

        # Ingest 3 items across 2 dates and 3 event types (including large 640x480 to verify 360px thumb scaling)
        m1 = await self.lock_service.media.ingest_jpeg(
            device_id=self.device_id,
            raw_jpeg=self.jpeg_lg,
            event_id="10",
            event_type="doorbell_ring",
            captured_at="2027-01-01T02:00:00.000+00:00",  # 2027-01-01 10:00 CST
            event_occurred_at="2027-01-01T02:00:00.000+00:00",
            event_title="门铃呼叫",
            actor_name="访客",
        )
        m2 = await self.lock_service.media.ingest_jpeg(
            device_id=self.device_id,
            raw_jpeg=self.jpeg_sm,
            event_id="11",
            event_type="alarm_tamper_alarm",
            captured_at="2027-01-02T03:00:00.000+00:00",  # 2027-01-02 11:00 CST
            event_occurred_at="2027-01-02T03:00:00.000+00:00",
            event_title="门锁安全告警",
            actor_name="",
        )
        m3 = await self.lock_service.media.ingest_jpeg(
            device_id=self.device_id,
            raw_jpeg=self.jpeg_sm,
            event_id="12",
            event_type="lock_unlocked",
            captured_at="2027-01-02T06:00:00.000+00:00",  # 2027-01-02 14:00 CST
            event_occurred_at="2027-01-02T06:00:00.000+00:00",
            event_title="爸爸 开锁抓拍",
            actor_name="爸爸",
        )

        # Verify 0600 thumbnail exists and was scaled to <= 360px wide
        row1 = self.lock_service.store.get_media(m1["media_id"])
        thumb_path = self.lock_service.media._resolve_safe_path(row1["thumb_relpath"])
        self.assertTrue(thumb_path.is_file())
        self.assertEqual(stat.S_IMODE(os.stat(thumb_path).st_mode), 0o600)
        _, thumb_bytes = await self.request("GET", f"/api/lock/media/{m1['media_id']}?thumb=1", headers=admin_hdr, status=200)
        tw, _th = parse_jpeg_dimensions(thumb_bytes)
        self.assertIsNotNone(tw)
        self.assertLessEqual(tw, 360)

        # Filter by event_type=alarm (matches alarm_tamper_alarm)
        res_alarm = await self.api("GET", "/api/lock/media?event_type=alarm", headers=admin_hdr)
        self.assertEqual(res_alarm["total"], 1)
        self.assertEqual(res_alarm["items"][0]["media_id"], m2["media_id"])
        self.assertEqual(res_alarm["items"][0]["fetch_status"], "ready")
        self.assertTrue(res_alarm["items"][0]["thumb_url"].endswith("?thumb=1"))

        # Filter by date_from & date_to (CST date)
        res_day1 = await self.api("GET", "/api/lock/media?date_from=2027-01-01&date_to=2027-01-01", headers=admin_hdr)
        self.assertEqual(res_day1["total"], 1)
        self.assertEqual(res_day1["items"][0]["media_id"], m1["media_id"])
        self.assertEqual(res_day1["items"][0]["actor_name"], "访客")

        res_unlock = await self.api("GET", "/api/lock/media?event_type=lock_unlocked&date_from=2027-01-02", headers=admin_hdr)
        self.assertEqual(res_unlock["total"], 1)
        self.assertEqual(res_unlock["items"][0]["media_id"], m3["media_id"])
        self.assertEqual(res_unlock["items"][0]["actor_name"], "爸爸")

        # Invalid date format -> 400
        await self.request("GET", "/api/lock/media?date_from=not-a-date", headers=admin_hdr, status=400)

        # Retention settings support {0, 7, 15, 30}; setting 0 immediately purges stored media + thumbs
        r_15 = await self.api("PUT", "/api/lock/media/settings", payload={"retention_days": 15}, headers=admin_hdr, status=200)
        self.assertEqual(r_15["retention_days"], 15)
        r_zero = await self.api("PUT", "/api/lock/media/settings", payload={"retention_days": 0}, headers=admin_hdr, status=200)
        self.assertEqual(r_zero["retention_days"], 0)
        self.assertEqual(r_zero["purged_count"], 3)
        self.assertFalse(thumb_path.exists())
        after_zero = await self.api("GET", "/api/lock/media", headers=admin_hdr)
        self.assertEqual(after_zero["total"], 0)

        # Verify stream_id -> mms.kwicdn.com .mjif fallback when direct image.uri fails
        mjif_secret = "0123456789abcdef0123456789abcdef"
        mjif_blob = _wrap_mjif_packet(self.jpeg_sm, secret_hex=mjif_secret, frame_type=1, crypt=1)
        await self.api("PUT", "/api/lock/media/settings", payload={"retention_days": 7}, headers=admin_hdr, status=200)

        async def fake_stream(did, sid, **kwargs):
            return {
                "id": sid,
                "media": {"uri": "https://mms.kwicdn.com/clip/fallback.mjif?Signature=M1", "secret": mjif_secret},
            }

        async def fake_dl_fallback(url: str, **kwargs):
            validate_media_url(url)
            if url.endswith(".jpg") or ".jpg?" in url:
                raise SmartLockError("jpg expired", code="MEDIA_HTTP_ERROR", status_code=502)
            return mjif_blob, "application/octet-stream"

        now = utc_now()
        with (
            patch.object(self.lock_service, "is_authorized", return_value=True),
            patch.object(self.lock_service, "ensure_access_token", return_value="TOK_TEST"),
            patch.object(self.lock_service.client, "get_event_stream", side_effect=fake_stream),
            patch.object(self.lock_service.client, "download_media_bytes", side_effect=fake_dl_fallback),
        ):
            ing_fb = await self.lock_service.ingest_event(
                device_id=self.device_id,
                raw_event={
                    "id": "v2-mjif-fb-1",
                    "did": self.vendor_did,
                    "name": "ACTIVE_MONITOR",
                    "level": "INFO",
                    "created_at": iso_utc(now - timedelta(seconds=2)),
                    "data": {
                        "image": {"uri": "https://ims.kwicdn.com/expired.jpg?Signature=OLD"},
                        "stream_id": "strm-mjif-fallback-01",
                    },
                },
                is_backfill=False,
                received_at=now,
            )
        self.assertIsNotNone(ing_fb["media"])
        self.assertEqual(ing_fb["media"]["source_type"], "mjif_keyframe")
        await self.lock_service.stop()


if __name__ == "__main__":
    unittest.main()
