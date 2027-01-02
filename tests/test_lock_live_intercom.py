"""Tests for KiwiOT Live Peephole Video, G.711 A-law Audio, and Two-Way Voice Intercom."""
from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import struct
import subprocess
import unittest
from datetime import timedelta
from unittest.mock import patch

from aiohttp import web

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app import admin_db, admin_identity
from app.core import auth
from app.core.container import container
from app.smart_lock.live_media import (
    FRAME_AUDIO_DOWN,
    FRAME_AUDIO_UP,
    FRAME_VIDEO_DOWN,
    INTERCOM_CHUNK_PCM_BYTES,
    LivePeepholeManager,
    _aes_ecb_ctr_xor_in_place,
    alaw_to_pcm16,
    build_intercom_alaw_packet,
    parse_live_mjif_frame,
    pcm16_to_alaw,
    validate_live_wss_url,
)
from app.smart_lock.mjif import FFMPEG_BIN
from app.smart_lock.models import SmartLockError, iso_utc, stable_device_id, utc_now
from app.smart_lock.service import SmartLockService


def _make_test_jpeg(width: int = 64, height: int = 48) -> bytes:
    proc = subprocess.run(
        [
            FFMPEG_BIN,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=blue:s={width}x{height}:d=0.1",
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


def _find_sos_end(jpeg_bytes: bytes) -> int:
    pos = 2
    total = len(jpeg_bytes)
    while pos + 4 <= total:
        assert jpeg_bytes[pos] == 0xFF
        marker = struct.unpack_from(">H", jpeg_bytes, pos)[0]
        seg_len = struct.unpack_from(">H", jpeg_bytes, pos + 2)[0]
        if marker == 0xFFDA:
            return pos + 2 + seg_len
        pos += 2 + seg_len
    raise AssertionError("JPEG missing SOS")


def _build_live_mjif_frame(
    *,
    video_payload: bytes,
    audio_alaw: bytes,
    secret_bytes: bytes,
    frame_type: int = 1,
    crypt: int = 2,
    width: int = 64,
    height: int = 48,
    pts: int = 12345,
    utc: int = 1770001234,
    index: int = 7,
) -> bytes:
    """Build a synthetic live .mjif binary WS message (supports MJPEG and H.264/H.265 + A-law audio)."""
    if frame_type in (0, 1):
        sos_end = _find_sos_end(video_payload)
        head_after_soi = video_payload[2:sos_end]
        eoi_idx = video_payload.rindex(b"\xff\xd9")
        vscan = bytearray(video_payload[sos_end:eoi_idx])
    else:
        head_after_soi = struct.pack(">HH", 0xFFDA, 2)  # minimal SOS marker
        vscan = bytearray(video_payload)

    ascan = bytearray(audio_alaw)
    vsize = len(vscan)
    asize = len(ascan)

    app2_payload_len = 33
    app2_seg_len = 2 + app2_payload_len
    packet_len = 2 + 2 + app2_seg_len + len(head_after_soi) + vsize + asize

    if crypt > 0:
        v_len_word = (packet_len & 0xFFFFFF) if crypt == 2 else (packet_len & 0xFFFFFFFF)
        _aes_ecb_ctr_xor_in_place(
            secret_bytes,
            vscan,
            0,
            vsize,
            w0=pts,
            w1=utc,
            w2=v_len_word,
            w3_base=(index & 0xFFFF) << 16,
            stride=16,
        )
        a_len_word = ((1 << 24) | (packet_len & 0xFFFFFF)) if crypt == 2 else (packet_len & 0xFFFFFFFF)
        _aes_ecb_ctr_xor_in_place(
            secret_bytes,
            ascan,
            0,
            asize,
            w0=pts,
            w1=utc,
            w2=a_len_word,
            w3_base=(index & 0xFFFF) << 16,
            stride=1,
        )

    app2 = bytearray(app2_payload_len)
    struct.pack_into(">H", app2, 0, 1)  # version
    struct.pack_into(">I", app2, 2, packet_len)
    struct.pack_into(">H", app2, 6, index)
    struct.pack_into(">H", app2, 8, height)
    struct.pack_into(">H", app2, 10, width)
    app2[12] = frame_type
    app2[13] = 15  # rate
    app2[14] = 0  # rotate
    app2[15] = crypt
    struct.pack_into(">I", app2, 16, pts)
    struct.pack_into(">I", app2, 20, utc)
    struct.pack_into(">I", app2, 24, vsize)
    struct.pack_into(">I", app2, 28, asize)
    app2[32] = 0  # audioFmt (A-law)

    return b"\xff\xd8" + struct.pack(">HH", 0xFFE2, app2_seg_len) + bytes(app2) + head_after_soi + bytes(vscan) + bytes(ascan)


class _FakeBrowserWebSocket:
    """In-memory async duplex WebSocket mock matching FastAPI/Starlette WebSocket interface."""

    def __init__(self) -> None:
        self.accepted = False
        self.closed_code: int | None = None
        self.sent_bytes: list[bytes] = []
        self.sent_texts: list[str] = []
        self.rx_queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    async def accept(self) -> None:
        self.accepted = True

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code

    async def send_bytes(self, data: bytes) -> None:
        self.sent_bytes.append(bytes(data))

    async def send_text(self, data: str) -> None:
        self.sent_texts.append(str(data))

    async def receive(self) -> dict[str, object]:
        return await self.rx_queue.get()

    async def push_client_bytes(self, data: bytes) -> None:
        await self.rx_queue.put({"type": "websocket.receive", "bytes": data})

    async def push_client_text(self, data: str) -> None:
        await self.rx_queue.put({"type": "websocket.receive", "text": data})

    async def push_disconnect(self) -> None:
        await self.rx_queue.put({"type": "websocket.disconnect"})


class LiveMediaCodecTests(unittest.TestCase):
    """Pure-Python ITU-T G.711 A-law codec, live .mjif decryption (crypt=1/2), intercom 0xFFE4, and WSS allowlist."""

    def test_alaw_roundtrip_all_256_codes_and_pcm_quantization(self) -> None:
        # Every 8-bit A-law code must decode -> re-encode losslessly back to the exact same byte!
        all_alaw = bytes(range(256))
        pcm = alaw_to_pcm16(all_alaw)
        self.assertEqual(len(pcm), 512)
        re_encoded = pcm16_to_alaw(pcm)
        self.assertEqual(re_encoded, all_alaw)

        # Known silence & full-scale landmarks
        self.assertEqual(struct.unpack("<h", alaw_to_pcm16(b"\xd5"))[0], 8)
        self.assertEqual(struct.unpack("<h", alaw_to_pcm16(b"\x55"))[0], -8)
        self.assertEqual(struct.unpack("<h", alaw_to_pcm16(b"\xaa"))[0], 32256)
        self.assertEqual(struct.unpack("<h", alaw_to_pcm16(b"\x2a"))[0], -32256)

        # Smooth PCM waveform roundtrip stays within G.711 A-law tolerance (~3.5% max relative quantization error)
        samples = [0, 12, -12, 300, -300, 1500, -4096, 12000, -24000, 32000, -32768]
        raw_pcm = struct.pack(f"<{len(samples)}h", *samples)
        rt_samples = struct.unpack(f"<{len(samples)}h", alaw_to_pcm16(pcm16_to_alaw(raw_pcm)))
        for orig, decoded in zip(samples, rt_samples):
            tol = max(24, int(abs(orig) * 0.04))
            self.assertLessEqual(abs(orig - decoded), tol, f"orig={orig} decoded={decoded}")

    def test_live_mjif_video_and_audio_decrypt_crypt1_and_crypt2(self) -> None:
        jpeg = _make_test_jpeg(64, 48)
        secret_hex = "00112233445566778899aabbccddeeff"
        secret_bytes = bytes.fromhex(secret_hex)
        audio_alaw = bytes([0xD5, 0xAA, 0x2A, 0x55] * 40)  # 160 bytes = 20ms @ 8kHz

        for crypt_mode in (1, 2):
            frame = _build_live_mjif_frame(
                video_payload=jpeg,
                audio_alaw=audio_alaw,
                secret_bytes=secret_bytes,
                frame_type=1,
                crypt=crypt_mode,
                pts=55555,
                utc=1770005555,
                index=3,
            )
            parsed = parse_live_mjif_frame(frame, secret_bytes)
            self.assertIsNotNone(parsed)
            self.assertFalse(parsed["is_h264"])
            self.assertFalse(parsed["is_h265"])
            self.assertEqual(parsed["width"], 64)
            self.assertEqual(parsed["height"], 48)
            self.assertTrue(parsed["video_bytes"].startswith(b"\xff\xd8"))
            self.assertTrue(parsed["video_bytes"].endswith(b"\xff\xd9"))
            self.assertEqual(parsed["pcm16_bytes"], alaw_to_pcm16(audio_alaw))

        # H.264 Annex-B NALU payload (type=32, crypt=2)
        nalu = b"\x00\x00\x00\x01\x67\x42\x00\x1e" + bytes(range(64))
        h264_frame = _build_live_mjif_frame(
            video_payload=nalu,
            audio_alaw=audio_alaw,
            secret_bytes=secret_bytes,
            frame_type=32,
            crypt=2,
            index=9,
        )
        parsed_h264 = parse_live_mjif_frame(h264_frame, secret_bytes)
        self.assertIsNotNone(parsed_h264)
        self.assertTrue(parsed_h264["is_h264"])
        self.assertEqual(parsed_h264["video_bytes"], nalu)
        self.assertEqual(parsed_h264["pcm16_bytes"], alaw_to_pcm16(audio_alaw))

    def test_intercom_packet_0xffe4_encoding_and_aes_encryption(self) -> None:
        secret_bytes = bytes.fromhex("abcdef0123456789fedcba9876543210")
        alaw = bytes([0xD5, 0x80, 0x2A, 0x7F] * 80)  # 320 bytes = 40ms @ 8kHz
        pkt = build_intercom_alaw_packet(alaw, secret_bytes, index=5)

        u = len(alaw)
        c = 4
        f = u + c + 8
        self.assertEqual(len(pkt), 12 + u)
        marker, rem_len, ver, hdr_c, idx, b1, b2, payload_u = struct.unpack(">HHBBHBBH", pkt[:12])
        self.assertEqual((marker, rem_len, ver, hdr_c, idx, b1, b2, payload_u), (0xFFE4, f - 2, 0, 4, 5, 1, 1, u))
        self.assertNotEqual(pkt[12:], alaw, "intercom audio must be AES-128-ECB encrypted")

        # Decrypt with identical stride=1 counter [0, 0, f, index << 16] and verify exact match
        dec = bytearray(pkt[12:])
        _aes_ecb_ctr_xor_in_place(
            secret_bytes,
            dec,
            0,
            u,
            w0=0,
            w1=0,
            w2=f,
            w3_base=5 << 16,
            stride=1,
        )
        self.assertEqual(bytes(dec), alaw)

    def test_live_wss_url_allowlist(self) -> None:
        for ok in (
            "wss://live.kwicdn.com/stream/abc?token=1",
            "wss://relay.kiwiot.com/live/1",
            "wss://stream.kiwik.cn/v1/live",
        ):
            self.assertEqual(validate_live_wss_url(ok), ok)
        for bad in (
            "ws://live.kwicdn.com/stream/1",
            "https://live.kwicdn.com/stream/1",
            "wss://127.0.0.1/stream/1",
            "wss://[::1]/stream/1",
            "wss://192.168.1.5/stream/1",
            "wss://localhost/stream/1",
            "wss://evil.example.com/stream/1?secret=LEAK",
            "wss://user:pass@live.kwicdn.com/stream/1",
        ):
            with self.assertRaises(SmartLockError) as cm:
                validate_live_wss_url(bad)
            self.assertEqual(cm.exception.code, "LIVE_URL_FORBIDDEN")
            self.assertNotIn("evil.example.com", str(cm.exception))
            self.assertNotIn("LEAK", str(cm.exception))


class LivePeepholeDuplexRelayTests(unittest.IsolatedAsyncioTestCase):
    """End-to-end loopback mock KiwiOT WS <-> LivePeepholeManager duplex relay + single-session preemption."""

    async def asyncSetUp(self) -> None:
        self.jpeg = _make_test_jpeg(64, 48)
        self.secret_hex = "0123456789abcdef0123456789abcdef"
        self.secret_bytes = bytes.fromhex(self.secret_hex)
        self.down_alaw = bytes([0xD5, 0xAA, 0x55, 0x2A] * 40)
        self.received_uplink: list[bytes] = []
        self.uplink_ready = asyncio.Event()

        async def handle_mock_kiwiot_ws(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            # Push 1 live .mjif frame with both MJPEG video and A-law audio
            frame = _build_live_mjif_frame(
                video_payload=self.jpeg,
                audio_alaw=self.down_alaw,
                secret_bytes=self.secret_bytes,
                frame_type=1,
                crypt=2,
                index=1,
            )
            await ws.send_bytes(frame)
            async for msg in ws:
                if msg.type == web.WSMsgType.BINARY:
                    self.received_uplink.append(bytes(msg.data))
                    self.uplink_ready.set()
            return ws

        self.app = web.Application()
        self.app.router.add_get("/live", handle_mock_kiwiot_ws)
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        self.port = self.site._server.sockets[0].getsockname()[1]
        self.mock_ws_url = f"ws://127.0.0.1:{self.port}/live"

    async def asyncTearDown(self) -> None:
        await self.runner.cleanup()

    async def test_duplex_video_audio_intercom_and_single_session_preemption(self) -> None:
        mgr = LivePeepholeManager()
        with patch("app.smart_lock.live_media.validate_live_wss_url", side_effect=lambda u: u):
            s1 = await mgr.create_session(
                device_id="lock:dev1",
                principal_id="u1",
                wss_url=self.mock_ws_url,
                secret_hex=self.secret_hex,
                rotation=90,
            )
            browser1 = _FakeBrowserWebSocket()
            relay_task1 = asyncio.create_task(
                mgr.attach_browser_ws(
                    s1.session_id,
                    browser1,
                    expected_device_id="lock:dev1",
                    expected_principal_id="u1",
                    ssl_context=False,
                )
            )

            # Wait for init JSON + downlink video (0x01) + downlink audio (0x02)
            for _ in range(50):
                if browser1.sent_texts and len(browser1.sent_bytes) >= 2:
                    break
                await asyncio.sleep(0.02)

            self.assertTrue(browser1.accepted)
            init_msg = json.loads(browser1.sent_texts[0])
            self.assertEqual(init_msg["type"], "init")
            self.assertEqual(init_msg["rotation"], 90)
            self.assertEqual(init_msg["sample_rate"], 8000)

            video_msgs = [b for b in browser1.sent_bytes if b[0] == FRAME_VIDEO_DOWN]
            audio_msgs = [b for b in browser1.sent_bytes if b[0] == FRAME_AUDIO_DOWN]
            self.assertEqual(len(video_msgs), 1)
            self.assertTrue(video_msgs[0][1:].startswith(b"\xff\xd8"))
            self.assertEqual(len(audio_msgs), 1)
            self.assertEqual(audio_msgs[0][1:], alaw_to_pcm16(self.down_alaw))

            # Send 40ms (640B) uplink mic PCM16 with prefix 0x03 -> verify encrypted 0xFFE4 reaches mock KiwiOT WS
            mic_pcm = struct.pack("<320h", *([1200, -1200] * 160))
            self.assertEqual(len(mic_pcm), INTERCOM_CHUNK_PCM_BYTES)
            await browser1.push_client_bytes(bytes([FRAME_AUDIO_UP]) + mic_pcm)
            await asyncio.wait_for(self.uplink_ready.wait(), timeout=3.0)

            self.assertEqual(len(self.received_uplink), 1)
            up_pkt = self.received_uplink[0]
            self.assertEqual(struct.unpack_from(">H", up_pkt, 0)[0], 0xFFE4)
            self.assertEqual(len(up_pkt), 12 + 320)
            # Decrypt uplink packet and verify exact A-law payload
            dec_up = bytearray(up_pkt[12:])
            f_len = 320 + 4 + 8
            _aes_ecb_ctr_xor_in_place(
                self.secret_bytes,
                dec_up,
                0,
                320,
                w0=0,
                w1=0,
                w2=f_len,
                w3_base=1 << 16,
                stride=1,
            )
            self.assertEqual(bytes(dec_up), pcm16_to_alaw(mic_pcm))

            # Single-session preemption: creating s2 cleanly stops s1
            s2 = await mgr.create_session(
                device_id="lock:dev1",
                principal_id="u2",
                wss_url=self.mock_ws_url,
                secret_hex=self.secret_hex,
            )
            await asyncio.wait_for(relay_task1, timeout=3.0)
            self.assertTrue(s1.closed)
            closed_msgs = [json.loads(t) for t in browser1.sent_texts if '"closed"' in t]
            self.assertTrue(any(m["reason"] == "preempted" for m in closed_msgs))

            stopped = await mgr.stop_session(s2.session_id, device_id="lock:dev1")
            self.assertTrue(stopped)
            await mgr.close_all()


class LiveSessionAsgiAndMemoryOnlyTests(RouteCase):
    """HTTP start/stop RBAC, interactive-session guard, and zero SQLite persistence of WSS uri/secret."""

    def setUp(self) -> None:
        super().setUp()
        admin_db.migrate(admin_db.database())
        self.secret = secrets.token_hex(12) + "LV!"
        self.lock_service = SmartLockService(data_dir=self.root, bus=container.event_bus)
        self.enterContext(patch.object(container, "smart_lock", self.lock_service))
        self.vendor_did = "DID_LIVE_ASGI_01"
        self.device_id = stable_device_id(self.vendor_did)
        self.lock_service.store.upsert_device(
            device_id=self.device_id,
            vendor_did=self.vendor_did,
            group_id="g1",
            group_name="家",
            name="德川",
            connection_state="sleeping",
            capabilities={"read_only": False, "support_video": True},
        )
        self.lock_service.store.update_device_abilities(self.device_id, abilities={"4364": 1})

    async def _create_user(self, role: str, *, username: str, devices: list[str]) -> dict[str, str]:
        await self.api(
            "POST",
            "/api/admin/users",
            {
                "username": username,
                "name": username,
                "role": role,
                "devices": devices,
                "scenes": [],
                "rooms": [],
                "password": self.secret,
            },
        )
        _, cookie, _ = admin_identity.login(username, self.secret, 900)
        return {"Cookie": f"{auth.SESSION_COOKIE}={cookie}", "Sec-Fetch-Site": "same-origin"}

    async def test_live_start_stop_rbac_and_zero_secret_persistence(self) -> None:
        member_lock = await self._create_user("member", username="livemem", devices=["lock"])
        member_other = await self._create_user("member", username="liveother", devices=["plug"])

        live_wss = "wss://live.kwicdn.com/live/session99?tok=SUPER_SECRET_LIVE_TOK"
        live_secret = "fedcba98765432100123456789abcdef"
        now = utc_now()

        # Doorbell WS event populates memory-only _live_streams cache (never written to SQLite!)
        await self.lock_service.ingest_event(
            device_id=self.device_id,
            raw_event={
                "id": "live-bell-wss-1",
                "did": self.vendor_did,
                "name": "REMOTE_UNLOCK",
                "level": "CRITICAL",
                "created_at": iso_utc(now - timedelta(seconds=1)),
                "data": {
                    "media": {"live": True, "uri": live_wss, "secret": live_secret},
                    "stream_id": "strm-live-01",
                },
            },
            is_backfill=False,
            received_at=now,
        )

        # Unscoped member gets 403
        await self.request("POST", f"/api/lock/devices/{self.device_id}/live/start", payload={}, headers=member_other, status=403)
        # Static API token rejected on interactive /live/start (403)
        await self.request(
            "POST",
            f"/api/lock/devices/{self.device_id}/live/start",
            payload={},
            headers={"X-Api-Token": auth._api_token()},
            status=403,
        )

        # Scoped member with lock.view succeeds using cached live stream (zero CMD_SELFVIEW needed)
        started = await self.api(
            "POST",
            f"/api/lock/devices/{self.device_id}/live/start",
            payload={},
            headers=member_lock,
            status=200,
        )
        self.assertTrue(started["ok"])
        self.assertEqual(started["max_duration_s"], 90)
        self.assertEqual(started["sample_rate"], 8000)
        self.assertTrue(started["supports_intercom"])
        self.assertIn(f"/api/lock/devices/{self.device_id}/live/ws?session_id={started['session_id']}", started["ws_url"])
        self.assertNotIn(live_wss, json.dumps(started))
        self.assertNotIn(live_secret, json.dumps(started))

        # Verify ZERO live uri/secret persisted anywhere in smart_lock.db
        conn = sqlite3.connect(self.lock_service.store.db_path)
        try:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            dump = []
            for tbl in tables:
                dump.append(conn.execute(f"SELECT * FROM {tbl}").fetchall())
            db_text = json.dumps(dump, ensure_ascii=False, default=str)
        finally:
            conn.close()
        self.assertNotIn(live_wss, db_text)
        self.assertNotIn("SUPER_SECRET_LIVE_TOK", db_text)
        self.assertNotIn(live_secret, db_text)

        # Stop session cleanly
        stopped = await self.api(
            "POST",
            f"/api/lock/devices/{self.device_id}/live/stop",
            payload={"session_id": started["session_id"]},
            headers=member_lock,
            status=200,
        )
        self.assertTrue(stopped["ok"])
        self.assertTrue(stopped["stopped"])
        await self.lock_service.stop()


if __name__ == "__main__":
    unittest.main()
