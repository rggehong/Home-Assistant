"""SQLite WAL persistence for SmartHome Smart Lock Center (data/smart_lock.db)."""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.smart_lock.models import (
    ConnectionState,
    DoorState,
    LockState,
    NormalizedLockEvent,
    iso_utc,
    utc_now,
)

logger = get_logger("smart_lock.store")


def _chmod_0600(path: Path) -> None:
    if path.exists():
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)


class SmartLockStore:
    """Thread-safe SQLite WAL store for lock devices, users, events, media, calls, and WS health."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (settings.data_dir / "smart_lock.db")
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        _chmod_0600(self.db_path)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS lock_devices (
                    device_id TEXT PRIMARY KEY,
                    vendor_did TEXT NOT NULL UNIQUE,
                    group_id TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL,
                    brand TEXT NOT NULL DEFAULT 'xingyueshen_kiwiot',
                    model TEXT NOT NULL DEFAULT '',
                    product_id TEXT NOT NULL DEFAULT '',
                    product_key TEXT NOT NULL DEFAULT '',
                    verify_flag INTEGER,
                    firmware_version TEXT NOT NULL DEFAULT '',
                    connection_state TEXT NOT NULL DEFAULT 'unknown',
                    lock_state TEXT NOT NULL DEFAULT 'unknown',
                    lock_state_source TEXT NOT NULL DEFAULT 'event_inferred',
                    door_state TEXT NOT NULL DEFAULT 'unknown',
                    battery_pct INTEGER,
                    low_battery INTEGER,
                    capabilities_json TEXT NOT NULL DEFAULT '{}',
                    last_event_at TEXT,
                    last_event_type TEXT,
                    last_auth_method TEXT,
                    last_direction TEXT,
                    last_live_event_at TEXT,
                    ws_connected INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lock_users (
                    device_id TEXT NOT NULL,
                    auth_method TEXT NOT NULL,
                    user_slot_id TEXT NOT NULL,
                    vendor_alias TEXT NOT NULL DEFAULT '',
                    local_nickname TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'member',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (device_id, auth_method, user_slot_id),
                    FOREIGN KEY (device_id) REFERENCES lock_devices(device_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS lock_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    dedup_key TEXT NOT NULL,
                    vendor_event_id TEXT NOT NULL DEFAULT '',
                    vendor_event_name TEXT NOT NULL,
                    vendor_level TEXT NOT NULL DEFAULT 'INFO',
                    normalized_type TEXT NOT NULL,
                    auth_method TEXT NOT NULL DEFAULT 'UNKNOWN',
                    direction TEXT NOT NULL DEFAULT 'unknown',
                    user_slot_id TEXT NOT NULL DEFAULT '',
                    user_display_name TEXT NOT NULL DEFAULT '',
                    is_backfill INTEGER NOT NULL DEFAULT 0,
                    is_out_of_order INTEGER NOT NULL DEFAULT 0,
                    has_image INTEGER NOT NULL DEFAULT 0,
                    has_media INTEGER NOT NULL DEFAULT 0,
                    stream_id TEXT NOT NULL DEFAULT '',
                    event_created_at TEXT,
                    platform_received_at TEXT NOT NULL,
                    latency_ms REAL,
                    state_delta_json TEXT NOT NULL DEFAULT '{}',
                    sanitized_payload_json TEXT NOT NULL DEFAULT '{}',
                    UNIQUE (device_id, dedup_key),
                    FOREIGN KEY (device_id) REFERENCES lock_devices(device_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_lock_events_device_time
                    ON lock_events(device_id, event_created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_lock_events_type_time
                    ON lock_events(normalized_type, platform_received_at DESC);

                CREATE TABLE IF NOT EXISTS lock_ws_health (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event TEXT NOT NULL,
                    close_code TEXT NOT NULL DEFAULT '',
                    backoff_sec REAL NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT '',
                    occurred_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lock_ws_health_time
                    ON lock_ws_health(id DESC);

                CREATE TABLE IF NOT EXISTS lock_media (
                    media_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    event_id TEXT,
                    event_type TEXT,
                    source_type TEXT NOT NULL,
                    captured_at TEXT,
                    created_at TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT 'image/jpeg',
                    size_bytes INTEGER NOT NULL,
                    width INTEGER,
                    height INTEGER,
                    rotation INTEGER NOT NULL DEFAULT 0,
                    file_relpath TEXT NOT NULL,
                    event_title TEXT,
                    upstream_hash TEXT,
                    UNIQUE (device_id, upstream_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_lock_media_device_time
                    ON lock_media(device_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_lock_media_event
                    ON lock_media(event_id);

                CREATE TABLE IF NOT EXISTS lock_media_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    rotation INTEGER NOT NULL DEFAULT 0,
                    retention_days INTEGER NOT NULL DEFAULT 14,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lock_doorbell_calls (
                    call_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    event_id TEXT,
                    state TEXT NOT NULL,
                    triggered_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    resolved_at TEXT,
                    resolution TEXT,
                    handled_by TEXT,
                    media_id TEXT,
                    snapshot_captured_at TEXT,
                    ws_epoch_id TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_lock_calls_state_exp
                    ON lock_doorbell_calls(state, expires_at DESC);
                """
            )
            conn.commit()
        for suffix in ("", "-wal", "-shm"):
            _chmod_0600(Path(f"{self.db_path}{suffix}"))

    @staticmethod
    def _device_row_to_dict(row: sqlite3.Row, *, include_vendor_did: bool = False) -> dict[str, Any]:
        caps = {}
        raw_caps = row["capabilities_json"]
        if raw_caps:
            with contextlib.suppress(ValueError, TypeError):
                parsed = json.loads(raw_caps)
                if isinstance(parsed, dict):
                    caps = parsed
        out: dict[str, Any] = {
            "device_id": row["device_id"],
            "group_name": row["group_name"],
            "name": row["name"],
            "brand": row["brand"],
            "model": row["model"],
            "product_id": row["product_id"],
            "product_key": row["product_key"],
            "verify": None if row["verify_flag"] is None else bool(row["verify_flag"]),
            "firmware_version": row["firmware_version"],
            "connection_state": row["connection_state"],
            "lock_state": row["lock_state"],
            "lock_state_source": row["lock_state_source"],
            "door_state": row["door_state"],
            "battery_pct": row["battery_pct"],
            "low_battery": None if row["low_battery"] is None else bool(row["low_battery"]),
            "capabilities": caps,
            "last_event_at": row["last_event_at"],
            "last_event_type": row["last_event_type"],
            "last_auth_method": row["last_auth_method"],
            "last_direction": row["last_direction"],
            "last_live_event_at": row["last_live_event_at"],
            "ws_connected": bool(row["ws_connected"]),
            "read_only": True,
            "updated_at": row["updated_at"],
        }
        if include_vendor_did:
            out["vendor_did"] = row["vendor_did"]
        return out

    @staticmethod
    def _user_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        local_nick = row["local_nickname"] or ""
        vendor_alias = row["vendor_alias"] or ""
        return {
            "device_id": row["device_id"],
            "auth_method": row["auth_method"],
            "user_slot_id": row["user_slot_id"],
            "vendor_alias": vendor_alias,
            "local_nickname": local_nick,
            "display_name": local_nick or vendor_alias or f"{row['auth_method']}#{row['user_slot_id']}",
            "role": row["role"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _event_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        delta: dict[str, Any] = {}
        payload: dict[str, Any] = {}
        with contextlib.suppress(ValueError, TypeError):
            parsed_d = json.loads(row["state_delta_json"] or "{}")
            if isinstance(parsed_d, dict):
                delta = parsed_d
        with contextlib.suppress(ValueError, TypeError):
            parsed_p = json.loads(row["sanitized_payload_json"] or "{}")
            if isinstance(parsed_p, dict):
                payload = parsed_p
        return {
            "id": row["id"],
            "device_id": row["device_id"],
            "vendor_event_name": row["vendor_event_name"],
            "vendor_level": row["vendor_level"],
            "normalized_type": row["normalized_type"],
            "auth_method": row["auth_method"],
            "direction": row["direction"],
            "user_slot_id": row["user_slot_id"],
            "user_display_name": row["user_display_name"],
            "is_backfill": bool(row["is_backfill"]),
            "is_out_of_order": bool(row["is_out_of_order"]),
            "has_image": bool(row["has_image"]),
            "has_media": bool(row["has_media"]),
            "stream_id": row["stream_id"],
            "event_created_at": row["event_created_at"],
            "platform_received_at": row["platform_received_at"],
            "latency_ms": row["latency_ms"],
            "state_delta": delta,
            "sanitized_payload": payload,
        }

    @staticmethod
    def _media_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "media_id": row["media_id"],
            "device_id": row["device_id"],
            "event_id": row["event_id"],
            "event_type": row["event_type"] or "",
            "source_type": row["source_type"],
            "captured_at": row["captured_at"],
            "created_at": row["created_at"],
            "mime_type": row["mime_type"] or "image/jpeg",
            "size_bytes": int(row["size_bytes"] or 0),
            "width": row["width"],
            "height": row["height"],
            "rotation": int(row["rotation"] or 0),
            "file_relpath": row["file_relpath"],
            "event_title": row["event_title"] or "",
            "upstream_hash": row["upstream_hash"],
        }

    @staticmethod
    def _call_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "call_id": row["call_id"],
            "device_id": row["device_id"],
            "device_name": row["device_name"],
            "event_id": row["event_id"],
            "state": row["state"],
            "triggered_at": row["triggered_at"],
            "expires_at": row["expires_at"],
            "resolved_at": row["resolved_at"],
            "resolution": row["resolution"],
            "handled_by": row["handled_by"],
            "media_id": row["media_id"],
            "snapshot_captured_at": row["snapshot_captured_at"],
            "ws_epoch_id": row["ws_epoch_id"],
        }

    def upsert_device(
        self,
        *,
        device_id: str,
        vendor_did: str,
        group_id: str,
        group_name: str,
        name: str,
        brand: str = "xingyueshen_kiwiot",
        model: str = "",
        product_id: str = "",
        product_key: str = "",
        verify_flag: bool | None = None,
        firmware_version: str = "",
        connection_state: str = ConnectionState.UNKNOWN.value,
        battery_pct: int | None = None,
        low_battery: bool | None = None,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = iso_utc()
        caps_json = json.dumps(capabilities or {"read_only": True}, ensure_ascii=False)
        vf = None if verify_flag is None else int(bool(verify_flag))
        lb = None if low_battery is None else int(bool(low_battery))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_devices (
                    device_id, vendor_did, group_id, group_name, name, brand, model,
                    product_id, product_key, verify_flag, firmware_version,
                    connection_state, lock_state, lock_state_source, door_state,
                    battery_pct, low_battery, capabilities_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'event_inferred', ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    vendor_did=excluded.vendor_did,
                    group_id=excluded.group_id,
                    group_name=excluded.group_name,
                    name=excluded.name,
                    brand=excluded.brand,
                    model=CASE WHEN excluded.model != '' THEN excluded.model ELSE lock_devices.model END,
                    product_id=CASE WHEN excluded.product_id != '' THEN excluded.product_id ELSE lock_devices.product_id END,
                    product_key=CASE WHEN excluded.product_key != '' THEN excluded.product_key ELSE lock_devices.product_key END,
                    verify_flag=COALESCE(excluded.verify_flag, lock_devices.verify_flag),
                    firmware_version=CASE WHEN excluded.firmware_version != '' THEN excluded.firmware_version ELSE lock_devices.firmware_version END,
                    connection_state=CASE
                        WHEN excluded.connection_state != 'unknown' THEN excluded.connection_state
                        ELSE lock_devices.connection_state
                    END,
                    battery_pct=COALESCE(excluded.battery_pct, lock_devices.battery_pct),
                    low_battery=COALESCE(excluded.low_battery, lock_devices.low_battery),
                    capabilities_json=excluded.capabilities_json,
                    updated_at=excluded.updated_at
                """,
                (
                    device_id,
                    vendor_did,
                    group_id,
                    group_name,
                    name,
                    brand,
                    model,
                    product_id,
                    product_key,
                    vf,
                    firmware_version,
                    connection_state,
                    LockState.UNKNOWN.value,
                    DoorState.UNKNOWN.value,
                    battery_pct,
                    lb,
                    caps_json,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row)

    def update_device_state(
        self,
        device_id: str,
        *,
        connection_state: str | None = None,
        lock_state: str | None = None,
        lock_state_source: str | None = None,
        door_state: str | None = None,
        battery_pct: int | None = None,
        low_battery: bool | None = None,
        last_event_at: str | None = None,
        last_event_type: str | None = None,
        last_auth_method: str | None = None,
        last_direction: str | None = None,
        last_live_event_at: str | None = None,
        ws_connected: bool | None = None,
    ) -> dict[str, Any] | None:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [iso_utc()]
        mapping = (
            ("connection_state", connection_state),
            ("lock_state", lock_state),
            ("lock_state_source", lock_state_source),
            ("door_state", door_state),
            ("battery_pct", battery_pct),
            ("low_battery", None if low_battery is None else int(bool(low_battery))),
            ("last_event_at", last_event_at),
            ("last_event_type", last_event_type),
            ("last_auth_method", last_auth_method),
            ("last_direction", last_direction),
            ("last_live_event_at", last_live_event_at),
            ("ws_connected", None if ws_connected is None else int(bool(ws_connected))),
        )
        for col, val in mapping:
            if val is not None:
                updates.append(f"{col} = ?")
                params.append(val)
        params.append(device_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE lock_devices SET {', '.join(updates)} WHERE device_id = ?", params)
            conn.commit()
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row) if row is not None else None

    def set_all_ws_connected(self, connected: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE lock_devices SET ws_connected = ?, updated_at = ?",
                (int(bool(connected)), iso_utc()),
            )
            conn.commit()

    def list_devices(self, *, include_vendor_did: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM lock_devices ORDER BY name ASC, device_id ASC").fetchall()
            return [self._device_row_to_dict(r, include_vendor_did=include_vendor_did) for r in rows]

    def get_device(self, device_id: str, *, include_vendor_did: bool = False) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row, include_vendor_did=include_vendor_did) if row is not None else None

    def get_device_by_vendor_did(self, vendor_did: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_devices WHERE vendor_did = ?", (vendor_did,)).fetchone()
            return self._device_row_to_dict(row, include_vendor_did=True) if row is not None else None

    def upsert_users(self, device_id: str, users: list[dict[str, Any]]) -> int:
        """Upsert lock users while preserving user-defined `local_nickname`."""
        now = iso_utc()
        count = 0
        with self._lock, self._connect() as conn:
            for u in users:
                auth_method = str(u.get("auth_method") or "UNKNOWN").strip().upper()
                slot_id = str(u.get("user_slot_id") if u.get("user_slot_id") is not None else "").strip()
                if not slot_id:
                    continue
                vendor_alias = str(u.get("vendor_alias") or "").strip()[:64]
                role = str(u.get("role") or "member").strip()[:32]
                conn.execute(
                    """
                    INSERT INTO lock_users (
                        device_id, auth_method, user_slot_id, vendor_alias, local_nickname, role, updated_at
                    ) VALUES (?, ?, ?, ?, '', ?, ?)
                    ON CONFLICT(device_id, auth_method, user_slot_id) DO UPDATE SET
                        vendor_alias=excluded.vendor_alias,
                        role=excluded.role,
                        updated_at=excluded.updated_at
                    """,
                    (device_id, auth_method, slot_id, vendor_alias, role, now),
                )
                count += 1
            conn.commit()
        return count

    def list_users(self, device_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM lock_users
                WHERE device_id = ?
                ORDER BY auth_method ASC, CAST(user_slot_id AS INTEGER) ASC, user_slot_id ASC
                """,
                (device_id,),
            ).fetchall()
            return [self._user_row_to_dict(r) for r in rows]

    def set_user_local_nickname(
        self,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        local_nickname: str,
    ) -> dict[str, Any] | None:
        """Update local-only friendly display name in SQLite (zero vendor cloud writes)."""
        norm_method = auth_method.strip().upper()
        norm_slot = user_slot_id.strip()
        clean_nick = local_nickname.strip()[:40]
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_users
                SET local_nickname = ?, updated_at = ?
                WHERE device_id = ? AND auth_method = ? AND user_slot_id = ?
                """,
                (clean_nick, now, device_id, norm_method, norm_slot),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT * FROM lock_users
                WHERE device_id = ? AND auth_method = ? AND user_slot_id = ?
                """,
                (device_id, norm_method, norm_slot),
            ).fetchone()
            return self._user_row_to_dict(row) if row is not None else None

    def resolve_user_display_name(
        self,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        fallback_alias: str = "",
    ) -> str:
        if not user_slot_id:
            return fallback_alias
        norm_method = auth_method.strip().upper()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT local_nickname, vendor_alias FROM lock_users
                WHERE device_id = ? AND auth_method = ? AND user_slot_id = ?
                """,
                (device_id, norm_method, user_slot_id.strip()),
            ).fetchone()
            if row is not None:
                if row["local_nickname"]:
                    return str(row["local_nickname"])
                if row["vendor_alias"]:
                    return str(row["vendor_alias"])
        return fallback_alias

    def insert_event(self, ev: NormalizedLockEvent) -> tuple[bool, int | None]:
        """Insert normalized event with DB-level UNIQUE(device_id, dedup_key) deduplication."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO lock_events (
                    device_id, dedup_key, vendor_event_id, vendor_event_name, vendor_level,
                    normalized_type, auth_method, direction, user_slot_id, user_display_name,
                    is_backfill, is_out_of_order, has_image, has_media, stream_id,
                    event_created_at, platform_received_at, latency_ms,
                    state_delta_json, sanitized_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev.device_id,
                    ev.dedup_key,
                    ev.vendor_event_id,
                    ev.vendor_event_name,
                    ev.vendor_level,
                    ev.normalized_type,
                    ev.auth_method,
                    ev.direction,
                    ev.user_slot_id,
                    ev.user_display_name,
                    int(bool(ev.is_backfill)),
                    int(bool(ev.is_out_of_order)),
                    int(bool(ev.has_image)),
                    int(bool(ev.has_media)),
                    ev.stream_id,
                    ev.event_created_at,
                    ev.platform_received_at,
                    ev.latency_ms,
                    json.dumps(ev.state_delta, ensure_ascii=False),
                    json.dumps(ev.sanitized_payload, ensure_ascii=False),
                ),
            )
            conn.commit()
            if cur.rowcount == 0:
                return False, None
            return True, cur.lastrowid

    def list_events(
        self,
        device_id: str | None = None,
        *,
        limit: int = 50,
        offset: int = 0,
        event_type: str | None = None,
        include_backfill: bool = True,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        if event_type:
            clauses.append("normalized_type = ?")
            params.append(event_type.strip())
        if not include_backfill:
            clauses.append("is_backfill = 0")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([safe_limit, safe_offset])
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM lock_events
                {where_sql}
                ORDER BY COALESCE(event_created_at, platform_received_at) DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
            return [self._event_row_to_dict(r) for r in rows]

    def recent_live_events(self, *, within_minutes: int = 15, limit: int = 50) -> list[dict[str, Any]]:
        cutoff = iso_utc(utc_now() - timedelta(minutes=max(1, within_minutes)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM lock_events
                WHERE is_backfill = 0 AND is_out_of_order = 0 AND platform_received_at >= ?
                ORDER BY platform_received_at DESC, id DESC
                LIMIT ?
                """,
                (cutoff, max(1, min(200, limit))),
            ).fetchall()
            return [self._event_row_to_dict(r) for r in rows]

    def record_ws_health(
        self,
        event: str,
        *,
        close_code: str = "",
        backoff_sec: float = 0.0,
        detail: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_ws_health (event, close_code, backoff_sec, detail, occurred_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (event[:40], str(close_code)[:32], float(backoff_sec), str(detail)[:160], iso_utc()),
            )
            conn.execute(
                """
                DELETE FROM lock_ws_health
                WHERE id NOT IN (SELECT id FROM lock_ws_health ORDER BY id DESC LIMIT 500)
                """
            )
            conn.commit()

    def list_ws_health(self, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lock_ws_health ORDER BY id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "event": r["event"],
                    "close_code": r["close_code"],
                    "backoff_sec": r["backoff_sec"],
                    "detail": r["detail"],
                    "occurred_at": r["occurred_at"],
                }
                for r in rows
            ]

    def prune_old_events(self, *, keep_days: int = 90, max_rows: int = 5000) -> int:
        cutoff = iso_utc(utc_now() - timedelta(days=max(1, keep_days)))
        with self._lock, self._connect() as conn:
            cur1 = conn.execute("DELETE FROM lock_events WHERE platform_received_at < ?", (cutoff,))
            cur2 = conn.execute(
                """
                DELETE FROM lock_events
                WHERE id NOT IN (SELECT id FROM lock_events ORDER BY id DESC LIMIT ?)
                """,
                (max(100, max_rows),),
            )
            conn.commit()
            return (cur1.rowcount or 0) + (cur2.rowcount or 0)

    # --- LOCK-P4: Visitor Media CRUD ---

    def insert_media(
        self,
        *,
        media_id: str,
        device_id: str,
        event_id: str | None = None,
        event_type: str = "",
        source_type: str = "image",
        captured_at: str | None = None,
        created_at: str | None = None,
        mime_type: str = "image/jpeg",
        size_bytes: int = 0,
        width: int | None = None,
        height: int | None = None,
        rotation: int = 0,
        file_relpath: str = "",
        event_title: str = "",
        upstream_hash: str | None = None,
    ) -> dict[str, Any]:
        now = created_at or iso_utc()
        clean_hash = str(upstream_hash).strip() if upstream_hash else None
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO lock_media (
                    media_id, device_id, event_id, event_type, source_type,
                    captured_at, created_at, mime_type, size_bytes,
                    width, height, rotation, file_relpath, event_title, upstream_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id,
                    device_id,
                    event_id,
                    event_type,
                    source_type,
                    captured_at or now,
                    now,
                    mime_type,
                    int(size_bytes),
                    width,
                    height,
                    int(rotation),
                    file_relpath,
                    event_title,
                    clean_hash,
                ),
            )
            conn.commit()
            if cur.rowcount == 0 and clean_hash is not None:
                existing = conn.execute(
                    "SELECT * FROM lock_media WHERE device_id = ? AND upstream_hash = ?",
                    (device_id, clean_hash),
                ).fetchone()
                if existing is not None:
                    return self._media_row_to_dict(existing)
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            return self._media_row_to_dict(row)

    def get_media(self, media_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            return self._media_row_to_dict(row) if row is not None else None

    def get_media_by_upstream_hash(self, device_id: str, upstream_hash: str) -> dict[str, Any] | None:
        if not upstream_hash:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lock_media WHERE device_id = ? AND upstream_hash = ?",
                (device_id, upstream_hash),
            ).fetchone()
            return self._media_row_to_dict(row) if row is not None else None

    def get_media_map_by_event_ids(self, event_ids: list[str]) -> dict[str, dict[str, Any]]:
        clean_ids = [str(eid) for eid in event_ids if eid]
        if not clean_ids:
            return {}
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM lock_media
                WHERE event_id IN ({placeholders})
                ORDER BY created_at DESC, media_id DESC
                """,
                clean_ids,
            ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                eid = str(r["event_id"] or "")
                if eid and eid not in out:
                    out[eid] = self._media_row_to_dict(r)
            return out

    def list_media(
        self,
        *,
        device_id: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        where_sql = "WHERE device_id = ?" if device_id else ""
        base_params: list[Any] = [device_id] if device_id else []
        with self._lock, self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM lock_media {where_sql}",
                base_params,
            ).fetchone()
            total = int(total_row["cnt"]) if total_row is not None else 0
            rows = conn.execute(
                f"""
                SELECT * FROM lock_media
                {where_sql}
                ORDER BY COALESCE(captured_at, created_at) DESC, created_at DESC, media_id DESC
                LIMIT ? OFFSET ?
                """,
                [*base_params, safe_limit, safe_offset],
            ).fetchall()
            return [self._media_row_to_dict(r) for r in rows], total

    def list_all_media_for_retention(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lock_media ORDER BY created_at DESC, media_id DESC"
            ).fetchall()
            return [self._media_row_to_dict(r) for r in rows]

    def update_media_transform(
        self,
        media_id: str,
        *,
        rotation: int,
        size_bytes: int,
        width: int | None,
        height: int | None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_media
                SET rotation = ?, size_bytes = ?, width = ?, height = ?
                WHERE media_id = ?
                """,
                (int(rotation), int(size_bytes), width, height, media_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            return self._media_row_to_dict(row) if row is not None else None

    def delete_media(self, media_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            if row is None:
                return None
            conn.execute("DELETE FROM lock_media WHERE media_id = ?", (media_id,))
            conn.commit()
            return self._media_row_to_dict(row)

    def delete_media_batch(self, media_ids: list[str]) -> int:
        clean_ids = [str(mid) for mid in media_ids if mid]
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"DELETE FROM lock_media WHERE media_id IN ({placeholders})", clean_ids)
            conn.commit()
            return cur.rowcount or 0

    # --- LOCK-P4: Media Settings CRUD ---

    def get_media_settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_media_settings WHERE id = 1").fetchone()
            if row is None:
                return {
                    "rotation": 0,
                    "retention_days": 14,
                    "updated_at": None,
                }
            return {
                "rotation": int(row["rotation"]),
                "retention_days": int(row["retention_days"]),
                "updated_at": row["updated_at"],
            }

    def update_media_settings(
        self,
        *,
        rotation: int | None = None,
        retention_days: int | None = None,
    ) -> dict[str, Any]:
        current = self.get_media_settings()
        new_rot = int(current["rotation"] if rotation is None else rotation)
        new_days = int(current["retention_days"] if retention_days is None else retention_days)
        now = iso_utc()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_media_settings (id, rotation, retention_days, updated_at)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    rotation = excluded.rotation,
                    retention_days = excluded.retention_days,
                    updated_at = excluded.updated_at
                """,
                (new_rot, new_days, now),
            )
            conn.commit()
        return {
            "rotation": new_rot,
            "retention_days": new_days,
            "updated_at": now,
        }

    # --- LOCK-P4: Doorbell Calls CRUD ---

    def create_doorbell_call(
        self,
        *,
        call_id: str,
        device_id: str,
        device_name: str,
        event_id: str | None = None,
        state: str = "ringing",
        triggered_at: str,
        expires_at: str,
        media_id: str | None = None,
        snapshot_captured_at: str | None = None,
        ws_epoch_id: str = "",
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_doorbell_calls (
                    call_id, device_id, device_name, event_id, state,
                    triggered_at, expires_at, resolved_at, resolution,
                    handled_by, media_id, snapshot_captured_at, ws_epoch_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?)
                """,
                (
                    call_id,
                    device_id,
                    device_name,
                    event_id,
                    state,
                    triggered_at,
                    expires_at,
                    media_id,
                    snapshot_captured_at,
                    ws_epoch_id,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row)

    def get_doorbell_call(self, call_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def get_active_call(self, now_iso: str | None = None) -> dict[str, Any] | None:
        now = now_iso or iso_utc()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM lock_doorbell_calls
                WHERE state = 'ringing' AND expires_at > ?
                ORDER BY triggered_at DESC, call_id DESC
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def expire_stale_calls(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        now = now_iso or iso_utc()
        with self._lock, self._connect() as conn:
            stale_rows = conn.execute(
                """
                SELECT * FROM lock_doorbell_calls
                WHERE state = 'ringing' AND expires_at <= ?
                """,
                (now,),
            ).fetchall()
            if not stale_rows:
                return []
            stale_ids = [str(r["call_id"]) for r in stale_rows]
            placeholders = ",".join("?" for _ in stale_ids)
            conn.execute(
                f"""
                UPDATE lock_doorbell_calls
                SET state = 'expired', resolved_at = ?, resolution = 'expired'
                WHERE call_id IN ({placeholders}) AND state = 'ringing'
                """,
                [now, *stale_ids],
            )
            conn.commit()
            updated_rows = conn.execute(
                f"SELECT * FROM lock_doorbell_calls WHERE call_id IN ({placeholders})",
                stale_ids,
            ).fetchall()
            return [self._call_row_to_dict(r) for r in updated_rows]

    def dismiss_call(
        self,
        call_id: str,
        actor_name: str = "",
        now_iso: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        """Idempotently dismiss a ringing doorbell call. Returns ``(call_dict, changed)``."""
        now = now_iso or iso_utc()
        clean_actor = str(actor_name or "").strip()[:64]
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            if existing is None:
                return None, False
            if existing["state"] != "ringing":
                return self._call_row_to_dict(existing), False
            conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'dismissed', resolved_at = ?, resolution = 'dismissed', handled_by = ?
                WHERE call_id = ? AND state = 'ringing'
                """,
                (now, clean_actor, call_id),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            return (self._call_row_to_dict(updated) if updated is not None else None), True

    def attach_media_to_call(
        self,
        call_id: str,
        media_id: str,
        captured_at: str | None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET media_id = ?, snapshot_captured_at = COALESCE(?, snapshot_captured_at)
                WHERE call_id = ?
                """,
                (media_id, captured_at, call_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None
