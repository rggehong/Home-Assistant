"""SQLite WAL persistence for SmartHome Home Energy Center (data/energy.db)."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings

CST = timezone(timedelta(hours=8))

DEFAULT_LADDER_SHANGHAI = {
    "cycle": "yearly",
    "tier1_max": 3120.0,
    "tier2_max": 4800.0,
    "tier1_price": 0.617,
    "tier2_price": 0.667,
    "tier3_price": 0.917,
    "peak_price": 0.617,
    "valley_price": 0.307,
}
DEFAULT_LADDER_JIANGSU = {
    "cycle": "yearly",
    "tier1_max": 2760.0,
    "tier2_max": 4800.0,
    "tier1_price": 0.5283,
    "tier2_price": 0.5783,
    "tier3_price": 0.8283,
    "peak_price": 0.5583,
    "valley_price": 0.3583,
}
DEFAULT_ALERT_CONFIG = {
    "low_balance_yuan": 50.0,
    "daily_anomaly_ratio": 1.8,
    "daily_anomaly_min_kwh": 15.0,
    "monthly_budget_kwh": 600.0,
    "ladder_warn_pct": 85.0,
}


def now_cst_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def mask_account_id(raw: str | None) -> str:
    s = str(raw or "").strip()
    if len(s) <= 4:
        return "****"
    return "****" + s[-4:]


def default_ladder_for_region(province: str, org_name: str) -> dict[str, Any]:
    text = f"{province} {org_name}"
    if "上海" in text:
        return dict(DEFAULT_LADDER_SHANGHAI)
    if "江苏" in text or "南通" in text:
        return dict(DEFAULT_LADDER_JIANGSU)
    return dict(DEFAULT_LADDER_SHANGHAI)


class EnergyStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (settings.data_dir / "energy.db")
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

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
                CREATE TABLE IF NOT EXISTS energy_accounts (
                    account_id TEXT PRIMARY KEY,
                    masked_id TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    province TEXT NOT NULL DEFAULT '',
                    org_name TEXT NOT NULL DEFAULT '',
                    billing_type TEXT NOT NULL DEFAULT '',
                    ladder_config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS energy_daily_usage (
                    account_id TEXT NOT NULL,
                    usage_date TEXT NOT NULL,
                    total_kwh REAL,
                    peak_kwh REAL,
                    flat_kwh REAL,
                    valley_kwh REAL,
                    sharp_kwh REAL,
                    source TEXT NOT NULL DEFAULT 'state_grid',
                    synced_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, usage_date)
                );
                CREATE INDEX IF NOT EXISTS idx_energy_daily_date ON energy_daily_usage(usage_date DESC);

                CREATE TABLE IF NOT EXISTS energy_monthly_bills (
                    account_id TEXT NOT NULL,
                    bill_month TEXT NOT NULL,
                    total_kwh REAL,
                    total_cost REAL,
                    ladder_level TEXT NOT NULL DEFAULT '',
                    meter_reading REAL,
                    transformer_ratio REAL,
                    cycle_start TEXT NOT NULL DEFAULT '',
                    cycle_end TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'state_grid',
                    synced_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, bill_month)
                );

                CREATE TABLE IF NOT EXISTS energy_balance_snapshots (
                    account_id TEXT PRIMARY KEY,
                    balance REAL,
                    amount_due REAL,
                    billing_type TEXT NOT NULL DEFAULT '',
                    latest_data_date TEXT,
                    current_year_usage REAL,
                    current_year_charge REAL,
                    synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS energy_sync_runs (
                    run_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL DEFAULT 'all',
                    trigger_source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_code TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    duration_ms REAL NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_energy_sync_started ON energy_sync_runs(started_at DESC);

                CREATE TABLE IF NOT EXISTS energy_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.commit()

    def get_alert_config(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value_json FROM energy_settings WHERE key='alert_config'").fetchone()
            cfg = dict(DEFAULT_ALERT_CONFIG)
            if row:
                try:
                    cfg.update(json.loads(row["value_json"]))
                except Exception:
                    return cfg
            return cfg

    def save_alert_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = self.get_alert_config()
        for k in DEFAULT_ALERT_CONFIG:
            if k in updates and updates[k] is not None:
                cfg[k] = float(updates[k])
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO energy_settings (key, value_json, updated_at)
                VALUES ('alert_config', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (json.dumps(cfg, ensure_ascii=False), now_cst_iso()),
            )
            conn.commit()
        return cfg

    def get_plug_account_id(self) -> str | None:
        """Return persisted local-plug account binding: None=unset (auto), ''=explicitly unbound, or account_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value_json FROM energy_settings WHERE key='plug_account_id'").fetchone()
            if not row:
                return None
            try:
                data = json.loads(row["value_json"])
            except (ValueError, TypeError):
                return None
            if isinstance(data, dict):
                raw = data.get("account_id")
                return None if raw is None else str(raw).strip()
            if isinstance(data, str):
                return data.strip()
            return None

    def set_plug_account_id(self, account_id: str | None) -> str | None:
        """Persist local-plug household binding (None resets to auto, '' explicitly unbinds)."""
        with self._lock, self._connect() as conn:
            if account_id is None:
                conn.execute("DELETE FROM energy_settings WHERE key='plug_account_id'")
                conn.commit()
                return None
            val = str(account_id).strip()
            conn.execute(
                """
                INSERT INTO energy_settings (key, value_json, updated_at)
                VALUES ('plug_account_id', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (json.dumps({"account_id": val}, ensure_ascii=False), now_cst_iso()),
            )
            conn.commit()
            return val

    def upsert_account(
        self,
        *,
        account_id: str,
        province: str = "",
        org_name: str = "",
        billing_type: str = "",
        nickname: str | None = None,
    ) -> dict[str, Any]:
        masked = mask_account_id(account_id)
        now = now_cst_iso()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM energy_accounts WHERE account_id=?", (account_id,)).fetchone()
            if existing:
                final_nick = nickname if nickname is not None else existing["nickname"]
                final_prov = province or existing["province"]
                final_org = org_name or existing["org_name"]
                final_bt = billing_type or existing["billing_type"]
                conn.execute(
                    """
                    UPDATE energy_accounts
                    SET masked_id=?, nickname=?, province=?, org_name=?, billing_type=?, updated_at=?
                    WHERE account_id=?
                    """,
                    (masked, final_nick, final_prov, final_org, final_bt, now, account_id),
                )
            else:
                default_nick = nickname or (f"{province or org_name or '家庭电表'} {masked}".strip())
                ladder = default_ladder_for_region(province, org_name)
                conn.execute(
                    """
                    INSERT INTO energy_accounts (
                        account_id, masked_id, nickname, province, org_name, billing_type, ladder_config_json, enabled, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (account_id, masked, default_nick, province, org_name, billing_type, json.dumps(ladder, ensure_ascii=False), now),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM energy_accounts WHERE account_id=?", (account_id,)).fetchone()
        return self._row_to_account(row)

    def update_account_meta(
        self,
        account_id: str,
        *,
        nickname: str | None = None,
        ladder_config: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM energy_accounts WHERE account_id=?", (account_id,)).fetchone()
            if not existing:
                return None
            nick = existing["nickname"] if nickname is None else str(nickname).strip()[:40]
            ladder_json = existing["ladder_config_json"]
            if ladder_config is not None:
                cur = json.loads(ladder_json or "{}")
                cur.update(ladder_config)
                ladder_json = json.dumps(cur, ensure_ascii=False)
            conn.execute(
                "UPDATE energy_accounts SET nickname=?, ladder_config_json=?, updated_at=? WHERE account_id=?",
                (nick, ladder_json, now_cst_iso(), account_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM energy_accounts WHERE account_id=?", (account_id,)).fetchone()
        return self._row_to_account(row)

    @staticmethod
    def _row_to_account(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["ladder_config"] = json.loads(d.pop("ladder_config_json", "{}") or "{}")
        except Exception:
            d["ladder_config"] = dict(DEFAULT_LADDER_SHANGHAI)
        d["enabled"] = bool(d.get("enabled", 1))
        # Expose only masked_id for UI labels; keep opaque internal key for selection
        return d

    def list_accounts(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM energy_accounts WHERE enabled=1 ORDER BY account_id ASC").fetchall()
        return [self._row_to_account(r) for r in rows]

    def upsert_daily_readings(self, account_id: str, readings: list[dict[str, Any]], *, source: str = "state_grid") -> int:
        now = now_cst_iso()
        count = 0
        with self._lock, self._connect() as conn:
            for item in readings:
                ud = str(item.get("usage_date") or "").strip()
                total = item.get("total_kwh")
                if not ud or total is None:
                    continue  # Never fabricate 0 for unpublished days
                conn.execute(
                    """
                    INSERT INTO energy_daily_usage (
                        account_id, usage_date, total_kwh, peak_kwh, flat_kwh, valley_kwh, sharp_kwh, source, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id, usage_date) DO UPDATE SET
                        total_kwh=excluded.total_kwh,
                        peak_kwh=COALESCE(excluded.peak_kwh, energy_daily_usage.peak_kwh),
                        flat_kwh=COALESCE(excluded.flat_kwh, energy_daily_usage.flat_kwh),
                        valley_kwh=COALESCE(excluded.valley_kwh, energy_daily_usage.valley_kwh),
                        sharp_kwh=COALESCE(excluded.sharp_kwh, energy_daily_usage.sharp_kwh),
                        source=excluded.source,
                        synced_at=excluded.synced_at
                    """,
                    (
                        account_id,
                        ud,
                        float(total),
                        float(item["peak_kwh"]) if item.get("peak_kwh") is not None else None,
                        float(item["flat_kwh"]) if item.get("flat_kwh") is not None else None,
                        float(item["valley_kwh"]) if item.get("valley_kwh") is not None else None,
                        float(item["sharp_kwh"]) if item.get("sharp_kwh") is not None else None,
                        source,
                        now,
                    ),
                )
                count += 1
            conn.commit()
        return count

    def upsert_monthly_bills(self, account_id: str, bills: list[dict[str, Any]], *, source: str = "state_grid") -> int:
        now = now_cst_iso()
        count = 0
        with self._lock, self._connect() as conn:
            for b in bills:
                bm = str(b.get("bill_month") or "").strip()
                if not bm:
                    continue
                conn.execute(
                    """
                    INSERT INTO energy_monthly_bills (
                        account_id, bill_month, total_kwh, total_cost, ladder_level,
                        meter_reading, transformer_ratio, cycle_start, cycle_end, source, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id, bill_month) DO UPDATE SET
                        total_kwh=COALESCE(excluded.total_kwh, energy_monthly_bills.total_kwh),
                        total_cost=COALESCE(excluded.total_cost, energy_monthly_bills.total_cost),
                        ladder_level=CASE WHEN excluded.ladder_level != '' THEN excluded.ladder_level ELSE energy_monthly_bills.ladder_level END,
                        meter_reading=COALESCE(excluded.meter_reading, energy_monthly_bills.meter_reading),
                        transformer_ratio=COALESCE(excluded.transformer_ratio, energy_monthly_bills.transformer_ratio),
                        cycle_start=CASE WHEN excluded.cycle_start != '' THEN excluded.cycle_start ELSE energy_monthly_bills.cycle_start END,
                        cycle_end=CASE WHEN excluded.cycle_end != '' THEN excluded.cycle_end ELSE energy_monthly_bills.cycle_end END,
                        source=excluded.source,
                        synced_at=excluded.synced_at
                    """,
                    (
                        account_id,
                        bm,
                        float(b["total_kwh"]) if b.get("total_kwh") is not None else None,
                        float(b["total_cost"]) if b.get("total_cost") is not None else None,
                        str(b.get("ladder_level") or ""),
                        float(b["meter_reading"]) if b.get("meter_reading") is not None else None,
                        float(b["transformer_ratio"]) if b.get("transformer_ratio") is not None else None,
                        str(b.get("cycle_start") or ""),
                        str(b.get("cycle_end") or ""),
                        source,
                        now,
                    ),
                )
                count += 1
            conn.commit()
        return count

    def upsert_balance_snapshot(
        self,
        *,
        account_id: str,
        balance: float | None,
        amount_due: float | None,
        billing_type: str = "",
        latest_data_date: str | None = None,
        current_year_usage: float | None = None,
        current_year_charge: float | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO energy_balance_snapshots (
                    account_id, balance, amount_due, billing_type, latest_data_date,
                    current_year_usage, current_year_charge, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    balance=excluded.balance,
                    amount_due=excluded.amount_due,
                    billing_type=CASE WHEN excluded.billing_type != '' THEN excluded.billing_type ELSE energy_balance_snapshots.billing_type END,
                    latest_data_date=COALESCE(excluded.latest_data_date, energy_balance_snapshots.latest_data_date),
                    current_year_usage=COALESCE(excluded.current_year_usage, energy_balance_snapshots.current_year_usage),
                    current_year_charge=COALESCE(excluded.current_year_charge, energy_balance_snapshots.current_year_charge),
                    synced_at=excluded.synced_at
                """,
                (
                    account_id,
                    balance,
                    amount_due,
                    billing_type,
                    latest_data_date,
                    current_year_usage,
                    current_year_charge,
                    now_cst_iso(),
                ),
            )
            conn.commit()

    def get_balance_snapshot(self, account_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM energy_balance_snapshots WHERE account_id=?", (account_id,)).fetchone()
        return dict(row) if row else None

    def query_daily(self, account_id: str, *, days: int = 30, start_date: str | None = None, end_date: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if start_date and end_date:
                rows = conn.execute(
                    """
                    SELECT * FROM energy_daily_usage
                    WHERE account_id=? AND usage_date>=? AND usage_date<=?
                    ORDER BY usage_date ASC
                    """,
                    (account_id, start_date, end_date),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM (
                        SELECT * FROM energy_daily_usage
                        WHERE account_id=?
                        ORDER BY usage_date DESC
                        LIMIT ?
                    ) ORDER BY usage_date ASC
                    """,
                    (account_id, max(1, min(366, int(days)))),
                ).fetchall()
        return [dict(r) for r in rows]

    def query_monthly_bills(self, account_id: str, *, year: int | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if year is not None:
                rows = conn.execute(
                    "SELECT * FROM energy_monthly_bills WHERE account_id=? AND bill_month LIKE ? ORDER BY bill_month ASC",
                    (account_id, f"{int(year):04d}-%"),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM energy_monthly_bills WHERE account_id=? ORDER BY bill_month DESC LIMIT 24",
                    (account_id,),
                ).fetchall()
                rows = list(reversed(rows))
        return [dict(r) for r in rows]

    def query_monthly_from_daily(self, account_id: str, *, year: int | None = None) -> list[dict[str, Any]]:
        """Aggregate daily usage by YYYY-MM as a fallback when formal monthly bills have not settled yet."""
        with self._lock, self._connect() as conn:
            if year is not None:
                rows = conn.execute(
                    """
                    SELECT substr(usage_date, 1, 7) AS bill_month,
                           ROUND(SUM(total_kwh), 2) AS total_kwh,
                           ROUND(SUM(COALESCE(peak_kwh, 0)), 2) AS peak_kwh,
                           ROUND(SUM(COALESCE(flat_kwh, 0)), 2) AS flat_kwh,
                           ROUND(SUM(COALESCE(valley_kwh, 0)), 2) AS valley_kwh,
                           COUNT(*) AS days_count
                    FROM energy_daily_usage
                    WHERE account_id=? AND usage_date LIKE ?
                    GROUP BY substr(usage_date, 1, 7)
                    ORDER BY bill_month ASC
                    """,
                    (account_id, f"{int(year):04d}-%"),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT substr(usage_date, 1, 7) AS bill_month,
                           ROUND(SUM(total_kwh), 2) AS total_kwh,
                           ROUND(SUM(COALESCE(peak_kwh, 0)), 2) AS peak_kwh,
                           ROUND(SUM(COALESCE(flat_kwh, 0)), 2) AS flat_kwh,
                           ROUND(SUM(COALESCE(valley_kwh, 0)), 2) AS valley_kwh,
                           COUNT(*) AS days_count
                    FROM energy_daily_usage
                    WHERE account_id=?
                    GROUP BY substr(usage_date, 1, 7)
                    ORDER BY bill_month ASC
                    """,
                    (account_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def record_sync_run(
        self,
        *,
        trigger_source: str,
        status: str,
        account_id: str = "all",
        error_code: str = "",
        error_message: str = "",
        duration_ms: float = 0.0,
        started_at: str | None = None,
    ) -> str:
        rid = f"esync_{uuid.uuid4().hex[:10]}"
        now = now_cst_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO energy_sync_runs (
                    run_id, account_id, trigger_source, status, error_code, error_message, duration_ms, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (rid, account_id, trigger_source, status, error_code, error_message[:300], round(duration_ms, 1), started_at or now, now),
            )
            # Prune old sync logs beyond 200 rows
            conn.execute(
                "DELETE FROM energy_sync_runs WHERE run_id NOT IN (SELECT run_id FROM energy_sync_runs ORDER BY started_at DESC LIMIT 200)"
            )
            conn.commit()
        return rid

    def list_sync_runs(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM energy_sync_runs ORDER BY started_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        return [dict(r) for r in rows]
