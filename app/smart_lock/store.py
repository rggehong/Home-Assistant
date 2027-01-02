"""SQLite WAL persistence for SmartHome Smart Lock Center (data/smart_lock.db)."""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.smart_lock.models import (
    CST,
    ConnectionState,
    DoorState,
    LockState,
    NormalizedLockEvent,
    compute_control_mode,
    decode_lkset_features,
    iso_utc,
    parse_iso_dt,
    utc_now,
)

logger = get_logger("smart_lock.store")

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_AUDIT_GENESIS_HASH = "0" * 64
_FORBIDDEN_AUDIT_KEYS = frozenset(
    {
        "password",
        "credential",
        "vendor_pin",
        "pin",
        "securetoken",
        "secure_token",
        "access_token",
        "refresh_token",
        "stepup_token",
        "unlock_nonce",
        "nonce",
        "secret",
        "authorization",
        "cookie",
        "token",
    }
)


def _sanitize_audit_detail(data: Any, *, _depth: int = 0) -> Any:
    """Recursively strip any credential/token/PIN/nonce keys before persisting audit detail."""
    if _depth > 6:
        return "[REDACTED_DEPTH]"
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in data.items():
            key_str = str(k)
            low = key_str.lower()
            if low in _FORBIDDEN_AUDIT_KEYS or any(
                bad in low for bad in ("password", "secret", "token", "nonce", "credential", "vendor_pin")
            ):
                continue
            out[key_str[:64]] = _sanitize_audit_detail(v, _depth=_depth + 1)
        return out
    if isinstance(data, list):
        return [_sanitize_audit_detail(item, _depth=_depth + 1) for item in data[:32]]
    if isinstance(data, (bool, int, float)) or data is None:
        return data
    return str(data)[:256]


def _compute_audit_hash(
    *,
    prev_hash: str,
    audit_id: str,
    ts: str,
    actor_id: str,
    actor_name: str,
    action: str,
    device_id: str | None,
    call_id: str | None,
    outcome: str,
    failure_code: str | None,
    surface: str | None,
    client_ip: str | None,
    detail_json: str,
) -> str:
    canonical = "|".join(
        [
            prev_hash,
            audit_id,
            ts,
            actor_id,
            actor_name,
            action,
            device_id or "",
            call_id or "",
            outcome,
            failure_code or "",
            surface or "",
            client_ip or "",
            detail_json,
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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

    @contextmanager
    def _transaction(self, *, immediate: bool = True):
        """Explicit SQLite transaction with immediate write-lock acquisition for atomic CAS."""
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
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
                    retention_days INTEGER NOT NULL DEFAULT 7,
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

                CREATE TABLE IF NOT EXISTS lock_unlock_policy (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    remote_unlock_enabled INTEGER NOT NULL DEFAULT 0,
                    hardware_verified INTEGER NOT NULL DEFAULT 0,
                    call_ttl_seconds INTEGER NOT NULL DEFAULT 60,
                    cooldown_seconds INTEGER NOT NULL DEFAULT 10,
                    require_vendor_pin INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    updated_by TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS lock_unlock_grants (
                    principal_id TEXT PRIMARY KEY,
                    granted INTEGER NOT NULL DEFAULT 0,
                    granted_by TEXT NOT NULL DEFAULT '',
                    granted_at TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS lock_webauthn_credentials (
                    credential_id TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    rp_id TEXT NOT NULL,
                    alg INTEGER NOT NULL,
                    public_key_json TEXT NOT NULL,
                    sign_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_lock_webauthn_creds_principal
                    ON lock_webauthn_credentials(principal_id);

                CREATE TABLE IF NOT EXISTS lock_webauthn_challenges (
                    challenge_id TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    call_id TEXT,
                    challenge TEXT NOT NULL,
                    rp_id TEXT NOT NULL,
                    expected_origin TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_lock_webauthn_ch_exp
                    ON lock_webauthn_challenges(expires_at);

                CREATE TABLE IF NOT EXISTS lock_stepup_tokens (
                    token_hash TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    call_id TEXT NOT NULL,
                    method TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_lock_stepup_tok_exp
                    ON lock_stepup_tokens(expires_at);

                CREATE TABLE IF NOT EXISTS lock_stepup_lockouts (
                    principal_id TEXT PRIMARY KEY,
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lock_audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_id TEXT UNIQUE NOT NULL,
                    ts TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    actor_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    device_id TEXT,
                    call_id TEXT,
                    outcome TEXT NOT NULL,
                    failure_code TEXT,
                    surface TEXT,
                    client_ip TEXT,
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lock_audit_seq
                    ON lock_audit_log(seq DESC);
                CREATE INDEX IF NOT EXISTS idx_lock_audit_call
                    ON lock_audit_log(call_id);
                """
            )
            # Idempotent LOCK-P5 / LOCK-V2 column migrations on lock_doorbell_calls
            existing_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(lock_doorbell_calls)").fetchall()
            }
            for col_name, col_type in (
                ("unlock_nonce", "TEXT"),
                ("unlock_attempt_by", "TEXT"),
                ("unlock_failure_code", "TEXT"),
                ("accepted_at", "TEXT"),
                ("confirmed_at", "TEXT"),
                ("media_fetch_status", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE lock_doorbell_calls ADD COLUMN {col_name} {col_type}")

            # Idempotent LOCK-V2 column migrations on lock_media
            existing_media_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(lock_media)").fetchall()
            }
            for col_name, col_type in (
                ("thumb_relpath", "TEXT NOT NULL DEFAULT ''"),
                ("actor_name", "TEXT NOT NULL DEFAULT ''"),
                ("fetch_status", "TEXT NOT NULL DEFAULT 'ready'"),
                ("event_occurred_at", "TEXT"),
            ):
                if col_name not in existing_media_cols:
                    conn.execute(f"ALTER TABLE lock_media ADD COLUMN {col_name} {col_type}")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_lock_media_type_time ON lock_media(event_type, captured_at DESC)"
            )

            # Idempotent LOCK-V2-P2 column migrations on lock_devices
            existing_dev_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(lock_devices)").fetchall()
            }
            for col_name, col_type in (
                ("wifi_rssi", "INTEGER"),
                ("battery_peephole_pct", "INTEGER"),
                ("lkset_mask", "INTEGER"),
                ("ulkway_mask", "INTEGER"),
                ("abilities_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("device_info_json", "TEXT NOT NULL DEFAULT '{}'"),
            ):
                if col_name not in existing_dev_cols:
                    conn.execute(f"ALTER TABLE lock_devices ADD COLUMN {col_name} {col_type}")

            # Idempotent LOCK-V2-P5/P7 schema migrations: lock_users.federal_user_id, lock_temp_passwords, lock_federal_users
            existing_user_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(lock_users)").fetchall()
            }
            if "federal_user_id" not in existing_user_cols:
                conn.execute("ALTER TABLE lock_users ADD COLUMN federal_user_id TEXT NOT NULL DEFAULT ''")

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS lock_temp_passwords (
                    passcode_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    passcode_type TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    masked_pin TEXT NOT NULL,
                    slot_id TEXT,
                    valid_from TEXT,
                    valid_until TEXT,
                    status TEXT NOT NULL DEFAULT 'pending_sync',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    revoked_at TEXT,
                    FOREIGN KEY (device_id) REFERENCES lock_devices(device_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_lock_temp_pw_device_time
                    ON lock_temp_passwords(device_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS lock_federal_users (
                    device_id TEXT NOT NULL,
                    federal_user_id TEXT NOT NULL,
                    alias TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (device_id, federal_user_id),
                    FOREIGN KEY (device_id) REFERENCES lock_devices(device_id) ON DELETE CASCADE
                );
                """
            )

            # Ensure default kill-switch policy row exists (ALL OFF by default)
            conn.execute(
                """
                INSERT OR IGNORE INTO lock_unlock_policy (
                    id, remote_unlock_enabled, hardware_verified,
                    call_ttl_seconds, cooldown_seconds, require_vendor_pin,
                    updated_at, updated_by
                ) VALUES (1, 0, 0, 60, 10, 1, ?, '')
                """,
                (iso_utc(),),
            )
            conn.commit()
        for suffix in ("", "-wal", "-shm"):
            _chmod_0600(Path(f"{self.db_path}{suffix}"))

    @staticmethod
    def _read_policy_on_conn(conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM lock_unlock_policy WHERE id = 1").fetchone()
        if row is None:
            return {"remote_unlock_enabled": False, "hardware_verified": False}
        return {
            "remote_unlock_enabled": bool(row["remote_unlock_enabled"]),
            "hardware_verified": bool(row["hardware_verified"]),
        }

    @staticmethod
    def _device_row_to_dict(
        row: sqlite3.Row,
        *,
        include_vendor_did: bool = False,
        policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        keys = set(row.keys())
        caps: dict[str, Any] = {}
        raw_caps = row["capabilities_json"]
        if raw_caps:
            with contextlib.suppress(ValueError, TypeError):
                parsed = json.loads(raw_caps)
                if isinstance(parsed, dict):
                    caps = parsed

        abilities: dict[str, Any] = {}
        if "abilities_json" in keys and row["abilities_json"]:
            with contextlib.suppress(ValueError, TypeError):
                parsed_ab = json.loads(row["abilities_json"])
                if isinstance(parsed_ab, dict):
                    abilities = parsed_ab

        device_info_meta: dict[str, Any] = {}
        if "device_info_json" in keys and row["device_info_json"]:
            with contextlib.suppress(ValueError, TypeError):
                parsed_di = json.loads(row["device_info_json"])
                if isinstance(parsed_di, dict):
                    device_info_meta = parsed_di

        lkset_mask = row["lkset_mask"] if "lkset_mask" in keys else None
        ulkway_mask = row["ulkway_mask"] if "ulkway_mask" in keys else None
        lkset_features = decode_lkset_features(lkset_mask)
        supports_door_sensor = bool(
            (lkset_mask is not None and lkset_mask >= 0 and ((int(lkset_mask) >> 14) & 1))
            or any(str(k).upper() == "DOOR_SENSOR" for k in abilities)
        )
        control_mode, read_only = compute_control_mode(policy)
        caps = {
            **caps,
            "executor_read_only": True,
            "read_only": read_only,
            "remote_unlock_enabled": not read_only,
            "control_mode": control_mode,
            "supports_door_sensor": supports_door_sensor,
        }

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
            "battery_peephole_pct": row["battery_peephole_pct"] if "battery_peephole_pct" in keys else None,
            "low_battery": None if row["low_battery"] is None else bool(row["low_battery"]),
            "wifi_rssi": row["wifi_rssi"] if "wifi_rssi" in keys else None,
            "lkset_mask": lkset_mask,
            "ulkway_mask": ulkway_mask,
            "lkset_features": lkset_features,
            "supports_door_sensor": supports_door_sensor,
            "abilities": abilities,
            "device_info": device_info_meta,
            "capabilities": caps,
            "last_event_at": row["last_event_at"],
            "last_event_type": row["last_event_type"],
            "last_auth_method": row["last_auth_method"],
            "last_direction": row["last_direction"],
            "last_live_event_at": row["last_live_event_at"],
            "ws_connected": bool(row["ws_connected"]),
            "read_only": read_only,
            "control_mode": control_mode,
            "executor_read_only": True,
            "updated_at": row["updated_at"],
        }
        if include_vendor_did:
            out["vendor_did"] = row["vendor_did"]
            out["group_id"] = row["group_id"]
        return out

    @staticmethod
    def _user_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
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
            "federal_user_id": str(row["federal_user_id"] or "") if "federal_user_id" in keys else "",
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
        keys = set(row.keys())
        actor = str(row["actor_name"] or "") if "actor_name" in keys else ""
        if not actor and "ev_actor_name" in keys and row["ev_actor_name"]:
            actor = str(row["ev_actor_name"])
        occ = row["event_occurred_at"] if ("event_occurred_at" in keys and row["event_occurred_at"]) else None
        if not occ and "ev_created_at" in keys and row["ev_created_at"]:
            occ = row["ev_created_at"]
        return {
            "media_id": row["media_id"],
            "device_id": row["device_id"],
            "event_id": row["event_id"],
            "event_type": row["event_type"] or "",
            "source_type": row["source_type"],
            "captured_at": row["captured_at"],
            "event_occurred_at": occ or row["captured_at"],
            "created_at": row["created_at"],
            "mime_type": row["mime_type"] or "image/jpeg",
            "size_bytes": int(row["size_bytes"] or 0),
            "width": row["width"],
            "height": row["height"],
            "rotation": int(row["rotation"] or 0),
            "file_relpath": row["file_relpath"],
            "thumb_relpath": str(row["thumb_relpath"] or "") if "thumb_relpath" in keys else "",
            "event_title": row["event_title"] or "",
            "actor_name": actor,
            "fetch_status": str(row["fetch_status"] or "ready") if "fetch_status" in keys else "ready",
            "upstream_hash": row["upstream_hash"],
        }

    @staticmethod
    def _call_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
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
            "media_fetch_status": str(row["media_fetch_status"] or "") if "media_fetch_status" in keys else "",
            "ws_epoch_id": row["ws_epoch_id"],
            "unlock_nonce": row["unlock_nonce"] if "unlock_nonce" in keys else None,
            "unlock_attempt_by": row["unlock_attempt_by"] if "unlock_attempt_by" in keys else None,
            "unlock_failure_code": row["unlock_failure_code"] if "unlock_failure_code" in keys else None,
            "accepted_at": row["accepted_at"] if "accepted_at" in keys else None,
            "confirmed_at": row["confirmed_at"] if "confirmed_at" in keys else None,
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
        caps_json = json.dumps(capabilities or {"executor_read_only": True}, ensure_ascii=False)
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
            policy = self._read_policy_on_conn(conn)
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row, policy=policy)

    def update_device_abilities(
        self,
        device_id: str,
        *,
        battery_pct: int | None = None,
        low_battery: bool | None = None,
        battery_peephole_pct: int | None = None,
        wifi_rssi: int | None = None,
        firmware_version: str = "",
        model: str = "",
        lkset_mask: int | None = None,
        ulkway_mask: int | None = None,
        abilities: dict[str, Any] | None = None,
        device_info: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Persist read-only WS RPC ability/info fields cleanly without fabricating absent metrics."""
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [iso_utc()]
        if battery_pct is not None:
            updates.append("battery_pct = ?")
            params.append(int(battery_pct))
        if low_battery is not None:
            updates.append("low_battery = ?")
            params.append(int(bool(low_battery)))
        if battery_peephole_pct is not None:
            updates.append("battery_peephole_pct = ?")
            params.append(int(battery_peephole_pct))
        if wifi_rssi is not None:
            updates.append("wifi_rssi = ?")
            params.append(int(wifi_rssi))
        if firmware_version:
            updates.append("firmware_version = ?")
            params.append(str(firmware_version)[:64])
        if model:
            updates.append("model = ?")
            params.append(str(model)[:64])
        if lkset_mask is not None:
            updates.append("lkset_mask = ?")
            params.append(int(lkset_mask))
        if ulkway_mask is not None:
            updates.append("ulkway_mask = ?")
            params.append(int(ulkway_mask))
        if abilities:
            updates.append("abilities_json = ?")
            params.append(json.dumps(abilities, ensure_ascii=False))
        if device_info:
            updates.append("device_info_json = ?")
            params.append(json.dumps(device_info, ensure_ascii=False))
        params.append(device_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE lock_devices SET {', '.join(updates)} WHERE device_id = ?", params)
            conn.commit()
            policy = self._read_policy_on_conn(conn)
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row, policy=policy) if row is not None else None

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
            policy = self._read_policy_on_conn(conn)
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row, policy=policy) if row is not None else None

    def set_all_ws_connected(self, connected: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE lock_devices SET ws_connected = ?, updated_at = ?",
                (int(bool(connected)), iso_utc()),
            )
            conn.commit()

    def list_devices(self, *, include_vendor_did: bool = False) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            policy = self._read_policy_on_conn(conn)
            rows = conn.execute("SELECT * FROM lock_devices ORDER BY name ASC, device_id ASC").fetchall()
            return [self._device_row_to_dict(r, include_vendor_did=include_vendor_did, policy=policy) for r in rows]

    def get_device(self, device_id: str, *, include_vendor_did: bool = False) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            policy = self._read_policy_on_conn(conn)
            row = conn.execute("SELECT * FROM lock_devices WHERE device_id = ?", (device_id,)).fetchone()
            return self._device_row_to_dict(row, include_vendor_did=include_vendor_did, policy=policy) if row is not None else None

    def get_device_by_vendor_did(self, vendor_did: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            policy = self._read_policy_on_conn(conn)
            row = conn.execute("SELECT * FROM lock_devices WHERE vendor_did = ?", (vendor_did,)).fetchone()
            return self._device_row_to_dict(row, include_vendor_did=True, policy=policy) if row is not None else None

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
                fed_id = str(u.get("federal_user_id") or "").strip()[:64]
                conn.execute(
                    """
                    INSERT INTO lock_users (
                        device_id, auth_method, user_slot_id, vendor_alias, local_nickname, role, federal_user_id, updated_at
                    ) VALUES (?, ?, ?, ?, '', ?, ?, ?)
                    ON CONFLICT(device_id, auth_method, user_slot_id) DO UPDATE SET
                        vendor_alias=excluded.vendor_alias,
                        role=excluded.role,
                        federal_user_id=CASE
                            WHEN excluded.federal_user_id != '' THEN excluded.federal_user_id
                            ELSE lock_users.federal_user_id
                        END,
                        updated_at=excluded.updated_at
                    """,
                    (device_id, auth_method, slot_id, vendor_alias, role, fed_id, now),
                )
                count += 1
            conn.commit()
        return count

    def update_user_vendor_alias(
        self,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        vendor_alias: str,
    ) -> dict[str, Any] | None:
        norm_method = auth_method.strip().upper()
        norm_slot = user_slot_id.strip()
        clean_alias = vendor_alias.strip()[:64]
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_users
                SET vendor_alias = ?, updated_at = ?
                WHERE device_id = ? AND auth_method = ? AND user_slot_id = ?
                """,
                (clean_alias, now, device_id, norm_method, norm_slot),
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

    def upsert_federal_users(self, device_id: str, federal_users: list[dict[str, Any]]) -> int:
        now = iso_utc()
        count = 0
        with self._lock, self._connect() as conn:
            for item in federal_users:
                fid = str(item.get("id") or item.get("federal_user_id") or "").strip()[:64]
                if not fid:
                    continue
                alias = str(item.get("alias") or item.get("name") or "").strip()[:64]
                conn.execute(
                    """
                    INSERT INTO lock_federal_users (device_id, federal_user_id, alias, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(device_id, federal_user_id) DO UPDATE SET
                        alias=excluded.alias,
                        updated_at=excluded.updated_at
                    """,
                    (device_id, fid, alias, now),
                )
                count += 1
            conn.commit()
        return count

    def update_federal_user_alias(
        self,
        device_id: str,
        federal_user_id: str,
        alias: str,
    ) -> dict[str, Any] | None:
        fid = str(federal_user_id or "").strip()[:64]
        clean_alias = str(alias or "").strip()[:64]
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_federal_users
                SET alias = ?, updated_at = ?
                WHERE device_id = ? AND federal_user_id = ?
                """,
                (clean_alias, now, device_id, fid),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            return {
                "device_id": device_id,
                "federal_user_id": fid,
                "alias": clean_alias,
                "updated_at": now,
            }

    def delete_federal_user(self, device_id: str, federal_user_id: str) -> bool:
        fid = str(federal_user_id or "").strip()[:64]
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                DELETE FROM lock_federal_users
                WHERE device_id = ? AND federal_user_id = ?
                """,
                (device_id, fid),
            )
            conn.execute(
                """
                UPDATE lock_users
                SET federal_user_id = '', updated_at = ?
                WHERE device_id = ? AND federal_user_id = ?
                """,
                (now, device_id, fid),
            )
            conn.commit()
            return cur.rowcount > 0

    def update_user_federal_id(
        self,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        federal_user_id: str,
    ) -> dict[str, Any] | None:
        norm_method = auth_method.strip().upper()
        norm_slot = user_slot_id.strip()
        fid = str(federal_user_id or "").strip()[:64]
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_users
                SET federal_user_id = ?, updated_at = ?
                WHERE device_id = ? AND auth_method = ? AND user_slot_id = ?
                """,
                (fid, now, device_id, norm_method, norm_slot),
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

    def list_federal_users(self, device_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT device_id, federal_user_id, alias, updated_at
                FROM lock_federal_users
                WHERE device_id = ?
                ORDER BY alias ASC, federal_user_id ASC
                """,
                (device_id,),
            ).fetchall()
            return [
                {
                    "device_id": r["device_id"],
                    "federal_user_id": r["federal_user_id"],
                    "alias": r["alias"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    @staticmethod
    def _temp_password_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "passcode_id": row["passcode_id"],
            "device_id": row["device_id"],
            "passcode_type": row["passcode_type"],
            "label": row["label"],
            "masked_pin": row["masked_pin"],
            "slot_id": row["slot_id"],
            "valid_from": row["valid_from"],
            "valid_until": row["valid_until"],
            "status": row["status"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "revoked_at": row["revoked_at"],
        }

    def create_temp_password(
        self,
        *,
        passcode_id: str,
        device_id: str,
        passcode_type: str,
        label: str,
        masked_pin: str,
        slot_id: str | None = None,
        valid_from: str | None = None,
        valid_until: str | None = None,
        status: str = "pending_sync",
        created_by: str = "",
    ) -> dict[str, Any]:
        now = iso_utc()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_temp_passwords (
                    passcode_id, device_id, passcode_type, label, masked_pin,
                    slot_id, valid_from, valid_until, status, created_by, created_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    passcode_id,
                    device_id,
                    passcode_type,
                    label[:64],
                    masked_pin[:16],
                    slot_id,
                    valid_from,
                    valid_until,
                    status,
                    created_by[:64],
                    now,
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM lock_temp_passwords WHERE passcode_id = ?",
                (passcode_id,),
            ).fetchone()
            return self._temp_password_row_to_dict(row)

    def list_temp_passwords(self, device_id: str, *, now_iso: str | None = None) -> list[dict[str, Any]]:
        ref = now_iso or iso_utc()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE lock_temp_passwords
                SET status = 'expired'
                WHERE device_id = ? AND status IN ('active', 'pending_sync')
                  AND valid_until IS NOT NULL AND valid_until != '' AND valid_until <= ?
                """,
                (device_id, ref),
            )
            conn.commit()
            rows = conn.execute(
                """
                SELECT * FROM lock_temp_passwords
                WHERE device_id = ?
                ORDER BY created_at DESC
                """,
                (device_id,),
            ).fetchall()
            return [self._temp_password_row_to_dict(r) for r in rows]

    def get_temp_password(self, device_id: str, passcode_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lock_temp_passwords WHERE device_id = ? AND passcode_id = ?",
                (device_id, passcode_id),
            ).fetchone()
            return self._temp_password_row_to_dict(row) if row is not None else None

    def revoke_temp_password(self, device_id: str, passcode_id: str) -> dict[str, Any] | None:
        now = iso_utc()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE lock_temp_passwords
                SET status = 'revoked', revoked_at = ?
                WHERE device_id = ? AND passcode_id = ?
                """,
                (now, device_id, passcode_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM lock_temp_passwords WHERE device_id = ? AND passcode_id = ?",
                (device_id, passcode_id),
            ).fetchone()
            return self._temp_password_row_to_dict(row) if row is not None else None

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

    def _find_matching_event_id_locked(self, conn: sqlite3.Connection, ev: NormalizedLockEvent) -> int | None:
        row = conn.execute(
            "SELECT id FROM lock_events WHERE device_id = ? AND dedup_key = ?",
            (ev.device_id, ev.dedup_key),
        ).fetchone()
        if row is not None:
            return int(row["id"])
        if ev.vendor_event_id:
            row = conn.execute(
                "SELECT id FROM lock_events WHERE device_id = ? AND vendor_event_id = ? LIMIT 1",
                (ev.device_id, ev.vendor_event_id),
            ).fetchone()
            if row is not None:
                return int(row["id"])
        if ev.event_created_at:
            if ev.stream_id:
                row = conn.execute(
                    """
                    SELECT id FROM lock_events
                    WHERE device_id = ? AND vendor_event_name = ? AND stream_id = ?
                    ORDER BY id ASC LIMIT 1
                    """,
                    (ev.device_id, ev.vendor_event_name, ev.stream_id),
                ).fetchone()
                if row is not None:
                    return int(row["id"])
            # Match legacy pre-V2 rows (vid:/ts:) representing the same physical event
            auth_candidates = [ev.auth_method]
            if ev.auth_method in ("INDOOR", "DEFAULT") and ev.user_slot_id in ("", "0"):
                auth_candidates = ["INDOOR", "DEFAULT"]
            placeholders = ",".join("?" for _ in auth_candidates)
            row = conn.execute(
                f"""
                SELECT id FROM lock_events
                WHERE device_id = ?
                  AND vendor_event_name = ?
                  AND event_created_at = ?
                  AND user_slot_id = ?
                  AND auth_method IN ({placeholders})
                  AND stream_id = ?
                ORDER BY id ASC LIMIT 1
                """,
                [ev.device_id, ev.vendor_event_name, ev.event_created_at, ev.user_slot_id, *auth_candidates, ev.stream_id],
            ).fetchone()
            if row is not None:
                return int(row["id"])
        return None

    def find_event_id(self, ev: NormalizedLockEvent) -> int | None:
        with self._lock, self._connect() as conn:
            return self._find_matching_event_id_locked(conn, ev)

    def insert_event(self, ev: NormalizedLockEvent) -> tuple[bool, int | None]:
        """Insert normalized event with DB-level UNIQUE(device_id, dedup_key) & legacy WS/REST dedup.

        Always returns ``(False, existing_row_id)`` when duplicate so media backfill can still link ``event_id``.
        """
        with self._lock, self._connect() as conn:
            existing_id = self._find_matching_event_id_locked(conn, ev)
            if existing_id is not None:
                return False, existing_id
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
                return False, self._find_matching_event_id_locked(conn, ev)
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

    # --- LOCK-P4 / V2: Visitor Media CRUD ---

    def insert_media(
        self,
        *,
        media_id: str,
        device_id: str,
        event_id: str | None = None,
        event_type: str = "",
        source_type: str = "image",
        captured_at: str | None = None,
        event_occurred_at: str | None = None,
        created_at: str | None = None,
        mime_type: str = "image/jpeg",
        size_bytes: int = 0,
        width: int | None = None,
        height: int | None = None,
        rotation: int = 0,
        file_relpath: str = "",
        thumb_relpath: str = "",
        event_title: str = "",
        actor_name: str = "",
        fetch_status: str = "ready",
        upstream_hash: str | None = None,
    ) -> dict[str, Any]:
        now = created_at or iso_utc()
        clean_hash = str(upstream_hash).strip() if upstream_hash else None
        occ = event_occurred_at or captured_at or now
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO lock_media (
                    media_id, device_id, event_id, event_type, source_type,
                    captured_at, event_occurred_at, created_at, mime_type, size_bytes,
                    width, height, rotation, file_relpath, thumb_relpath,
                    event_title, actor_name, fetch_status, upstream_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id,
                    device_id,
                    event_id,
                    event_type,
                    source_type,
                    captured_at or now,
                    occ,
                    now,
                    mime_type,
                    int(size_bytes),
                    width,
                    height,
                    int(rotation),
                    file_relpath,
                    thumb_relpath,
                    event_title,
                    actor_name,
                    fetch_status,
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
                    if (event_id and not existing["event_id"]) or (actor_name and not existing["actor_name"]):
                        conn.execute(
                            """
                            UPDATE lock_media
                            SET event_id = COALESCE(NULLIF(event_id, ''), ?),
                                actor_name = COALESCE(NULLIF(actor_name, ''), ?),
                                event_occurred_at = COALESCE(NULLIF(event_occurred_at, ''), ?)
                            WHERE media_id = ?
                            """,
                            (event_id, actor_name, occ, existing["media_id"]),
                        )
                        conn.commit()
                        existing = conn.execute(
                            "SELECT * FROM lock_media WHERE media_id = ?",
                            (existing["media_id"],),
                        ).fetchone()
                    return self._media_row_to_dict(existing)
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            return self._media_row_to_dict(row)

    def update_media_event_link(
        self,
        media_id: str,
        *,
        event_id: str | None = None,
        actor_name: str = "",
        event_occurred_at: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE lock_media
                SET event_id = COALESCE(NULLIF(event_id, ''), ?),
                    actor_name = COALESCE(NULLIF(actor_name, ''), ?),
                    event_occurred_at = COALESCE(NULLIF(event_occurred_at, ''), ?)
                WHERE media_id = ?
                """,
                (event_id, actor_name, event_occurred_at, media_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM lock_media WHERE media_id = ?", (media_id,)).fetchone()
            return self._media_row_to_dict(row) if row is not None else None

    def get_media(self, media_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT m.*, e.user_display_name AS ev_actor_name, e.event_created_at AS ev_created_at
                FROM lock_media m
                LEFT JOIN lock_events e ON CAST(e.id AS TEXT) = m.event_id
                WHERE m.media_id = ?
                """,
                (media_id,),
            ).fetchone()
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

    @staticmethod
    def _parse_local_date_bounds(date_from: str | None, date_to: str | None) -> tuple[str | None, str | None]:
        start_utc: str | None = None
        end_utc: str | None = None
        if date_from:
            raw_from = str(date_from).strip()
            if not _ISO_DATE_RE.fullmatch(raw_from):
                raise ValueError("date_from 格式须为 YYYY-MM-DD")
            dt_from = datetime.strptime(raw_from, "%Y-%m-%d").replace(tzinfo=CST)
            start_utc = iso_utc(dt_from)
        if date_to:
            raw_to = str(date_to).strip()
            if not _ISO_DATE_RE.fullmatch(raw_to):
                raise ValueError("date_to 格式须为 YYYY-MM-DD")
            dt_to_end = datetime.strptime(raw_to, "%Y-%m-%d").replace(tzinfo=CST) + timedelta(days=1)
            end_utc = iso_utc(dt_to_end)
        return start_utc, end_utc

    def list_media(
        self,
        *,
        device_id: str | None = None,
        event_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        start_utc, end_utc = self._parse_local_date_bounds(date_from, date_to)

        clauses: list[str] = []
        base_params: list[Any] = []
        if device_id:
            clauses.append("m.device_id = ?")
            base_params.append(device_id)
        if event_type:
            et = str(event_type).strip()
            if et == "alarm":
                clauses.append("(m.event_type LIKE 'alarm_%' OR m.event_type = 'door_ajar')")
            elif et:
                clauses.append("m.event_type = ?")
                base_params.append(et)
        ts_expr = "COALESCE(m.event_occurred_at, m.captured_at, m.created_at)"
        if start_utc is not None:
            clauses.append(f"{ts_expr} >= ?")
            base_params.append(start_utc)
        if end_utc is not None:
            clauses.append(f"{ts_expr} < ?")
            base_params.append(end_utc)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM lock_media m {where_sql}",
                base_params,
            ).fetchone()
            total = int(total_row["cnt"]) if total_row is not None else 0
            rows = conn.execute(
                f"""
                SELECT m.*, e.user_display_name AS ev_actor_name, e.event_created_at AS ev_created_at
                FROM lock_media m
                LEFT JOIN lock_events e ON CAST(e.id AS TEXT) = m.event_id
                {where_sql}
                ORDER BY {ts_expr} DESC, m.created_at DESC, m.media_id DESC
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
        thumb_relpath: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            if thumb_relpath is not None:
                cur = conn.execute(
                    """
                    UPDATE lock_media
                    SET rotation = ?, size_bytes = ?, width = ?, height = ?, thumb_relpath = ?
                    WHERE media_id = ?
                    """,
                    (int(rotation), int(size_bytes), width, height, thumb_relpath, media_id),
                )
            else:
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

    # --- LOCK-P4 / V2: Media Settings CRUD ---

    def get_media_settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_media_settings WHERE id = 1").fetchone()
            if row is None:
                return {
                    "rotation": 0,
                    "retention_days": 7,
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

    # --- LOCK-P4 / P5: Doorbell Calls CRUD & Atomic CAS ---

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
        unlock_nonce: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lock_doorbell_calls (
                    call_id, device_id, device_name, event_id, state,
                    triggered_at, expires_at, resolved_at, resolution,
                    handled_by, media_id, snapshot_captured_at, ws_epoch_id,
                    unlock_nonce, unlock_attempt_by, unlock_failure_code,
                    accepted_at, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, NULL, NULL, NULL, NULL)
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
                    unlock_nonce,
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
                WHERE (state IN ('ringing', 'confirming') AND expires_at > ?)
                   OR state IN ('unlocking', 'accepted')
                ORDER BY triggered_at DESC, call_id DESC
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def get_accepted_call_for_device(self, device_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM lock_doorbell_calls
                WHERE device_id = ? AND state = 'accepted'
                ORDER BY accepted_at DESC, triggered_at DESC
                LIMIT 1
                """,
                (device_id,),
            ).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def expire_stale_calls(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            stale_rows = conn.execute(
                """
                SELECT * FROM lock_doorbell_calls
                WHERE state IN ('ringing', 'confirming') AND expires_at <= ?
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
                SET state = 'expired', resolved_at = ?, resolution = 'expired', unlock_nonce = NULL
                WHERE call_id IN ({placeholders}) AND state IN ('ringing', 'confirming')
                """,
                [now, *stale_ids],
            )
            updated_rows = conn.execute(
                f"SELECT * FROM lock_doorbell_calls WHERE call_id IN ({placeholders})",
                stale_ids,
            ).fetchall()
            return [self._call_row_to_dict(r) for r in updated_rows]

    def boot_invalidate_calls(self, now_iso: str | None = None) -> int:
        """Invalidate any non-terminal calls surviving a server restart (ZERO post-restart replay)."""
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'expired',
                    resolved_at = ?,
                    resolution = 'server_restarted',
                    unlock_nonce = NULL
                WHERE state IN ('ringing', 'confirming', 'unlocking', 'accepted')
                """,
                (now,),
            )
            return int(cur.rowcount or 0)

    def dismiss_call(
        self,
        call_id: str,
        actor_name: str = "",
        now_iso: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        """Idempotently dismiss a ringing/confirming doorbell call. Returns ``(call_dict, changed)``."""
        now = now_iso or iso_utc()
        clean_actor = str(actor_name or "").strip()[:64]
        with self._lock, self._transaction(immediate=True) as conn:
            existing = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            if existing is None:
                return None, False
            if existing["state"] not in ("ringing", "confirming"):
                return self._call_row_to_dict(existing), False
            conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'dismissed',
                    resolved_at = ?,
                    resolution = 'dismissed',
                    handled_by = ?,
                    unlock_nonce = NULL
                WHERE call_id = ? AND state IN ('ringing', 'confirming')
                """,
                (now, clean_actor, call_id),
            )
            updated = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            return (self._call_row_to_dict(updated) if updated is not None else None), True

    def mark_call_confirming(self, call_id: str, now_iso: str | None = None) -> dict[str, Any] | None:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'confirming'
                WHERE call_id = ? AND state = 'ringing' AND expires_at > ?
                """,
                (call_id, now),
            )
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def claim_call_for_unlock(
        self,
        call_id: str,
        expected_nonce: str,
        actor_id: str,
        actor_name: str,
        now_iso: str | None = None,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Atomic BEGIN IMMEDIATE CAS to claim a doorbell call for remote unlock & burn single-use nonce."""
        now = now_iso or iso_utc()
        clean_actor = str(actor_name or actor_id or "").strip()[:64]
        with self._lock, self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?",
                (call_id,),
            ).fetchone()
            if row is None:
                return False, "not_found", None

            state = str(row["state"])
            if state in ("unlocking", "accepted", "unlocked_confirmed"):
                return False, "handled_by_other", self._call_row_to_dict(row)
            if state in ("expired", "dismissed", "failed", "unconfirmed"):
                return False, state, self._call_row_to_dict(row)
            if state not in ("ringing", "confirming"):
                return False, "invalid_state", self._call_row_to_dict(row)

            if str(row["expires_at"]) <= now:
                conn.execute(
                    """
                    UPDATE lock_doorbell_calls
                    SET state = 'expired', resolved_at = ?, resolution = 'expired', unlock_nonce = NULL
                    WHERE call_id = ? AND state IN ('ringing', 'confirming')
                    """,
                    (now, call_id),
                )
                expired_row = conn.execute(
                    "SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)
                ).fetchone()
                return False, "expired", (self._call_row_to_dict(expired_row) if expired_row else None)

            stored_nonce = str(row["unlock_nonce"] or "")
            supplied_nonce = str(expected_nonce or "")
            if not stored_nonce or not supplied_nonce or not hmac.compare_digest(stored_nonce, supplied_nonce):
                return False, "nonce_invalid", self._call_row_to_dict(row)

            cur = conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'unlocking',
                    unlock_attempt_by = ?,
                    handled_by = ?,
                    unlock_nonce = NULL
                WHERE call_id = ?
                  AND state IN ('ringing', 'confirming')
                  AND unlock_nonce IS NOT NULL
                  AND expires_at > ?
                """,
                (clean_actor, clean_actor, call_id, now),
            )
            updated = conn.execute(
                "SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)
            ).fetchone()
            if cur.rowcount != 1:
                return False, "handled_by_other", (self._call_row_to_dict(updated) if updated else None)
            return True, "claimed", (self._call_row_to_dict(updated) if updated else None)

    def mark_call_accepted(self, call_id: str, now_iso: str | None = None) -> dict[str, Any] | None:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'accepted', accepted_at = ?
                WHERE call_id = ? AND state = 'unlocking'
                """,
                (now, call_id),
            )
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def mark_call_confirmed(
        self,
        call_id: str,
        now_iso: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'unlocked_confirmed',
                    confirmed_at = ?,
                    resolved_at = ?,
                    resolution = 'unlocked_confirmed'
                WHERE call_id = ? AND state IN ('accepted', 'unlocking')
                """,
                (now, now, call_id),
            )
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return (self._call_row_to_dict(row) if row is not None else None), (cur.rowcount == 1)

    def mark_call_unconfirmed(
        self,
        call_id: str,
        failure_code: str = "CONFIRMATION_TIMEOUT",
        now_iso: str | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'unconfirmed',
                    resolved_at = ?,
                    resolution = 'unconfirmed',
                    unlock_failure_code = ?
                WHERE call_id = ? AND state = 'accepted'
                """,
                (now, str(failure_code or "CONFIRMATION_TIMEOUT")[:64], call_id),
            )
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return (self._call_row_to_dict(row) if row is not None else None), (cur.rowcount == 1)

    def mark_call_failed(
        self,
        call_id: str,
        failure_code: str,
        now_iso: str | None = None,
    ) -> dict[str, Any] | None:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                UPDATE lock_doorbell_calls
                SET state = 'failed',
                    resolved_at = ?,
                    resolution = 'failed',
                    unlock_failure_code = ?,
                    unlock_nonce = NULL
                WHERE call_id = ? AND state IN ('unlocking', 'accepted')
                """,
                (now, str(failure_code or "UNLOCK_FAILED")[:64], call_id),
            )
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def get_last_unlock_attempt_at(self, device_id: str | None = None) -> str | None:
        with self._lock, self._connect() as conn:
            if device_id:
                row = conn.execute(
                    """
                    SELECT ts FROM lock_audit_log
                    WHERE device_id = ? AND action = 'unlock_dispatch'
                    ORDER BY seq DESC
                    LIMIT 1
                    """,
                    (device_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT ts FROM lock_audit_log
                    WHERE action = 'unlock_dispatch'
                    ORDER BY seq DESC
                    LIMIT 1
                    """
                ).fetchone()
            return str(row["ts"]) if row is not None and row["ts"] else None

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
                SET media_id = ?,
                    snapshot_captured_at = COALESCE(?, snapshot_captured_at),
                    media_fetch_status = 'ready'
                WHERE call_id = ?
                """,
                (media_id, captured_at, call_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    def set_call_media_fetch_status(self, call_id: str, fetch_status: str) -> dict[str, Any] | None:
        clean = str(fetch_status or "").strip()[:24]
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE lock_doorbell_calls SET media_fetch_status = ? WHERE call_id = ?",
                (clean, call_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM lock_doorbell_calls WHERE call_id = ?", (call_id,)).fetchone()
            return self._call_row_to_dict(row) if row is not None else None

    # --- LOCK-P5: Unlock Policy & Per-Principal Explicit Grants ---

    def get_unlock_policy(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lock_unlock_policy WHERE id = 1").fetchone()
            if row is None:
                return {
                    "remote_unlock_enabled": False,
                    "hardware_verified": False,
                    "call_ttl_seconds": 60,
                    "cooldown_seconds": 10,
                    "require_vendor_pin": True,
                    "updated_at": "",
                    "updated_by": "",
                }
            return {
                "remote_unlock_enabled": bool(row["remote_unlock_enabled"]),
                "hardware_verified": bool(row["hardware_verified"]),
                "call_ttl_seconds": int(row["call_ttl_seconds"]),
                "cooldown_seconds": int(row["cooldown_seconds"]),
                "require_vendor_pin": bool(row["require_vendor_pin"]),
                "updated_at": row["updated_at"],
                "updated_by": row["updated_by"],
            }

    def update_unlock_policy(
        self,
        *,
        remote_unlock_enabled: bool | None = None,
        hardware_verified: bool | None = None,
        call_ttl_seconds: int | None = None,
        cooldown_seconds: int | None = None,
        require_vendor_pin: bool | None = None,
        updated_by: str = "",
    ) -> dict[str, Any]:
        cur = self.get_unlock_policy()
        new_enabled = cur["remote_unlock_enabled"] if remote_unlock_enabled is None else bool(remote_unlock_enabled)
        new_hw = cur["hardware_verified"] if hardware_verified is None else bool(hardware_verified)
        new_ttl = cur["call_ttl_seconds"] if call_ttl_seconds is None else max(30, min(90, int(call_ttl_seconds)))
        new_cd = cur["cooldown_seconds"] if cooldown_seconds is None else max(0, min(300, int(cooldown_seconds)))
        new_pin = cur["require_vendor_pin"] if require_vendor_pin is None else bool(require_vendor_pin)
        now = iso_utc()
        clean_actor = str(updated_by or "").strip()[:64]

        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO lock_unlock_policy (
                    id, remote_unlock_enabled, hardware_verified,
                    call_ttl_seconds, cooldown_seconds, require_vendor_pin,
                    updated_at, updated_by
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    remote_unlock_enabled = excluded.remote_unlock_enabled,
                    hardware_verified = excluded.hardware_verified,
                    call_ttl_seconds = excluded.call_ttl_seconds,
                    cooldown_seconds = excluded.cooldown_seconds,
                    require_vendor_pin = excluded.require_vendor_pin,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                """,
                (
                    1 if new_enabled else 0,
                    1 if new_hw else 0,
                    new_ttl,
                    new_cd,
                    1 if new_pin else 0,
                    now,
                    clean_actor,
                ),
            )
        return {
            "remote_unlock_enabled": new_enabled,
            "hardware_verified": new_hw,
            "call_ttl_seconds": new_ttl,
            "cooldown_seconds": new_cd,
            "require_vendor_pin": new_pin,
            "updated_at": now,
            "updated_by": clean_actor,
        }

    def get_unlock_grant(self, principal_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lock_unlock_grants WHERE principal_id = ?",
                (principal_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "principal_id": row["principal_id"],
                "granted": bool(row["granted"]),
                "granted_by": row["granted_by"],
                "granted_at": row["granted_at"],
                "note": row["note"],
            }

    def list_unlock_grants(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lock_unlock_grants ORDER BY granted DESC, granted_at DESC, principal_id ASC"
            ).fetchall()
            return [
                {
                    "principal_id": r["principal_id"],
                    "granted": bool(r["granted"]),
                    "granted_by": r["granted_by"],
                    "granted_at": r["granted_at"],
                    "note": r["note"],
                }
                for r in rows
            ]

    def set_unlock_grant(
        self,
        *,
        principal_id: str,
        granted: bool,
        granted_by: str,
        note: str = "",
    ) -> dict[str, Any]:
        clean_pid = str(principal_id or "").strip()[:128]
        clean_by = str(granted_by or "").strip()[:64]
        clean_note = str(note or "").strip()[:128]
        now = iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO lock_unlock_grants (principal_id, granted, granted_by, granted_at, note)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(principal_id) DO UPDATE SET
                    granted = excluded.granted,
                    granted_by = excluded.granted_by,
                    granted_at = excluded.granted_at,
                    note = excluded.note
                """,
                (clean_pid, 1 if granted else 0, clean_by, now, clean_note),
            )
        return {
            "principal_id": clean_pid,
            "granted": bool(granted),
            "granted_by": clean_by,
            "granted_at": now,
            "note": clean_note,
        }

    # --- LOCK-P5: WebAuthn Credentials & Challenges ---

    def create_webauthn_credential(
        self,
        *,
        credential_id: str,
        principal_id: str,
        label: str,
        rp_id: str,
        alg: int,
        public_key_json: str,
        sign_count: int = 0,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        now = created_at or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO lock_webauthn_credentials (
                    credential_id, principal_id, label, rp_id, alg,
                    public_key_json, sign_count, created_at, last_used_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (credential_id, principal_id, label, rp_id, int(alg), public_key_json, int(sign_count), now),
            )
        return {
            "credential_id": credential_id,
            "principal_id": principal_id,
            "label": label,
            "rp_id": rp_id,
            "alg": int(alg),
            "sign_count": int(sign_count),
            "created_at": now,
            "last_used_at": None,
        }

    def get_webauthn_credential(self, credential_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lock_webauthn_credentials WHERE credential_id = ?",
                (credential_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def list_webauthn_credentials(self, principal_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT credential_id, principal_id, label, rp_id, alg, sign_count, created_at, last_used_at
                FROM lock_webauthn_credentials
                WHERE principal_id = ?
                ORDER BY created_at DESC
                """,
                (principal_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_webauthn_sign_count(self, credential_id: str, sign_count: int, last_used_at: str) -> None:
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute(
                """
                UPDATE lock_webauthn_credentials
                SET sign_count = ?, last_used_at = ?
                WHERE credential_id = ?
                """,
                (int(sign_count), last_used_at, credential_id),
            )

    def delete_webauthn_credential(self, credential_id: str, *, principal_id: str | None = None) -> bool:
        with self._lock, self._transaction(immediate=True) as conn:
            if principal_id is not None:
                cur = conn.execute(
                    "DELETE FROM lock_webauthn_credentials WHERE credential_id = ? AND principal_id = ?",
                    (credential_id, principal_id),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM lock_webauthn_credentials WHERE credential_id = ?",
                    (credential_id,),
                )
            return int(cur.rowcount or 0) > 0

    def create_webauthn_challenge(
        self,
        *,
        challenge_id: str,
        principal_id: str,
        purpose: str,
        call_id: str | None,
        challenge: str,
        rp_id: str,
        expected_origin: str,
        expires_at: str,
    ) -> None:
        now = iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            # Prune expired challenges opportunistically
            conn.execute("DELETE FROM lock_webauthn_challenges WHERE expires_at <= ?", (now,))
            conn.execute(
                """
                INSERT INTO lock_webauthn_challenges (
                    challenge_id, principal_id, purpose, call_id,
                    challenge, rp_id, expected_origin, expires_at, consumed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (challenge_id, principal_id, purpose, call_id, challenge, rp_id, expected_origin, expires_at),
            )

    def consume_webauthn_challenge(
        self,
        *,
        challenge_id: str,
        principal_id: str,
        purpose: str,
        call_id: str | None = None,
        now_iso: str | None = None,
    ) -> dict[str, Any] | None:
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM lock_webauthn_challenges WHERE challenge_id = ?",
                (challenge_id,),
            ).fetchone()
            if row is None:
                return None
            if (
                row["consumed_at"] is not None
                or row["principal_id"] != principal_id
                or row["purpose"] != purpose
                or str(row["expires_at"]) <= now
            ):
                return None
            if call_id is not None and row["call_id"] != call_id:
                return None
            cur = conn.execute(
                """
                UPDATE lock_webauthn_challenges
                SET consumed_at = ?
                WHERE challenge_id = ? AND consumed_at IS NULL AND expires_at > ?
                """,
                (now, challenge_id, now),
            )
            if cur.rowcount != 1:
                return None
            return dict(row)

    # --- LOCK-P5: Step-Up Tokens & Lockouts ---

    def create_stepup_token(
        self,
        *,
        token_hash: str,
        principal_id: str,
        call_id: str,
        method: str,
        expires_at: str,
    ) -> None:
        now = iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute("DELETE FROM lock_stepup_tokens WHERE expires_at <= ?", (now,))
            conn.execute(
                """
                INSERT INTO lock_stepup_tokens (
                    token_hash, principal_id, call_id, method, expires_at, consumed_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (token_hash, principal_id, call_id, method, expires_at),
            )

    def consume_stepup_token(
        self,
        *,
        token_hash: str,
        principal_id: str,
        call_id: str,
        now_iso: str | None = None,
    ) -> tuple[bool, str, str]:
        """Atomically consume a single-use stepup token. Returns ``(ok, code, method)``."""
        now = now_iso or iso_utc()
        with self._lock, self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM lock_stepup_tokens WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return False, "stepup_token_invalid", ""
            if row["consumed_at"] is not None:
                return False, "stepup_token_reused", ""
            if str(row["expires_at"]) <= now:
                return False, "stepup_token_expired", ""
            if row["principal_id"] != principal_id:
                return False, "stepup_token_wrong_user", ""
            if row["call_id"] != call_id:
                return False, "stepup_token_wrong_call", ""
            cur = conn.execute(
                """
                UPDATE lock_stepup_tokens
                SET consumed_at = ?
                WHERE token_hash = ? AND consumed_at IS NULL AND expires_at > ?
                """,
                (now, token_hash, now),
            )
            if cur.rowcount != 1:
                return False, "stepup_token_reused", ""
            return True, "ok", str(row["method"])

    def get_stepup_lockout(self, principal_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM lock_stepup_lockouts WHERE principal_id = ?",
                (principal_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def record_stepup_failure(
        self,
        principal_id: str,
        *,
        now_iso: str | None = None,
        max_failures: int = 3,
        lockout_seconds: int = 600,
    ) -> dict[str, Any]:
        now_dt = parse_iso_dt(now_iso) if now_iso else utc_now()
        if now_dt is None:
            now_dt = utc_now()
        now = iso_utc(now_dt)
        with self._lock, self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM lock_stepup_lockouts WHERE principal_id = ?",
                (principal_id,),
            ).fetchone()
            prev_fails = int(row["fail_count"]) if row is not None else 0
            # Reset counter if previous lockout already expired
            if row is not None and row["locked_until"] and str(row["locked_until"]) <= now:
                prev_fails = 0
            new_fails = prev_fails + 1
            locked_until: str | None = None
            if new_fails >= max_failures:
                locked_until = iso_utc(now_dt + timedelta(seconds=lockout_seconds))
            conn.execute(
                """
                INSERT INTO lock_stepup_lockouts (principal_id, fail_count, locked_until, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(principal_id) DO UPDATE SET
                    fail_count = excluded.fail_count,
                    locked_until = excluded.locked_until,
                    updated_at = excluded.updated_at
                """,
                (principal_id, new_fails, locked_until, now),
            )
            return {
                "principal_id": principal_id,
                "fail_count": new_fails,
                "locked_until": locked_until,
                "updated_at": now,
            }

    def clear_stepup_lockout(self, principal_id: str) -> None:
        with self._lock, self._transaction(immediate=True) as conn:
            conn.execute("DELETE FROM lock_stepup_lockouts WHERE principal_id = ?", (principal_id,))

    # --- LOCK-P5: Tamper-Evident Hash-Chained Audit Log (NEVER PRUNED) ---

    def append_audit(
        self,
        *,
        actor_id: str,
        actor_name: str,
        action: str,
        outcome: str,
        device_id: str | None = None,
        call_id: str | None = None,
        failure_code: str | None = None,
        surface: str | None = None,
        client_ip: str | None = None,
        detail: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> dict[str, Any]:
        clean_ts = ts or iso_utc()
        audit_id = secrets.token_hex(16)
        clean_actor_id = str(actor_id or "system")[:128]
        clean_actor_name = str(actor_name or clean_actor_id)[:64]
        clean_action = str(action or "unknown")[:64]
        clean_outcome = str(outcome or "unknown")[:32]
        clean_device = str(device_id)[:128] if device_id else None
        clean_call = str(call_id)[:64] if call_id else None
        clean_failure = str(failure_code)[:64] if failure_code else None
        clean_surface = str(surface)[:32] if surface else None
        clean_ip = str(client_ip)[:64] if client_ip else None
        safe_detail = _sanitize_audit_detail(detail or {})
        detail_json = json.dumps(safe_detail, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

        with self._lock, self._transaction(immediate=True) as conn:
            last_row = conn.execute(
                "SELECT entry_hash FROM lock_audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(last_row["entry_hash"]) if last_row is not None else _AUDIT_GENESIS_HASH
            entry_hash = _compute_audit_hash(
                prev_hash=prev_hash,
                audit_id=audit_id,
                ts=clean_ts,
                actor_id=clean_actor_id,
                actor_name=clean_actor_name,
                action=clean_action,
                device_id=clean_device,
                call_id=clean_call,
                outcome=clean_outcome,
                failure_code=clean_failure,
                surface=clean_surface,
                client_ip=clean_ip,
                detail_json=detail_json,
            )
            cur = conn.execute(
                """
                INSERT INTO lock_audit_log (
                    audit_id, ts, actor_id, actor_name, action,
                    device_id, call_id, outcome, failure_code,
                    surface, client_ip, detail_json, prev_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    clean_ts,
                    clean_actor_id,
                    clean_actor_name,
                    clean_action,
                    clean_device,
                    clean_call,
                    clean_outcome,
                    clean_failure,
                    clean_surface,
                    clean_ip,
                    detail_json,
                    prev_hash,
                    entry_hash,
                ),
            )
            seq = int(cur.lastrowid or 0)
        return {
            "seq": seq,
            "audit_id": audit_id,
            "ts": clean_ts,
            "actor_id": clean_actor_id,
            "actor_name": clean_actor_name,
            "action": clean_action,
            "device_id": clean_device,
            "call_id": clean_call,
            "outcome": clean_outcome,
            "failure_code": clean_failure,
            "surface": clean_surface,
            "client_ip": clean_ip,
            "detail": safe_detail,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
        }

    def list_audit_log(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action: str | None = None,
        call_id: str | None = None,
        device_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        if action:
            clauses.append("action = ?")
            params.append(action)
        if call_id:
            clauses.append("call_id = ?")
            params.append(call_id)
        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        with self._lock, self._connect() as conn:
            total = int(conn.execute(f"SELECT COUNT(*) FROM lock_audit_log {where_sql}", params).fetchone()[0])
            rows = conn.execute(
                f"SELECT * FROM lock_audit_log {where_sql} ORDER BY seq DESC LIMIT ? OFFSET ?",
                [*params, safe_limit, safe_offset],
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            parsed_detail: dict[str, Any] = {}
            with contextlib.suppress(ValueError, TypeError):
                loaded = json.loads(r["detail_json"] or "{}")
                if isinstance(loaded, dict):
                    parsed_detail = loaded
            items.append(
                {
                    "seq": r["seq"],
                    "audit_id": r["audit_id"],
                    "ts": r["ts"],
                    "actor_id": r["actor_id"],
                    "actor_name": r["actor_name"],
                    "action": r["action"],
                    "device_id": r["device_id"],
                    "call_id": r["call_id"],
                    "outcome": r["outcome"],
                    "failure_code": r["failure_code"],
                    "surface": r["surface"],
                    "client_ip": r["client_ip"],
                    "detail": parsed_detail,
                    "prev_hash": r["prev_hash"],
                    "entry_hash": r["entry_hash"],
                }
            )
        return items, total

    def verify_audit_chain(self) -> tuple[bool, int]:
        """Verify SHA-256 hash chain integrity across the entire ``lock_audit_log`` table."""
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM lock_audit_log ORDER BY seq ASC").fetchall()
        expected_prev = _AUDIT_GENESIS_HASH
        checked = 0
        for row in rows:
            if not hmac.compare_digest(str(row["prev_hash"]), expected_prev):
                return False, checked
            recomputed = _compute_audit_hash(
                prev_hash=expected_prev,
                audit_id=str(row["audit_id"]),
                ts=str(row["ts"]),
                actor_id=str(row["actor_id"]),
                actor_name=str(row["actor_name"]),
                action=str(row["action"]),
                device_id=row["device_id"],
                call_id=row["call_id"],
                outcome=str(row["outcome"]),
                failure_code=row["failure_code"],
                surface=row["surface"],
                client_ip=row["client_ip"],
                detail_json=str(row["detail_json"] or "{}"),
            )
            if not hmac.compare_digest(str(row["entry_hash"]), recomputed):
                return False, checked
            expected_prev = str(row["entry_hash"])
            checked += 1
        return True, checked
