"""SQLite WAL persistence layer for automations, executions, delayed tasks, ownership, and audit logs."""
from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import os
import sqlite3

logger = logging.getLogger('smarthome.automation.store')
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.realtime import emit
from app.automation.models import (
    AutomationRuleCreate,
    AutomationRuleUpdate,
    build_night_bath_zero_cold_rule,
    utc_now_iso,
)

MAX_LOG_ROWS = 2000


def _default_db_path() -> Path:
    data_dir = Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data"))))
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "automations.db"


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS automation_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automations (
    automation_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    trigger_type TEXT NOT NULL,
    triggers_json TEXT NOT NULL,
    conditions_json TEXT,
    actions_json TEXT NOT NULL,
    exit_conditions_json TEXT,
    execution_policy_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    last_triggered_at TEXT,
    last_status TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_executions (
    execution_id TEXT PRIMARY KEY,
    automation_id TEXT NOT NULL,
    execution_version INTEGER NOT NULL,
    trigger_device TEXT,
    trigger_state_json TEXT,
    trigger_reason TEXT,
    status TEXT NOT NULL,
    owned_resources_json TEXT NOT NULL DEFAULT '[]',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error_message TEXT,
    FOREIGN KEY (automation_id) REFERENCES automations(automation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_exec_auto_time
    ON automation_executions(automation_id, started_at DESC);

CREATE TABLE IF NOT EXISTS automation_delayed_tasks (
    task_id TEXT PRIMARY KEY,
    automation_id TEXT NOT NULL,
    execution_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    resource_key TEXT,
    action_json TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL,
    cancel_reason TEXT,
    execution_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (automation_id) REFERENCES automations(automation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_delay_status_sched
    ON automation_delayed_tasks(status, scheduled_at);

CREATE INDEX IF NOT EXISTS idx_delay_auto_status
    ON automation_delayed_tasks(automation_id, status);

CREATE TABLE IF NOT EXISTS automation_device_ownership (
    resource_key TEXT PRIMARY KEY,
    owner_type TEXT NOT NULL,
    automation_id TEXT,
    execution_id TEXT,
    execution_version INTEGER,
    owned_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id TEXT,
    automation_id TEXT NOT NULL,
    automation_name TEXT NOT NULL,
    device_id TEXT,
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_logs_time ON automation_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_auto ON automation_logs(automation_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_device ON automation_logs(device_id, created_at DESC);

CREATE TABLE IF NOT EXISTS automation_merges (
    merge_id TEXT PRIMARY KEY,
    merged_rule_id TEXT NOT NULL,
    merged_rule_name TEXT NOT NULL,
    source_rule_ids_json TEXT NOT NULL,
    source_enabled_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reverted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_status ON automation_logs(status, created_at DESC);
"""


def _log_values(obj, level=0):
    from app.core.logging import scrub_secrets
    if level > 4:
        return None
    if isinstance(obj, dict):
        return {k: _log_values(v, level + 1) for k, v in list(obj.items())[:30]
                if not any(term in str(k).lower() for term in
                           ("password", "token", "secret", "cookie", "authorization", "url", "serial", "verifycode"))}
    if isinstance(obj, list):
        return [_log_values(x, level + 1) for x in obj[:12]]
    if isinstance(obj, str):
        return scrub_secrets(obj)[:240]
    return obj


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default



def describe_skip_code(code: str, summary: str = "") -> str:
    """Single source of truth for user-friendly Chinese skip reason text."""
    if code == "missing_owner":
        return "本场景未持有设备控制权，暂未执行自动恢复"
    if code == "manual_override":
        return "检测到您已手动接管设备，本次保持现状"
    if code == "already_active":
        return "设备已处于目标状态，无需重复操作"
    return summary


def describe_failure_code(code: str, summary: str = "") -> str:
    """Single source of truth for user-friendly Chinese failure reason text."""
    if code == "restore_failed":
        return summary or "自动恢复未确认，请检查设备连接"
    if code == "unconfirmed":
        return "指令已发送但未确认真实状态，未取得控制权"
    if code in ("offline", "unknown"):
        return summary or "未获取到有效设备状态，暂未执行操作"
    return summary


def summarize_latest_logs(logs: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract latest exit timestamp, result text, and current-run skip/failure reason."""
    generic_exit_skip = "退出动作有跳过项"
    last_exited_at = None
    last_result_text = ""
    skip_reason = None
    restore_failure_reason = None
    latest_run_settled = False
    fallback_skip = None

    for entry in logs:
        phase = entry.get("phase") or ""
        status = entry.get("status") or ""
        summary = entry.get("summary") or ""
        code = str((entry.get("detail") or {}).get("code") or "")
        if last_exited_at is None and phase == "exit":
            last_exited_at = entry.get("created_at")
        if not last_result_text and phase in ("readback", "action", "exit", "trigger"):
            if not (phase == "exit" and status == "skipped" and generic_exit_skip in summary):
                last_result_text = describe_skip_code(code, summary) if status == "skipped" else summary
        if latest_run_settled:
            continue
        if status == "ok" and phase in ("readback", "action", "exit"):
            latest_run_settled = True
        elif skip_reason is None and status == "skipped" and phase in ("action", "exit", "condition"):
            if phase == "exit" and not code and generic_exit_skip in summary:
                fallback_skip = fallback_skip or summary
            else:
                skip_reason = describe_skip_code(code, summary)
        elif restore_failure_reason is None and status in ("failed", "unconfirmed") and phase in ("readback", "action", "exit"):
            restore_failure_reason = describe_failure_code(code, summary)

    if skip_reason is None:
        skip_reason = fallback_skip
    if not last_result_text and skip_reason:
        last_result_text = skip_reason
    return {
        "last_exited_at": last_exited_at,
        "last_result_text": last_result_text,
        "skip_reason": skip_reason,
        "restore_failure_reason": restore_failure_reason,
    }


class AutomationStore:
    """Thread-safe SQLite WAL repository for the automation engine."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._explicit_path = db_path
        self._lock = threading.RLock()
        self._initialized_path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self._explicit_path or _default_db_path()

    @contextmanager
    def _readonly(self):
        # Diagnostics must not create, migrate, or seed a missing database.
        conn = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            yield conn
        finally:
            conn.close()

    def rule_counts(self) -> tuple[int, int]:
        with self._readonly() as conn:
            return conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN enabled = 1 THEN 1 END) FROM automations"
            ).fetchone()

    def activity(self, now: datetime) -> dict[str, Any]:
        """Bounded, read-only projection. Count executions, never individual log lines."""
        local = now.astimezone(timezone(timedelta(hours=8)))
        start = (local - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        with self._readonly() as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            groups = conn.execute(
                """SELECT strftime('%Y-%m-%d %H', started_at, '+8 hours') AS bucket,
                          status, COUNT(*) AS n FROM automation_executions
                   WHERE julianday(started_at) BETWEEN julianday(?) AND julianday(?)
                   GROUP BY bucket, status ORDER BY bucket""",
                (start.isoformat(), local.isoformat()),
            ).fetchall()
            recent = conn.execute(
                """SELECT a.name, e.started_at, e.finished_at, e.status
                   FROM automation_executions e JOIN automations a USING (automation_id)
                   WHERE julianday(e.started_at) <= julianday(?)
                   ORDER BY e.started_at DESC, e.execution_id DESC LIMIT 12""",
                (local.isoformat(),),
            ).fetchall()
        days: dict[str, dict[str, int]] = {}
        hours: dict[str, int] = {}
        for row in groups:
            if not row["bucket"]:
                continue
            day = days.setdefault(row["bucket"][:10], {})
            day[row["status"]] = day.get(row["status"], 0) + row["n"]
            hours[row["bucket"]] = hours.get(row["bucket"], 0) + row["n"]
        items = []
        for row in recent:
            duration = None
            if row["finished_at"]:
                try:
                    elapsed = datetime.fromisoformat(row["finished_at"]) - datetime.fromisoformat(row["started_at"])
                    duration = max(0, round(elapsed.total_seconds() * 1000))
                except (TypeError, ValueError):
                    duration = None
            items.append({"name": row["name"], "started_at": row["started_at"],
                          "status": row["status"], "duration_ms": duration})
        return {"as_of": local.isoformat(), "hours": hours, "recent": items,
                "days": [{"day": key, "counts": counts} for key, counts in days.items()]}

    @contextmanager
    def _connect(self):
        path = self.db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA busy_timeout=5000;")
            if self._initialized_path != path:
                conn.executescript(SCHEMA_SQL)
                conn.commit()
                self._initialized_path = path
                cols = {r[1] for r in conn.execute("PRAGMA table_info(automations)").fetchall()}
                if "category" not in cols:
                    conn.execute("ALTER TABLE automations ADD COLUMN category TEXT NOT NULL DEFAULT '通用'")
                if "priority" not in cols:
                    conn.execute("ALTER TABLE automations ADD COLUMN priority INTEGER NOT NULL DEFAULT 50")
                conn.commit()
                self._seed_defaults_if_needed(conn)
            with conn:
                yield conn
        finally:
            conn.close()

    def _seed_defaults_if_needed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT value FROM automation_meta WHERE key = 'seeded_v1'").fetchone()
        if row is not None:
            return
        rule = build_night_bath_zero_cold_rule()
        now = utc_now_iso()
        conn.execute(
            """
            INSERT OR IGNORE INTO automations (
                automation_id, name, description, enabled, sort_order, trigger_type,
                triggers_json, conditions_json, actions_json, exit_conditions_json,
                execution_policy_json, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                rule.automation_id,
                rule.name,
                rule.description,
                1 if rule.enabled else 0,
                rule.sort_order,
                rule.trigger_type,
                _dumps([t.model_dump() for t in rule.triggers]),
                _dumps(rule.conditions.model_dump()) if rule.conditions else None,
                _dumps([a.model_dump() for a in rule.actions]),
                _dumps(rule.exit_conditions.model_dump()) if rule.exit_conditions else None,
                _dumps(rule.execution_policy.model_dump()),
                now,
                now,
            ),
        )
        conn.execute("INSERT OR REPLACE INTO automation_meta (key, value) VALUES ('seeded_v1', ?)", (now,))
        conn.commit()

    def _row_to_rule(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "automationId": row["automation_id"],
            "automation_id": row["automation_id"],
            "name": row["name"],
            "description": row["description"],
            "category": row["category"] if "category" in row.keys() else "通用",
            "priority": int(row["priority"]) if "priority" in row.keys() else 50,
            "enabled": bool(row["enabled"]),
            "sort_order": row["sort_order"],
            "triggerType": row["trigger_type"],
            "trigger_type": row["trigger_type"],
            "triggers": _loads(row["triggers_json"], []),
            "conditions": _loads(row["conditions_json"], None),
            "actions": _loads(row["actions_json"], []),
            "exitConditions": _loads(row["exit_conditions_json"], None),
            "exit_conditions": _loads(row["exit_conditions_json"], None),
            "executionPolicy": _loads(row["execution_policy_json"], {}),
            "execution_policy": _loads(row["execution_policy_json"], {}),
            "version": row["version"],
            "last_triggered_at": row["last_triggered_at"],
            "last_status": row["last_status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # --- Rules CRUD ---

    def list_rules(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                sql = "SELECT * FROM automations"
                if enabled_only:
                    sql += " WHERE enabled = 1"
                sql += " ORDER BY priority DESC, sort_order ASC, created_at ASC"
                rows = conn.execute(sql).fetchall()
                return [self._row_to_rule(r) for r in rows]

    def get_rule(self, automation_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automations WHERE automation_id = ?", (automation_id,)
                ).fetchone()
                return self._row_to_rule(row) if row else None

    def create_rule(self, payload: AutomationRuleCreate) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                aid = (payload.automation_id or "").strip() or f"auto_{uuid.uuid4().hex[:12]}"
                now = utc_now_iso()
                max_order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM automations").fetchone()[0]
                order = payload.sort_order if payload.sort_order > 0 else int(max_order) + 1
                conn.execute(
                    """
                    INSERT INTO automations (
                        automation_id, name, description, category, priority, enabled, sort_order, trigger_type,
                        triggers_json, conditions_json, actions_json, exit_conditions_json,
                        execution_policy_json, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        aid,
                        payload.name.strip(),
                        payload.description.strip(),
                        (payload.category or "通用").strip(),
                        int(payload.priority),
                        1 if payload.enabled else 0,
                        order,
                        payload.trigger_type,
                        _dumps([t.model_dump() for t in payload.triggers]),
                        _dumps(payload.conditions.model_dump()) if payload.conditions else None,
                        _dumps([a.model_dump() for a in payload.actions]),
                        _dumps(payload.exit_conditions.model_dump()) if payload.exit_conditions else None,
                        _dumps(payload.execution_policy.model_dump()),
                        now,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM automations WHERE automation_id = ?", (aid,)).fetchone()
                from app.admin_policy import bind
                bind("automation", aid, self._row_to_rule(row), new=True)
                conn.commit()
                return self._row_to_rule(row)

    @staticmethod
    def _invalidate(conn, aid: str, reason: str) -> None:
        """Same transaction as the rule revision; never transfer leases on edit or clone."""
        now = utc_now_iso()
        conn.execute("DELETE FROM automation_meta WHERE key IN "
                     "(SELECT 'lease:'||resource_key FROM automation_device_ownership WHERE automation_id=?)", (aid,))
        owners = conn.execute("DELETE FROM automation_device_ownership WHERE automation_id=?", (aid,))
        jobs = conn.execute(
            "UPDATE automation_delayed_tasks SET status='cancelled', cancel_reason=?, updated_at=? "
            "WHERE automation_id=? AND status='pending'", (reason, now, aid))
        if jobs.rowcount:
            conn.execute("UPDATE automation_executions SET status='cancelled', finished_at=?, error_message=? "
                         "WHERE automation_id=? AND status='waiting_delay'", (now, reason, aid))
        if owners.rowcount or jobs.rowcount:
            conn.execute(
                "INSERT INTO automation_logs(execution_id,automation_id,automation_name,phase,status,summary,detail_json,created_at) "
                "SELECT ?,automation_id,name,'ownership','cancelled',?,?,? FROM automations WHERE automation_id=?",
                ("event_" + uuid.uuid4().hex, reason, _dumps(dict(code="stale_task", source="rule_edit",
                    version=conn.execute("SELECT version FROM automations WHERE automation_id=?", (aid,)).fetchone()[0],
                    owners=owners.rowcount, tasks=jobs.rowcount)), now, aid))
            conn.execute("DELETE FROM automation_logs WHERE log_id <= "
                         "(SELECT log_id FROM automation_logs ORDER BY log_id DESC LIMIT 1 OFFSET ?)", (MAX_LOG_ROWS,))

    def update_rule(self, automation_id: str, payload: AutomationRuleUpdate) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM automations WHERE automation_id = ?", (automation_id,)
                ).fetchone()
                if not existing:
                    return None
                now = utc_now_iso()
                expected = getattr(payload, "expected_version", None)
                if expected is not None and expected != existing["version"]:
                    from app.automation.models import RuleVersionConflict
                    raise RuleVersionConflict("规则已更新，请重新载入后再保存")
                changed = payload.model_fields_set
                bump_version = bool(changed & {
                    "triggers", "conditions", "actions", "exit_conditions", "execution_policy", "trigger_type"
                }) or (payload.enabled is not None and payload.enabled != bool(existing["enabled"]))
                next_ver = int(existing["version"]) + int(bump_version)
                if bump_version:
                    self._invalidate(conn, automation_id, "规则修改或停用，旧任务已失效")
                fields = {
                    "name": payload.name.strip() if payload.name is not None else existing["name"],
                    "description": payload.description.strip() if payload.description is not None else existing["description"],
                    "category": (payload.category.strip() or "通用") if payload.category is not None else (existing["category"] if "category" in existing.keys() else "通用"),
                    "priority": int(payload.priority) if payload.priority is not None else (int(existing["priority"]) if "priority" in existing.keys() else 50),
                    "enabled": (1 if payload.enabled else 0) if payload.enabled is not None else existing["enabled"],
                    "sort_order": payload.sort_order if payload.sort_order is not None else existing["sort_order"],
                    "trigger_type": payload.trigger_type if payload.trigger_type is not None else existing["trigger_type"],
                    "triggers_json": _dumps([t.model_dump() for t in payload.triggers]) if payload.triggers is not None else existing["triggers_json"],
                    "conditions_json": _dumps(payload.conditions.model_dump()) if payload.conditions is not None else (None if "conditions" in changed else existing["conditions_json"]),
                    "actions_json": _dumps([a.model_dump() for a in payload.actions]) if payload.actions is not None else existing["actions_json"],
                    "exit_conditions_json": _dumps(payload.exit_conditions.model_dump()) if payload.exit_conditions is not None else (None if "exit_conditions" in changed else existing["exit_conditions_json"]),
                    "execution_policy_json": _dumps(payload.execution_policy.model_dump()) if payload.execution_policy is not None else existing["execution_policy_json"],
                    "version": next_ver,
                    "updated_at": now,
                }
                conn.execute(
                    """
                    UPDATE automations SET
                        name = ?, description = ?, category = ?, priority = ?, enabled = ?, sort_order = ?, trigger_type = ?,
                        triggers_json = ?, conditions_json = ?, actions_json = ?,
                        exit_conditions_json = ?, execution_policy_json = ?,
                        version = ?, updated_at = ?
                    WHERE automation_id = ?
                    """,
                    (
                        fields["name"],
                        fields["description"],
                        fields["category"],
                        fields["priority"],
                        fields["enabled"],
                        fields["sort_order"],
                        fields["trigger_type"],
                        fields["triggers_json"],
                        fields["conditions_json"],
                        fields["actions_json"],
                        fields["exit_conditions_json"],
                        fields["execution_policy_json"],
                        fields["version"],
                        fields["updated_at"],
                        automation_id,
                    ),
                )
                row = conn.execute("SELECT * FROM automations WHERE automation_id = ?", (automation_id,)).fetchone()
                from app.admin_policy import bind
                bind("automation", automation_id, self._row_to_rule(row), new=False)
                conn.commit()
                return self._row_to_rule(row)

    def duplicate_rule(self, automation_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM automations WHERE automation_id = ?", (automation_id,)
                ).fetchone()
                if not existing:
                    return None
                new_id = f"auto_{uuid.uuid4().hex[:12]}"
                now = utc_now_iso()
                max_order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM automations").fetchone()[0]
                copy_name = f"{existing['name'][:72]}（副本）"
                cat = existing["category"] if "category" in existing.keys() else "通用"
                prio = int(existing["priority"]) if "priority" in existing.keys() else 50
                conn.execute(
                    """
                    INSERT INTO automations (
                        automation_id, name, description, category, priority, enabled, sort_order, trigger_type,
                        triggers_json, conditions_json, actions_json, exit_conditions_json,
                        execution_policy_json, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        new_id,
                        copy_name,
                        existing["description"],
                        cat,
                        prio,
                        int(max_order) + 1,
                        existing["trigger_type"],
                        existing["triggers_json"],
                        existing["conditions_json"],
                        existing["actions_json"],
                        existing["exit_conditions_json"],
                        existing["execution_policy_json"],
                        now,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM automations WHERE automation_id = ?", (new_id,)).fetchone()
                from app.admin_policy import bind
                bind("automation", new_id, self._row_to_rule(row), new=True)
                conn.commit()
                return self._row_to_rule(row)

    def rule_execution_stats(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT automation_id,
                           SUM(CASE WHEN status != 'running' THEN 1 ELSE 0 END) AS total,
                           SUM(CASE WHEN status IN ('success', 'ok', 'completed', 'exited', 'waiting_delay') THEN 1 ELSE 0 END) AS ok_cnt,
                           SUM(CASE WHEN status IN ('failed', 'error', 'partial_success') THEN 1 ELSE 0 END) AS fail_cnt
                    FROM automation_executions
                    GROUP BY automation_id
                    """
                ).fetchall()
                out: dict[str, dict[str, Any]] = {}
                for r in rows:
                    tot = int(r["total"] or 0)
                    ok = int(r["ok_cnt"] or 0)
                    fail = int(r["fail_cnt"] or 0)
                    out[r["automation_id"]] = {
                        "run_count": tot,
                        "success_count": ok,
                        "failed_count": fail,
                        "success_rate": round((ok / tot) * 100, 1) if tot > 0 else None,
                    }
                return out

    def finalize_stale_running_executions(self, reason: str = "服务重启导致执行中断") -> int:
        """Mark orphaned status='running' executions from a prior process as failed (preserves all history)."""
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE automation_executions
                    SET status = 'failed', finished_at = COALESCE(finished_at, ?), error_message = COALESCE(error_message, ?)
                    WHERE status = 'running'
                    """,
                    (now, reason),
                )
                return cur.rowcount

    def list_merges(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                sql = "SELECT * FROM automation_merges"
                if active_only:
                    sql += " WHERE reverted_at IS NULL"
                sql += " ORDER BY created_at DESC LIMIT 20"
                rows = conn.execute(sql).fetchall()
                return [
                    {
                        "merge_id": r["merge_id"],
                        "merged_rule_id": r["merged_rule_id"],
                        "merged_rule_name": r["merged_rule_name"],
                        "source_rule_ids": _loads(r["source_rule_ids_json"], []),
                        "source_enabled": _loads(r["source_enabled_json"], {}),
                        "created_at": r["created_at"],
                        "reverted_at": r["reverted_at"],
                    }
                    for r in rows
                ]

    def apply_rule_merge(
        self,
        source_rule_ids: list[str],
        merged_payload: AutomationRuleCreate,
    ) -> dict[str, Any]:
        """Create merged multi-window rule, disable original rules (preserving logs), and store undo record."""
        source_enabled: dict[str, bool] = {}
        for sid in source_rule_ids:
            r = self.get_rule(sid)
            if not r:
                raise KeyError(sid)
            source_enabled[sid] = bool(r["enabled"])

        merged_rule = self.create_rule(merged_payload)
        merge_id = f"mrg_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                for sid in source_rule_ids:
                    self._invalidate(conn, sid, "规则合并，旧任务已失效")
                    conn.execute(
                        "UPDATE automations SET enabled = 0, version = version + 1, updated_at = ? WHERE automation_id = ?",
                        (now, sid),
                    )
                conn.execute(
                    """
                    INSERT INTO automation_merges (
                        merge_id, merged_rule_id, merged_rule_name,
                        source_rule_ids_json, source_enabled_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        merge_id,
                        merged_rule["automation_id"],
                        merged_rule["name"],
                        _dumps(source_rule_ids),
                        _dumps(source_enabled),
                        now,
                    ),
                )
                conn.commit()
        return {
            "merge_id": merge_id,
            "merged_rule": merged_rule,
            "archived_rule_ids": source_rule_ids,
        }

    def revert_rule_merge(self, merge_id: str) -> dict[str, Any] | None:
        """Undo a merge: delete merged rule and restore original rules' enabled flags."""
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automation_merges WHERE merge_id = ? AND reverted_at IS NULL",
                    (merge_id,),
                ).fetchone()
                if not row:
                    return None
                merged_id = row["merged_rule_id"]
                src_enabled = _loads(row["source_enabled_json"], {})
                now = utc_now_iso()
                from app.automation.validator import validate_ownership
                for sid, was_on in src_enabled.items():
                    if was_on:
                        old = conn.execute("SELECT * FROM automations WHERE automation_id=?", (sid,)).fetchone()
                        if old and not validate_ownership(dict(self._row_to_rule(old), enabled=True))["valid"]:
                            raise ValueError("原规则的结束动作缺少安全保护，请修正后再恢复")
                self._invalidate(conn, merged_id, "撤销合并，旧任务已失效")
                conn.execute("DELETE FROM automations WHERE automation_id = ?", (merged_id,))
                for sid, was_on in src_enabled.items():
                    conn.execute(
                        "UPDATE automations SET enabled = ?, version = version + 1, updated_at = ? WHERE automation_id = ?",
                        (1 if was_on else 0, now, sid),
                    )
                conn.execute(
                    "UPDATE automation_merges SET reverted_at = ? WHERE merge_id = ?",
                    (now, merge_id),
                )
                conn.commit()
                return {
                    "reverted": True,
                    "merge_id": merge_id,
                    "deleted_merged_rule_id": merged_id,
                    "restored_rule_ids": list(src_enabled.keys()),
                }

    def delete_rule(self, automation_id: str) -> bool:
        with self._lock:
            with self._connect() as conn:
                self._invalidate(conn, automation_id, "删除规则，旧任务已失效")
                cur = conn.execute("DELETE FROM automations WHERE automation_id = ?", (automation_id,))
                conn.commit()
                return cur.rowcount > 0

    def reorder_rules(self, ordered_ids: list[str]) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                now = utc_now_iso()
                for idx, aid in enumerate(ordered_ids):
                    conn.execute(
                        "UPDATE automations SET sort_order = ?, updated_at = ? WHERE automation_id = ?",
                        (idx, now, aid),
                    )
                conn.commit()
        return self.list_rules()

    def record_rule_run(self, automation_id: str, status: str, *, triggered_at: str | None = None) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE automations SET last_triggered_at = ?, last_status = ? WHERE automation_id = ?",
                    (triggered_at or utc_now_iso(), status, automation_id),
                )
                conn.commit()

    # --- Executions ---

    def create_execution(
        self,
        *,
        automation_id: str,
        execution_version: int,
        trigger_device: str | None,
        trigger_state: dict[str, Any] | None,
        trigger_reason: str,
    ) -> str:
        eid = f"exec_{uuid.uuid4().hex[:12]}"
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO automation_executions (
                        execution_id, automation_id, execution_version,
                        trigger_device, trigger_state_json, trigger_reason,
                        status, owned_resources_json, started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'running', '[]', ?)
                    """,
                    (
                        eid,
                        automation_id,
                        execution_version,
                        trigger_device,
                        _dumps(_log_values(trigger_state or {})),
                        trigger_reason,
                        utc_now_iso(),
                    ),
                )
                conn.commit()
        emit("automation.started", automation_id, automation_id=automation_id, status="accepted")
        return eid

    def finish_execution(
        self,
        execution_id: str,
        status: str,
        *,
        owned_resources: list[str] | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._lock:
            with self._connect() as conn:
                if owned_resources is not None:
                    conn.execute(
                        """
                        UPDATE automation_executions
                        SET status = ?, owned_resources_json = ?, finished_at = ?, error_message = ?
                        WHERE execution_id = ?
                        """,
                        (status, _dumps(owned_resources), utc_now_iso(), error_message, execution_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE automation_executions
                        SET status = ?, finished_at = ?, error_message = ?
                        WHERE execution_id = ?
                        """,
                        (status, utc_now_iso(), error_message, execution_id),
                    )
                conn.commit()

    # --- Delayed Tasks ---

    def _row_to_task(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "taskId": row["task_id"],
            "task_id": row["task_id"],
            "automationId": row["automation_id"],
            "automation_id": row["automation_id"],
            "executionId": row["execution_id"],
            "execution_id": row["execution_id"],
            "deviceId": row["device_id"],
            "device_id": row["device_id"],
            "resource_key": row["resource_key"],
            "action": _loads(row["action_json"], {}),
            "scheduledAt": row["scheduled_at"],
            "scheduled_at": row["scheduled_at"],
            "status": row["status"],
            "cancelReason": row["cancel_reason"],
            "cancel_reason": row["cancel_reason"],
            "executionVersion": row["execution_version"],
            "execution_version": row["execution_version"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_delayed_task(
        self,
        *,
        automation_id: str,
        execution_id: str,
        device_id: str,
        resource_key: str | None,
        action: dict[str, Any],
        delay_seconds: int,
        execution_version: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        base = now or datetime.now(timezone.utc)
        scheduled_at = (base + timedelta(seconds=int(delay_seconds))).isoformat()
        tid = f"task_{uuid.uuid4().hex[:12]}"
        now_iso = base.isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO automation_delayed_tasks (
                        task_id, automation_id, execution_id, device_id, resource_key,
                        action_json, scheduled_at, status, execution_version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                    """,
                    (
                        tid,
                        automation_id,
                        execution_id,
                        device_id,
                        resource_key,
                        _dumps(action),
                        scheduled_at,
                        execution_version,
                        now_iso,
                        now_iso,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM automation_delayed_tasks WHERE task_id = ?", (tid,)).fetchone()
                return self._row_to_task(row)

    def get_delayed_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM automation_delayed_tasks WHERE task_id = ?", (task_id,)).fetchone()
                return self._row_to_task(row) if row else None

    def list_delayed_tasks(
        self,
        *,
        automation_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                clauses, params = [], []
                if automation_id:
                    clauses.append("automation_id = ?")
                    params.append(automation_id)
                if status:
                    clauses.append("status = ?")
                    params.append(status)
                where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
                rows = conn.execute(
                    f"SELECT * FROM automation_delayed_tasks{where} ORDER BY scheduled_at ASC LIMIT ?",
                    (*params, limit),
                ).fetchall()
                return [self._row_to_task(r) for r in rows]

    def extend_delayed_task(self, task_id: str, extend_seconds: int) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automation_delayed_tasks WHERE task_id = ? AND status = 'pending'",
                    (task_id,),
                ).fetchone()
                if not row:
                    return None
                cur_dt = datetime.fromisoformat(row["scheduled_at"])
                new_dt = max(cur_dt, datetime.now(timezone.utc)) + timedelta(seconds=int(extend_seconds))
                conn.execute(
                    "UPDATE automation_delayed_tasks SET scheduled_at = ?, updated_at = ? WHERE task_id = ?",
                    (new_dt.isoformat(), utc_now_iso(), task_id),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM automation_delayed_tasks WHERE task_id = ?", (task_id,)).fetchone()
                return self._row_to_task(updated)

    def reset_delayed_task(self, task_id: str, delay_seconds: int) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automation_delayed_tasks WHERE task_id = ? AND status = 'pending'",
                    (task_id,),
                ).fetchone()
                if not row:
                    return None
                new_dt = datetime.now(timezone.utc) + timedelta(seconds=int(delay_seconds))
                conn.execute(
                    "UPDATE automation_delayed_tasks SET scheduled_at = ?, updated_at = ? WHERE task_id = ?",
                    (new_dt.isoformat(), utc_now_iso(), task_id),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM automation_delayed_tasks WHERE task_id = ?", (task_id,)).fetchone()
                return self._row_to_task(updated)

    def cancel_delayed_task(self, task_id: str, reason: str) -> bool:
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE automation_delayed_tasks
                    SET status = 'cancelled', cancel_reason = ?, updated_at = ?
                    WHERE task_id = ? AND status = 'pending'
                    """,
                    (reason, utc_now_iso(), task_id),
                )
                conn.commit()
                return cur.rowcount > 0

    def cancel_tasks_for_automation(self, automation_id: str, reason: str) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM automation_delayed_tasks WHERE automation_id = ? AND status = 'pending'",
                    (automation_id,),
                ).fetchall()
                if not rows:
                    return []
                now_iso = utc_now_iso()
                conn.execute(
                    """
                    UPDATE automation_delayed_tasks
                    SET status = 'cancelled', cancel_reason = ?, updated_at = ?
                    WHERE automation_id = ? AND status = 'pending'
                    """,
                    (reason, now_iso, automation_id),
                )
                conn.commit()
                return [self._row_to_task(r) for r in rows]

    def settle_delays(self, execution_id: str) -> None:
        """Do not report a completed parent while another branch is still waiting."""
        with self._lock, self._connect() as conn:
            states = {r[0] for r in conn.execute(
                "SELECT status FROM automation_delayed_tasks WHERE execution_id=?", (execution_id,))}
            if not states or states.intersection({"pending", "running"}):
                return
            status = next((s for s in ("failed", "expired", "cancelled") if s in states), "completed")
            conn.execute("UPDATE automation_executions SET status=?, finished_at=? "
                         "WHERE execution_id=? AND status='waiting_delay'",
                         (status, utc_now_iso(), execution_id))
            conn.commit()

    def mark_task_status(self, task_id: str, status: str, *, cancel_reason: str | None = None) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE automation_delayed_tasks
                    SET status = ?, cancel_reason = COALESCE(?, cancel_reason), updated_at = ?
                    WHERE task_id = ?
                    """,
                    (status, cancel_reason, utc_now_iso(), task_id),
                )
                conn.commit()

    def claim_pending_task_for_run(self, task_id: str) -> bool:
        """Atomic idempotent claim: only one worker can transition pending -> running."""
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    "UPDATE automation_delayed_tasks SET status = 'running', updated_at = ? WHERE task_id = ? AND status = 'pending'",
                    (utc_now_iso(), task_id),
                )
                conn.commit()
                return cur.rowcount == 1

    # --- Ownership & Manual Override ---

    def retire_stale_owners(self) -> list[dict[str, Any]]:
        """Privacy evidence is process-local. Never infer it from a persisted row."""
        with self._lock, self._connect() as conn:
            rows = conn.execute("""
                SELECT o.*, a.name FROM automation_device_ownership o
                LEFT JOIN automations a ON a.automation_id=o.automation_id
                WHERE o.owner_type='automation' AND (
                  a.automation_id IS NULL OR a.enabled=0 OR o.execution_version IS NOT a.version
                  OR o.resource_key LIKE '%:privacy_mask'
                  OR NOT EXISTS (SELECT 1 FROM automation_meta m WHERE m.key='lease:'||o.resource_key)
                  OR NOT EXISTS (SELECT 1 FROM automation_executions e
                      WHERE e.execution_id=o.execution_id AND e.automation_id=o.automation_id
                        AND e.execution_version=o.execution_version))
            """).fetchall()
            for row in rows:
                conn.execute("DELETE FROM automation_device_ownership WHERE resource_key=? AND updated_at=?",
                             (row["resource_key"], row["updated_at"]))
            conn.execute("DELETE FROM automation_meta WHERE key LIKE 'lease:%' AND key NOT IN "
                         "(SELECT 'lease:'||resource_key FROM automation_device_ownership WHERE owner_type='automation')")
            return [dict(r) for r in rows]

    def lease_evidence(self, key, eid):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM automation_meta WHERE key=?", ("lease:"+key,)).fetchone()
            proof = _loads(row[0], {}) if row else {}
            return proof if proof.get("execution_id") == eid else None

    def claim_ownership(
        self,
        resource_key: str,
        *,
        automation_id: str,
        execution_id: str,
        execution_version: int,
        before=None,
        after=None,
    ) -> None:
        now_iso = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO automation_device_ownership (
                        resource_key, owner_type, automation_id, execution_id,
                        execution_version, owned_at, updated_at
                    ) VALUES (?, 'automation', ?, ?, ?, ?, ?)
                    """,
                    (resource_key, automation_id, execution_id, execution_version, now_iso, now_iso),
                )
                conn.execute("INSERT OR REPLACE INTO automation_meta(key,value) VALUES(?,?)",
                             ("lease:"+resource_key, _dumps(dict(execution_id=execution_id, before=before, after=after))))
                conn.commit()

    def mark_manual_override(self, resource_key: str, *, source="manual") -> dict[str, Any] | None:
        """Mark a device resource as manually controlled; returns previous automation owner if any."""
        now_iso = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                prev = conn.execute(
                    "SELECT * FROM automation_device_ownership WHERE resource_key = ?",
                    (resource_key,),
                ).fetchone()
                prev_dict = dict(prev) if prev else None
                conn.execute("DELETE FROM automation_meta WHERE key=?", ("lease:"+resource_key,))
                conn.execute(
                    """
                    INSERT OR REPLACE INTO automation_device_ownership (
                        resource_key, owner_type, automation_id, execution_id,
                        execution_version, owned_at, updated_at
                    ) VALUES (?, ?, NULL, NULL, NULL, ?, ?)
                    """,
                    (resource_key, "manual" if source == "manual" else "external", now_iso, now_iso),
                )
                conn.commit()
                return prev_dict

    def get_ownership(self, resource_key: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automation_device_ownership WHERE resource_key = ?",
                    (resource_key,),
                ).fetchone()
                return dict(row) if row else None

    def release_ownership(self, resource_key: str, *, automation_id: str | None = None) -> None:
        with self._lock:
            with self._connect() as conn:
                if automation_id:
                    conn.execute(
                        "DELETE FROM automation_device_ownership WHERE resource_key = ? AND owner_type = 'automation' AND automation_id = ?",
                        (resource_key, automation_id),
                    )
                else:
                    conn.execute(
                        "DELETE FROM automation_device_ownership WHERE resource_key = ?",
                        (resource_key,),
                    )
                conn.execute("DELETE FROM automation_meta WHERE key=? AND NOT EXISTS "
                             "(SELECT 1 FROM automation_device_ownership WHERE resource_key=?)",
                             ("lease:"+resource_key, resource_key))
                conn.commit()

    def list_ownership(self) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute("SELECT * FROM automation_device_ownership ORDER BY updated_at DESC").fetchall()
                return [dict(r) for r in rows]

    # --- Audit Logs ---

    def add_log(
        self,
        *,
        automation_id: str,
        automation_name: str,
        phase: str,
        status: str,
        summary: str,
        execution_id: str | None = None,
        device_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> int:
        from app.core.logging import scrub_secrets
        summary = scrub_secrets(summary)[:420]
        detail = _log_values(detail or {})
        if not execution_id:
            execution_id = "event_" + uuid.uuid4().hex
        if "version" not in detail:
            rule = self.get_rule(automation_id)
            if rule:
                detail["version"] = rule["version"]
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO automation_logs (
                        execution_id, automation_id, automation_name, device_id,
                        phase, status, summary, detail_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        execution_id,
                        automation_id,
                        automation_name,
                        device_id,
                        phase,
                        status,
                        summary,
                        _dumps(detail) if detail is not None else None,
                        utc_now_iso(),
                    ),
                )
                # Keep table bounded
                conn.execute(
                    """
                    DELETE FROM automation_logs
                    WHERE log_id NOT IN (
                        SELECT log_id FROM automation_logs ORDER BY log_id DESC LIMIT ?
                    )
                    """,
                    (MAX_LOG_ROWS,),
                )
                conn.commit()
                log_id = int(cur.lastrowid or 0)
        if str(execution_id).startswith("event_") and status in ("skipped", "cancelled"):
            emit("automation.log", automation_id, automation_id=automation_id, status=status)
        return log_id


    def completed_delay_keys_for_latest_execution(self, automation_id: str) -> tuple[str | None, set[str]]:
        """Return (execution_id, resource_keys) for the latest non-exit execution whose delayed tasks already settled."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT execution_id, status
                FROM automation_executions
                WHERE automation_id = ? AND trigger_reason NOT LIKE '退出条件%'
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (automation_id,),
            ).fetchone()
            if not row or row["status"] not in ("completed", "cancelled", "exited"):
                return None, set()
            eid = row["execution_id"]
            task_rows = conn.execute(
                """
                SELECT resource_key, action_json, status
                FROM automation_delayed_tasks
                WHERE execution_id = ?
                """,
                (eid,),
            ).fetchall()
            settled_keys: set[str] = set()
            for tr in task_rows:
                if tr["status"] not in ("completed", "cancelled"):
                    continue
                if tr["resource_key"]:
                    settled_keys.add(tr["resource_key"])
                try:
                    payload = json.loads(tr["action_json"] or "{}")
                    for act in payload.get("actions") or []:
                        did = act.get("device_id")
                        prop = act.get("property") or ("power" if act.get("type") in ("device_on", "device_off") else None)
                        if did and prop:
                            settled_keys.add(f"{did}:{prop}")
                except Exception as exc:
                    logger.debug('skip malformed delayed action_json: %s', type(exc).__name__)
            return eid, settled_keys

    def list_execution_runs(
        self,
        *,
        automation_id: str | None = None,
        result_code: str | None = None,
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        """Aggregate automation_executions + logs + delayed_tasks into user-friendly per-run summaries."""
        _RESULT_LABELS = {
            "running": "执行中",
            "waiting": "等待执行",
            "completed": "正常完成",
            "early_completed": "提前完成",
            "noop": "无需操作",
            "manual_override": "手动接管",
            "partial_failed": "部分失败",
            "failed": "执行失败",
        }
        with self._lock, self._connect() as conn:
            rule_names = {
                r["automation_id"]: r["name"]
                for r in conn.execute("SELECT automation_id, name FROM automations")
            }
            clauses = []
            params: list[Any] = []
            if automation_id:
                clauses.append("automation_id = ?")
                params.append(automation_id)
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            fetch_limit = max(limit * 3, 60) if result_code else limit
            exec_rows = conn.execute(
                f"""
                SELECT * FROM automation_executions
                {where}
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (*params, fetch_limit),
            ).fetchall()
            if not exec_rows:
                return []
            eids = [r["execution_id"] for r in exec_rows]
            placeholders = ",".join("?" for _ in eids)
            log_rows = conn.execute(
                f"""
                SELECT * FROM automation_logs
                WHERE execution_id IN ({placeholders})
                ORDER BY created_at ASC
                """,
                eids,
            ).fetchall()
            task_rows = conn.execute(
                f"""
                SELECT task_id, execution_id, status, scheduled_at, cancel_reason, resource_key
                FROM automation_delayed_tasks
                WHERE execution_id IN ({placeholders})
                ORDER BY created_at ASC
                """,
                eids,
            ).fetchall()

        logs_by_eid: dict[str, list[dict[str, Any]]] = {}
        for lr in log_rows:
            d = dict(lr)
            try:
                d["detail"] = json.loads(d.get("detail_json") or "{}")
            except Exception:
                d["detail"] = {}
            logs_by_eid.setdefault(d.get("execution_id") or "", []).append(d)

        tasks_by_eid: dict[str, list[dict[str, Any]]] = {}
        for tr in task_rows:
            tasks_by_eid.setdefault(tr["execution_id"] or "", []).append(dict(tr))

        runs: list[dict[str, Any]] = []
        for er in exec_rows:
            eid = er["execution_id"]
            aid = er["automation_id"]
            raw_status = er["status"] or "completed"
            elogs = logs_by_eid.get(eid, [])
            etasks = tasks_by_eid.get(eid, [])
            codes = [str((lg.get("detail") or {}).get("code") or "") for lg in elogs if (lg.get("detail") or {}).get("code")]
            has_pending_task = any(t["status"] in ("pending", "running") for t in etasks)
            has_failed_log = any(lg.get("status") in ("failed", "unconfirmed") for lg in elogs)
            has_ok_action = any(lg.get("phase") in ("readback", "action") and lg.get("status") == "ok" for lg in elogs)

            if raw_status == "waiting_delay" or has_pending_task:
                rcode = "waiting"
            elif raw_status == "running":
                rcode = "running"
            elif "manual_override" in codes:
                rcode = "manual_override"
            elif raw_status == "failed" or (has_failed_log and not has_ok_action):
                rcode = "failed"
            elif has_failed_log and has_ok_action:
                rcode = "partial_failed"
            elif raw_status == "exited":
                rcode = "early_completed"
            elif raw_status == "skipped" or (
                raw_status in ("completed", "cancelled")
                and not has_ok_action
                and ("already_active" in codes or "missing_owner" in codes or "other_owner" in codes)
            ):
                rcode = "noop"
            else:
                rcode = "completed"

            if result_code and rcode != result_code:
                continue

            # Build concise plain-Chinese step timeline
            steps: list[str] = []
            issue_reason: str | None = None
            for lg in elogs:
                phase = lg.get("phase") or ""
                st_val = lg.get("status") or ""
                code = str((lg.get("detail") or {}).get("code") or "")
                summary = lg.get("summary") or ""
                if phase == "readback" and code == "claimed":
                    steps.append("已执行设备动作并确认生效")
                elif phase == "readback" and code == "released":
                    steps.append("已自动恢复设备状态并释放控制权")
                elif phase == "delay_create":
                    steps.append(summary)
                elif phase == "delay_cancel":
                    steps.append("提前结束，已取消待执行延时任务")
                elif phase == "action" and code == "already_active":
                    steps.append("设备已处于目标状态，无需重复操作")
                elif phase == "action" and code == "manual_override":
                    msg = "检测到您已手动接管设备，保持手动状态"
                    steps.append(msg)
                    issue_reason = msg
                elif phase in ("action", "readback", "exit", "delay_fire") and st_val in ("failed", "unconfirmed"):
                    steps.append(summary)
                    if not issue_reason:
                        issue_reason = summary
                elif phase == "action" and code == "missing_owner":
                    msg = "未持有设备控制权，未执行自动恢复"
                    steps.append(msg)
                    if not issue_reason:
                        issue_reason = msg

            if not steps:
                steps.append(er["trigger_reason"] or _RESULT_LABELS.get(rcode, raw_status))

            duration_sec: float | None = None
            try:
                if er["started_at"] and er["finished_at"]:
                    t0 = datetime.fromisoformat(er["started_at"])
                    t1 = datetime.fromisoformat(er["finished_at"])
                    duration_sec = round(max(0.0, (t1 - t0).total_seconds()), 1)
            except Exception as exc:
                logger.debug('skip malformed execution timestamp: %s', type(exc).__name__)

            try:
                owned_res = json.loads(er["owned_resources_json"] or "[]")
            except Exception:
                owned_res = []

            runs.append({
                "run_id": eid,
                "execution_id": eid,
                "automation_id": aid,
                "automation_name": rule_names.get(aid) or (elogs[0].get("automation_name") if elogs else aid),
                "rule_version": er["execution_version"],
                "trigger_device": er["trigger_device"],
                "trigger_reason": er["trigger_reason"],
                "result_code": rcode,
                "result_label": _RESULT_LABELS.get(rcode, raw_status),
                "raw_status": raw_status,
                "started_at": er["started_at"],
                "finished_at": er["finished_at"],
                "duration_seconds": duration_sec,
                "steps": steps,
                "issue_reason": issue_reason,
                "details": {
                    "execution_id": eid,
                    "rule_version": er["execution_version"],
                    "reason_codes": list(dict.fromkeys(codes)),
                    "owned_resources": owned_res,
                    "delayed_tasks": etasks,
                    "raw_logs": [
                        {
                            "phase": lg.get("phase"),
                            "status": lg.get("status"),
                            "summary": lg.get("summary"),
                            "device_id": lg.get("device_id"),
                            "detail": lg.get("detail"),
                            "created_at": lg.get("created_at"),
                        }
                        for lg in elogs
                    ],
                },
            })
            if len(runs) >= limit:
                break
        return runs


    def prune_old_records(self, *, keep_days: int = 30, max_logs: int = 5000, max_executions: int = 1500) -> dict[str, int]:
        """Prune aged automation_logs and finished automation_executions while preserving active state."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, keep_days))).isoformat()
        with self._lock, self._connect() as conn:
            del_logs = conn.execute("DELETE FROM automation_logs WHERE created_at < ?", (cutoff,)).rowcount
            del_logs += conn.execute(
                """
                DELETE FROM automation_logs
                WHERE rowid NOT IN (
                    SELECT rowid FROM automation_logs ORDER BY created_at DESC LIMIT ?
                )
                """,
                (max(100, max_logs),),
            ).rowcount
            del_execs = conn.execute(
                """
                DELETE FROM automation_executions
                WHERE status NOT IN ('running', 'waiting_delay') AND started_at < ?
                """,
                (cutoff,),
            ).rowcount
            del_execs += conn.execute(
                """
                DELETE FROM automation_executions
                WHERE status NOT IN ('running', 'waiting_delay')
                  AND execution_id NOT IN (
                      SELECT execution_id FROM automation_executions ORDER BY started_at DESC LIMIT ?
                  )
                """,
                (max(50, max_executions),),
            ).rowcount
            conn.commit()
        return {"deleted_logs": int(del_logs or 0), "deleted_executions": int(del_execs or 0)}

    def query_logs(
        self,
        *,
        automation_id: str | None = None,
        device_id: str | None = None,
        status: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                clauses, params = [], []
                if automation_id:
                    clauses.append("automation_id = ?")
                    params.append(automation_id)
                if device_id:
                    clauses.append("device_id = ?")
                    params.append(device_id)
                if status:
                    clauses.append("status = ?")
                    params.append(status)
                if since:
                    clauses.append("created_at >= ?")
                    params.append(since)
                if until:
                    clauses.append("created_at <= ?")
                    params.append(until)
                where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
                rows = conn.execute(
                    f"SELECT * FROM automation_logs{where} ORDER BY log_id DESC LIMIT ?",
                    (*params, min(max(1, limit), 300)),
                ).fetchall()
                return [
                    {
                        "log_id": r["log_id"],
                        "execution_id": r["execution_id"],
                        "automation_id": r["automation_id"],
                        "automation_name": r["automation_name"],
                        "device_id": r["device_id"],
                        "phase": r["phase"],
                        "status": r["status"],
                        "summary": r["summary"],
                        "detail": _loads(r["detail_json"], None),
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
