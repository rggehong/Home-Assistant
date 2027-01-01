"""Persistent alert lifecycle and per-principal read/ack state store."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("alert_state")

RESOLVED_RETENTION_DAYS = 7
MAX_RESOLVED_KEEP = 50

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS alert_events (
    alert_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    device TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    target_view TEXT NOT NULL DEFAULT '',
    target_admin_path TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS alert_user_state (
    principal_id TEXT NOT NULL,
    alert_id TEXT NOT NULL,
    read_at TEXT,
    read_fingerprint TEXT NOT NULL DEFAULT '',
    acknowledged_at TEXT,
    ack_fingerprint TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (principal_id, alert_id)
);

CREATE INDEX IF NOT EXISTS idx_alert_events_status_resolved
    ON alert_events(status, resolved_at DESC);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_principal(principal_id: str | None) -> str:
    cleaned = str(principal_id or "").strip()
    return cleaned or "legacy"


def classify_alert(alert: dict[str, Any]) -> dict[str, str]:
    """Derive canonical source, category, and navigation targets from an alert."""
    aid = str(alert.get("id") or "")
    source = str(alert.get("source") or "").strip()
    category = str(alert.get("category") or "").strip()
    target_view = str(alert.get("target_view") or "").strip()
    target_admin_path = str(alert.get("target_admin_path") or "").strip()

    if aid.startswith("energy_"):
        defaults = ("energy", "energy", "energy", "/admin/energy")
    elif aid.startswith("ac_"):
        dev_suffix = aid.split(":", 1)[1].strip() if ":" in aid else ""
        admin_path = f"/admin/devices/ac:{dev_suffix}" if dev_suffix else "/admin/devices"
        defaults = ("ac", "device", "control", admin_path)
    elif aid.startswith("aupu_"):
        defaults = ("aupu", "device", "aupu", "/admin/devices/aupu")
    elif aid == "purifier_heating":
        defaults = ("purifier", "safety", "purifier", "/admin/devices/purifier")
    elif aid.startswith("purifier_"):
        defaults = ("purifier", "device", "purifier", "/admin/devices/purifier")
    elif aid.startswith("oven_"):
        defaults = ("oven", "device", "oven", "/admin/devices/oven")
    elif aid.startswith(("water_heater", "wh_")):
        defaults = ("water-heater", "device", "water-heater", "/admin/devices/water-heater")
    elif aid.startswith("hood_"):
        defaults = ("hood", "device", "hood", "/admin/devices/hood")
    elif aid.startswith("ezviz_"):
        defaults = ("ezviz", "safety", "ezviz", "/admin/events")
    elif aid.startswith("lock_"):
        cat = "safety" if aid.startswith(("lock_alarm:", "lock_wandering:", "lock_door_open:")) else ("event" if aid.startswith("lock_doorbell:") else "device")
        defaults = ("lock", cat, "lock", "/admin/locks")
    else:
        defaults = ("system", "system", "scenes", "/admin/alerts")

    return {
        "source": source or defaults[0],
        "category": category or defaults[1],
        "target_view": target_view or defaults[2],
        "target_admin_path": target_admin_path or defaults[3],
    }


def compute_fingerprint(alert: dict[str, Any], episode_key: str) -> str:
    """Build a stable semantic fingerprint that avoids ticking-duration resets.

    - Duration alerts (ac_long_on, aupu_long_on): ignore ticking hours/minutes
      while continuously active; reset only on severity escalation or a new
      episode after recovery.
    - Value/billing alerts (energy_*, purifier_filter:*): include title so a new
      bill amount or further drop re-triggers unread while the same value stays
      read across polling and restarts.
    - All other alerts: track severity, title, detail, and episode anchor.
    """
    aid = str(alert.get("id") or "")
    severity = str(alert.get("severity") or "warning")
    title = str(alert.get("title") or "")
    detail = str(alert.get("detail") or "")

    if aid.startswith("ac_long_on:") or aid == "aupu_long_on":
        raw = f"duration|{aid}|{severity}|{episode_key}"
    elif aid.startswith("energy_") or aid.startswith("purifier_filter:"):
        raw = f"value|{aid}|{severity}|{title}|{episode_key}"
    elif aid.startswith(("lock_battery_low:", "lock_low_battery:")):
        bucket = "critical" if severity == "error" else "low"
        raw = f"lock_battery|{aid}|{severity}|{bucket}|{episode_key}"
    elif aid.startswith(("lock_doorbell:", "lock_alarm:", "lock_wandering:")):
        ev_id = str(alert.get("event_id") or episode_key)
        raw = f"lock_event|{aid}|{severity}|{ev_id}"
    else:
        raw = f"state|{aid}|{severity}|{title}|{detail}|{episode_key}"

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class AlertStateStore:
    """SQLite-backed store for alert lifecycle and per-principal read/ack state."""

    _init_lock = threading.Lock()
    _initialized_paths: set[str] = set()

    def __init__(self, db_path: Path | None = None) -> None:
        self._explicit_path = Path(db_path) if db_path is not None else None

    @property
    def db_path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return settings.data_dir / "alerts_state.db"

    def _ensure_schema(self, path: Path) -> None:
        key = str(path.resolve())
        if key in self._initialized_paths and path.is_file():
            return
        with self._init_lock:
            if key in self._initialized_paths and path.is_file():
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(path), timeout=5.0)
            try:
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA_SQL)
                conn.commit()
            finally:
                conn.close()
            try:
                os.chmod(path, 0o600)
            except OSError as exc:
                logger.debug("chmod alerts_state.db skipped: %s", type(exc).__name__)
            self._initialized_paths.add(key)

    @contextmanager
    def _connect(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        path = self.db_path
        if not read_only:
            self._ensure_schema(path)
            conn = sqlite3.connect(str(path), timeout=5.0)
        else:
            conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            if read_only:
                conn.execute("PRAGMA query_only=ON")
            yield conn
        finally:
            conn.close()

    def _read_maps(
        self,
        principal_id: str,
        *,
        read_only: bool = False,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        path = self.db_path
        if read_only and not path.is_file():
            return {}, {}
        try:
            with self._connect(read_only=read_only) as conn:
                events = {
                    row["alert_id"]: dict(row)
                    for row in conn.execute("SELECT * FROM alert_events").fetchall()
                }
                states = {
                    row["alert_id"]: dict(row)
                    for row in conn.execute(
                        "SELECT * FROM alert_user_state WHERE principal_id = ?",
                        (principal_id,),
                    ).fetchall()
                }
            return events, states
        except sqlite3.OperationalError as exc:
            logger.debug("alert_state read skipped: %s", type(exc).__name__)
            return {}, {}

    def sync_active_alerts(
        self,
        alerts: list[dict[str, Any]],
        *,
        now_iso: str | None = None,
    ) -> None:
        """Upsert active alerts, transition missing alerts to resolved, and prune old history."""
        now = now_iso or _now_iso()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RESOLVED_RETENTION_DAYS)).isoformat()
        with self._connect(read_only=False) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = {
                    row["alert_id"]: dict(row)
                    for row in conn.execute(
                        "SELECT alert_id, status, first_seen_at, fingerprint FROM alert_events"
                    ).fetchall()
                }
                seen_ids: set[str] = set()
                for alert in alerts:
                    aid = str(alert.get("id") or "").strip()
                    if not aid:
                        continue
                    seen_ids.add(aid)
                    meta = classify_alert(alert)
                    prev = existing.get(aid)
                    if prev and prev["status"] == "active":
                        first_seen_at = str(prev["first_seen_at"])
                    else:
                        first_seen_at = now
                    fp = compute_fingerprint(alert, first_seen_at)
                    conn.execute(
                        """
                        INSERT INTO alert_events (
                            alert_id, source, category, severity, device, title, detail,
                            target_view, target_admin_path, fingerprint, status,
                            first_seen_at, last_seen_at, resolved_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL)
                        ON CONFLICT(alert_id) DO UPDATE SET
                            source = excluded.source,
                            category = excluded.category,
                            severity = excluded.severity,
                            device = excluded.device,
                            title = excluded.title,
                            detail = excluded.detail,
                            target_view = excluded.target_view,
                            target_admin_path = excluded.target_admin_path,
                            fingerprint = excluded.fingerprint,
                            status = 'active',
                            first_seen_at = excluded.first_seen_at,
                            last_seen_at = excluded.last_seen_at,
                            resolved_at = NULL
                        """,
                        (
                            aid,
                            meta["source"],
                            meta["category"],
                            str(alert.get("severity") or "warning"),
                            str(alert.get("device") or ""),
                            str(alert.get("title") or ""),
                            str(alert.get("detail") or ""),
                            meta["target_view"],
                            meta["target_admin_path"],
                            fp,
                            first_seen_at,
                            now,
                        ),
                    )

                for aid, prev in existing.items():
                    if prev["status"] == "active" and aid not in seen_ids:
                        conn.execute(
                            """
                            UPDATE alert_events
                            SET status = 'resolved', resolved_at = ?, last_seen_at = ?
                            WHERE alert_id = ?
                            """,
                            (now, now, aid),
                        )

                conn.execute(
                    "DELETE FROM alert_events WHERE status = 'resolved' AND resolved_at < ?",
                    (cutoff,),
                )
                conn.execute(
                    """
                    DELETE FROM alert_events
                    WHERE status = 'resolved'
                      AND alert_id NOT IN (
                          SELECT alert_id FROM alert_events
                          WHERE status = 'resolved'
                          ORDER BY resolved_at DESC
                          LIMIT ?
                      )
                    """,
                    (MAX_RESOLVED_KEEP,),
                )
                conn.execute(
                    """
                    DELETE FROM alert_user_state
                    WHERE alert_id NOT IN (SELECT alert_id FROM alert_events)
                      AND updated_at < ?
                    """,
                    (cutoff,),
                )
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    @staticmethod
    def _decorate_item(
        base: dict[str, Any],
        event_row: dict[str, Any] | None,
        user_row: dict[str, Any] | None,
        *,
        status: str,
    ) -> dict[str, Any]:
        meta = classify_alert(base)
        first_seen = (event_row or {}).get("first_seen_at")
        last_seen = (event_row or {}).get("last_seen_at")
        resolved_at = (event_row or {}).get("resolved_at") if status == "resolved" else None
        fp = (event_row or {}).get("fingerprint") or compute_fingerprint(base, str(first_seen or ""))

        is_ack = bool(
            user_row
            and user_row.get("acknowledged_at")
            and user_row.get("ack_fingerprint") == fp
        )
        is_read = bool(
            is_ack
            or (
                user_row
                and user_row.get("read_at")
                and user_row.get("read_fingerprint") == fp
            )
        )
        read_at = user_row.get("read_at") if (user_row and is_read) else None
        ack_at = user_row.get("acknowledged_at") if (user_row and is_ack) else None

        item = dict(base)
        item.update(
            {
                "source": (event_row or {}).get("source") or meta["source"],
                "category": (event_row or {}).get("category") or meta["category"],
                "target_view": (event_row or {}).get("target_view") or meta["target_view"],
                "target_admin_path": (event_row or {}).get("target_admin_path") or meta["target_admin_path"],
                "status": status,
                "first_seen_at": first_seen,
                "last_seen_at": last_seen,
                "resolved_at": resolved_at,
                "read": is_read,
                "read_at": read_at,
                "acknowledged": is_ack,
                "acknowledged_at": ack_at,
            }
        )
        return item

    def decorate_alerts(
        self,
        alerts: list[dict[str, Any]],
        principal_id: str | None,
        *,
        include_resolved: bool = False,
        read_only: bool = False,
    ) -> dict[str, Any]:
        """Join live alerts with persisted lifecycle & per-principal read/ack state."""
        pid = _normalize_principal(principal_id)
        events, states = self._read_maps(pid, read_only=read_only)

        decorated_active: list[dict[str, Any]] = []
        active_ids: set[str] = set()
        for raw in alerts:
            aid = str(raw.get("id") or "").strip()
            if not aid:
                item = dict(raw)
                item.setdefault("status", "active")
                item.setdefault("read", False)
                item.setdefault("acknowledged", False)
                decorated_active.append(item)
                continue
            active_ids.add(aid)
            decorated_active.append(
                self._decorate_item(raw, events.get(aid), states.get(aid), status="active")
            )

        resolved_list: list[dict[str, Any]] = []
        if include_resolved:
            resolved_rows = [
                ev
                for aid, ev in events.items()
                if ev.get("status") == "resolved" and aid not in active_ids
            ]
            resolved_rows.sort(key=lambda r: str(r.get("resolved_at") or ""), reverse=True)
            for ev in resolved_rows[:30]:
                base = {
                    "id": ev["alert_id"],
                    "severity": ev["severity"],
                    "device": ev["device"],
                    "title": ev["title"],
                    "detail": ev["detail"],
                }
                resolved_list.append(
                    self._decorate_item(base, ev, states.get(ev["alert_id"]), status="resolved")
                )

        unread_count = sum(1 for item in decorated_active if not item["read"])
        unack_count = sum(1 for item in decorated_active if not item["acknowledged"])
        return {
            "alerts": decorated_active,
            "resolved_alerts": resolved_list,
            "active_count": len(decorated_active),
            "unread_count": unread_count,
            "unacknowledged_count": unack_count,
        }

    def _active_counts(self, conn: sqlite3.Connection, principal_id: str) -> tuple[int, int, int]:
        rows = conn.execute(
            """
            SELECT e.alert_id, e.fingerprint,
                   u.read_at, u.read_fingerprint,
                   u.acknowledged_at, u.ack_fingerprint
            FROM alert_events e
            LEFT JOIN alert_user_state u
              ON u.alert_id = e.alert_id AND u.principal_id = ?
            WHERE e.status = 'active'
            """,
            (principal_id,),
        ).fetchall()
        active_count = len(rows)
        unread_count = 0
        unack_count = 0
        for row in rows:
            fp = row["fingerprint"]
            is_ack = bool(row["acknowledged_at"] and row["ack_fingerprint"] == fp)
            is_read = bool(is_ack or (row["read_at"] and row["read_fingerprint"] == fp))
            if not is_read:
                unread_count += 1
            if not is_ack:
                unack_count += 1
        return active_count, unread_count, unack_count

    def mark_read(self, principal_id: str | None, alert_ids: list[str]) -> dict[str, Any]:
        """Mark one or more alerts as read for the given principal."""
        pid = _normalize_principal(principal_id)
        cleaned = list(dict.fromkeys(str(x).strip() for x in alert_ids if str(x or "").strip()))
        now = _now_iso()
        updated: list[str] = []
        with self._connect(read_only=False) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for aid in cleaned:
                    row = conn.execute(
                        "SELECT fingerprint FROM alert_events WHERE alert_id = ?",
                        (aid,),
                    ).fetchone()
                    if row is None:
                        continue
                    fp = str(row["fingerprint"])
                    conn.execute(
                        """
                        INSERT INTO alert_user_state (
                            principal_id, alert_id, read_at, read_fingerprint,
                            acknowledged_at, ack_fingerprint, updated_at
                        ) VALUES (?, ?, ?, ?, NULL, '', ?)
                        ON CONFLICT(principal_id, alert_id) DO UPDATE SET
                            read_at = excluded.read_at,
                            read_fingerprint = excluded.read_fingerprint,
                            updated_at = excluded.updated_at
                        """,
                        (pid, aid, now, fp, now),
                    )
                    updated.append(aid)
                active_count, unread_count, unack_count = self._active_counts(conn, pid)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        return {
            "ok": True,
            "updated_ids": updated,
            "active_count": active_count,
            "unread_count": unread_count,
            "unacknowledged_count": unack_count,
        }

    def mark_all_read(self, principal_id: str | None) -> dict[str, Any]:
        """Mark all known alerts as read for the given principal."""
        pid = _normalize_principal(principal_id)
        now = _now_iso()
        with self._connect(read_only=False) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute("SELECT alert_id, fingerprint FROM alert_events").fetchall()
                for row in rows:
                    conn.execute(
                        """
                        INSERT INTO alert_user_state (
                            principal_id, alert_id, read_at, read_fingerprint,
                            acknowledged_at, ack_fingerprint, updated_at
                        ) VALUES (?, ?, ?, ?, NULL, '', ?)
                        ON CONFLICT(principal_id, alert_id) DO UPDATE SET
                            read_at = excluded.read_at,
                            read_fingerprint = excluded.read_fingerprint,
                            updated_at = excluded.updated_at
                        """,
                        (pid, row["alert_id"], now, row["fingerprint"], now),
                    )
                active_count, unread_count, unack_count = self._active_counts(conn, pid)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        return {
            "ok": True,
            "count": len(rows),
            "active_count": active_count,
            "unread_count": unread_count,
            "unacknowledged_count": unack_count,
        }

    def acknowledge(
        self,
        principal_id: str | None,
        alert_id: str,
        *,
        acknowledged: bool = True,
    ) -> dict[str, Any]:
        """Acknowledge (or un-acknowledge) an alert for the given principal."""
        pid = _normalize_principal(principal_id)
        aid = str(alert_id or "").strip()
        if not aid:
            raise KeyError("alert_id")
        now = _now_iso()
        with self._connect(read_only=False) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT fingerprint FROM alert_events WHERE alert_id = ?",
                    (aid,),
                ).fetchone()
                if row is None:
                    raise KeyError(aid)
                fp = str(row["fingerprint"])
                if acknowledged:
                    conn.execute(
                        """
                        INSERT INTO alert_user_state (
                            principal_id, alert_id, read_at, read_fingerprint,
                            acknowledged_at, ack_fingerprint, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(principal_id, alert_id) DO UPDATE SET
                            read_at = COALESCE(alert_user_state.read_at, excluded.read_at),
                            read_fingerprint = excluded.read_fingerprint,
                            acknowledged_at = excluded.acknowledged_at,
                            ack_fingerprint = excluded.ack_fingerprint,
                            updated_at = excluded.updated_at
                        """,
                        (pid, aid, now, fp, now, fp, now),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO alert_user_state (
                            principal_id, alert_id, read_at, read_fingerprint,
                            acknowledged_at, ack_fingerprint, updated_at
                        ) VALUES (?, ?, NULL, '', NULL, '', ?)
                        ON CONFLICT(principal_id, alert_id) DO UPDATE SET
                            acknowledged_at = NULL,
                            ack_fingerprint = '',
                            updated_at = excluded.updated_at
                        """,
                        (pid, aid, now),
                    )
                ust = conn.execute(
                    "SELECT read_at, read_fingerprint, acknowledged_at, ack_fingerprint FROM alert_user_state WHERE principal_id = ? AND alert_id = ?",
                    (pid, aid),
                ).fetchone()
                is_ack = bool(ust and ust["acknowledged_at"] and ust["ack_fingerprint"] == fp)
                is_read = bool(is_ack or (ust and ust["read_at"] and ust["read_fingerprint"] == fp))
                active_count, unread_count, unack_count = self._active_counts(conn, pid)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
        return {
            "ok": True,
            "alert_id": aid,
            "acknowledged": is_ack,
            "read": is_read,
            "active_count": active_count,
            "unread_count": unread_count,
            "unacknowledged_count": unack_count,
        }
