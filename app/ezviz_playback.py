"""On-demand FFmpeg H.265/HEVC -> H.264+AAC HLS playback session manager for Ezviz recordings.

Security & lifecycle guarantees:
  - Upstream Ezviz signed URLs and tokens are NEVER logged or returned to browsers.
  - Strict filename/session_id allowlist prevents path traversal.
  - Max 2 concurrent FFmpeg sessions; starting a new playback for the same camera
    cleanly terminates its previous session first.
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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger("smarthome.ezviz_playback")

_SESSION_ID_RE = re.compile(r"^[0-9a-f]{16,32}$")
_SAFE_FILE_RE = re.compile(r"^(?:index\.m3u8|seg_\d{5}\.ts)$")


@dataclass
class PlaybackSession:
    session_id: str
    camera_id: str
    source: str
    start_time: str
    stop_time: str
    work_dir: Path
    process: asyncio.subprocess.Process | None = None
    created_at: float = field(default_factory=time.monotonic)
    last_access: float = field(default_factory=time.monotonic)


class PlaybackSessionManager:
    MAX_CONCURRENT = 2
    IDLE_TIMEOUT_SEC = 60.0
    MAX_LIFETIME_SEC = 1800.0
    STARTUP_WAIT_SEC = 14.0

    def __init__(self, temp_root: Path | None = None) -> None:
        self.temp_root = temp_root or (Path(tempfile.gettempdir()) / "smarthome_ezviz_playback")
        self._sessions: dict[str, PlaybackSession] = {}
        self._lock = asyncio.Lock()
        self._reaper_task: asyncio.Task[None] | None = None

    def _ensure_reaper(self) -> None:
        if self._reaper_task is None or self._reaper_task.done():
            try:
                self._reaper_task = asyncio.create_task(self._reaper_loop())
            except RuntimeError:
                pass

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
        expired_ids: list[str] = []
        async with self._lock:
            for sid, sess in list(self._sessions.items()):
                idle = now - sess.last_access
                age = now - sess.created_at
                if idle >= self.IDLE_TIMEOUT_SEC or age >= self.MAX_LIFETIME_SEC:
                    expired_ids.append(sid)
        for sid in expired_ids:
            await self.stop_session(sid)
        return len(expired_ids)

    async def stop_camera_sessions(self, camera_id: str) -> None:
        async with self._lock:
            sids = [sid for sid, s in self._sessions.items() if s.camera_id == camera_id]
        for sid in sids:
            await self.stop_session(sid)

    async def stop_session(self, session_id: str) -> bool:
        async with self._lock:
            sess = self._sessions.pop(session_id, None)
        if not sess:
            return False
        await self._cleanup_session(sess)
        return True

    async def _cleanup_session(self, sess: PlaybackSession) -> None:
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

    async def start_session(
        self,
        camera_id: str,
        source_url: str,
        *,
        start_time: str,
        stop_time: str,
        source: str = "local",
    ) -> dict[str, Any]:
        """Start an on-demand H.264+AAC HLS transcoding session for a historical recording."""
        # Replace any prior session for this camera, and enforce MAX_CONCURRENT
        await self.stop_camera_sessions(camera_id)
        async with self._lock:
            while len(self._sessions) >= self.MAX_CONCURRENT:
                oldest_sid = min(self._sessions, key=lambda k: self._sessions[k].last_access)
                old_sess = self._sessions.pop(oldest_sid)
                asyncio.create_task(self._cleanup_session(old_sess))

        sid = secrets.token_hex(12)
        self.temp_root.mkdir(parents=True, exist_ok=True)
        work_dir = self.temp_root / sid
        work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        playlist = work_dir / "index.m3u8"
        seg_pattern = str(work_dir / "seg_%05d.ts")

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "warning",
            "-rw_timeout", "15000000",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "3",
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

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        sess = PlaybackSession(
            session_id=sid,
            camera_id=camera_id,
            source=source,
            start_time=start_time,
            stop_time=stop_time,
            work_dir=work_dir,
            process=proc,
        )
        async with self._lock:
            self._sessions[sid] = sess
        self._ensure_reaper()

        # Wait until playlist exists and references at least one .ts segment
        deadline = time.monotonic() + self.STARTUP_WAIT_SEC
        ready = False
        while time.monotonic() < deadline:
            if playlist.exists():
                try:
                    content = playlist.read_text(encoding="utf-8", errors="ignore")
                    if "seg_" in content and ".ts" in content:
                        ready = True
                        break
                except OSError:
                    pass
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.25)

        if not ready:
            await self.stop_session(sid)
            raise RuntimeError("当前时间段暂无可播放录像或转码初始化超时")

        logger.info("playback session started: sid=%s camera=%s source=%s", sid[:8], camera_id, source)
        return {
            "ok": True,
            "session_id": sid,
            "camera_id": camera_id,
            "source": source,
            "start_time": start_time,
            "stop_time": stop_time,
            "codec": "h264+aac",
            "mode": "compat_hls",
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
