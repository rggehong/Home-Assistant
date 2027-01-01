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
    """Thread-safe SQLite WAL store for lock devices, users, events, and WS health."""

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
        device_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        event_type: str | None = None,
        include_backfill: bool = True,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        clauses = ["device_id = ?"]
        params: list[Any] = [device_id]
        if event_type:
            clauses.append("normalized_type = ?")
            params.append(event_type.strip())
        if not include_backfill:
            clauses.append("is_backfill = 0")
        params.extend([safe_limit, safe_offset])
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM lock_events
                WHERE {' AND '.join(clauses)}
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
