"""KiwiOT live peephole video (MJPEG/H.264/H.265), G.711 A-law audio, and two-way intercom relay."""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import re
import secrets
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.logging import get_logger
from app.smart_lock.mjif import ALLOWED_ROTATIONS, FFMPEG_BIN
from app.smart_lock.models import SmartLockError

logger = get_logger("smart_lock.live_media")

MAX_SESSION_SECONDS: Final[int] = 90
PENDING_ATTACH_TIMEOUT_SECONDS: Final[float] = 25.0
AUDIO_SAMPLE_RATE: Final[int] = 8000
INTERCOM_CHUNK_SAMPLES: Final[int] = 320  # 40ms @ 8kHz
INTERCOM_CHUNK_PCM_BYTES: Final[int] = INTERCOM_CHUNK_SAMPLES * 2  # 640 bytes Int16 LE
MAX_INCOMING_FRAME_BYTES: Final[int] = 4 * 1024 * 1024
MAX_INTERCOM_BUFFER_BYTES: Final[int] = 64 * 1024

FRAME_VIDEO_DOWN: Final[int] = 0x01
FRAME_AUDIO_DOWN: Final[int] = 0x02
FRAME_AUDIO_UP: Final[int] = 0x03

ALLOWED_LIVE_WSS_SUFFIXES: Final[tuple[str, ...]] = (
    "kwicdn.com",
    "kiwiot.com",
    "kiwik.cn",
)

_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_SESSION_ID_RE = re.compile(r"^[a-f0-9]{24,64}$")

_MARKER_SOI: Final[int] = 0xFFD8
_MARKER_APP2: Final[int] = 0xFFE2
_MARKER_SOS: Final[int] = 0xFFDA
_MARKER_INTERCOM: Final[int] = 0xFFE4


# --- Pure-Python ITU-T G.711 A-law Codec (8kHz, 1ch, Int16 LE PCM) ---


def _build_alaw_decode_tables() -> tuple[tuple[int, ...], tuple[bytes, ...]]:
    ints: list[int] = []
    packed: list[bytes] = []
    for code in range(256):
        a = code ^ 0x55
        t = (a & 0x0F) << 4
        seg = (a & 0x70) >> 4
        if seg == 0:
            t += 8
        elif seg == 1:
            t += 0x108
        else:
            t += 0x108
            t <<= seg - 1
        sample = t if (a & 0x80) else -t
        ints.append(sample)
        packed.append(struct.pack("<h", sample))
    return tuple(ints), tuple(packed)


def _encode_single_pcm16_to_alaw(sample: int) -> int:
    if sample >= 0:
        sign = 0x80
        pcm = sample
    else:
        sign = 0x00
        pcm = -sample - 1
    if pcm > 32767:
        pcm = 32767
    if pcm >= 256:
        exp = pcm.bit_length() - 8  # 1..7
        mant = (pcm >> (exp + 3)) & 0x0F
        aval = sign | (exp << 4) | mant
    else:
        aval = sign | (pcm >> 4)
    return aval ^ 0x55


def _build_pcm16_to_alaw_table() -> bytes:
    tbl = bytearray(65536)
    for u16 in range(65536):
        signed = u16 - 65536 if u16 >= 32768 else u16
        tbl[u16] = _encode_single_pcm16_to_alaw(signed)
    return bytes(tbl)


_ALAW_DECODE_INT, _ALAW_DECODE_BYTES = _build_alaw_decode_tables()
_PCM16_U16_TO_ALAW = _build_pcm16_to_alaw_table()


def alaw_to_pcm16(alaw_bytes: bytes | bytearray | memoryview) -> bytes:
    """Decode ITU-T G.711 A-law bytes into little-endian signed 16-bit PCM bytes."""
    if not alaw_bytes:
        return b""
    dec = _ALAW_DECODE_BYTES
    return b"".join(dec[b] for b in bytes(alaw_bytes))


def pcm16_to_alaw(pcm_bytes: bytes | bytearray | memoryview) -> bytes:
    """Encode little-endian signed 16-bit PCM bytes into ITU-T G.711 A-law bytes."""
    n = len(pcm_bytes) & ~1
    if n <= 0:
        return b""
    raw = bytes(pcm_bytes[:n])
    tbl = _PCM16_U16_TO_ALAW
    return bytes(tbl[u16] for (u16,) in struct.iter_unpack("<H", raw))


# --- Strict Live WSS URL & Secret Validation ---


def validate_live_wss_url(
    url: str,
    *,
    allowed_suffixes: tuple[str, ...] = ALLOWED_LIVE_WSS_SUFFIXES,
) -> str:
    """Validate KiwiOT live media WSS URL (strict wss:// + host allowlist; zero URL leak)."""
    raw = str(url or "").strip()
    if not raw:
        raise SmartLockError("实时流地址为空", code="LIVE_URL_FORBIDDEN", status_code=403)
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "wss":
        raise SmartLockError("实时流仅允许使用 WSS 加密通道", code="LIVE_URL_FORBIDDEN", status_code=403)
    if parsed.username is not None or parsed.password is not None:
        raise SmartLockError("实时流地址不允许包含认证凭据", code="LIVE_URL_FORBIDDEN", status_code=403)

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in ("localhost", "localhost.localdomain"):
        raise SmartLockError("不允许的实时流主机地址", code="LIVE_URL_FORBIDDEN", status_code=403)

    is_ip_literal = False
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        is_ip_literal = True
    if is_ip_literal:
        raise SmartLockError("实时流禁止直连 IP 地址", code="LIVE_URL_FORBIDDEN", status_code=403)

    if not any(host == suffix or host.endswith("." + suffix) for suffix in allowed_suffixes):
        raise SmartLockError("不允许的实时流域名", code="LIVE_URL_FORBIDDEN", status_code=403)
    return raw


def parse_secret_bytes(secret_hex: str) -> bytes:
    cleaned = str(secret_hex or "").strip()
    if not _HEX32_RE.fullmatch(cleaned):
        raise SmartLockError("实时流密钥格式无效", code="LIVE_SECRET_INVALID", status_code=422)
    return bytes.fromhex(cleaned)


# --- AES-128-ECB Counter XOR & Live .mjif / Intercom Packet Codec ---


def _aes_ecb_ctr_xor_in_place(
    secret_bytes: bytes,
    buf: bytearray,
    offset: int,
    size: int,
    *,
    w0: int,
    w1: int,
    w2: int,
    w3_base: int,
    stride: int,
) -> None:
    """In-place AES-128-ECB counter XOR matching KiwiOT worker.077f44a3.js."""
    if size <= 0:
        return
    encryptor = Cipher(algorithms.AES(secret_bytes), modes.ECB()).encryptor()
    total_blocks = (size + 15) // 16
    u0 = w0 & 0xFFFFFFFF
    u1 = w1 & 0xFFFFFFFF
    u2 = w2 & 0xFFFFFFFF
    base3 = w3_base & 0xFFFFFFFF
    step = max(1, int(stride))

    for block_idx in range(0, total_blocks, step):
        iv = struct.pack(">IIII", u0, u1, u2, (base3 | (block_idx & 0xFFFF)) & 0xFFFFFFFF)
        keystream = encryptor.update(iv)
        pos = offset + block_idx * 16
        count = min(16, size - block_idx * 16)
        for i in range(count):
            buf[pos + i] ^= keystream[i]


def parse_live_mjif_frame(data: bytes, secret_bytes: bytes) -> dict[str, Any] | None:
    """Parse and decrypt a single KiwiOT live binary .mjif WebSocket message.

    Returns ``{type, is_h264, is_h265, width, height, rate, rotate, crypt, pts, utc, index,
    video_bytes, pcm16_bytes}`` or ``None`` if the binary packet is not a valid .mjif frame.
    """
    if not isinstance(data, (bytes, bytearray)) or len(data) < 40 or len(data) > MAX_INCOMING_FRAME_BYTES:
        return None
    if not isinstance(secret_bytes, (bytes, bytearray)) or len(secret_bytes) != 16:
        raise SmartLockError("实时流 AES 密钥长度无效", code="LIVE_SECRET_INVALID", status_code=422)

    raw = bytes(data)
    total = len(raw)
    pos = 0
    if struct.unpack_from(">H", raw, 0)[0] != _MARKER_SOI:
        found = raw.find(b"\xff\xd8")
        if found < 0 or found + 40 > total:
            return None
        pos = found

    cursor = pos + 2
    header: dict[str, int] | None = None
    app2_end: int | None = None
    sos_data: int | None = None

    while cursor + 4 <= total:
        if raw[cursor] != 0xFF:
            break
        marker = struct.unpack_from(">H", raw, cursor)[0]
        seg_len = struct.unpack_from(">H", raw, cursor + 2)[0]
        if seg_len < 2 or cursor + 2 + seg_len > total:
            break

        if marker == _MARKER_APP2:
            q = cursor + 4
            if q + 32 <= total and seg_len >= 34:
                header = {
                    "version": struct.unpack_from(">H", raw, q)[0],
                    "length": struct.unpack_from(">I", raw, q + 2)[0],
                    "index": struct.unpack_from(">H", raw, q + 6)[0],
                    "height": struct.unpack_from(">H", raw, q + 8)[0],
                    "width": struct.unpack_from(">H", raw, q + 10)[0],
                    "type": raw[q + 12],
                    "rate": raw[q + 13],
                    "rotate": raw[q + 14],
                    "crypt": raw[q + 15],
                    "pts": struct.unpack_from(">I", raw, q + 16)[0],
                    "utc": struct.unpack_from(">I", raw, q + 20)[0],
                    "video_size": struct.unpack_from(">I", raw, q + 24)[0],
                    "audio_size": struct.unpack_from(">I", raw, q + 28)[0],
                    "audio_fmt": raw[q + 32] if (q + 33 <= cursor + 2 + seg_len) else 0,
                }
                app2_end = cursor + 2 + seg_len
        elif marker == _MARKER_SOS:
            if header is not None:
                sos_data = cursor + 2 + seg_len
            break

        cursor += 2 + seg_len

    if header is None:
        return None
    if sos_data is None:
        if header["type"] in (32, 48) and app2_end is not None:
            sos_data = app2_end
        else:
            return None

    frame_type = header["type"]
    is_h264 = frame_type == 32
    is_h265 = frame_type == 48
    crypt = header["crypt"]
    length = header["length"]
    index = header["index"]
    pts = header["pts"]
    utc = header["utc"]

    remaining_after_sos = max(0, total - sos_data)
    video_size = min(header["video_size"], remaining_after_sos)
    audio_offset = sos_data + video_size
    remaining_after_video = max(0, total - audio_offset)
    audio_size = min(header["audio_size"], remaining_after_video)

    sec_bytes = bytes(secret_bytes)
    video_bytes = b""
    if video_size > 0:
        if is_h264 or is_h265:
            vbuf = bytearray(raw[sos_data : sos_data + video_size])
            if crypt > 0:
                v_len_word = (length & 0xFFFFFF) if crypt == 2 else (length & 0xFFFFFFFF)
                _aes_ecb_ctr_xor_in_place(
                    sec_bytes,
                    vbuf,
                    0,
                    video_size,
                    w0=pts,
                    w1=utc,
                    w2=v_len_word,
                    w3_base=(index & 0xFFFF) << 16,
                    stride=16,
                )
            video_bytes = bytes(vbuf)
        elif frame_type in (0, 1):
            # Complete JPEG frame = SOI..SOS headers + decrypted scan data + EOI
            jbuf = bytearray(raw[pos : sos_data + video_size])
            rel_scan = sos_data - pos
            if crypt > 0:
                v_len_word = (length & 0xFFFFFF) if crypt == 2 else (length & 0xFFFFFFFF)
                _aes_ecb_ctr_xor_in_place(
                    sec_bytes,
                    jbuf,
                    rel_scan,
                    video_size,
                    w0=pts,
                    w1=utc,
                    w2=v_len_word,
                    w3_base=(index & 0xFFFF) << 16,
                    stride=16,
                )
            if not jbuf.endswith(b"\xff\xd9"):
                jbuf.extend(b"\xff\xd9")
            video_bytes = bytes(jbuf)

    pcm16_bytes = b""
    if audio_size > 0:
        abuf = bytearray(raw[audio_offset : audio_offset + audio_size])
        if crypt > 0:
            a_len_word = ((1 << 24) | (length & 0xFFFFFF)) if crypt == 2 else (length & 0xFFFFFFFF)
            _aes_ecb_ctr_xor_in_place(
                sec_bytes,
                abuf,
                0,
                audio_size,
                w0=pts,
                w1=utc,
                w2=a_len_word,
                w3_base=(index & 0xFFFF) << 16,
                stride=1,
            )
        pcm16_bytes = alaw_to_pcm16(abuf)

    return {
        "type": frame_type,
        "is_h264": is_h264,
        "is_h265": is_h265,
        "width": header["width"],
        "height": header["height"],
        "rate": header["rate"],
        "rotate": header["rotate"],
        "crypt": crypt,
        "pts": pts,
        "utc": utc,
        "index": index,
        "video_bytes": video_bytes,
        "pcm16_bytes": pcm16_bytes,
    }


def build_intercom_alaw_packet(
    alaw_bytes: bytes,
    secret_bytes: bytes,
    *,
    index: int,
) -> bytes:
    """Pack and encrypt an ITU-T G.711 A-law uplink intercom frame (`0xFFE4` v0 protocol)."""
    if not isinstance(secret_bytes, (bytes, bytearray)) or len(secret_bytes) != 16:
        raise SmartLockError("对讲密钥长度无效", code="LIVE_SECRET_INVALID", status_code=422)
    payload = bytearray(alaw_bytes)
    u = len(payload)
    if u <= 0 or u > 65500:
        raise ValueError("对讲音频分片长度必须在 1..65500 字节之间")

    c = 4
    f = u + c + 8
    idx16 = int(index) & 0xFFFF
    header = struct.pack(">HHBBHBBH", _MARKER_INTERCOM, f - 2, 0, c, idx16, 1, 1, u)
    _aes_ecb_ctr_xor_in_place(
        bytes(secret_bytes),
        payload,
        0,
        u,
        w0=0,
        w1=0,
        w2=f,
        w3_base=idx16 << 16,
        stride=1,
    )
    return header + bytes(payload)


# --- Live Peephole Duplex Session & Single-Active-Session Manager ---


@dataclass
class LivePeepholeSession:
    session_id: str
    device_id: str
    principal_id: str
    wss_url: str = field(repr=False)
    secret_bytes: bytes = field(repr=False)
    rotation: int = 0
    max_duration_s: int = MAX_SESSION_SECONDS
    created_mono: float = field(default_factory=time.monotonic)
    started_mono: float = 0.0
    attached: bool = False
    closed: bool = False
    close_reason: str = ""
    intercom_index: int = 0
    video_frames_sent: int = 0
    audio_frames_sent: int = 0
    intercom_frames_sent: int = 0
    _stop_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _ws_send_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    _pending_timer: asyncio.Task[None] | None = field(default=None, repr=False)
    _ffmpeg_proc: asyncio.subprocess.Process | None = field(default=None, repr=False)
    _ffmpeg_codec: str = field(default="", repr=False)
    _ffmpeg_reader_task: asyncio.Task[None] | None = field(default=None, repr=False)
    _intercom_pcm_buf: bytearray = field(default_factory=bytearray, repr=False)

    def request_stop(self, reason: str = "client_stop") -> None:
        if not self.close_reason:
            self.close_reason = reason
        self._stop_event.set()


class LivePeepholeManager:
    """Manages at most ONE active live peephole video+audio+intercom relay session globally."""

    MAX_SESSION_SECONDS = MAX_SESSION_SECONDS

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._active: LivePeepholeSession | None = None

    def get_session(self, session_id: str) -> LivePeepholeSession | None:
        clean = str(session_id or "").strip().lower()
        if not _SESSION_ID_RE.fullmatch(clean):
            return None
        sess = self._active
        if sess is not None and sess.session_id == clean and not sess.closed:
            return sess
        return None

    def active_summary(self) -> dict[str, Any] | None:
        sess = self._active
        if sess is None or sess.closed:
            return None
        elapsed = time.monotonic() - (sess.started_mono or sess.created_mono)
        return {
            "session_id": sess.session_id,
            "device_id": sess.device_id,
            "attached": sess.attached,
            "rotation": sess.rotation,
            "max_duration_s": sess.max_duration_s,
            "remaining_s": max(0, int(round(sess.max_duration_s - elapsed))),
            "video_frames_sent": sess.video_frames_sent,
            "audio_frames_sent": sess.audio_frames_sent,
            "intercom_frames_sent": sess.intercom_frames_sent,
        }

    async def create_session(
        self,
        *,
        device_id: str,
        principal_id: str,
        wss_url: str,
        secret_hex: str,
        rotation: int = 0,
        max_duration_s: int = MAX_SESSION_SECONDS,
    ) -> LivePeepholeSession:
        validated_url = validate_live_wss_url(wss_url)
        secret_bytes = parse_secret_bytes(secret_hex)
        rot = int(rotation) if int(rotation) in ALLOWED_ROTATIONS else 0
        dur = max(10, min(MAX_SESSION_SECONDS, int(max_duration_s)))

        async with self._lock:
            if self._active is not None and not self._active.closed:
                old = self._active
                old.request_stop("preempted")
                self._cancel_pending_timer(old)
                if not old.attached:
                    old.closed = True
            sess = LivePeepholeSession(
                session_id=secrets.token_hex(16),
                device_id=device_id,
                principal_id=str(principal_id or "").strip(),
                wss_url=validated_url,
                secret_bytes=secret_bytes,
                rotation=rot,
                max_duration_s=dur,
            )
            self._active = sess
            sess._pending_timer = asyncio.create_task(
                self._expire_unattached(sess),
                name=f"lock-live-pending-{sess.session_id[:8]}",
            )
            return sess

    @staticmethod
    def _cancel_pending_timer(sess: LivePeepholeSession) -> None:
        task = sess._pending_timer
        sess._pending_timer = None
        if task is not None and not task.done():
            task.cancel()

    async def _expire_unattached(self, sess: LivePeepholeSession) -> None:
        try:
            await asyncio.sleep(PENDING_ATTACH_TIMEOUT_SECONDS)
            async with self._lock:
                if self._active is sess and not sess.attached and not sess.closed:
                    sess.closed = True
                    sess.request_stop("attach_timeout")
                    self._active = None
        except asyncio.CancelledError:
            raise

    async def stop_session(
        self,
        session_id: str = "",
        *,
        device_id: str = "",
        reason: str = "client_stop",
    ) -> bool:
        async with self._lock:
            sess = self._active
            if sess is None or sess.closed:
                return False
            if session_id and sess.session_id != session_id.strip().lower():
                return False
            if device_id and sess.device_id != device_id:
                return False
            sess.request_stop(reason)
            self._cancel_pending_timer(sess)
            if not sess.attached:
                sess.closed = True
                self._active = None
            return True

    async def close_all(self, reason: str = "service_shutdown") -> None:
        async with self._lock:
            sess = self._active
            if sess is not None:
                sess.request_stop(reason)
                self._cancel_pending_timer(sess)
                if not sess.attached:
                    sess.closed = True
                self._active = None

    @staticmethod
    async def _send_browser_bytes(sess: LivePeepholeSession, browser_ws: Any, payload: bytes) -> None:
        async with sess._ws_send_lock:
            await browser_ws.send_bytes(payload)

    @staticmethod
    async def _send_browser_json(sess: LivePeepholeSession, browser_ws: Any, data: dict[str, Any]) -> None:
        async with sess._ws_send_lock:
            await browser_ws.send_text(json.dumps(data, ensure_ascii=False))

    async def _ensure_ffmpeg_transcoder(
        self,
        sess: LivePeepholeSession,
        browser_ws: Any,
        codec: str,
    ) -> asyncio.subprocess.Process | None:
        if sess._ffmpeg_proc is not None and sess._ffmpeg_proc.returncode is None and sess._ffmpeg_codec == codec:
            return sess._ffmpeg_proc

        await self._teardown_ffmpeg(sess)
        cmd = [
            FFMPEG_BIN,
            "-hide_banner",
            "-loglevel",
            "error",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-f",
            codec,
            "-i",
            "pipe:0",
            "-vcodec",
            "mjpeg",
            "-q:v",
            "5",
            "-f",
            "image2pipe",
            "pipe:1",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            logger.warning("live ffmpeg start failed codec=%s err=%s", codec, type(exc).__name__)
            return None

        sess._ffmpeg_proc = proc
        sess._ffmpeg_codec = codec
        sess._ffmpeg_reader_task = asyncio.create_task(
            self._ffmpeg_stdout_loop(sess, proc, browser_ws),
            name=f"lock-live-ff-{sess.session_id[:8]}",
        )
        return proc

    async def _ffmpeg_stdout_loop(
        self,
        sess: LivePeepholeSession,
        proc: asyncio.subprocess.Process,
        browser_ws: Any,
    ) -> None:
        if proc.stdout is None:
            return
        buf = bytearray()
        try:
            while not sess._stop_event.is_set():
                chunk = await proc.stdout.read(32768)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_INCOMING_FRAME_BYTES:
                    # Keep tail only if runaway corrupt stream occurs
                    del buf[:-65536]
                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi < 0:
                        buf.clear()
                        break
                    if soi > 0:
                        del buf[:soi]
                    eoi = buf.find(b"\xff\xd9", 2)
                    if eoi < 0:
                        break
                    jpeg = bytes(buf[: eoi + 2])
                    del buf[: eoi + 2]
                    await self._send_browser_bytes(sess, browser_ws, bytes([FRAME_VIDEO_DOWN]) + jpeg)
                    sess.video_frames_sent += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("live ffmpeg reader stopped: %s", type(exc).__name__)

    @staticmethod
    async def _teardown_ffmpeg(sess: LivePeepholeSession) -> None:
        reader = sess._ffmpeg_reader_task
        sess._ffmpeg_reader_task = None
        if reader is not None and not reader.done():
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader

        proc = sess._ffmpeg_proc
        sess._ffmpeg_proc = None
        sess._ffmpeg_codec = ""
        if proc is not None:
            if proc.stdin is not None:
                with contextlib.suppress(OSError, BrokenPipeError, ConnectionResetError):
                    proc.stdin.close()
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError, OSError):
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.5)
                except (asyncio.TimeoutError, OSError):
                    with contextlib.suppress(ProcessLookupError, OSError):
                        proc.kill()
                    with contextlib.suppress(asyncio.TimeoutError, OSError):
                        await asyncio.wait_for(proc.wait(), timeout=1.5)

    async def attach_browser_ws(
        self,
        session_id: str,
        websocket: Any,
        *,
        expected_device_id: str = "",
        expected_principal_id: str = "",
        ssl_context: Any = True,
    ) -> None:
        """Accept browser WebSocket and run full duplex relay to KiwiOT live WSS."""
        async with self._lock:
            sess = self.get_session(session_id)
            if (
                sess is None
                or sess.attached
                or (expected_device_id and sess.device_id != expected_device_id)
                or (expected_principal_id and sess.principal_id != expected_principal_id)
            ):
                await websocket.close(code=1008)
                return
            sess.attached = True
            sess.started_mono = time.monotonic()
            self._cancel_pending_timer(sess)

        await websocket.accept()
        upstream_client: aiohttp.ClientSession | None = None
        upstream_ws: aiohttp.ClientWebSocketResponse | None = None
        close_reason = "completed"

        try:
            connector = aiohttp.TCPConnector(ssl=ssl_context)
            upstream_client = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10),
            )
            try:
                upstream_ws = await upstream_client.ws_connect(
                    sess.wss_url,
                    heartbeat=15.0,
                    autoping=True,
                    max_msg_size=MAX_INCOMING_FRAME_BYTES,
                )
            except Exception as exc:
                close_reason = "upstream_connect_failed"
                logger.warning("live upstream wss connect failed err=%s", type(exc).__name__)
                sess.request_stop(close_reason)
                return

            await self._send_browser_json(
                sess,
                websocket,
                {
                    "type": "init",
                    "session_id": sess.session_id,
                    "rotation": sess.rotation,
                    "max_duration_s": sess.max_duration_s,
                    "sample_rate": AUDIO_SAMPLE_RATE,
                    "supports_intercom": True,
                },
            )

            async def _upstream_rx() -> str:
                assert upstream_ws is not None
                async for msg in upstream_ws:
                    if sess._stop_event.is_set():
                        return sess.close_reason or "client_stop"
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        parsed = parse_live_mjif_frame(msg.data, sess.secret_bytes)
                        if parsed is None:
                            continue
                        vbytes = parsed["video_bytes"]
                        if vbytes:
                            if parsed["is_h264"] or parsed["is_h265"]:
                                codec = "h264" if parsed["is_h264"] else "hevc"
                                proc = await self._ensure_ffmpeg_transcoder(sess, websocket, codec)
                                if proc is not None and proc.stdin is not None and proc.returncode is None:
                                    with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
                                        proc.stdin.write(vbytes)
                                        await proc.stdin.drain()
                            else:
                                await self._send_browser_bytes(
                                    sess,
                                    websocket,
                                    bytes([FRAME_VIDEO_DOWN]) + vbytes,
                                )
                                sess.video_frames_sent += 1
                        pcm16 = parsed["pcm16_bytes"]
                        if pcm16:
                            await self._send_browser_bytes(
                                sess,
                                websocket,
                                bytes([FRAME_AUDIO_DOWN]) + pcm16,
                            )
                            sess.audio_frames_sent += 1
                    elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                        return "upstream_closed"
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        return "upstream_error"
                return "upstream_closed"

            async def _browser_rx() -> str:
                assert upstream_ws is not None
                while not sess._stop_event.is_set():
                    message = await websocket.receive()
                    mtype = message.get("type")
                    if mtype == "websocket.disconnect":
                        return "client_disconnect"
                    raw_bytes = message.get("bytes")
                    if raw_bytes:
                        if raw_bytes[0] == FRAME_AUDIO_UP and len(raw_bytes) > 1:
                            sess._intercom_pcm_buf.extend(raw_bytes[1:])
                            if len(sess._intercom_pcm_buf) > MAX_INTERCOM_BUFFER_BYTES:
                                del sess._intercom_pcm_buf[:-MAX_INTERCOM_BUFFER_BYTES]
                            while len(sess._intercom_pcm_buf) >= INTERCOM_CHUNK_PCM_BYTES:
                                chunk = bytes(sess._intercom_pcm_buf[:INTERCOM_CHUNK_PCM_BYTES])
                                del sess._intercom_pcm_buf[:INTERCOM_CHUNK_PCM_BYTES]
                                alaw = pcm16_to_alaw(chunk)
                                sess.intercom_index += 1
                                pkt = build_intercom_alaw_packet(
                                    alaw,
                                    sess.secret_bytes,
                                    index=sess.intercom_index,
                                )
                                await upstream_ws.send_bytes(pkt)
                                sess.intercom_frames_sent += 1
                        continue
                    raw_text = message.get("text")
                    if raw_text:
                        with contextlib.suppress(ValueError, TypeError):
                            obj = json.loads(raw_text)
                            if isinstance(obj, dict) and obj.get("type") == "stop":
                                return "client_stop"
                return sess.close_reason or "client_stop"

            async def _stats_and_timeout() -> str:
                last_frames = 0
                last_ts = time.monotonic()
                while not sess._stop_event.is_set():
                    elapsed = time.monotonic() - sess.started_mono
                    remaining = max(0.0, sess.max_duration_s - elapsed)
                    if remaining <= 0.0:
                        return "max_duration_timeout"
                    wait_step = min(2.0, remaining)
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(sess._stop_event.wait(), timeout=wait_step)
                        return sess.close_reason or "client_stop"
                    now = time.monotonic()
                    dt = max(0.1, now - last_ts)
                    df = sess.video_frames_sent - last_frames
                    fps = round(df / dt, 1)
                    last_frames = sess.video_frames_sent
                    last_ts = now
                    rem_after = max(0, int(round(sess.max_duration_s - (now - sess.started_mono))))
                    with contextlib.suppress(Exception):
                        await self._send_browser_json(
                            sess,
                            websocket,
                            {
                                "type": "stats",
                                "fps": fps,
                                "remaining_s": rem_after,
                                "video_frames": sess.video_frames_sent,
                                "audio_frames": sess.audio_frames_sent,
                                "intercom_frames": sess.intercom_frames_sent,
                            },
                        )
                    if rem_after <= 0:
                        return "max_duration_timeout"
                return sess.close_reason or "client_stop"

            async def _stop_signal() -> str:
                await sess._stop_event.wait()
                return sess.close_reason or "client_stop"

            tasks = [
                asyncio.create_task(_upstream_rx(), name=f"lock-live-up-{sess.session_id[:8]}"),
                asyncio.create_task(_browser_rx(), name=f"lock-live-br-{sess.session_id[:8]}"),
                asyncio.create_task(_stats_and_timeout(), name=f"lock-live-st-{sess.session_id[:8]}"),
                asyncio.create_task(_stop_signal(), name=f"lock-live-sp-{sess.session_id[:8]}"),
            ]
            try:
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    if not task.cancelled():
                        exc = task.exception()
                        if exc is None:
                            close_reason = str(task.result() or "completed")
                        else:
                            close_reason = "relay_error"
                            logger.debug("live relay task ended with %s", type(exc).__name__)
                        break
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            sess.request_stop(close_reason)
            sess.closed = True
            await self._teardown_ffmpeg(sess)
            if upstream_ws is not None and not upstream_ws.closed:
                with contextlib.suppress(Exception):
                    await upstream_ws.close()
            if upstream_client is not None and not upstream_client.closed:
                with contextlib.suppress(Exception):
                    await upstream_client.close()
            with contextlib.suppress(Exception):
                await self._send_browser_json(
                    sess,
                    websocket,
                    {"type": "closed", "reason": sess.close_reason or close_reason},
                )
            with contextlib.suppress(Exception):
                await websocket.close(code=1000)
            async with self._lock:
                if self._active is sess:
                    self._active = None
