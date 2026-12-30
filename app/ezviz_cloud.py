"""Ezviz Open Platform (open.ys7.com) client, capability normalizer, and local SQLite persistence.

Provides:
- AccessToken caching and automatic refresh (never exposes AppSecret or AccessToken).
- Read-only device discovery, capability normalization, and status sync.
- Safe PTZ control with server-side auto-stop watchdog (prevents runaway camera rotation).
- Preset management, privacy mask, defence (arm/disarm), indicator light, mirror flip,
  on-demand SD/cloud playback URL lookup, local capture gallery, alarm event deduplication,
  per-endpoint rate limiting, and daily API usage statistics.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app import realtime
from app.core.logging import get_logger

logger = get_logger("ezviz_cloud")

OPEN_YS7_BASE = "https://open.ys7.com"
SHANGHAI_TZ = timezone(timedelta(hours=8))

DATA_DIR = Path(os.getenv("EZVIZ_DATA_DIR", "/opt/gree-ac-control/data"))
DB_PATH = DATA_DIR / "ezviz.db"
CAPTURE_DIR = DATA_DIR / "ezviz_captures"
MAX_STORED_CAPTURES = 80
MAX_STORED_EVENTS = 500

PTZ_DIRECTIONS: dict[str, int] = {
    "up": 0,
    "down": 1,
    "left": 2,
    "right": 3,
    "up_left": 4,
    "down_left": 5,
    "up_right": 6,
    "down_right": 7,
    "zoom_in": 8,
    "zoom_out": 9,
    "focus_near": 10,
    "focus_far": 11,
}

MIRROR_COMMANDS: dict[str, int] = {
    "vertical": 0,
    "horizontal": 1,
    "center": 2,
    "reset": 3,
}

ALARM_TYPE_LABELS: dict[int, str] = {
    10000: "人体感应事件",
    10002: "移动侦测告警",
    10004: "异常声音告警",
    10011: "人形检测告警",
    10025: "画面遮挡告警",
    10035: "智能人形追踪",
}


class EzvizCloudError(RuntimeError):
    """Structured error from Ezviz Open Platform or local guard."""

    def __init__(self, message: str, *, code: str = "EZVIZ_ERROR", status_code: int = 502) -> None:
        super().__init__(message)
        self.code = str(code)
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(SHANGHAI_TZ).isoformat(timespec="seconds")


def _today_str() -> str:
    return datetime.now(SHANGHAI_TZ).strftime("%Y-%m-%d")


def mask_serial(serial: str | None) -> str:
    s = (serial or "").strip()
    if not s:
        return ""
    return f"{s[:3]}***{s[-3:]}" if len(s) > 6 else "***"


def _switch(value: Any) -> bool | None:
    if type(value) in (int, str) and value in (0, 1, "0", "1"):
        return bool(int(value))
    return None


def _cap_flag(raw: dict[str, Any], key: str) -> bool:
    val = raw.get(key)
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val > 0
    s = str(val or "").strip()
    return s not in ("", "0", "false", "False", "none", "None")


def normalize_capabilities(
    raw_cap: dict[str, Any] | None,
    status_get: dict[str, Any] | None = None,
    *,
    has_local_rtsp: bool = True,
    has_onvif_events: bool = False,
    light_supported: bool | None = None,
) -> dict[str, Any]:
    """Build a unified, honest capability map; unverified fields remain None (unknown)."""
    cap = raw_cap if isinstance(raw_cap, dict) else {}
    st = status_get if isinstance(status_get, dict) else {}
    has_cloud = bool(cap)

    disk_num = st.get("diskNum")
    sd_ok = bool(isinstance(disk_num, int) and disk_num > 0) if st else None
    cloud_status = st.get("cloudStatus")
    # Ezviz cloudStatus: 1=active, 2=not activated/expired, 3=active(other)
    cloud_active = (cloud_status in (1, 3)) if isinstance(cloud_status, int) else None

    ptz_ok = _cap_flag(cap, "support_ptz") if has_cloud else None
    preset_ok = (
        bool(ptz_ok and (_cap_flag(cap, "support_preset_alarm") or _cap_flag(cap, "support_ptz_homing_point")))
        if has_cloud
        else None
    )
    defence_ok = _cap_flag(cap, "support_defence") if has_cloud else None
    privacy_ok = _cap_flag(cap, "support_privacy") if has_cloud else None
    human_ok = (
        bool(_cap_flag(cap, "support_human_filter") or _cap_flag(cap, "support_human_service"))
        if has_cloud
        else None
    )
    led_ok = (
        True
        if light_supported is True
        else (_cap_flag(cap, "support_device_light") if has_cloud else None)
    )

    return {
        "live_hd": bool(has_local_rtsp),
        "live_sub": bool(has_local_rtsp),
        "audio_listen": bool(has_local_rtsp),
        "local_capture": bool(has_local_rtsp),
        "cloud_capture": _cap_flag(cap, "support_capture") if has_cloud else None,
        "ptz": ptz_ok,
        "ptz_left_right": _cap_flag(cap, "ptz_left_right") if has_cloud else None,
        "ptz_top_bottom": _cap_flag(cap, "ptz_top_bottom") if has_cloud else None,
        "ptz_presets": preset_ok,
        "ptz_calibration": _cap_flag(cap, "support_ptz_position_correction") if has_cloud else None,
        "ptz_mirror": _cap_flag(cap, "ptz_center_mirror") if has_cloud else None,
        "zoom": _cap_flag(cap, "support_zoom") if has_cloud else None,
        "talk": _cap_flag(cap, "support_talk") if has_cloud else None,
        "privacy_mask": privacy_ok,
        "defence": defence_ok,
        "motion_detect": bool(defence_ok or has_onvif_events) if (has_cloud or has_onvif_events) else None,
        "human_detect": human_ok,
        "indicator_light": led_ok,
        "sd_storage": sd_ok if has_cloud else None,
        "cloud_storage": cloud_active if has_cloud else None,
        "local_playback": sd_ok if has_cloud else None,
        "cloud_playback": cloud_active if has_cloud else None,
    }


class EzvizStore:
    """SQLite persistence for camera presets, captures, events, and API usage stats."""

    def __init__(self, db_path: Path = DB_PATH, capture_dir: Path = CAPTURE_DIR) -> None:
        self.db_path = Path(db_path)
        self.capture_dir = Path(capture_dir)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        self.capture_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ezviz_presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    camera_id TEXT NOT NULL,
                    preset_index INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(camera_id, preset_index)
                );
                CREATE TABLE IF NOT EXISTS ezviz_captures (
                    id TEXT PRIMARY KEY,
                    camera_id TEXT NOT NULL,
                    camera_name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    quality TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ezviz_captures_cam ON ezviz_captures(camera_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS ezviz_events (
                    id TEXT PRIMARY KEY,
                    event_key TEXT UNIQUE NOT NULL,
                    camera_id TEXT NOT NULL,
                    camera_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'info',
                    summary TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'cloud',
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    raw_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_ezviz_events_time ON ezviz_events(occurred_at DESC);
                CREATE TABLE IF NOT EXISTS ezviz_api_stats (
                    day TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    call_count INTEGER NOT NULL DEFAULT 0,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(day, endpoint)
                );
                """
            )

    # --- Presets ---
    def list_presets(self, camera_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT camera_id, preset_index, name, created_at FROM ezviz_presets WHERE camera_id = ? ORDER BY preset_index ASC",
                (camera_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_preset(self, camera_id: str, preset_index: int, name: str) -> dict[str, Any]:
        now = _now_iso()
        clean_name = (name or "").strip()[:32] or f"预置点 {preset_index}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ezviz_presets (camera_id, preset_index, name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(camera_id, preset_index) DO UPDATE SET name = excluded.name
                """,
                (camera_id, int(preset_index), clean_name, now),
            )
        return {"camera_id": camera_id, "preset_index": int(preset_index), "name": clean_name, "created_at": now}

    def delete_preset(self, camera_id: str, preset_index: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM ezviz_presets WHERE camera_id = ? AND preset_index = ?",
                (camera_id, int(preset_index)),
            )
            return cur.rowcount > 0

    # --- Captures ---
    def save_capture(
        self,
        camera_id: str,
        camera_name: str,
        jpeg_bytes: bytes,
        *,
        source: str = "local_rtsp",
        quality: str = "hd",
        note: str = "",
    ) -> dict[str, Any]:
        cap_id = uuid.uuid4().hex[:16]
        now = _now_iso()
        safe_cam = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in camera_id)
        file_name = f"{safe_cam}_{int(time.time())}_{cap_id[:6]}.jpg"
        file_path = self.capture_dir / file_name
        file_path.write_bytes(jpeg_bytes)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ezviz_captures (id, camera_id, camera_name, source, quality, file_path, size_bytes, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cap_id, camera_id, camera_name, source, quality, str(file_path), len(jpeg_bytes), (note or "")[:120], now),
            )
            # Prune old captures beyond MAX_STORED_CAPTURES
            old_rows = conn.execute(
                "SELECT id, file_path FROM ezviz_captures ORDER BY created_at DESC LIMIT -1 OFFSET ?",
                (MAX_STORED_CAPTURES,),
            ).fetchall()
            for r in old_rows:
                try:
                    Path(r["file_path"]).unlink(missing_ok=True)
                except OSError as fallback_error:
                    logger.debug("expired capture cleanup: %s", type(fallback_error).__name__)
                conn.execute("DELETE FROM ezviz_captures WHERE id = ?", (r["id"],))
        return {
            "id": cap_id,
            "camera_id": camera_id,
            "camera_name": camera_name,
            "source": source,
            "quality": quality,
            "size_bytes": len(jpeg_bytes),
            "note": (note or "")[:120],
            "created_at": now,
            "image_url": f"/api/ezviz/captures/{cap_id}/image",
        }

    def list_captures(self, camera_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        with self._connect() as conn:
            if camera_id:
                rows = conn.execute(
                    "SELECT id, camera_id, camera_name, source, quality, size_bytes, note, created_at FROM ezviz_captures WHERE camera_id = ? ORDER BY created_at DESC LIMIT ?",
                    (camera_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, camera_id, camera_name, source, quality, size_bytes, note, created_at FROM ezviz_captures ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["image_url"] = f"/api/ezviz/captures/{item['id']}/image"
            out.append(item)
        return out

    def capture_owner(self, capture_id: str):
        with self._connect() as conn:
            row = conn.execute("SELECT camera_id FROM ezviz_captures WHERE id=?", (capture_id,)).fetchone()
        return row[0] if row else None

    def get_capture_file(self, capture_id: str) -> Path | None:
        with self._connect() as conn:
            row = conn.execute("SELECT file_path FROM ezviz_captures WHERE id = ?", (capture_id,)).fetchone()
        if not row:
            return None
        p = Path(row["file_path"])
        return p if p.exists() else None

    def delete_capture(self, capture_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT file_path FROM ezviz_captures WHERE id = ?", (capture_id,)).fetchone()
            if not row:
                return False
            try:
                Path(row["file_path"]).unlink(missing_ok=True)
            except OSError as fallback_error:
                logger.debug("capture file removal: %s", type(fallback_error).__name__)
            conn.execute("DELETE FROM ezviz_captures WHERE id = ?", (capture_id,))
            return True

    # --- Events ---
    def record_event(
        self,
        *,
        event_key: str,
        camera_id: str,
        camera_name: str,
        event_type: str,
        summary: str,
        severity: str = "info",
        occurred_at: str | None = None,
        source: str = "cloud",
        raw: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Insert event if event_key is new; returns event dict if inserted, None if duplicate."""
        ev_id = uuid.uuid4().hex[:16]
        ts = occurred_at or _now_iso()
        raw_str = json.dumps(raw or {}, ensure_ascii=False)[:1000]
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO ezviz_events
                (id, event_key, camera_id, camera_name, event_type, severity, summary, occurred_at, source, acknowledged, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (ev_id, event_key, camera_id, camera_name, event_type, severity, summary[:200], ts, source, raw_str),
            )
            if cur.rowcount == 0:
                return None
            conn.execute(
                "DELETE FROM ezviz_events WHERE id IN (SELECT id FROM ezviz_events ORDER BY occurred_at DESC LIMIT -1 OFFSET ?)",
                (MAX_STORED_EVENTS,),
            )
        return {
            "id": ev_id,
            "event_key": event_key,
            "camera_id": camera_id,
            "camera_name": camera_name,
            "event_type": event_type,
            "severity": severity,
            "summary": summary[:200],
            "occurred_at": ts,
            "source": source,
            "acknowledged": False,
        }

    def list_events(self, camera_id: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            if camera_id:
                rows = conn.execute(
                    "SELECT id, camera_id, camera_name, event_type, severity, summary, occurred_at, source, acknowledged FROM ezviz_events WHERE camera_id = ? ORDER BY occurred_at DESC LIMIT ?",
                    (camera_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, camera_id, camera_name, event_type, severity, summary, occurred_at, source, acknowledged FROM ezviz_events ORDER BY occurred_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["acknowledged"] = bool(item["acknowledged"])
            out.append(item)
        return out

    def ack_events(self, event_id: str | None = None) -> int:
        with self._connect() as conn:
            if event_id:
                cur = conn.execute("UPDATE ezviz_events SET acknowledged = 1 WHERE id = ?", (event_id,))
            else:
                cur = conn.execute("UPDATE ezviz_events SET acknowledged = 1 WHERE acknowledged = 0")
            return cur.rowcount

    # --- API Stats ---
    def record_api_call(self, endpoint: str, *, ok: bool, error: str = "") -> None:
        day = _today_str()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ezviz_api_stats (day, endpoint, call_count, error_count, last_error)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(day, endpoint) DO UPDATE SET
                    call_count = call_count + 1,
                    error_count = error_count + excluded.error_count,
                    last_error = CASE WHEN excluded.last_error != '' THEN excluded.last_error ELSE last_error END
                """,
                (day, endpoint, 0 if ok else 1, error[:200]),
            )

    def get_api_stats(self, days: int = 7) -> dict[str, Any]:
        since = (datetime.now(SHANGHAI_TZ) - timedelta(days=max(1, min(days, 30)))).strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT day, endpoint, call_count, error_count, last_error FROM ezviz_api_stats WHERE day >= ? ORDER BY day DESC, call_count DESC",
                (since,),
            ).fetchall()
        today = _today_str()
        today_calls = sum(r["call_count"] for r in rows if r["day"] == today)
        today_errors = sum(r["error_count"] for r in rows if r["day"] == today)
        return {
            "today": today,
            "today_calls": today_calls,
            "today_errors": today_errors,
            "rows": [dict(r) for r in rows],
        }


class EzvizCloudClient:
    """Async wrapper for Ezviz Open Platform (open.ys7.com) with caching, rate limiting, and PTZ safety."""

    def __init__(self, store: EzvizStore | None = None) -> None:
        self.store = store or EzvizStore()
        self._token: str = ""
        self._token_expire_at: float = 0.0
        self._token_lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()
        # Cached cloud state keyed by deviceSerial
        self._devices_by_serial: dict[str, dict[str, Any]] = {}
        self._capacity_by_serial: dict[str, dict[str, Any]] = {}
        self._status_by_serial: dict[str, dict[str, Any]] = {}
        self._privacy_by_serial: dict[str, bool | None] = {}
        # Process-local continuity per camera: binding, observed value, revision.
        # Neither a command nor the temporary media interlock is an observation.
        self._privacy_history: dict[str, tuple[str, bool | None, int]] = {}
        self._pending_masks: set[str] = set()
        self._light_by_serial: dict[str, bool | None] = {}
        self._last_sync_at: float = 0.0
        self._last_cap_sync_at: float = 0.0
        # camera_id -> deviceSerial mapping
        self._cam_serial_map: dict[str, str] = {}
        # Server-side PTZ auto-stop watchdog tasks keyed by camera_id
        self._ptz_watchdogs: dict[str, asyncio.Task[Any]] = {}
        # Sliding-window rate limiter: bucket -> deque[monotonic_ts]
        self._rate_buckets: dict[str, deque[float]] = {}

    @property
    def configured(self) -> bool:
        return bool(self._app_key() and self._app_secret())

    def _app_key(self) -> str:
        return os.getenv("EZVIZ_APP_KEY", "").strip()

    def _app_secret(self) -> str:
        return os.getenv("EZVIZ_APP_SECRET", "").strip()

    def _check_rate_limit(self, bucket: str, max_calls: int, window_seconds: float) -> None:
        now = time.monotonic()
        dq = self._rate_buckets.setdefault(bucket, deque())
        while dq and now - dq[0] > window_seconds:
            dq.popleft()
        if len(dq) >= max_calls:
            raise EzvizCloudError(
                f"操作过于频繁，请稍后再试（{int(window_seconds)}秒内最多{max_calls}次）",
                code="RATE_LIMITED",
                status_code=429,
            )
        dq.append(now)

    def _http_post_sync(self, path: str, data: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
        body = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(
            f"{OPEN_YS7_BASE}{path}",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    async def _get_token(self, force_refresh: bool = False) -> str:
        if not self.configured:
            raise EzvizCloudError("尚未配置萤石开放平台 AppKey / AppSecret", code="NOT_CONFIGURED", status_code=503)
        now = time.time()
        if not force_refresh and self._token and now < self._token_expire_at:
            return self._token
        async with self._token_lock:
            now = time.time()
            if not force_refresh and self._token and now < self._token_expire_at:
                return self._token
            try:
                res = await asyncio.to_thread(
                    self._http_post_sync,
                    "/api/lapp/token/get",
                    {"appKey": self._app_key(), "appSecret": self._app_secret()},
                )
            except Exception as exc:
                self.store.record_api_call("/api/lapp/token/get", ok=False, error=str(exc))
                raise EzvizCloudError(f"萤石开放平台鉴权失败: {exc}", code="TOKEN_HTTP_ERR", status_code=502) from exc
            if str(res.get("code")) != "200" or not isinstance(res.get("data"), dict):
                msg = str(res.get("msg") or "token error")
                self.store.record_api_call("/api/lapp/token/get", ok=False, error=f"{res.get('code')}:{msg}")
                raise EzvizCloudError(f"萤石鉴权失败({res.get('code')}): {msg}", code=str(res.get("code") or "TOKEN_ERR"), status_code=502)
            self._token = str(res["data"]["accessToken"])
            expire_ms = float(res["data"].get("expireTime") or (time.time() + 3600) * 1000)
            self._token_expire_at = max(time.time() + 60.0, expire_ms / 1000.0 - 300.0)
            self.store.record_api_call("/api/lapp/token/get", ok=True)
            return self._token

    async def api_call(self, path: str, params: dict[str, Any] | None = None, *, allow_error: bool = False) -> dict[str, Any]:
        """Call an Ezviz Open Platform endpoint with auto token retry and usage tracking."""
        token = await self._get_token()
        payload = {"accessToken": token, **(params or {})}
        for attempt in range(2):
            try:
                res = await asyncio.to_thread(self._http_post_sync, path, payload)
            except Exception as exc:
                self.store.record_api_call(path, ok=False, error=str(exc))
                if allow_error:
                    return {"code": "HTTP_ERR", "msg": str(exc)}
                raise EzvizCloudError(f"萤石云请求失败: {exc}", code="HTTP_ERR", status_code=502) from exc
            code = str(res.get("code") or "")
            if code == "10002" and attempt == 0:
                token = await self._get_token(force_refresh=True)
                payload["accessToken"] = token
                continue
            ok = code == "200"
            self.store.record_api_call(path, ok=ok, error="" if ok else f"{code}:{res.get('msg', '')}")
            if not ok and not allow_error:
                msg = str(res.get("msg") or f"code={code}")
                status = 403 if code in ("10001", "10002", "10005", "60020") else 502
                raise EzvizCloudError(f"萤石云返回错误({code}): {msg}", code=code, status_code=status)
            return res
        return {"code": "RETRY_EXHAUSTED", "msg": "token retry failed"}

    def _parse_explicit_serial_map(self) -> dict[str, str]:
        raw = os.getenv("EZVIZ_SERIAL_MAP", "").strip()
        out: dict[str, str] = {}
        for part in raw.split(","):
            if ":" in part:
                cid, sn = part.split(":", 1)
                if cid.strip() and sn.strip():
                    out[cid.strip()] = sn.strip()
        return out

    def bind_cameras(self, local_cameras: tuple[Any, ...]) -> None:
        """Bind local LAN camera_ids to Ezviz cloud deviceSerials deterministically."""
        explicit = self._parse_explicit_serial_map()
        mapping: dict[str, str] = dict(explicit)
        cloud_list = list(self._devices_by_serial.values())

        for cam in local_cameras:
            cid = cam.camera_id
            if cid in mapping:
                continue
            cname = (cam.name or "").strip()
            # 1. Exact or substring name match (prefer online devices)
            candidates = sorted(cloud_list, key=lambda d: (0 if d.get("status") == 1 else 1))
            matched = None
            for d in candidates:
                dname = str(d.get("deviceName") or "").strip()
                if not dname:
                    continue
                if dname == cname or dname in cname or cname in dname:
                    matched = d.get("deviceSerial")
                    break
                if ("卧室" in cname or "次卧" in cname) and ("卧室" in dname or "次卧" in dname):
                    matched = d.get("deviceSerial")
                    break
                if "客厅" in cname and "客厅" in dname:
                    matched = d.get("deviceSerial")
                    break
            if matched:
                mapping[cid] = str(matched)
        self._cam_serial_map = mapping

    def serial_for(self, camera_id: str) -> str | None:
        return self._cam_serial_map.get(camera_id)

    def _observe_privacy(self, camera_id: str, sn: str, value: bool | None) -> int:
        old_sn, old, revision = self._privacy_history.get(camera_id, (sn, value, 1))
        if sn != old_sn or (value is None and old is not None):
            revision += 2  # Gaps and rebindings cannot look like one verified transition.
        elif old is not None and value is not old:
            revision += 1
        self._privacy_history[camera_id] = (sn, value, revision)
        self._privacy_by_serial[sn] = value
        if value is True:
            self._pending_masks.discard(camera_id)
        return revision

    def invalidate_privacy(self, camera_id: str) -> None:
        sn = self.serial_for(camera_id)
        if sn is None and camera_id in self._privacy_history:
            sn = self._privacy_history[camera_id][0]
        if sn:
            self._observe_privacy(camera_id, sn, None)
            realtime.invalidate_privacy("ezviz:" + camera_id)

    def privacy_revision(self, camera_id: str) -> int | None:
        sn, value, revision = self._privacy_history.get(camera_id, ("", None, 0))
        if value is not None and sn == self.serial_for(camera_id) and self._privacy_by_serial.get(sn) is value:
            return revision
        return None

    async def sync(self, local_cameras: tuple[Any, ...], *, force: bool = False) -> dict[str, int]:
        """Return privacy revisions proven by this round only, never by a cache hit."""
        if not self.configured:
            return {}
        async with self._sync_lock:
            now = time.monotonic()
            if not force and (now - self._last_sync_at) < 25.0 and self._devices_by_serial:
                self.bind_cameras(local_cameras)
                return {}
            started = time.time()
            revisions = {}
            confirmed = {}
            previous = set(self._cam_serial_map)
            try:
                dev_res = await self.api_call("/api/lapp/device/list", {"pageStart": 0, "pageSize": 50}, allow_error=True)
            except (Exception, asyncio.CancelledError):
                for cid in previous:
                    self.invalidate_privacy(cid)
                raise
            if (not isinstance(dev_res, dict) or str(dev_res.get("code")) != "200"
                    or not isinstance(dev_res.get("data"), list)):
                for cid in previous:
                    self.invalidate_privacy(cid)
                return {}
            self._devices_by_serial = {
                str(d["deviceSerial"]): d for d in dev_res["data"] if isinstance(d, dict) and d.get("deviceSerial")
            }
            # Freeze only this round's actual device-list observations.
            for serial, item in self._devices_by_serial.items():
                confirmed[serial] = {key: value for raw, key in
                                     (("status", "cloud_online"), ("defence", "defence"))
                                     if (value := _switch(item.get(raw))) is not None}
            self.bind_cameras(local_cameras)
            for cid in previous - self._cam_serial_map.keys():
                self.invalidate_privacy(cid)
            need_caps = force or (now - self._last_cap_sync_at) > 600.0 or not self._capacity_by_serial

            async def _refresh_one(cam_id: str, sn: str) -> None:
                observed = confirmed.get(sn, {}).copy()
                if observed.get("cloud_online") is not True:
                    self._observe_privacy(cam_id, sn, None)
                if need_caps or sn not in self._capacity_by_serial:
                    cap_r = await self.api_call("/api/lapp/device/capacity", {"deviceSerial": sn}, allow_error=True)
                    if str(cap_r.get("code")) == "200" and isinstance(cap_r.get("data"), dict):
                        self._capacity_by_serial[sn] = cap_r["data"]
                status_flag = None
                st_r = await self.api_call("/api/lapp/device/status/get", {"deviceSerial": sn, "channel": 1}, allow_error=True)
                if str(st_r.get("code")) == "200" and isinstance(st_r.get("data"), dict):
                    self._status_by_serial[sn] = st_r["data"]
                    status_flag = _switch(st_r["data"].get("privacyStatus"))
                    if type(st_r["data"].get("diskNum")) is int:
                        observed["sd_card_ok"] = st_r["data"]["diskNum"] > 0
                    if type(st_r["data"].get("cloudStatus")) is int:
                        observed["cloud_storage_active"] = st_r["data"]["cloudStatus"] in (1, 3)
                sc_r = await self.api_call("/api/lapp/device/scene/switch/status", {"deviceSerial": sn}, allow_error=True)
                if (observed.get("cloud_online") is True and str(sc_r.get("code")) == "200"
                        and isinstance(sc_r.get("data"), dict) and sc_r["data"].get("deviceSerial", sn) == sn):
                    flag = _switch(sc_r["data"].get("enable"))
                    # status/get is never positive proof (C6CN keeps privacyStatus=0 even when
                    # scene/switch/status reports enable=1), but privacyStatus=1 still vetoes release.
                    if flag is not None and not (flag is False and status_flag is True):
                        revisions[cam_id] = self._observe_privacy(cam_id, sn, flag)
                        observed["privacy_mask"] = flag
                    elif flag is False and status_flag is True:
                        logger.warning(
                            "Ezviz privacy release vetoed by contradictory status/get: cam=%s serial=%s enable=0 privacyStatus=1",
                            cam_id, mask_serial(sn),
                        )
                if cam_id not in revisions:
                    logger.debug(
                        "Ezviz privacy state unverified: cam=%s serial=%s cloud_online=%s sc_code=%s status_flag=%s",
                        cam_id, mask_serial(sn), observed.get("cloud_online"), sc_r.get("code"), status_flag,
                    )
                    self._observe_privacy(cam_id, sn, None)
                try:
                    lt_r = await self.api_call("/api/lapp/device/light/switch/status", {"deviceSerial": sn}, allow_error=True)
                    if str(lt_r.get("code")) == "200" and isinstance(lt_r.get("data"), dict):
                        self._light_by_serial[sn] = bool(int(lt_r["data"].get("enable", 0)) == 1)
                        if lt_r["data"].get("enable") in (0, 1, "0", "1"):
                            observed["indicator_light"] = self._light_by_serial[sn]
                finally:
                    if observed:
                        # Local reachability is independent of cloud presence.
                        realtime.observe("ezviz:" + cam_id, {"online": None, **observed}, started=started)

            tasks = [_refresh_one(cid, sn) for cid, sn in self._cam_serial_map.items()]
            try:
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                for cid in self._cam_serial_map.keys() - revisions.keys():
                    self.invalidate_privacy(cid)
            self._last_sync_at = time.monotonic()
            if need_caps:
                self._last_cap_sync_at = self._last_sync_at
            return revisions

    def camera_cloud_info(self, camera_id: str, *, has_onvif_events: bool = False) -> dict[str, Any]:
        sn = self.serial_for(camera_id)
        if not sn or sn not in self._devices_by_serial:
            return {
                "cloud_linked": False,
                "serial_masked": "",
                "cloud_name": None,
                "firmware": None,
                "cloud_online": None,
                "defence": None,
                "privacy_mask": None,
                "indicator_light": None,
                "sd_card_ok": None,
                "cloud_storage_active": None,
                "signal": None,
                "capabilities": normalize_capabilities(None, None, has_local_rtsp=True, has_onvif_events=has_onvif_events),
                "presets": self.store.list_presets(camera_id),
            }
        dev = self._devices_by_serial[sn]
        cap_raw = self._capacity_by_serial.get(sn)
        st = self._status_by_serial.get(sn) or {}
        priv = self._privacy_state(sn)
        light = self._light_by_serial.get(sn)
        caps = normalize_capabilities(
            cap_raw,
            st,
            has_local_rtsp=True,
            has_onvif_events=has_onvif_events,
            light_supported=(light is not None),
        )
        return {
            "cloud_linked": True,
            "serial_masked": mask_serial(sn),
            "cloud_name": dev.get("deviceName"),
            "firmware": dev.get("deviceVersion"),
            "cloud_online": _switch(dev.get("status")),
            "defence": bool(dev.get("defence") == 1) if dev.get("defence") is not None else None,
            "privacy_mask": priv,
            "indicator_light": light,
            "sd_card_ok": caps["sd_storage"],
            "cloud_storage_active": caps["cloud_storage"],
            "signal": st.get("signal"),
            "capabilities": caps,
            "presets": self.store.list_presets(camera_id),
        }

    def _privacy_state(self, sn: str) -> bool | None:
        if sn in self._privacy_by_serial:
            return self._privacy_by_serial[sn]  # Explicit unknown must mask older fallback data.
        if self.configured:
            return None
        status = (self._status_by_serial.get(sn) or {}).get("privacyStatus")
        return _switch(status)

    def is_privacy_enabled(self, camera_id: str) -> bool:
        """Media interlock, not reported state. Unknown cloud privacy stays locked."""
        if camera_id in self._pending_masks:
            return True
        sn = self.serial_for(camera_id)
        if not sn:
            return self.configured or camera_id in self._privacy_history
        return self._privacy_state(sn) is not False

    def _require_serial(self, camera_id: str) -> str:
        sn = self.serial_for(camera_id)
        if not sn:
            raise EzvizCloudError(f"摄像头 {camera_id} 未绑定萤石开放平台设备", code="UNLINKED", status_code=404)
        return sn

    # --- Controls (P2) ---
    async def set_privacy(self, camera_id: str, camera_name: str, enabled: bool) -> dict[str, Any]:
        if type(enabled) is not bool:
            raise EzvizCloudError("隐私遮蔽必须为布尔值", code="INVALID_PARAM", status_code=422)
        self._check_rate_limit(f"ctrl:{camera_id}", 12, 60.0)
        # A read started before this write may not release the media interlock.
        async with self._sync_lock:
            from app.automation.ownership import dispatch_allowed

            if not dispatch_allowed():
                raise EzvizCloudError("操作已被接管或作废", code="STALE_ACTION", status_code=409)
            sn = self._require_serial(camera_id)
            if enabled:
                # A delayed false after enabling is not permission to resume media.
                self._pending_masks.add(camera_id)
            self._privacy_by_serial[sn] = None
            realtime.invalidate_privacy("ezviz:" + camera_id)
            try:
                ack = await self.api_call("/api/lapp/device/scene/switch/set", {"deviceSerial": sn, "enable": int(enabled)})
                if not isinstance(ack, dict) or str(ack.get("code")) != "200":
                    raise EzvizCloudError("未收到有效的隐私指令应答", code="INVALID_ACK")
            except (Exception, asyncio.CancelledError):
                self._observe_privacy(camera_id, sn, None)
                raise
            if not enabled:
                # The switch is still unknown, so a fresh false is also required.
                self._pending_masks.discard(camera_id)
            return {"ok": True, "confirmed": False, "camera_id": camera_id, "privacy_mask": None}

    async def set_defence(self, camera_id: str, camera_name: str, enabled: bool) -> dict[str, Any]:
        self._check_rate_limit(f"ctrl:{camera_id}", 12, 60.0)
        sn = self._require_serial(camera_id)
        await self.api_call("/api/lapp/device/defence/set", {"deviceSerial": sn, "isDefence": 1 if enabled else 0})
        if sn in self._devices_by_serial:
            self._devices_by_serial[sn]["defence"] = 1 if enabled else 0
        self.store.record_event(
            event_key=f"defence:{camera_id}:{int(time.time())}:{int(enabled)}",
            camera_id=camera_id,
            camera_name=camera_name,
            event_type="defence_changed",
            severity="info",
            summary=f"{camera_name} 已{'开启布防' if enabled else '撤防'}",
            source="control",
            raw={"defence": bool(enabled)},
        )
        return {"ok": True, "camera_id": camera_id, "defence": bool(enabled)}

    async def set_indicator_light(self, camera_id: str, enabled: bool) -> dict[str, Any]:
        self._check_rate_limit(f"ctrl:{camera_id}", 12, 60.0)
        sn = self._require_serial(camera_id)
        await self.api_call("/api/lapp/device/light/switch/set", {"deviceSerial": sn, "enable": 1 if enabled else 0})
        self._light_by_serial[sn] = bool(enabled)
        return {"ok": True, "camera_id": camera_id, "indicator_light": bool(enabled)}

    async def mirror_flip(self, camera_id: str, command: str | int = "center") -> dict[str, Any]:
        self._check_rate_limit(f"ctrl:{camera_id}", 10, 60.0)
        if self.is_privacy_enabled(camera_id):
            raise EzvizCloudError("隐私保护中，无法翻转镜头", code="PRIVACY_LOCKED", status_code=409)
        sn = self._require_serial(camera_id)
        if isinstance(command, str):
            cmd_int = MIRROR_COMMANDS.get(command.strip().lower())
            if cmd_int is None:
                raise EzvizCloudError(f"不支持的翻转指令: {command}", code="INVALID_PARAM", status_code=422)
        else:
            cmd_int = int(command)
            if cmd_int not in (0, 1, 2, 3):
                raise EzvizCloudError("翻转指令必须在 0..3 之间", code="INVALID_PARAM", status_code=422)
        await self.api_call("/api/lapp/device/ptz/mirror", {"deviceSerial": sn, "channelNo": 1, "command": cmd_int})
        return {"ok": True, "camera_id": camera_id, "command": cmd_int}

    async def ptz_start(
        self,
        camera_id: str,
        direction: str | int,
        speed: int = 1,
        max_seconds: float = 3.0,
    ) -> dict[str, Any]:
        self._check_rate_limit(f"ptz:{camera_id}", 30, 60.0)
        if self.is_privacy_enabled(camera_id):
            raise EzvizCloudError("镜头遮蔽已开启，请先关闭隐私遮蔽后再控制云台", code="PRIVACY_LOCKED", status_code=409)
        sn = self._require_serial(camera_id)
        if isinstance(direction, str):
            dir_int = PTZ_DIRECTIONS.get(direction.strip().lower())
            if dir_int is None:
                raise EzvizCloudError(f"不支持的云台方向: {direction}", code="INVALID_PARAM", status_code=422)
        else:
            dir_int = int(direction)
            if dir_int not in range(0, 12):
                raise EzvizCloudError("云台方向值必须在 0..11 之间", code="INVALID_PARAM", status_code=422)
        spd = max(0, min(int(speed), 2))
        duration = max(0.5, min(float(max_seconds), 5.0))

        await self.api_call(
            "/api/lapp/device/ptz/start",
            {"deviceSerial": sn, "channelNo": 1, "direction": dir_int, "speed": spd},
        )
        # Cancel any prior watchdog and start a fresh auto-stop safety watchdog
        old = self._ptz_watchdogs.pop(camera_id, None)
        if old and not old.done():
            old.cancel()

        async def _watchdog() -> None:
            try:
                await asyncio.sleep(duration)
                await self.api_call(
                    "/api/lapp/device/ptz/stop",
                    {"deviceSerial": sn, "channelNo": 1, "direction": dir_int},
                    allow_error=True,
                )
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("PTZ watchdog stop error for %s: %s", camera_id, exc)

        self._ptz_watchdogs[camera_id] = asyncio.create_task(_watchdog())
        return {"ok": True, "camera_id": camera_id, "direction": dir_int, "speed": spd, "auto_stop_sec": duration}

    async def ptz_stop(self, camera_id: str, direction: str | int | None = None) -> dict[str, Any]:
        old = self._ptz_watchdogs.pop(camera_id, None)
        if old and not old.done():
            old.cancel()
        sn = self._require_serial(camera_id)
        params: dict[str, Any] = {"deviceSerial": sn, "channelNo": 1}
        if direction is not None:
            dir_int = PTZ_DIRECTIONS.get(direction.strip().lower()) if isinstance(direction, str) else int(direction)
            if dir_int is not None:
                params["direction"] = dir_int
        await self.api_call("/api/lapp/device/ptz/stop", params, allow_error=True)
        return {"ok": True, "camera_id": camera_id, "stopped": True}

    async def add_preset(self, camera_id: str, name: str) -> dict[str, Any]:
        self._check_rate_limit(f"preset:{camera_id}", 10, 60.0)
        if self.is_privacy_enabled(camera_id):
            raise EzvizCloudError("镜头遮蔽已开启，无法添加预置点", code="PRIVACY_LOCKED", status_code=409)
        sn = self._require_serial(camera_id)
        res = await self.api_call("/api/lapp/device/preset/add", {"deviceSerial": sn, "channelNo": 1})
        idx = int((res.get("data") or {}).get("index", 1))
        saved = self.store.upsert_preset(camera_id, idx, name)
        return {"ok": True, "preset": saved}

    async def move_preset(self, camera_id: str, index: int) -> dict[str, Any]:
        self._check_rate_limit(f"preset:{camera_id}", 20, 60.0)
        if self.is_privacy_enabled(camera_id):
            raise EzvizCloudError("镜头遮蔽已开启，请先关闭隐私遮蔽后再调用预置点", code="PRIVACY_LOCKED", status_code=409)
        sn = self._require_serial(camera_id)
        await self.api_call("/api/lapp/device/preset/move", {"deviceSerial": sn, "channelNo": 1, "index": int(index)})
        return {"ok": True, "camera_id": camera_id, "preset_index": int(index)}

    async def delete_preset(self, camera_id: str, index: int) -> dict[str, Any]:
        self._check_rate_limit(f"preset:{camera_id}", 10, 60.0)
        sn = self._require_serial(camera_id)
        await self.api_call("/api/lapp/device/preset/clear", {"deviceSerial": sn, "channelNo": 1, "index": int(index)}, allow_error=True)
        self.store.delete_preset(camera_id, int(index))
        return {"ok": True, "camera_id": camera_id, "preset_index": int(index)}

    async def cloud_capture_url(self, camera_id: str) -> str:
        self._check_rate_limit(f"cloud_cap:{camera_id}", 6, 60.0)
        if self.is_privacy_enabled(camera_id):
            raise EzvizCloudError("镜头遮蔽已开启，无法抓拍", code="PRIVACY_LOCKED", status_code=409)
        sn = self._require_serial(camera_id)
        res = await self.api_call("/api/lapp/device/capture", {"deviceSerial": sn, "channelNo": 1})
        pic_url = str((res.get("data") or {}).get("picUrl") or "")
        if not pic_url:
            raise EzvizCloudError("萤石云未返回抓拍图片地址", code="EMPTY_CAPTURE", status_code=502)
        return pic_url

    async def get_playback_address(
        self,
        camera_id: str,
        start_time: str,
        stop_time: str,
        *,
        source: str = "local",
    ) -> dict[str, Any]:
        """On-demand playback HLS URL (type=2 local SD card, type=3 cloud storage)."""
        self._check_rate_limit(f"playback:{camera_id}", 10, 60.0)
        sn = self._require_serial(camera_id)
        rec_type = 3 if source == "cloud" else 2
        res = await self.api_call(
            "/api/lapp/v2/live/address/get",
            {
                "deviceSerial": sn,
                "channelNo": 1,
                "protocol": 2,  # HLS
                "type": rec_type,
                "supportH265": 1,  # Prevent 512x288 H.264 error slate on H.265 cameras
                "startTime": start_time,
                "stopTime": stop_time,
                "expireTime": 300,
            },
        )
        data = res.get("data") or {}
        return {
            "ok": True,
            "camera_id": camera_id,
            "source": source,
            "url": data.get("url"),
            "expire_time": data.get("expireTime"),
        }


    async def list_recordings(
        self,
        camera_id: str,
        date_str: str,
        *,
        source: str = "local",
    ) -> dict[str, Any]:
        """Query SD card (recType=2) or cloud (recType=1) recording segments for a Beijing date (YYYY-MM-DD)."""
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz

        self._check_rate_limit(f"rec_list:{camera_id}", 12, 60.0)
        sn = self._require_serial(camera_id)
        cst = _tz(_td(hours=8))
        try:
            day = _dt.strptime(date_str.strip(), "%Y-%m-%d").replace(tzinfo=cst)
        except ValueError as exc:
            raise EzvizCloudError("日期格式无效，请使用 YYYY-MM-DD", code="INVALID_DATE", status_code=400) from exc
        start_ms = int(day.timestamp() * 1000)
        end_ms = int((day + _td(days=1) - _td(seconds=1)).timestamp() * 1000)
        rec_type = 1 if source == "cloud" else 2
        res = await self.api_call(
            "/api/lapp/video/by/time",
            {
                "deviceSerial": sn,
                "channelNo": 1,
                "startTime": start_ms,
                "endTime": end_ms,
                "recType": rec_type,
            },
            allow_error=True,
        )
        code = str(res.get("code", ""))
        if code != "200":
            # 20007/20014/no recordings -> return empty list gracefully when device has no clips
            if code in ("20007", "20014", "10029"):
                return {"ok": True, "camera_id": camera_id, "date": date_str, "source": source, "segments": []}
            raise EzvizCloudError(f"录像列表查询失败: {res.get('msg') or code}", code=code or "REC_LIST_ERR", status_code=502)

        raw_items = res.get("data") if isinstance(res.get("data"), list) else []
        segments: list[dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            s_ms = item.get("startTime")
            e_ms = item.get("endTime")
            if not isinstance(s_ms, (int, float)) or not isinstance(e_ms, (int, float)) or e_ms <= s_ms:
                continue
            s_dt = _dt.fromtimestamp(s_ms / 1000.0, tz=cst)
            e_dt = _dt.fromtimestamp(e_ms / 1000.0, tz=cst)
            day_start_sec = max(0, int((s_dt - day).total_seconds()))
            day_end_sec = min(86400, max(day_start_sec + 1, int((e_dt - day).total_seconds())))
            segments.append({
                "start_ms": int(s_ms),
                "end_ms": int(e_ms),
                "start_time": s_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "stop_time": e_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "start_hm": s_dt.strftime("%H:%M:%S"),
                "stop_hm": e_dt.strftime("%H:%M:%S"),
                "start_sec": day_start_sec,
                "end_sec": day_end_sec,
                "duration_sec": max(1, int(round((e_ms - s_ms) / 1000.0))),
                "type": str(item.get("localType") or ("CLOUD" if source == "cloud" else "LOCAL")),
                "encrypted": bool(item.get("crypt")),
            })
        segments.sort(key=lambda x: x["start_ms"])
        return {
            "ok": True,
            "camera_id": camera_id,
            "date": date_str,
            "source": source,
            "count": len(segments),
            "segments": segments,
        }

    # --- Alarms & Events (P3) ---
    async def sync_alarms(self, local_cameras: tuple[Any, ...]) -> list[dict[str, Any]]:
        """Pull recent cloud alarms (last 24h) and store deduplicated events."""
        if not self.configured:
            return []
        self.bind_cameras(local_cameras)
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - 24 * 3600 * 1000
        cam_names = {c.camera_id: c.name for c in local_cameras}
        newly_recorded: list[dict[str, Any]] = []
        for cid, sn in self._cam_serial_map.items():
            res = await self.api_call(
                "/api/lapp/alarm/device/list",
                {
                    "deviceSerial": sn,
                    "startTime": start_ms,
                    "endTime": now_ms,
                    "alarmType": -1,
                    "status": 2,
                    "pageStart": 0,
                    "pageSize": 15,
                },
                allow_error=True,
            )
            if str(res.get("code")) != "200" or not isinstance(res.get("data"), list):
                continue
            cname = cam_names.get(cid, cid)
            for item in res["data"]:
                if not isinstance(item, dict):
                    continue
                alarm_id = str(item.get("alarmId") or "")
                if not alarm_id:
                    continue
                atype = int(item.get("alarmType") or 0)
                label = ALARM_TYPE_LABELS.get(atype, item.get("alarmName") or f"安防告警({atype})")
                ts_ms = item.get("alarmTime")
                occ = (
                    datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=SHANGHAI_TZ).isoformat(timespec="seconds")
                    if ts_ms
                    else _now_iso()
                )
                ev = self.store.record_event(
                    event_key=f"cloud_alarm:{alarm_id}",
                    camera_id=cid,
                    camera_name=cname,
                    event_type="human_detected" if atype in (10000, 10011, 10035) else "motion_detected",
                    severity="warning",
                    summary=f"{cname}：{label}",
                    occurred_at=occ,
                    source="cloud_alarm",
                    raw={"alarmType": atype, "alarmId": alarm_id, "channelNo": item.get("channelNo", 1)},
                )
                if ev:
                    newly_recorded.append(ev)
        return newly_recorded

    async def stop_all_watchdogs(self) -> None:
        for cid, task in list(self._ptz_watchdogs.items()):
            if not task.done():
                task.cancel()
        self._ptz_watchdogs.clear()
