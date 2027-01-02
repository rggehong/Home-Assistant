"""Local 0700/0600 visitor media cache, SSRF host allowlist, and retention manager (LOCK-P4)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from app.core.logging import get_logger
from app.smart_lock.mjif import (
    ALLOWED_ROTATIONS,
    MAX_MEDIA_BYTES,
    THUMBNAIL_MAX_WIDTH,
    extract_first_keyframe,
    generate_thumbnail_with_ffmpeg,
    normalize_jpeg_with_ffmpeg,
)
from app.smart_lock.models import SmartLockError, iso_utc, parse_iso_dt, utc_now
from app.smart_lock.store import SmartLockStore

logger = get_logger("smart_lock.media")

ALLOWED_MEDIA_HOST_SUFFIXES: Final[tuple[str, ...]] = (
    "kwicdn.com",
    "kiwik.cn",
    "kiwiot.com",
    "aliyuncs.com",
    "myqcloud.com",
    "qcloud.com",
    "bcebos.com",
)
# Support V2 {0, 7, 15, 30} plus legacy 14 for backward compatibility with existing DB rows.
ALLOWED_RETENTION_DAYS: Final[tuple[int, ...]] = (0, 7, 14, 15, 30)
UI_RETENTION_DAYS: Final[tuple[int, ...]] = (0, 7, 15, 30)
DEFAULT_RETENTION_DAYS: Final[int] = 7
EPHEMERAL_ZERO_GRACE_SECONDS: Final[int] = 300
DEFAULT_MAX_FILES: Final[int] = 200
DEFAULT_MAX_BYTES: Final[int] = 100 * 1024 * 1024

MEDIA_ID_RE = re.compile(r"^[a-f0-9]{24,32}$")
_SAFE_DIR_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _ensure_dir_0700(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)


def _write_atomic_0600(path: Path, raw_bytes: bytes) -> None:
    _ensure_dir_0700(path.parent)
    tmp = path.with_suffix(f"{path.suffix}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw_bytes)
    except Exception:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    os.replace(tmp, path)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def validate_media_url(
    url: str,
    *,
    allowed_suffixes: tuple[str, ...] = ALLOWED_MEDIA_HOST_SUFFIXES,
) -> str:
    """Enforce strict HTTPS + host allowlist and reject private/loopback/raw IP URLs.

    NEVER includes the rejected URL or hostname in error details or logs.
    """
    raw = str(url or "").strip()
    if not raw:
        raise SmartLockError("媒体地址为空", code="MEDIA_URL_FORBIDDEN", status_code=403)

    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise SmartLockError("仅允许通过 HTTPS 下载访客媒体", code="MEDIA_URL_FORBIDDEN", status_code=403)
    if parsed.username is not None or parsed.password is not None:
        raise SmartLockError("媒体地址不允许包含认证信息", code="MEDIA_URL_FORBIDDEN", status_code=403)

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in ("localhost", "localhost.localdomain"):
        raise SmartLockError("不允许的媒体下载地址", code="MEDIA_URL_FORBIDDEN", status_code=403)

    # Reject any raw IPv4/IPv6 literal (private, loopback, link-local, public)
    is_ip_literal = False
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        is_ip_literal = True
    if is_ip_literal:
        raise SmartLockError("媒体下载禁止使用 IP 地址", code="MEDIA_URL_FORBIDDEN", status_code=403)

    if not any(host == suffix or host.endswith("." + suffix) for suffix in allowed_suffixes):
        raise SmartLockError("不允许的媒体下载域名", code="MEDIA_URL_FORBIDDEN", status_code=403)

    return raw


def _safe_device_segment(device_id: str) -> str:
    cleaned = _SAFE_DIR_RE.sub("_", str(device_id or "lock").strip()).strip("_")
    return (cleaned or "lock")[:48]


def compute_upstream_hash(device_id: str, upstream_key: str) -> str:
    """Hash stable device + upstream path/key (stripping volatile signed query strings)."""
    raw = str(upstream_key or "").strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        parts = urlsplit(raw)
        stable = f"{(parts.hostname or '').lower()}{parts.path}"
    else:
        stable = raw
    return hashlib.sha256(f"{device_id}|{stable}".encode("utf-8")).hexdigest()[:32]


def format_media_item(row: dict[str, Any]) -> dict[str, Any]:
    media_id = str(row["media_id"])
    captured_at = row.get("captured_at")
    rot = int(row.get("rotation") or 0) % 360
    url = f"/api/lock/media/{media_id}?r={rot}" if rot else f"/api/lock/media/{media_id}"
    thumb_url = f"/api/lock/media/{media_id}?thumb=1&r={rot}" if rot else f"/api/lock/media/{media_id}?thumb=1"
    return {
        "media_id": media_id,
        "device_id": row["device_id"],
        "event_id": row.get("event_id"),
        "event_type": row.get("event_type") or "",
        "source_type": row["source_type"],
        "captured_at": captured_at,
        "event_occurred_at": row.get("event_occurred_at") or captured_at,
        "created_at": row["created_at"],
        "mime_type": row.get("mime_type") or "image/jpeg",
        "size_bytes": int(row.get("size_bytes") or 0),
        "width": row.get("width"),
        "height": row.get("height"),
        "rotation": rot,
        "url": url,
        "thumb_url": thumb_url,
        "event_title": row.get("event_title") or "",
        "actor_name": row.get("actor_name") or "",
        "fetch_status": row.get("fetch_status") or "ready",
    }


class LockMediaManager:
    """Manages local 0700/0600 encrypted-origin visitor snapshots, MJIF extraction, and TTL pruning."""

    def __init__(self, store: SmartLockStore, media_dir: Path | None = None) -> None:
        self.store = store
        self.media_dir = Path(media_dir) if media_dir is not None else (store.db_path.parent / "lock_media")
        _ensure_dir_0700(self.media_dir)

    @staticmethod
    def validate_media_id(media_id: str) -> str:
        clean = str(media_id or "").strip().lower()
        if not MEDIA_ID_RE.fullmatch(clean):
            raise SmartLockError("无效的媒体 ID", code="INVALID_MEDIA_ID", status_code=400)
        return clean

    def _resolve_safe_path(self, file_relpath: str) -> Path:
        root = self.media_dir.resolve()
        candidate = (self.media_dir / file_relpath).resolve()
        if not candidate.is_relative_to(root) or candidate == root:
            raise SmartLockError("非法媒体路径", code="INVALID_MEDIA_PATH", status_code=403)
        return candidate

    def _resolve_rotation(self, rotation: int | None) -> int:
        if rotation is None:
            rot = int(self.store.get_media_settings().get("rotation", 0))
        else:
            rot = int(rotation)
        if rot not in ALLOWED_ROTATIONS:
            raise ValueError("rotation 必须为 0、90、180 或 270")
        return rot

    async def _persist_normalized_jpeg(
        self,
        *,
        device_id: str,
        raw_jpeg: bytes,
        source_type: str,
        event_id: str | None = None,
        event_type: str = "",
        captured_at: str | None = None,
        event_occurred_at: str | None = None,
        event_title: str = "",
        actor_name: str = "",
        fetch_status: str = "ready",
        upstream_hash: str = "",
        rotation: int | None = None,
        ephemeral: bool = False,
    ) -> dict[str, Any]:
        clean_hash = str(upstream_hash or "").strip() or None
        if clean_hash:
            existing = self.store.get_media_by_upstream_hash(device_id, clean_hash)
            if existing is not None:
                if (event_id and not existing.get("event_id")) or (actor_name and not existing.get("actor_name")):
                    updated_existing = self.store.update_media_event_link(
                        str(existing["media_id"]),
                        event_id=str(event_id) if event_id is not None else None,
                        actor_name=str(actor_name or "").strip()[:64],
                        event_occurred_at=event_occurred_at or captured_at,
                    )
                    if updated_existing is not None:
                        existing = updated_existing
                return format_media_item(existing)

        rot = self._resolve_rotation(rotation)
        out_bytes, width, height = await normalize_jpeg_with_ffmpeg(raw_jpeg, rotation=rot)
        thumb_bytes = await generate_thumbnail_with_ffmpeg(out_bytes, max_width=THUMBNAIL_MAX_WIDTH)

        media_id = secrets.token_hex(16)
        safe_dev = _safe_device_segment(device_id)
        relpath = f"{safe_dev}/{media_id}.jpg"
        thumb_relpath = f"{safe_dev}/{media_id}_thumb.jpg"
        target_path = self._resolve_safe_path(relpath)
        thumb_path = self._resolve_safe_path(thumb_relpath)

        await asyncio.to_thread(_write_atomic_0600, target_path, out_bytes)
        await asyncio.to_thread(_write_atomic_0600, thumb_path, thumb_bytes)

        created_at = iso_utc()
        occ = event_occurred_at or captured_at or created_at
        row = self.store.insert_media(
            media_id=media_id,
            device_id=device_id,
            event_id=str(event_id) if event_id is not None else None,
            event_type=str(event_type or "").strip()[:64],
            source_type=source_type,
            captured_at=captured_at or created_at,
            event_occurred_at=occ,
            created_at=created_at,
            mime_type="image/jpeg",
            size_bytes=len(out_bytes),
            width=width,
            height=height,
            rotation=rot,
            file_relpath=relpath,
            thumb_relpath=thumb_relpath,
            event_title=str(event_title or "").strip()[:120],
            actor_name=str(actor_name or "").strip()[:64],
            fetch_status=str(fetch_status or "ready").strip()[:24],
            upstream_hash=clean_hash,
        )

        # If a race caused UNIQUE(device_id, upstream_hash) hit, remove the newly written duplicate files.
        if row["media_id"] != media_id:
            self.delete_media_file(relpath)
            self.delete_media_file(thumb_relpath)
        elif not ephemeral:
            self.enforce_retention()

        return format_media_item(row)

    async def ingest_jpeg(
        self,
        *,
        device_id: str,
        raw_jpeg: bytes,
        event_id: str | None = None,
        event_type: str = "",
        captured_at: str | None = None,
        event_occurred_at: str | None = None,
        event_title: str = "",
        actor_name: str = "",
        fetch_status: str = "ready",
        upstream_hash: str = "",
        rotation: int | None = None,
        ephemeral: bool = False,
    ) -> dict[str, Any]:
        """Validate, normalize/rotate, thumbnail, cache (0600), and index a direct JPEG snapshot."""
        return await self._persist_normalized_jpeg(
            device_id=device_id,
            raw_jpeg=raw_jpeg,
            source_type="image",
            event_id=event_id,
            event_type=event_type,
            captured_at=captured_at,
            event_occurred_at=event_occurred_at,
            event_title=event_title,
            actor_name=actor_name,
            fetch_status=fetch_status,
            upstream_hash=upstream_hash,
            rotation=rotation,
            ephemeral=ephemeral,
        )

    async def ingest_mjif(
        self,
        *,
        device_id: str,
        raw_mjif: bytes,
        secret: str,
        event_id: str | None = None,
        event_type: str = "",
        captured_at: str | None = None,
        event_occurred_at: str | None = None,
        event_title: str = "",
        actor_name: str = "",
        fetch_status: str = "ready",
        upstream_hash: str = "",
        rotation: int | None = None,
        ephemeral: bool = False,
    ) -> dict[str, Any]:
        """Decrypt the first I-frame from a .mjif clip, normalize/rotate, thumbnail, cache (0600), and index."""
        clean_hash = str(upstream_hash or "").strip() or None
        if clean_hash:
            existing = self.store.get_media_by_upstream_hash(device_id, clean_hash)
            if existing is not None:
                if (event_id and not existing.get("event_id")) or (actor_name and not existing.get("actor_name")):
                    updated_existing = self.store.update_media_event_link(
                        str(existing["media_id"]),
                        event_id=str(event_id) if event_id is not None else None,
                        actor_name=str(actor_name or "").strip()[:64],
                        event_occurred_at=event_occurred_at or captured_at,
                    )
                    if updated_existing is not None:
                        existing = updated_existing
                return format_media_item(existing)

        keyframe_jpeg = await asyncio.to_thread(extract_first_keyframe, raw_mjif, secret)
        return await self._persist_normalized_jpeg(
            device_id=device_id,
            raw_jpeg=keyframe_jpeg,
            source_type="mjif_keyframe",
            event_id=event_id,
            event_type=event_type,
            captured_at=captured_at,
            event_occurred_at=event_occurred_at,
            event_title=event_title,
            actor_name=actor_name,
            fetch_status=fetch_status,
            upstream_hash=clean_hash or "",
            rotation=rotation,
            ephemeral=ephemeral,
        )

    def read_media_bytes(self, media_id: str, *, thumb: bool = False) -> tuple[bytes, str] | None:
        """Read locally cached media (or thumbnail) bytes by strict media_id."""
        clean = str(media_id or "").strip().lower()
        if not MEDIA_ID_RE.fullmatch(clean):
            return None
        row = self.store.get_media(clean)
        if row is None:
            return None

        mime = str(row.get("mime_type") or "image/jpeg")
        if thumb:
            thumb_rel = str(row.get("thumb_relpath") or "").strip()
            if thumb_rel:
                with contextlib.suppress(SmartLockError, OSError):
                    tpath = self._resolve_safe_path(thumb_rel)
                    if tpath.exists() and tpath.is_file():
                        return tpath.read_bytes(), mime

        try:
            path = self._resolve_safe_path(row["file_relpath"])
        except SmartLockError:
            return None
        if not path.exists() or not path.is_file():
            return None
        try:
            return path.read_bytes(), mime
        except OSError as exc:
            logger.warning("lock media read failed: %s", type(exc).__name__)
            return None

    def delete_media_file(self, file_relpath: str) -> bool:
        """Safely unlink a cached media file inside media_dir."""
        if not file_relpath:
            return False
        try:
            path = self._resolve_safe_path(file_relpath)
        except SmartLockError:
            return False
        if not path.exists():
            return False
        try:
            path.unlink()
            return True
        except OSError as exc:
            logger.warning("lock media unlink failed: %s", type(exc).__name__)
            return False

    def delete_media(self, media_id: str) -> bool:
        """Delete a media record from SQLite and remove its local full + thumbnail files."""
        clean = str(media_id or "").strip().lower()
        if not MEDIA_ID_RE.fullmatch(clean):
            return False
        deleted_row = self.store.delete_media(clean)
        if deleted_row is None:
            return False
        self.delete_media_file(str(deleted_row.get("file_relpath") or ""))
        self.delete_media_file(str(deleted_row.get("thumb_relpath") or ""))
        return True

    async def rotate_cached_media(self, media_id: str, rotation: int) -> dict[str, Any] | None:
        """Apply clockwise rotation (0/90/180/270) to an already cached JPEG and regenerate thumbnail."""
        clean = self.validate_media_id(media_id)
        rot = self._resolve_rotation(rotation)
        row = self.store.get_media(clean)
        if row is None:
            return None
        path = self._resolve_safe_path(row["file_relpath"])
        if not path.exists() or not path.is_file():
            return None

        current_bytes = await asyncio.to_thread(path.read_bytes)
        out_bytes, width, height = await normalize_jpeg_with_ffmpeg(current_bytes, rotation=rot)
        thumb_bytes = await generate_thumbnail_with_ffmpeg(out_bytes, max_width=THUMBNAIL_MAX_WIDTH)
        await asyncio.to_thread(_write_atomic_0600, path, out_bytes)

        thumb_rel = str(row.get("thumb_relpath") or "").strip()
        if not thumb_rel:
            thumb_rel = f"{_safe_device_segment(row['device_id'])}/{clean}_thumb.jpg"
        thumb_path = self._resolve_safe_path(thumb_rel)
        await asyncio.to_thread(_write_atomic_0600, thumb_path, thumb_bytes)

        new_total_rot = (int(row.get("rotation") or 0) + rot) % 360
        updated = self.store.update_media_transform(
            clean,
            rotation=new_total_rot,
            size_bytes=len(out_bytes),
            width=width,
            height=height,
            thumb_relpath=thumb_rel,
        )
        return format_media_item(updated) if updated is not None else None

    async def reorient_all_cached_media(self, target_rotation: int) -> int:
        """Rotate all cached local media files and thumbnails to match ``target_rotation``."""
        target = self._resolve_rotation(target_rotation)
        rows = self.store.list_all_media_for_retention()
        rotated_count = 0
        for row in rows:
            current = int(row.get("rotation") or 0) % 360
            delta = (target - current) % 360
            if delta == 0:
                continue
            try:
                res = await self.rotate_cached_media(str(row["media_id"]), delta)
                if res is not None:
                    rotated_count += 1
            except Exception as exc:
                logger.warning(
                    "reorient cached lock media failed: media_id=%s err=%s",
                    row.get("media_id"),
                    type(exc).__name__,
                )
        return rotated_count

    def enforce_retention(
        self,
        retention_days: int | None = None,
        *,
        max_files: int = DEFAULT_MAX_FILES,
        max_bytes: int = DEFAULT_MAX_BYTES,
        purge_all_on_zero: bool = False,
    ) -> int:
        """Purge expired media older than retention_days, then enforce LRU file/byte caps.

        When ``retention_days == 0`` (long-term local persistence disabled), ``purge_all_on_zero=True``
        purges all stored files immediately, while background calls purge anything older than
        ``EPHEMERAL_ZERO_GRACE_SECONDS`` so active live doorbell previews remain viewable.
        """
        if retention_days is None:
            days = int(self.store.get_media_settings().get("retention_days", DEFAULT_RETENTION_DAYS))
        else:
            days = int(retention_days)
        if days not in ALLOWED_RETENTION_DAYS:
            raise ValueError("retention_days 必须为 0、7、15 或 30")

        now_dt = utc_now()
        if days == 0:
            cutoff_dt = now_dt if purge_all_on_zero else (now_dt - timedelta(seconds=EPHEMERAL_ZERO_GRACE_SECONDS))
        else:
            cutoff_dt = now_dt - timedelta(days=days)
        all_rows = self.store.list_all_media_for_retention()

        to_purge: list[dict[str, Any]] = []
        kept_count = 0
        kept_bytes = 0

        for row in all_rows:
            created_dt = parse_iso_dt(row.get("created_at"))
            expired = (days == 0 and purge_all_on_zero) or (created_dt is not None and created_dt < cutoff_dt)
            size_b = max(0, int(row.get("size_bytes") or 0))
            if expired:
                to_purge.append(row)
                continue
            if kept_count >= max(1, int(max_files)) or (kept_bytes + size_b) > max(1, int(max_bytes)):
                to_purge.append(row)
                continue
            kept_count += 1
            kept_bytes += size_b

        if not to_purge:
            return 0

        purge_ids = [str(r["media_id"]) for r in to_purge]
        self.store.delete_media_batch(purge_ids)
        for row in to_purge:
            self.delete_media_file(str(row.get("file_relpath") or ""))
            self.delete_media_file(str(row.get("thumb_relpath") or ""))

        return len(to_purge)
