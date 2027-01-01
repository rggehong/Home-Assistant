"""Clean-room KiwiOT .mjif keyframe decryptor and FFmpeg JPEG normalizer (LOCK-P4)."""
from __future__ import annotations

import asyncio
import contextlib
import re
import struct
from typing import Any, Final

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.logging import get_logger
from app.smart_lock.models import SmartLockError

logger = get_logger("smart_lock.mjif")

FFMPEG_BIN: Final[str] = "/usr/bin/ffmpeg"
MAX_MEDIA_BYTES: Final[int] = 15 * 1024 * 1024
THUMBNAIL_MAX_WIDTH: Final[int] = 360
ALLOWED_ROTATIONS: Final[frozenset[int]] = frozenset({0, 90, 180, 270})

_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")

_MARKER_SOI: Final[int] = 0xFFD8
_MARKER_EOI: Final[int] = 0xFFD9
_MARKER_APP2: Final[int] = 0xFFE2
_MARKER_SOS: Final[int] = 0xFFDA

_SOF_MARKERS: Final[frozenset[int]] = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)
_STANDALONE_MARKERS: Final[frozenset[int]] = frozenset({0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9})

_FFMPEG_SEMAPHORE = asyncio.Semaphore(1)


class MjifDecodeError(SmartLockError):
    """Raised when a .mjif container, decryption secret, or JPEG payload is invalid."""

    def __init__(self, message: str, *, code: str = "MJIF_DECODE_ERROR", status_code: int = 422) -> None:
        super().__init__(message, code=code, status_code=status_code)


def _u16_be(buf: bytes, offset: int) -> int:
    return struct.unpack_from(">H", buf, offset)[0]


def _u32_be(buf: bytes, offset: int) -> int:
    return struct.unpack_from(">I", buf, offset)[0]


def _validate_secret(secret: str) -> bytes:
    cleaned = str(secret or "").strip()
    if not _HEX32_RE.fullmatch(cleaned):
        raise MjifDecodeError("MJIF 密钥格式无效（需 32 位十六进制字符）", code="MJIF_INVALID_SECRET")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise MjifDecodeError("MJIF 密钥解析失败", code="MJIF_INVALID_SECRET") from exc


def _decrypt_scan_in_place(
    encryptor: Any,
    frame_buf: bytearray,
    scan_offset: int,
    scan_size: int,
    *,
    pts: int,
    utc: int,
    packet_length: int,
    frame_index: int,
) -> None:
    """XOR every 16th 16-byte AES block of JPEG scan data with AES-128-ECB(pts, utc, len, idx|blk)."""
    total_blocks = (scan_size + 15) // 16
    pts_u32 = pts & 0xFFFFFFFF
    utc_u32 = utc & 0xFFFFFFFF
    len_u32 = packet_length & 0xFFFFFFFF
    idx_hi = (frame_index & 0xFFFF) << 16

    for block_idx in range(0, total_blocks, 16):
        iv_block = struct.pack(">IIII", pts_u32, utc_u32, len_u32, (idx_hi | (block_idx & 0xFFFF)) & 0xFFFFFFFF)
        keystream = encryptor.update(iv_block)
        start = scan_offset + block_idx * 16
        count = min(16, scan_size - block_idx * 16)
        for i in range(count):
            frame_buf[start + i] ^= keystream[i]


def decode_mjif_keyframes(data: bytes, secret: str, *, max_frames: int = 8) -> list[bytes]:
    """Parse a KiwiOT .mjif container and decrypt JPEG I-frame keyframes (clean-room).

    Fixes the upstream slice bug by slicing each packet from ``data[pos : sos_data + sos_size]``
    with relative scan offset ``sos_data - pos``.
    """
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise MjifDecodeError("MJIF 数据为空", code="MJIF_EMPTY_DATA")
    if len(data) > MAX_MEDIA_BYTES:
        raise MjifDecodeError("MJIF 数据超过大小限制", code="MJIF_TOO_LARGE", status_code=413)

    key_bytes = _validate_secret(secret)
    encryptor = Cipher(algorithms.AES(key_bytes), modes.ECB()).encryptor()

    raw = bytes(data)
    total = len(raw)
    frames: list[bytes] = []
    limit = max(1, int(max_frames))

    pos = 0
    while pos + 16 < total and len(frames) < limit:
        if _u16_be(raw, pos) != _MARKER_SOI:
            next_soi = raw.find(b"\xff\xd8", pos + 1)
            if next_soi < 0:
                break
            pos = next_soi
            continue

        cursor = pos + 2
        header: dict[str, int] | None = None
        sos_data: int | None = None
        sos_size = 0

        while cursor + 4 <= total:
            if raw[cursor] != 0xFF:
                break
            marker = _u16_be(raw, cursor)
            seg_len = _u16_be(raw, cursor + 2)
            if seg_len < 2 or cursor + 2 + seg_len > total:
                break

            if marker == _MARKER_APP2:
                payload_start = cursor + 4
                if payload_start + 32 <= total and seg_len >= 34:
                    header = {
                        "length": _u32_be(raw, payload_start + 2),
                        "index": _u16_be(raw, payload_start + 6),
                        "type": raw[payload_start + 12],
                        "crypt": raw[payload_start + 15],
                        "pts": _u32_be(raw, payload_start + 16),
                        "utc": _u32_be(raw, payload_start + 20),
                        "video_size": _u32_be(raw, payload_start + 24),
                        "audio_size": _u32_be(raw, payload_start + 28),
                    }
            elif marker == _MARKER_SOS:
                if header is None:
                    break
                sos_data = cursor + 2 + seg_len
                remaining = total - sos_data
                if remaining <= 0:
                    sos_data = None
                    break
                video_size = header["video_size"]
                sos_size = video_size if 0 < video_size <= remaining else remaining
                break

            cursor += 2 + seg_len

        if header is None or sos_data is None or sos_size <= 0:
            next_soi = raw.find(b"\xff\xd8", pos + 2)
            if next_soi < 0:
                break
            pos = next_soi
            continue

        frame_end = sos_data + sos_size
        # CRITICAL FIX: slice from current packet SOI (`pos`), NOT offset 0.
        packet_buf = bytearray(raw[pos:frame_end])
        rel_scan_offset = sos_data - pos

        if header["crypt"] > 0:
            _decrypt_scan_in_place(
                encryptor,
                packet_buf,
                rel_scan_offset,
                sos_size,
                pts=header["pts"],
                utc=header["utc"],
                packet_length=header["length"],
                frame_index=header["index"],
            )

        if header["type"] == 1:
            if not packet_buf.endswith(b"\xff\xd9"):
                packet_buf.extend(b"\xff\xd9")
            frames.append(bytes(packet_buf))

        packet_span = frame_end - pos
        declared_len = header["length"]
        step = declared_len if declared_len >= packet_span else packet_span
        pos += max(step, 2)

    if not frames:
        raise MjifDecodeError("MJIF 容器中未找到可解码的 I 帧关键帧", code="MJIF_NO_KEYFRAME")
    return frames


def extract_first_keyframe(data: bytes, secret: str) -> bytes:
    """Extract and decrypt the first JPEG I-frame from a .mjif container."""
    return decode_mjif_keyframes(data, secret, max_frames=1)[0]


def parse_jpeg_dimensions(jpeg_bytes: bytes) -> tuple[int | None, int | None]:
    """Parse JPEG (width, height) from SOF0/SOF2/SOF* headers in pure Python."""
    if not jpeg_bytes or len(jpeg_bytes) < 4 or jpeg_bytes[:2] != b"\xff\xd8":
        return None, None

    total = len(jpeg_bytes)
    pos = 2
    while pos + 2 <= total:
        # Advance to next 0xFF marker prefix
        if jpeg_bytes[pos] != 0xFF:
            pos += 1
            continue
        while pos < total and jpeg_bytes[pos] == 0xFF:
            pos += 1
        if pos >= total:
            break

        marker = jpeg_bytes[pos]
        pos += 1

        if marker == 0x00:
            continue
        if marker in _STANDALONE_MARKERS:
            if marker == 0xD9:
                break
            continue
        if marker == 0xDA:  # SOS: image scan payload begins
            break
        if pos + 2 > total:
            break

        seg_len = _u16_be(jpeg_bytes, pos)
        if seg_len < 2 or pos + seg_len > total:
            break

        if marker in _SOF_MARKERS and seg_len >= 7:
            # Segment layout after 2-byte length: precision (1B), height (2B), width (2B)
            height = _u16_be(jpeg_bytes, pos + 3)
            width = _u16_be(jpeg_bytes, pos + 5)
            if width > 0 and height > 0:
                return width, height
            return None, None

        pos += seg_len

    return None, None


def _rotation_filter(rotation: int) -> list[str]:
    if rotation == 90:
        return ["-vf", "transpose=1"]
    if rotation == 180:
        return ["-vf", "transpose=1,transpose=1"]
    if rotation == 270:
        return ["-vf", "transpose=2"]
    return []


async def _terminate_and_reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()
    with contextlib.suppress(ProcessLookupError, OSError, asyncio.TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=2.0)


async def normalize_jpeg_with_ffmpeg(
    raw_jpeg: bytes,
    rotation: int = 0,
    timeout_s: float = 8.0,
) -> tuple[bytes, int | None, int | None]:
    """Normalize (and optionally rotate) JPEG bytes using bounded `/usr/bin/ffmpeg`.

    Returns ``(jpeg_bytes, width, height)``. When ``rotation == 0`` and ``raw_jpeg`` is
    already a complete SOI..EOI JPEG, falls back safely to the validated raw bytes if
    FFmpeg is unavailable or fails.
    """
    if rotation not in ALLOWED_ROTATIONS:
        raise ValueError("rotation 必须为 0、90、180 或 270")
    if not isinstance(raw_jpeg, (bytes, bytearray)) or len(raw_jpeg) < 4:
        raise MjifDecodeError("图像数据为空或长度不足", code="INVALID_JPEG")
    if len(raw_jpeg) > MAX_MEDIA_BYTES:
        raise MjifDecodeError("图像文件超过 15MB 限制", code="MEDIA_TOO_LARGE", status_code=413)

    payload = bytes(raw_jpeg)
    if not payload.startswith(b"\xff\xd8"):
        raise MjifDecodeError("无效的 JPEG 文件头", code="INVALID_JPEG")

    can_fallback = rotation == 0 and payload.endswith(b"\xff\xd9")
    cmd = [
        FFMPEG_BIN,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-i",
        "pipe:0",
        *_rotation_filter(rotation),
        "-frames:v",
        "1",
        "-vcodec",
        "mjpeg",
        "-q:v",
        "4",
        "-f",
        "image2pipe",
        "pipe:1",
    ]

    async with _FFMPEG_SEMAPHORE:
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _stderr = await asyncio.wait_for(proc.communicate(input=payload), timeout=max(1.0, float(timeout_s)))
            if proc.returncode == 0 and stdout and stdout.startswith(b"\xff\xd8"):
                out_bytes = stdout if stdout.endswith(b"\xff\xd9") else (stdout + b"\xff\xd9")
                w, h = parse_jpeg_dimensions(out_bytes)
                return out_bytes, w, h
            logger.warning("ffmpeg jpeg normalize non-zero exit=%s rotation=%s", proc.returncode, rotation)
        except (FileNotFoundError, OSError, asyncio.TimeoutError) as exc:
            logger.warning("ffmpeg jpeg normalize failed err=%s rotation=%s", type(exc).__name__, rotation)
            if proc is not None:
                await _terminate_and_reap(proc)
        except asyncio.CancelledError:
            if proc is not None:
                await _terminate_and_reap(proc)
            raise
        finally:
            if proc is not None and proc.returncode is None:
                await _terminate_and_reap(proc)

    if can_fallback:
        w, h = parse_jpeg_dimensions(payload)
        return payload, w, h
    raise MjifDecodeError("图像转码或旋转处理失败", code="JPEG_NORMALIZE_FAILED", status_code=502)


async def generate_thumbnail_with_ffmpeg(
    jpeg_bytes: bytes,
    max_width: int = THUMBNAIL_MAX_WIDTH,
    timeout_s: float = 6.0,
) -> bytes:
    """Generate a compact JPEG thumbnail scaled to ``<= max_width`` px using `/usr/bin/ffmpeg`.

    Falls back to validated input JPEG bytes if FFmpeg is unavailable or fails so
    thumbnail generation never blocks visitor photo ingestion.
    """
    if not isinstance(jpeg_bytes, (bytes, bytearray)) or len(jpeg_bytes) < 4:
        raise MjifDecodeError("缩略图输入数据为空", code="INVALID_JPEG")
    payload = bytes(jpeg_bytes)
    if not payload.startswith(b"\xff\xd8"):
        raise MjifDecodeError("无效的 JPEG 文件头", code="INVALID_JPEG")

    safe_width = max(64, min(1280, int(max_width)))
    cmd = [
        FFMPEG_BIN,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-i",
        "pipe:0",
        "-vf",
        f"scale='min({safe_width},iw)':-2",
        "-frames:v",
        "1",
        "-vcodec",
        "mjpeg",
        "-q:v",
        "6",
        "-f",
        "image2pipe",
        "pipe:1",
    ]

    async with _FFMPEG_SEMAPHORE:
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _stderr = await asyncio.wait_for(
                proc.communicate(input=payload),
                timeout=max(1.0, float(timeout_s)),
            )
            if proc.returncode == 0 and stdout and stdout.startswith(b"\xff\xd8"):
                return stdout if stdout.endswith(b"\xff\xd9") else (stdout + b"\xff\xd9")
            logger.debug("ffmpeg thumbnail non-zero exit=%s; using full jpeg fallback", proc.returncode)
        except (FileNotFoundError, OSError, asyncio.TimeoutError) as exc:
            logger.debug("ffmpeg thumbnail skipped err=%s; using full jpeg fallback", type(exc).__name__)
            if proc is not None:
                await _terminate_and_reap(proc)
        except asyncio.CancelledError:
            if proc is not None:
                await _terminate_and_reap(proc)
            raise
        finally:
            if proc is not None and proc.returncode is None:
                await _terminate_and_reap(proc)

    return payload if payload.endswith(b"\xff\xd9") else (payload + b"\xff\xd9")
