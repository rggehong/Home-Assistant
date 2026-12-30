"""On-demand FFmpeg H.265/HEVC -> H.264+AAC HLS playback session manager for Ezviz recordings.

Security, single-upstream & lifecycle guarantees:
  - STRICT SINGLE UPSTREAM CONNECTION per playback session: NO separate ffprobe pre-pull!
    Input stream metadata (including 512x288@<=6fps Ezviz error slates) is parsed directly
    from FFmpeg's own stderr on the single active upstream pull.
  - Upstream Ezviz signed URLs and tokens are NEVER logged or returned to browsers.
  - Strict filename/session_id allowlist prevents path traversal.
  - Serialized start lock + same-window session reuse prevents rapid clicks from
    burning Ezviz Open Platform's 3-stream free-tier concurrency limit (9048).
  - MAX_CONCURRENT = 1 ensures this server holds at most 1 Ezviz Cloud playback slot.
  - Idle timeout (60s without playlist/segment reads) and max lifetime (30 min)
    automatically kill FFmpeg and remove temporary segment directories.
"""
from __future__ import annotations

import asyncio
import contextlib
import re
import secrets
import shutil
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.ezviz_cloud import EzvizCloudError

logger = get_logger("smarthome.ezviz_playback")

_SESSION_ID_RE = re.compile(r"^[0-9a-f]{16,32}$")
_SAFE_FILE_RE = re.compile(r"^(?:index\.m3u8|seg_\d{5}\.ts)$")
_VIDEO_STREAM_RE = re.compile(r"Stream #0:\d+.*Video:.*?(\d{2,5})x(\d{2,5}).*?([\d.]+)\s*fps")
_AUDIO_STREAM_RE = re.compile(r"Stream #0:\d+.*Audio:")
_CST = timezone(timedelta(hours=8))


def _iso_cst() -> str:
    return datetime.now(_CST).strftime("%Y-%m-%d %H:%M:%S")


def _detect_slate_from_stderr(stderr_lines: list[str]) -> dict[str, Any] | None:
    """Parse FFmpeg's own input header lines from the SINGLE upstream connection.
    Returns slate metadata if input is Ezviz's 512x288@<=6fps video-only error slate."""
    has_audio = any(_AUDIO_STREAM_RE.search(ln) for ln in stderr_lines)
    if has_audio:
        return None
    for ln in stderr_lines:
        if "-> #0:" in ln:
            continue
        m = _VIDEO_STREAM_RE.search(ln)
        if m:
            w, h, fps = int(m.group(1)), int(m.group(2)), float(m.group(3))
            if 0 < w <= 512 and 0 < h <= 288 and 0 < fps <= 6.0:
                return {"is_slate": True, "width": w, "height": h, "fps": fps}
    return None


@dataclass
class PlaybackSession:
    session_id: str
    camera_id: str
    source: str
    start_time: str
    stop_time: str
    work_dir: Path
    process: asyncio.subprocess.Process | None = None
    stderr_task: asyncio.Task[None] | None = None
    started_at_str: str = field(default_factory=_iso_cst)
    created_at: float = field(default_factory=time.monotonic)
    last_access: float = field(default_factory=time.monotonic)
    transport: str = "cloud_hls"
    exit_reason: str = ""


class PlaybackSessionManager:
    MAX_CONCURRENT = 1
    IDLE_TIMEOUT_SEC = 60.0
    MAX_LIFETIME_SEC = 1800.0
    STARTUP_WAIT_SEC = 14.0

    def __init__(self, temp_root: Path | None = None) -> None:
        self.temp_root = temp_root or (Path(tempfile.gettempdir()) / "smarthome_ezviz_playback")
        self._sessions: dict[str, PlaybackSession] = {}
        self._history: deque[dict[str, Any]] = deque(maxlen=20)
        self._lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()
        self._reaper_task: asyncio.Task[None] | None = None

    def _ensure_reaper(self) -> None:
        if self._reaper_task is None or self._reaper_task.done():
            try:
                self._reaper_task = asyncio.create_task(self._reaper_loop())
            except RuntimeError:
                logger.debug('reaper loop deferred: no running event loop')

    async def _reaper_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(15.0)
                await self.reap_expired()
                if not self._sessions:
                    return
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("playback reaper error: %s", type(exc).__name__)

    async def reap_expired(self) -> int:
        now = time.monotonic()
        expired: list[tuple[str, str]] = []
        async with self._lock:
            for sid, sess in list(self._sessions.items()):
                idle = now - sess.last_access
                age = now - sess.created_at
                if idle >= self.IDLE_TIMEOUT_SEC:
                    expired.append((sid, "idle_timeout"))
                elif age >= self.MAX_LIFETIME_SEC:
                    expired.append((sid, "max_lifetime"))
        for sid, reason in expired:
            await self.stop_session(sid, reason=reason)
        return len(expired)

    async def stop_camera_sessions(self, camera_id: str, *, reason: str = "replaced") -> None:
        async with self._lock:
            sids = [sid for sid, s in self._sessions.items() if s.camera_id == camera_id]
        for sid in sids:
            await self.stop_session(sid, reason=reason)

    async def stop_session(self, session_id: str, *, reason: str = "client_stop") -> bool:
        async with self._lock:
            sess = self._sessions.pop(session_id, None)
        if not sess:
            return False
        sess.exit_reason = reason
        await self._cleanup_session(sess)
        self._record_history(sess, status="closed", reason=reason)
        return True

    def _record_history(self, sess: PlaybackSession, *, status: str, reason: str) -> None:
        now = time.monotonic()
        self._history.appendleft({
            "session_id": sess.session_id[:8],
            "camera_id": sess.camera_id,
            "mode": "playback",
            "stream_source": "cloud_hls_transcode",
            "source": sess.source,
            "status": status,
            "started_at": sess.started_at_str,
            "duration_sec": max(0, int(now - sess.created_at)),
            "ffmpeg_alive": False,
            "exit_reason": reason,
        })

    async def _cleanup_session(self, sess: PlaybackSession) -> None:
        if sess.stderr_task and not sess.stderr_task.done():
            sess.stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sess.stderr_task
        proc = sess.process
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except (asyncio.TimeoutError, Exception):
                with contextlib.suppress(ProcessLookupError, OSError):
                    proc.kill()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), timeout=1.5)
        shutil.rmtree(sess.work_dir, ignore_errors=True)

    async def shutdown(self) -> None:
        if self._reaper_task and not self._reaper_task.done():
            self._reaper_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper_task
        self._reaper_task = None
        async with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for sess in sessions:
            await self._cleanup_session(sess)
        shutil.rmtree(self.temp_root, ignore_errors=True)

    async def _find_reusable_session(
        self,
        camera_id: str,
        source: str,
        start_time: str,
        stop_time: str,
    ) -> dict[str, Any] | None:
        async with self._lock:
            for sess in self._sessions.values():
                if (
                    sess.camera_id == camera_id
                    and sess.source == source
                    and sess.start_time == start_time
                    and sess.stop_time == stop_time
                    and (sess.work_dir / "index.m3u8").exists()
                ):
                    sess.last_access = time.monotonic()
                    return {
                        "ok": True,
                        "reused": True,
                        "session_id": sess.session_id,
                        "camera_id": camera_id,
                        "source": source,
                        "start_time": start_time,
                        "stop_time": stop_time,
                        "codec": "h264+aac",
                        "mode": "compat_hls",
                        "transport": sess.transport,
                        "hls_url": f"/api/ezviz/playback/sessions/{sess.session_id}/index.m3u8",
                    }
        return None

    async def _evict_for_new_session(self, camera_id: str) -> None:
        await self.stop_camera_sessions(camera_id, reason="switched_segment")
        async with self._lock:
            evict_ids: list[str] = []
            while len(self._sessions) - len(evict_ids) >= self.MAX_CONCURRENT:
                remaining = {k: v for k, v in self._sessions.items() if k not in evict_ids}
                if not remaining:
                    break
                evict_ids.append(min(remaining, key=lambda k: remaining[k].last_access))
        for sid in evict_ids:
            await self.stop_session(sid, reason="evicted_concurrency_cap")

    @staticmethod
    def _build_ffmpeg_command(
        source_url: str,
        playlist: Path,
        seg_pattern: str,
        *,
        is_rtsp: bool,
    ) -> list[str]:
        input_flags = (
            ["-rtsp_transport", "tcp"]
            if is_rtsp
            else [
                "-rw_timeout", "15000000",
                "-reconnect", "1",
                "-reconnect_streamed", "1",
                "-reconnect_delay_max", "3",
            ]
        )
        return [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "info",
            *input_flags,
            "-i", source_url,
            "-map", "0:v:0",
            "-map", "0:a:0?",
            "-vf", "scale='min(1280,iw)':-2",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-tune", "zerolatency",
            "-profile:v", "main",
            "-level", "3.1",
            "-pix_fmt", "yuv420p",
            "-g", "50",
            "-sc_threshold", "0",
            "-crf", "24",
            "-maxrate", "1500k",
            "-bufsize", "3000k",
            "-c:a", "aac",
            "-ar", "16000",
            "-ac", "1",
            "-b:a", "48k",
            "-f", "hls",
            "-hls_time", "2",
            "-hls_list_size", "0",
            "-hls_flags", "independent_segments+temp_file",
            "-hls_segment_filename", seg_pattern,
            str(playlist),
        ]

    @staticmethod
    def _spawn_stderr_drain(
        proc: asyncio.subprocess.Process,
        header_lines: list[str],
        header_done: asyncio.Event,
    ) -> asyncio.Task[None]:
        async def _drain_stderr() -> None:
            if proc.stderr is None:
                header_done.set()
                return
            try:
                while True:
                    raw = await proc.stderr.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not header_done.is_set():
                        if "Stream #0:" in line or "Output #0" in line:
                            header_lines.append(line)
                        if "Output #0" in line or "Stream mapping:" in line:
                            header_done.set()
            except Exception as exc:
                logger.debug("playback stderr drain stopped: %s", type(exc).__name__)
            finally:
                header_done.set()

        return asyncio.create_task(_drain_stderr())

    async def _wait_for_ready_or_slate(
        self,
        proc: asyncio.subprocess.Process,
        playlist: Path,
        *,
        is_rtsp: bool,
        header_lines: list[str],
        header_done: asyncio.Event,
    ) -> tuple[bool, dict[str, Any] | None]:
        startup_budget = 8.0 if is_rtsp else self.STARTUP_WAIT_SEC
        deadline = time.monotonic() + startup_budget
        while time.monotonic() < deadline:
            if not is_rtsp and header_done.is_set() and header_lines:
                slate_info = _detect_slate_from_stderr(header_lines)
                if slate_info:
                    return False, slate_info
            if playlist.exists():
                try:
                    content = playlist.read_text(encoding="utf-8", errors="ignore")
                    if "seg_" in content and ".ts" in content:
                        slate_info = _detect_slate_from_stderr(header_lines) if (not is_rtsp and header_lines) else None
                        return (not bool(slate_info)), slate_info
                except OSError as exc:
                    logger.debug("playlist read retry: %s", type(exc).__name__)
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.2)
        return False, None

    async def start_session(
        self,
        camera_id: str,
        source_url: str,
        *,
        start_time: str,
        stop_time: str,
        source: str = "local",
        transport: str | None = None,
    ) -> dict[str, Any]:
        """Start (or reuse) a SINGLE-CONNECTION on-demand H.264+AAC HLS transcoding session."""
        async with self._start_lock:
            reused = await self._find_reusable_session(camera_id, source, start_time, stop_time)
            if reused is not None:
                return reused

            await self._evict_for_new_session(camera_id)

            sid = secrets.token_hex(12)
            self.temp_root.mkdir(parents=True, exist_ok=True)
            work_dir = self.temp_root / sid
            work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            playlist = work_dir / "index.m3u8"
            seg_pattern = str(work_dir / "seg_%05d.ts")

            is_rtsp = source_url.lower().startswith("rtsp://")
            resolved_transport = transport or ("local_rtsp" if is_rtsp else "cloud_hls")
            cmd = self._build_ffmpeg_command(source_url, playlist, seg_pattern, is_rtsp=is_rtsp)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            header_lines: list[str] = []
            header_done = asyncio.Event()
            stderr_task = self._spawn_stderr_drain(proc, header_lines, header_done)
            sess = PlaybackSession(
                session_id=sid,
                camera_id=camera_id,
                source=source,
                start_time=start_time,
                stop_time=stop_time,
                work_dir=work_dir,
                process=proc,
                stderr_task=stderr_task,
                transport=resolved_transport,
            )
            async with self._lock:
                self._sessions[sid] = sess
            self._ensure_reaper()

            ready, slate_info = await self._wait_for_ready_or_slate(
                proc, playlist, is_rtsp=is_rtsp, header_lines=header_lines, header_done=header_done
            )
            if slate_info:
                await self.stop_session(sid, reason="cloud_concurrency_9048_slate")
                logger.warning(
                    "Ezviz playback rejected error-slate on single upstream stream: camera=%s %sx%s@%sfps",
                    camera_id, slate_info.get("width"), slate_info.get("height"), slate_info.get("fps"),
                )
                raise EzvizCloudError(
                    "萤石云端并发观看通道已满（9048），请先关闭其他端回放或等待约 30 秒后重试",
                    code="CLOUD_CONCURRENCY_9048",
                    status_code=429,
                )

            if not ready:
                await self.stop_session(sid, reason="startup_timeout_or_empty")
                raise EzvizCloudError("当前时间段暂无可播放录像或转码初始化超时", code="PLAYBACK_INIT_FAILED", status_code=502)

            logger.info("playback session started (single upstream): sid=%s camera=%s source=%s transport=%s", sid[:8], camera_id, source, resolved_transport)
            return {
                "ok": True,
                "reused": False,
                "session_id": sid,
                "camera_id": camera_id,
                "source": source,
                "start_time": start_time,
                "stop_time": stop_time,
                "codec": "h264+aac",
                "mode": "compat_hls",
                "transport": resolved_transport,
                "hls_url": f"/api/ezviz/playback/sessions/{sid}/index.m3u8",
            }

    def get_file(self, session_id: str, filename: str) -> tuple[Path, str] | None:
        if not _SESSION_ID_RE.match(session_id) or not _SAFE_FILE_RE.match(filename):
            return None
        sess = self._sessions.get(session_id)
        if not sess:
            return None
        sess.last_access = time.monotonic()
        target = sess.work_dir / filename
        if not target.exists() or not target.is_file():
            return None
        media_type = "application/vnd.apple.mpegurl" if filename.endswith(".m3u8") else "video/mp2t"
        return target, media_type

    def session_owner(self, session_id: str) -> str | None:
        if not _SESSION_ID_RE.match(session_id or ""):
            return None
        sess = self._sessions.get(session_id)
        return sess.camera_id if sess else None

    def active_count(self) -> int:
        return len(self._sessions)

    def list_sessions(self) -> dict[str, Any]:
        """Sanitized playback session diagnostics (zero URLs, tokens, or secrets)."""
        now = time.monotonic()
        active = []
        for sess in self._sessions.values():
            proc = sess.process
            active.append({
                "session_id": sess.session_id[:8],
                "camera_id": sess.camera_id,
                "mode": "playback",
                "stream_source": "cloud_hls_transcode",
                "source": sess.source,
                "status": "playing" if (proc is not None and proc.returncode is None) else "finishing",
                "started_at": sess.started_at_str,
                "duration_sec": max(0, int(now - sess.created_at)),
                "last_access_ago_sec": max(0, int(now - sess.last_access)),
                "ffmpeg_alive": bool(proc is not None and proc.returncode is None),
                "exit_reason": "",
            })
        return {
            "active_count": len(active),
            "max_concurrent": self.MAX_CONCURRENT,
            "idle_timeout_sec": int(self.IDLE_TIMEOUT_SEC),
            "active": active,
            "recent": list(self._history),
        }
