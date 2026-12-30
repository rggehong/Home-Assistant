"""Unified Smart Home Timer Center V2.0 (SQLite-persisted server scheduler).

Reuses ``app.automation.capabilities``, ``app.automation.device_hub``, and
``app.scenes`` with zero protocol duplication. Preserves legacy ``/api/schedules``
intact for backwards compatibility.
"""
from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Literal
import uuid
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from app.automation.capabilities import is_timer_action_allowed
from app.automation.device_hub import execute_device_action
from app.domain.scene_result import scene_result
from app.timer_workflow import (
    WorkflowConditionGroup,
    evaluate_workflow_condition,
    execute_workflow_nodes,
    is_workflow_protective_off,
    validate_workflow_safety,
)
from app.control_context import control_context, provenance
from app.realtime import emit
from app.core.logging import get_logger
from app.scheduling import run_periodic

logger = get_logger("timers_v2")

DEFAULT_TIMEZONE = (os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai"))
MAX_RUN_HISTORY = 500
START_GRACE_SECONDS = 120
COMPENSATE_OFF_GRACE_SECONDS = 900

ScheduleKind = Literal["once", "countdown", "daily", "workdays", "weekends", "weekly"]
MisfirePolicy = Literal["skip", "compensate_off"]


class TimerActionItem(BaseModel):
    kind: Literal["device", "scene"] = "device"
    device_id: str | None = None
    action_type: Literal["device_on", "device_off", "device_set_mode", "device_set_value", "execute_scene"] = "device_off"
    property: str | None = None
    value: Any = None
    scene_id: str | None = None
    delay_seconds: int = Field(default=0, ge=0, le=300)

    @model_validator(mode="after")
    def validate_target(self) -> "TimerActionItem":
        if self.kind == "scene" or self.action_type == "execute_scene":
            self.kind = "scene"
            self.action_type = "execute_scene"
            if not (self.scene_id and self.scene_id.strip()):
                raise ValueError("场景动作缺少 scene_id")
            self.scene_id = self.scene_id.strip()
        else:
            if not (self.device_id and self.device_id.strip()):
                raise ValueError("设备动作缺少 device_id")
            self.device_id = self.device_id.strip()
        return self


class TimerFollowupSpec(BaseModel):
    delay_minutes: int = Field(ge=1, le=720)
    action: TimerActionItem


class TimerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    schedule_kind: ScheduleKind = "once"
    run_at: str | None = None
    countdown_minutes: int | None = Field(default=None, ge=1, le=1440)
    time_of_day: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    weekdays: list[int] = Field(default_factory=list)
    date_start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    timezone: str = DEFAULT_TIMEZONE
    actions: list[TimerActionItem] = Field(default_factory=list, max_length=12)
    workflow_nodes: list[dict[str, Any]] | None = None
    entry_condition: WorkflowConditionGroup | None = None
    followup: TimerFollowupSpec | None = None
    misfire_policy: MisfirePolicy = "skip"
    max_retries: int = Field(default=1, ge=0, le=3)

    @model_validator(mode="after")
    def validate_schedule(self) -> "TimerCreateRequest":
        try:
            ZoneInfo(self.timezone)
        except Exception as exc:
            raise ValueError(f"无效时区: {self.timezone}") from exc
        if not self.actions and not self.workflow_nodes:
            raise ValueError("定时任务至少需要一个执行动作或工作流步骤")
        if self.date_start and self.date_end and self.date_start > self.date_end:
            raise ValueError("生效开始日期不能晚于结束日期")
        if self.schedule_kind == "once":
            if not self.run_at:
                raise ValueError("单次任务必须指定执行时间 run_at")
        elif self.schedule_kind == "countdown":
            if not self.countdown_minutes and not self.run_at:
                raise ValueError("倒计时任务必须指定 countdown_minutes 或 run_at")
        else:
            if not self.time_of_day:
                raise ValueError("周期任务必须指定 time_of_day (HH:MM)")
            hh, mm = (int(x) for x in self.time_of_day.split(":"))
            if not (0 <= hh <= 23 and 0 <= mm <= 59):
                raise ValueError("time_of_day 必须在 00:00–23:59 之间")
            if self.schedule_kind == "weekly":
                cleaned = sorted({int(d) for d in self.weekdays if 0 <= int(d) <= 6})
                if not cleaned:
                    raise ValueError("自定义星期任务至少选择一天 (0=周一..6=周日)")
                self.weekdays = cleaned
        return self


class TimerUpdateRequest(TimerCreateRequest):
    pass


class TimerToggleRequest(BaseModel):
    enabled: bool


@contextlib.contextmanager
def _live_run(timer_id: str, workflow: bool):
    topic = "workflow" if workflow else "schedule"
    emit(f"{topic}.started", timer_id, timer_id=timer_id, status="accepted")
    try:
        yield
    except (Exception, asyncio.CancelledError):
        emit(f"{topic}.finished", timer_id, timer_id=timer_id, status="failed")
        raise


def _data_dir() -> Path:
    return Path(
        os.getenv(
            "GREE_DATA_DIR",
            str(Path(__file__).resolve().parent.parent / "data"),
        )
    )


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(raw: str | None, tz_name: str = DEFAULT_TIMEZONE) -> datetime | None:
    if not raw:
        return None
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))
    return dt


def compute_next_run(
    *,
    schedule_kind: str,
    run_at: str | None = None,
    countdown_minutes: int | None = None,
    time_of_day: str | None = None,
    weekdays: list[int] | None = None,
    date_start: str | None = None,
    date_end: str | None = None,
    tz_name: str = DEFAULT_TIMEZONE,
    after: datetime | None = None,
) -> datetime | None:
    """Compute next aware execution datetime in the configured timezone."""
    tz = ZoneInfo(tz_name)
    ref = (after or _now_utc()).astimezone(tz)

    if schedule_kind == "countdown":
        if countdown_minutes is not None:
            return (ref + timedelta(minutes=int(countdown_minutes))).replace(second=0, microsecond=0) if countdown_minutes >= 60 else (ref + timedelta(minutes=int(countdown_minutes))).replace(microsecond=0)
        parsed = _parse_iso(run_at, tz_name)
        return parsed.astimezone(tz) if parsed else None

    if schedule_kind == "once":
        parsed = _parse_iso(run_at, tz_name)
        if parsed is None:
            return None
        return parsed.astimezone(tz)

    if not time_of_day:
        return None
    hh, mm = (int(x) for x in time_of_day.split(":"))
    allowed_days: set[int]
    if schedule_kind == "daily":
        allowed_days = {0, 1, 2, 3, 4, 5, 6}
    elif schedule_kind == "workdays":
        allowed_days = {0, 1, 2, 3, 4}
    elif schedule_kind == "weekends":
        allowed_days = {5, 6}
    elif schedule_kind == "weekly":
        allowed_days = {int(d) for d in (weekdays or []) if 0 <= int(d) <= 6}
    else:
        return None
    if not allowed_days:
        return None

    start_date = datetime.strptime(date_start, "%Y-%m-%d").date() if date_start else None
    end_date = datetime.strptime(date_end, "%Y-%m-%d").date() if date_end else None
    base_date = ref.date()
    if start_date and start_date > base_date:
        base_date = start_date

    for day_offset in range(0, 366):
        cand_date = base_date + timedelta(days=day_offset)
        if end_date and cand_date > end_date:
            return None
        if cand_date.weekday() not in allowed_days:
            continue
        cand = datetime(cand_date.year, cand_date.month, cand_date.day, hh, mm, tzinfo=tz)
        if cand > ref:
            return cand
    return None


def _is_protective_off(actions: list[dict[str, Any]]) -> bool:
    return bool(actions) and all(
        a.get("kind") == "device" and (
            a.get("action_type") == "device_off"
            or (a.get("property") in ("power", "heating", "preheat", "light") and a.get("value") is False)
        )
        for a in actions
    )


class TimerCenter:
    """SQLite-backed unified timer scheduler reusing DeviceHub & SceneManager."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_override = db_path
        self._lock = asyncio.Lock()
        self._running = False
        self._last_tick_at: str | None = None
        self._init_done_for: Path | None = None

    @property
    def db_path(self) -> Path:
        return self._db_override or (_data_dir() / "timers.db")

    @contextlib.contextmanager
    def _connect(self):
        path = self.db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            if self._init_done_for != path:
                self._init_schema(conn)
                self._init_done_for = path
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS timers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                schedule_kind TEXT NOT NULL,
                run_at TEXT,
                time_of_day TEXT,
                weekdays_json TEXT NOT NULL DEFAULT '[]',
                timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
                actions_json TEXT NOT NULL,
                followup_json TEXT,
                misfire_policy TEXT NOT NULL DEFAULT 'skip',
                max_retries INTEGER NOT NULL DEFAULT 1,
                next_run_at TEXT,
                last_run_at TEXT,
                last_status TEXT DEFAULT 'pending',
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS timer_followups (
                id TEXT PRIMARY KEY,
                timer_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                device_id TEXT NOT NULL,
                action_json TEXT NOT NULL,
                scheduled_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                cancel_reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                executed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_tf_status_sched ON timer_followups(status, scheduled_at);
            CREATE TABLE IF NOT EXISTS timer_runs (
                id TEXT PRIMARY KEY,
                timer_id TEXT NOT NULL,
                timer_name TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'timer',
                planned_at TEXT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                duration_ms INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                confirmed INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                error TEXT DEFAULT '',
                results_json TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_tr_started ON timer_runs(started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_tr_timer ON timer_runs(timer_id, started_at DESC);
            CREATE TABLE IF NOT EXISTS timer_workflow_checkpoints (
                id TEXT PRIMARY KEY,
                timer_id TEXT NOT NULL,
                timer_name TEXT NOT NULL,
                run_id TEXT NOT NULL,
                remaining_nodes_json TEXT NOT NULL,
                prior_results_json TEXT NOT NULL DEFAULT '[]',
                resume_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                cancel_reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                resumed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_twc_status_resume ON timer_workflow_checkpoints(status, resume_at);
            """
        )
        # Incremental schema migrations for existing timers.db
        cols = {r[1] for r in conn.execute("PRAGMA table_info(timers)").fetchall()}
        for col_name, col_def in (
            ("date_start", "TEXT"),
            ("date_end", "TEXT"),
            ("entry_condition_json", "TEXT"),
            ("workflow_json", "TEXT"),
        ):
            if col_name not in cols:
                conn.execute(f"ALTER TABLE timers ADD COLUMN {col_name} {col_def}")
        conn.commit()

    @staticmethod
    def _row_to_timer(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        wf_raw = row["workflow_json"] if "workflow_json" in keys else None
        ec_raw = row["entry_condition_json"] if "entry_condition_json" in keys else None
        return {
            "id": row["id"],
            "name": row["name"],
            "enabled": bool(row["enabled"]),
            "schedule_kind": row["schedule_kind"],
            "run_at": row["run_at"],
            "time_of_day": row["time_of_day"],
            "weekdays": json.loads(row["weekdays_json"] or "[]"),
            "date_start": row["date_start"] if "date_start" in keys else None,
            "date_end": row["date_end"] if "date_end" in keys else None,
            "timezone": row["timezone"],
            "actions": json.loads(row["actions_json"] or "[]"),
            "workflow_nodes": json.loads(wf_raw) if wf_raw else None,
            "entry_condition": json.loads(ec_raw) if ec_raw else None,
            "followup": json.loads(row["followup_json"]) if row["followup_json"] else None,
            "misfire_policy": row["misfire_policy"],
            "max_retries": int(row["max_retries"]),
            "next_run_at": row["next_run_at"],
            "last_run_at": row["last_run_at"],
            "last_status": row["last_status"] or "pending",
            "last_error": row["last_error"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "timer_id": row["timer_id"],
            "timer_name": row["timer_name"],
            "source": row["source"],
            "planned_at": row["planned_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "duration_ms": int(row["duration_ms"] or 0),
            "status": row["status"],
            "confirmed": bool(row["confirmed"]),
            "retry_count": int(row["retry_count"] or 0),
            "error": row["error"] or "",
            "results": json.loads(row["results_json"] or "[]"),
        }

    @staticmethod
    def _row_to_followup(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "timer_id": row["timer_id"],
            "run_id": row["run_id"],
            "device_id": row["device_id"],
            "action": json.loads(row["action_json"] or "{}"),
            "scheduled_at": row["scheduled_at"],
            "status": row["status"],
            "cancel_reason": row["cancel_reason"] or "",
            "created_at": row["created_at"],
            "executed_at": row["executed_at"],
        }

    def validate_actions(self, actions: list[TimerActionItem], followup: TimerFollowupSpec | None, main_module: Any) -> None:
        scene_ids = set()
        try:
            scene_ids = {s["id"] for s in main_module.scene_manager.list_scenes()}
        except Exception as fallback_error:
            logger.debug("scene catalog lookup: %s", type(fallback_error).__name__)
        all_items = list(actions) + ([followup.action] if followup else [])
        for act in all_items:
            if act.kind == "scene":
                if scene_ids and act.scene_id not in scene_ids:
                    raise ValueError(f"智能场景不存在: {act.scene_id}")
                continue
            ok, reason = is_timer_action_allowed(
                act.device_id or "",
                act.action_type,
                act.property,
                act.value,
                main_module,
            )
            if not ok:
                raise ValueError(reason)

    @staticmethod
    def _row_to_checkpoint(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "timer_id": row["timer_id"],
            "timer_name": row["timer_name"],
            "run_id": row["run_id"],
            "remaining_nodes": json.loads(row["remaining_nodes_json"] or "[]"),
            "prior_results": json.loads(row["prior_results_json"] or "[]"),
            "resume_at": row["resume_at"],
            "status": row["status"],
            "cancel_reason": row["cancel_reason"] or "",
            "created_at": row["created_at"],
            "resumed_at": row["resumed_at"],
        }

    def list_checkpoints(self, *, status: str | None = "pending") -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM timer_workflow_checkpoints WHERE status=? ORDER BY resume_at ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM timer_workflow_checkpoints ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
        return [self._row_to_checkpoint(r) for r in rows]

    def cancel_checkpoint(self, checkpoint_id: str, reason: str = "user_cancelled") -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE timer_workflow_checkpoints SET status='cancelled', cancel_reason=? WHERE id=? AND status='pending'",
                (reason, checkpoint_id),
            )
            conn.commit()
        return cur.rowcount > 0

    def create_timer(self, payload: TimerCreateRequest, main_module: Any) -> dict[str, Any]:
        if payload.actions or payload.followup:
            self.validate_actions(payload.actions, payload.followup, main_module)
        if payload.workflow_nodes:
            validate_workflow_safety(payload.workflow_nodes, main_module)
        now = _now_utc()
        next_dt = compute_next_run(
            schedule_kind=payload.schedule_kind,
            run_at=payload.run_at,
            countdown_minutes=payload.countdown_minutes,
            time_of_day=payload.time_of_day,
            weekdays=payload.weekdays,
            date_start=payload.date_start,
            date_end=payload.date_end,
            tz_name=payload.timezone,
            after=now,
        )
        if next_dt is None:
            raise ValueError("无法计算有效的下次执行时间")
        if payload.schedule_kind in ("once", "countdown") and next_dt <= now:
            raise ValueError("执行时间不能早于当前时间")
        tid = uuid.uuid4().hex[:12]
        now_iso = now.isoformat()
        run_at_val = next_dt.isoformat() if payload.schedule_kind in ("once", "countdown") else None
        next_iso = next_dt.isoformat() if payload.enabled else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO timers (
                    id, name, enabled, schedule_kind, run_at, time_of_day,
                    weekdays_json, date_start, date_end, timezone, actions_json,
                    workflow_json, entry_condition_json, followup_json,
                    misfire_policy, max_retries, next_run_at, last_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    tid,
                    payload.name.strip(),
                    1 if payload.enabled else 0,
                    payload.schedule_kind,
                    run_at_val,
                    payload.time_of_day,
                    json.dumps(payload.weekdays),
                    payload.date_start,
                    payload.date_end,
                    payload.timezone,
                    json.dumps([a.model_dump() for a in payload.actions], ensure_ascii=False),
                    json.dumps(payload.workflow_nodes, ensure_ascii=False) if payload.workflow_nodes else None,
                    json.dumps(payload.entry_condition.model_dump(), ensure_ascii=False) if payload.entry_condition else None,
                    json.dumps(payload.followup.model_dump(), ensure_ascii=False) if payload.followup else None,
                    payload.misfire_policy,
                    payload.max_retries,
                    next_iso,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (tid,)).fetchone()
            from app.admin_policy import bind
            bind("timer", tid, self._row_to_timer(row), new=True)
            conn.commit()
        return self._row_to_timer(row)

    def list_timers(
        self,
        *,
        device_id: str | None = None,
        status: str | None = None,
        enabled: bool | None = None,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM timers ORDER BY enabled DESC, COALESCE(next_run_at, '9999') ASC, created_at DESC").fetchall()
        items = [self._row_to_timer(r) for r in rows]
        if enabled is not None:
            items = [i for i in items if i["enabled"] is enabled]
        if status:
            items = [i for i in items if i["last_status"] == status]
        if device_id:
            items = [i for i in items if any(a.get("device_id") == device_id for a in i["actions"])]
        return items

    def get_timer(self, timer_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (timer_id,)).fetchone()
        return self._row_to_timer(row) if row else None

    def update_timer(self, timer_id: str, payload: TimerUpdateRequest, main_module: Any) -> dict[str, Any]:
        existing = self.get_timer(timer_id)
        if existing is None:
            raise KeyError(timer_id)
        if payload.actions or payload.followup:
            self.validate_actions(payload.actions, payload.followup, main_module)
        if payload.workflow_nodes:
            validate_workflow_safety(payload.workflow_nodes, main_module)
        now = _now_utc()
        next_dt = compute_next_run(
            schedule_kind=payload.schedule_kind,
            run_at=payload.run_at,
            countdown_minutes=payload.countdown_minutes,
            time_of_day=payload.time_of_day,
            weekdays=payload.weekdays,
            date_start=payload.date_start,
            date_end=payload.date_end,
            tz_name=payload.timezone,
            after=now,
        )
        if payload.enabled and next_dt is None:
            raise ValueError("无法计算有效的下次执行时间")
        if payload.enabled and payload.schedule_kind in ("once", "countdown") and next_dt is not None and next_dt <= now:
            raise ValueError("执行时间不能早于当前时间")
        now_iso = now.isoformat()
        run_at_val = next_dt.isoformat() if (next_dt and payload.schedule_kind in ("once", "countdown")) else payload.run_at
        next_iso = next_dt.isoformat() if (payload.enabled and next_dt) else None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE timers SET
                    name=?, enabled=?, schedule_kind=?, run_at=?, time_of_day=?,
                    weekdays_json=?, date_start=?, date_end=?, timezone=?, actions_json=?,
                    workflow_json=?, entry_condition_json=?, followup_json=?,
                    misfire_policy=?, max_retries=?, next_run_at=?, updated_at=?
                WHERE id=?
                """,
                (
                    payload.name.strip(),
                    1 if payload.enabled else 0,
                    payload.schedule_kind,
                    run_at_val,
                    payload.time_of_day,
                    json.dumps(payload.weekdays),
                    payload.date_start,
                    payload.date_end,
                    payload.timezone,
                    json.dumps([a.model_dump() for a in payload.actions], ensure_ascii=False),
                    json.dumps(payload.workflow_nodes, ensure_ascii=False) if payload.workflow_nodes else None,
                    json.dumps(payload.entry_condition.model_dump(), ensure_ascii=False) if payload.entry_condition else None,
                    json.dumps(payload.followup.model_dump(), ensure_ascii=False) if payload.followup else None,
                    payload.misfire_policy,
                    payload.max_retries,
                    next_iso,
                    now_iso,
                    timer_id,
                ),
            )
            conn.execute(
                "UPDATE timer_followups SET status='cancelled', cancel_reason='timer_updated' WHERE timer_id=? AND status='pending'",
                (timer_id,),
            )
            conn.execute(
                "UPDATE timer_workflow_checkpoints SET status='cancelled', cancel_reason='timer_updated' WHERE timer_id=? AND status='pending'",
                (timer_id,),
            )
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (timer_id,)).fetchone()
            from app.admin_policy import bind
            bind("timer", timer_id, self._row_to_timer(row), new=False)
            conn.commit()
        return self._row_to_timer(row)

    def toggle_timer(self, timer_id: str, enabled: bool) -> dict[str, Any]:
        existing = self.get_timer(timer_id)
        if existing is None:
            raise KeyError(timer_id)
        now = _now_utc()
        next_iso: str | None = None
        if enabled:
            next_dt = compute_next_run(
                schedule_kind=existing["schedule_kind"],
                run_at=existing["run_at"],
                time_of_day=existing["time_of_day"],
                weekdays=existing["weekdays"],
                date_start=existing.get("date_start"),
                date_end=existing.get("date_end"),
                tz_name=existing["timezone"],
                after=now,
            )
            if next_dt is None or (existing["schedule_kind"] in ("once", "countdown") and next_dt <= now):
                raise ValueError("该单次任务时间已过期，请编辑时间后再启用")
            next_iso = next_dt.isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE timers SET enabled=?, next_run_at=?, updated_at=? WHERE id=?",
                (1 if enabled else 0, next_iso, now.isoformat(), timer_id),
            )
            if not enabled:
                conn.execute(
                    "UPDATE timer_followups SET status='cancelled', cancel_reason='timer_disabled' WHERE timer_id=? AND status='pending'",
                    (timer_id,),
                )
                conn.execute(
                    "UPDATE timer_workflow_checkpoints SET status='cancelled', cancel_reason='timer_disabled' WHERE timer_id=? AND status='pending'",
                    (timer_id,),
                )
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (timer_id,)).fetchone()
            from app.admin_policy import bind
            bind("timer", timer_id, self._row_to_timer(row), new=False)
            conn.commit()
        return self._row_to_timer(row)

    def duplicate_timer(self, timer_id: str) -> dict[str, Any]:
        existing = self.get_timer(timer_id)
        if existing is None:
            raise KeyError(timer_id)
        now = _now_utc()
        new_id = uuid.uuid4().hex[:12]
        copy_name = f"{existing['name'][:72]}（副本）"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO timers (
                    id, name, enabled, schedule_kind, run_at, time_of_day,
                    weekdays_json, date_start, date_end, timezone, actions_json,
                    workflow_json, entry_condition_json, followup_json,
                    misfire_policy, max_retries, next_run_at, last_status,
                    created_at, updated_at
                ) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'pending', ?, ?)
                """,
                (
                    new_id,
                    copy_name,
                    existing["schedule_kind"],
                    existing["run_at"],
                    existing["time_of_day"],
                    json.dumps(existing["weekdays"]),
                    existing.get("date_start"),
                    existing.get("date_end"),
                    existing["timezone"],
                    json.dumps(existing["actions"], ensure_ascii=False),
                    json.dumps(existing["workflow_nodes"], ensure_ascii=False) if existing.get("workflow_nodes") else None,
                    json.dumps(existing["entry_condition"], ensure_ascii=False) if existing.get("entry_condition") else None,
                    json.dumps(existing["followup"], ensure_ascii=False) if existing["followup"] else None,
                    existing["misfire_policy"],
                    existing["max_retries"],
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (new_id,)).fetchone()
            from app.admin_policy import bind
            bind("timer", new_id, self._row_to_timer(row), new=True)
            conn.commit()
        return self._row_to_timer(row)

    def delete_timer(self, timer_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM timers WHERE id = ?", (timer_id,))
            conn.execute(
                "UPDATE timer_followups SET status='cancelled', cancel_reason='timer_deleted' WHERE timer_id=? AND status='pending'",
                (timer_id,),
            )
            conn.execute(
                "UPDATE timer_workflow_checkpoints SET status='cancelled', cancel_reason='timer_deleted' WHERE timer_id=? AND status='pending'",
                (timer_id,),
            )
            conn.commit()
        return cur.rowcount > 0

    def list_runs(
        self,
        *,
        timer_id: str | None = None,
        device_id: str | None = None,
        status: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(200, int(limit)))
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM timer_runs ORDER BY started_at DESC LIMIT ?", (limit * 2,)).fetchall()
        runs = [self._row_to_run(r) for r in rows]
        if timer_id:
            runs = [r for r in runs if r["timer_id"] == timer_id]
        if status:
            runs = [r for r in runs if r["status"] == status]
        if device_id:
            runs = [r for r in runs if any(x.get("device_id") == device_id for x in r["results"])]
        return runs[:limit]

    def list_followups(self, *, status: str | None = "pending") -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM timer_followups WHERE status=? ORDER BY scheduled_at ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM timer_followups ORDER BY scheduled_at DESC LIMIT 50").fetchall()
        return [self._row_to_followup(r) for r in rows]

    def cancel_followup(self, followup_id: str, reason: str = "user_cancelled") -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE timer_followups SET status='cancelled', cancel_reason=? WHERE id=? AND status='pending'",
                (reason, followup_id),
            )
            conn.commit()
        return cur.rowcount > 0

    def summary(self) -> dict[str, Any]:
        tz = ZoneInfo(DEFAULT_TIMEZONE)
        today = _now_utc().astimezone(tz).date()
        timers = self.list_timers()
        enabled_cnt = sum(1 for t in timers if t["enabled"])
        today_pending = 0
        for t in timers:
            if not t["enabled"] or not t.get("next_run_at"):
                continue
            dt = _parse_iso(t["next_run_at"], t["timezone"])
            if dt and dt.astimezone(tz).date() == today:
                today_pending += 1
        error_cnt = sum(1 for t in timers if t["last_status"] in ("failed", "partial_success"))
        pending_followups = len(self.list_followups(status="pending"))
        return {
            "scheduler_running": self._running,
            "last_tick_at": self._last_tick_at,
            "timezone": DEFAULT_TIMEZONE,
            "total_count": len(timers),
            "enabled_count": enabled_cnt,
            "today_pending_count": today_pending,
            "error_count": error_cnt,
            "pending_followups_count": pending_followups,
        }

    def _record_run(
        self,
        *,
        run_id: str,
        timer_id: str,
        timer_name: str,
        source: str,
        planned_at: str | None,
        started_at: str,
        finished_at: str,
        duration_ms: int,
        status: str,
        confirmed: bool,
        retry_count: int,
        error: str,
        results: list[dict[str, Any]],
        workflow: bool = False,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO timer_runs (
                    id, timer_id, timer_name, source, planned_at, started_at,
                    finished_at, duration_ms, status, confirmed, retry_count,
                    error, results_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, timer_id, timer_name, source, planned_at, started_at,
                    finished_at, duration_ms, status, 1 if confirmed else 0,
                    retry_count, error, json.dumps(results, ensure_ascii=False),
                ),
            )
            conn.execute(
                """
                DELETE FROM timer_runs WHERE id NOT IN (
                    SELECT id FROM timer_runs ORDER BY started_at DESC LIMIT ?
                )
                """,
                (MAX_RUN_HISTORY,),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM timer_runs WHERE id = ?", (run_id,)).fetchone()
        topic = "workflow" if workflow else "schedule"
        # A checkpoint, skipped condition or notification is not a device receipt.
        reported = status
        if status == "success":
            effects = [r for r in results if (r.get("node_type") or r.get("kind"))
                       in ("device", "device_action", "parallel", "scene")]
            if not effects:
                reported = "completed"
            elif confirmed and all((r.get("node_type") or r.get("kind")) != "scene"
                                   and r.get("ok") is True and r.get("confirmed") is True for r in effects):
                reported = "confirmed"
            else:
                reported = "unconfirmed"
        emit(f"{topic}.finished", timer_id, timer_id=timer_id, status=reported, duration_ms=duration_ms)
        return self._row_to_run(row)

    async def _execute_action_list(
        self,
        actions: list[dict[str, Any]],
        main_module: Any,
        *,
        max_retries: int,
    ) -> tuple[str, bool, str, list[dict[str, Any]]]:
        results: list[dict[str, Any]] = []
        ok_count = 0
        confirmed_all = True
        errors: list[str] = []
        timer_id = provenance().get("timer_id")
        for idx, act in enumerate(actions):
            delay_s = int(act.get("delay_seconds") or 0)
            if idx > 0 and delay_s > 0:
                if timer_id:
                    emit("schedule.step", timer_id, timer_id=timer_id, action="delay", step=idx + 1, status="waiting_delay")
                await asyncio.sleep(min(delay_s, 300))
            if timer_id:
                emit("schedule.step", timer_id, timer_id=timer_id, step=idx + 1, status="running",
                     action="scene" if act.get("kind") == "scene" else act.get("action_type"))
            if act.get("kind") == "scene":
                sid = str(act.get("scene_id") or "")
                try:
                    outcome = scene_result(await main_module.scene_manager.run_scene(sid, main_module))
                    results.append({
                        "kind": "scene", "scene_id": sid, "ok": outcome.ok,
                        "confirmed": outcome.confirmed, "partial": outcome.partial, "error": outcome.error,
                    })
                    confirmed_all &= outcome.confirmed
                    if outcome.ok:
                        ok_count += 1
                    else:
                        errors.append(f"场景 {sid}: {outcome.error}")
                except Exception as exc:
                    confirmed_all = False
                    err_s = str(exc) or type(exc).__name__
                    errors.append(f"场景 {sid}: {err_s}")
                    results.append({"kind": "scene", "scene_id": sid, "ok": False, "confirmed": False, "error": err_s})
            else:
                did = str(act.get("device_id") or "")
                res = await execute_device_action(
                    source="timer",
                    device_id=did,
                    action_type=str(act.get("action_type") or "device_off"),
                    prop=act.get("property"),
                    value=act.get("value"),
                    params={},
                    main_module=main_module,
                    max_retries=max_retries,
                )
                ok = bool(res.get("ok"))
                conf = bool(res.get("confirmed"))
                if ok:
                    ok_count += 1
                if not conf:
                    confirmed_all = False
                if res.get("error"):
                    errors.append(f"{did}: {res['error']}")
                results.append({
                    "kind": "device",
                    "device_id": did,
                    "action_type": act.get("action_type"),
                    "property": act.get("property"),
                    "value": act.get("value"),
                    "ok": ok,
                    "confirmed": conf,
                    "offline": bool(res.get("offline")),
                    "error": res.get("error") or "",
                })
        if ok_count == len(actions) and len(actions) > 0:
            status = "success"
        elif ok_count > 0 or any(r.get("partial") for r in results):
            status = "partial_success"
        else:
            status = "failed"
        return status, (status == "success" and confirmed_all), "; ".join(errors), results

    async def execute_timer(
        self,
        timer: dict[str, Any],
        main_module: Any,
        *,
        source: str = "timer",
        planned_at: str | None = None,
        retry_count: int = 0,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        run_id = uuid.uuid4().hex[:12]
        t0 = time.monotonic()
        ref_now = now or _now_utc()
        started_iso = ref_now.isoformat()
        workflow = bool(timer.get("workflow_nodes"))

        from app.admin_policy import executable, validate_invoker
        if source in {"manual_run", "retry"}:
            validate_invoker("timer", timer)
        if not executable("timer", timer["id"], timer):
            reason = "任务授权失效或设备已停用"
            record = self._record_run(
                run_id=run_id, timer_id=timer["id"], timer_name=timer["name"], source=source,
                planned_at=planned_at, started_at=started_iso, finished_at=started_iso, duration_ms=0,
                status="skipped", confirmed=False, retry_count=retry_count, error=reason, results=[], workflow=workflow)
            with self._connect() as db:
                db.execute("UPDATE timers SET last_run_at=?,last_status='skipped',last_error=? WHERE id=?",
                           (started_iso, reason, timer["id"]))
                db.commit()
            return record

        # 1. Optional pre-execution entry condition guard (never treats unknown/offline as true)
        entry_cond = timer.get("entry_condition")
        if entry_cond:
            matched, unknown_hit, trace = await evaluate_workflow_condition(entry_cond, main_module)
            if not matched:
                reason = f"前置条件未满足({'含未知/离线' if unknown_hit else '不匹配'})：{trace}"
                finished_dt = now or _now_utc()
                run_rec = self._record_run(
                    run_id=run_id,
                    timer_id=timer["id"],
                    timer_name=timer["name"],
                    source=source,
                    planned_at=planned_at,
                    started_at=started_iso,
                    finished_at=finished_dt.isoformat(),
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    status="skipped",
                    confirmed=True,
                    retry_count=retry_count,
                    error=reason,
                    results=[{"node_type": "condition", "ok": True, "confirmed": True, "detail": reason}],
                    workflow=workflow,
                )
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE timers SET last_run_at=?, last_status='skipped', last_error=?, updated_at=? WHERE id=?",
                        (finished_dt.isoformat(), reason, finished_dt.isoformat(), timer["id"]),
                    )
                    conn.commit()
                return run_rec

        # 2. Execute either visual workflow_nodes OR legacy actions list
        wf_nodes = timer.get("workflow_nodes")
        paused_checkpoint: dict[str, Any] | None = None
        with _live_run(timer["id"], workflow), control_context("timer", timer_id=timer["id"], run_id=run_id, trigger=source):
            if wf_nodes:
                wf_out = await execute_workflow_nodes(
                    wf_nodes,
                    main_module,
                    max_retries=int(timer.get("max_retries", 1)),
                )
                status = wf_out["status"]
                confirmed = wf_out["confirmed"]
                error = wf_out["error"]
                results = wf_out["results"]
                paused_checkpoint = wf_out.get("paused_checkpoint")
            else:
                status, confirmed, error, results = await self._execute_action_list(
                    timer["actions"],
                    main_module,
                    max_retries=int(timer.get("max_retries", 1)),
                )

        finished_dt = now or _now_utc()
        duration_ms = int((time.monotonic() - t0) * 1000)

        # Persist workflow delay checkpoint if paused on a long delay node
        if paused_checkpoint:
            cp_id = uuid.uuid4().hex[:12]
            resume_at = (finished_dt + timedelta(seconds=int(paused_checkpoint["resume_after_seconds"]))).isoformat()
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO timer_workflow_checkpoints (
                        id, timer_id, timer_name, run_id, remaining_nodes_json,
                        prior_results_json, resume_at, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        cp_id,
                        timer["id"],
                        timer["name"],
                        run_id,
                        json.dumps(paused_checkpoint["remaining_nodes"], ensure_ascii=False),
                        json.dumps(results, ensure_ascii=False),
                        resume_at,
                        finished_dt.isoformat(),
                    ),
                )
                conn.commit()

        # Schedule persistent follow-up action when primary execution succeeded (or partially succeeded)
        followup = timer.get("followup")
        if followup and status in ("success", "partial_success"):
            delay_min = int(followup.get("delay_minutes") or 0)
            f_act = followup.get("action") or {}
            if delay_min > 0 and f_act:
                sched_at = (finished_dt + timedelta(minutes=delay_min)).isoformat()
                fid = uuid.uuid4().hex[:12]
                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO timer_followups (
                            id, timer_id, run_id, device_id, action_json,
                            scheduled_at, status, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                        """,
                        (
                            fid,
                            timer["id"],
                            run_id,
                            str(f_act.get("device_id") or f_act.get("scene_id") or ""),
                            json.dumps(f_act, ensure_ascii=False),
                            sched_at,
                            finished_dt.isoformat(),
                        ),
                    )
                    conn.commit()

        run_rec = self._record_run(
            run_id=run_id,
            timer_id=timer["id"],
            timer_name=timer["name"],
            source=source,
            planned_at=planned_at,
            started_at=started_iso,
            finished_at=finished_dt.isoformat(),
            duration_ms=duration_ms,
            status=status,
            confirmed=confirmed,
            retry_count=retry_count,
            error=error,
            results=results,
            workflow=workflow,
        )

        # Update last_run_at/last_status without changing next_run_at for manual_run/retry
        with self._connect() as conn:
            conn.execute(
                "UPDATE timers SET last_run_at=?, last_status=?, last_error=?, updated_at=? WHERE id=?",
                (finished_dt.isoformat(), status, error, finished_dt.isoformat(), timer["id"]),
            )
            conn.commit()
        return run_rec

    async def run_now(self, timer_id: str, main_module: Any) -> dict[str, Any]:
        timer = self.get_timer(timer_id)
        if timer is None:
            raise KeyError(timer_id)
        return await self.execute_timer(timer, main_module, source="manual_run", planned_at=None)

    async def retry_run(self, run_id: str, main_module: Any) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM timer_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        prev = self._row_to_run(row)
        timer = self.get_timer(prev["timer_id"])
        if timer is None:
            raise KeyError(prev["timer_id"])
        return await self.execute_timer(
            timer,
            main_module,
            source="retry",
            planned_at=prev["planned_at"],
            retry_count=prev["retry_count"] + 1,
        )

    async def tick_once(self, main_module: Any, *, now: datetime | None = None) -> int:
        """Process all due timers and due persistent followups once (idempotent)."""
        cur_now = now or _now_utc()
        self._last_tick_at = cur_now.isoformat()
        processed = 0

        async with self._lock:
            # 1. Process due timers
            for timer in self.list_timers(enabled=True):
                if not timer.get("next_run_at"):
                    continue
                due_dt = _parse_iso(timer["next_run_at"], timer["timezone"])
                if due_dt is None or due_dt > cur_now:
                    continue

                # Compute next schedule occurrence (or disable for one-shot/countdown) BEFORE executing
                if timer["schedule_kind"] in ("once", "countdown"):
                    new_enabled = 0
                    new_next: str | None = None
                else:
                    nxt = compute_next_run(
                        schedule_kind=timer["schedule_kind"],
                        time_of_day=timer["time_of_day"],
                        weekdays=timer["weekdays"],
                        date_start=timer.get("date_start"),
                        date_end=timer.get("date_end"),
                        tz_name=timer["timezone"],
                        after=cur_now,
                    )
                    new_enabled = 1
                    new_next = nxt.isoformat() if nxt else None

                # Claim atomically in DB so concurrent ticks or restarts never double-fire
                with self._connect() as conn:
                    claimed = conn.execute(
                        "UPDATE timers SET enabled=?, next_run_at=?, last_status='running', updated_at=? WHERE id=? AND next_run_at=?",
                        (new_enabled, new_next, cur_now.isoformat(), timer["id"], timer["next_run_at"]),
                    ).rowcount
                    conn.commit()
                if claimed == 0:
                    continue

                lag_seconds = (cur_now - due_dt).total_seconds()
                protective_off = (
                    is_workflow_protective_off(timer["workflow_nodes"])
                    if timer.get("workflow_nodes")
                    else _is_protective_off(timer["actions"])
                )
                allow_misfire = (
                    lag_seconds <= START_GRACE_SECONDS
                    or (
                        timer["misfire_policy"] == "compensate_off"
                        and protective_off
                        and lag_seconds <= COMPENSATE_OFF_GRACE_SECONDS
                    )
                )
                if not allow_misfire:
                    msg = f"错过计划时间 {int(lag_seconds)}s，按策略跳过未补执行"
                    self._record_run(
                        run_id=uuid.uuid4().hex[:12],
                        timer_id=timer["id"],
                        timer_name=timer["name"],
                        source="timer",
                        planned_at=timer["next_run_at"],
                        started_at=cur_now.isoformat(),
                        finished_at=cur_now.isoformat(),
                        duration_ms=0,
                        status="skipped",
                        confirmed=False,
                        retry_count=0,
                        error=msg,
                        results=[],
                        workflow=bool(timer.get("workflow_nodes")),
                    )
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE timers SET last_run_at=?, last_status='skipped', last_error=?, updated_at=? WHERE id=?",
                            (cur_now.isoformat(), msg, cur_now.isoformat(), timer["id"]),
                        )
                        conn.commit()
                    processed += 1
                    continue

                await self.execute_timer(timer, main_module, source="timer", planned_at=timer["next_run_at"], now=cur_now)
                processed += 1

            # 2. Process due persistent followups (delayed-off tasks)
            for fu in self.list_followups(status="pending"):
                sched_dt = _parse_iso(fu["scheduled_at"], DEFAULT_TIMEZONE)
                if sched_dt is None or sched_dt > cur_now:
                    continue
                with self._connect() as conn:
                    claimed = conn.execute(
                        "UPDATE timer_followups SET status='running' WHERE id=? AND status='pending'",
                        (fu["id"],),
                    ).rowcount
                    conn.commit()
                if claimed == 0:
                    continue
                lag = (cur_now - sched_dt).total_seconds()
                act = fu["action"]
                if lag > COMPENSATE_OFF_GRACE_SECONDS:
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE timer_followups SET status='skipped', cancel_reason='expired_after_restart', executed_at=? WHERE id=?",
                            (cur_now.isoformat(), fu["id"]),
                        )
                        conn.commit()
                    emit("schedule.finished", fu["timer_id"], timer_id=fu["timer_id"], status="skipped")
                    processed += 1
                    continue
                t0 = time.monotonic()
                with _live_run(fu["timer_id"], False), control_context(
                    "followup", timer_id=fu["timer_id"], run_id=fu["run_id"], task_id=fu["id"]
                ):
                    status, confirmed, error, results = await self._execute_action_list([act], main_module, max_retries=1)
                fin = _now_utc().isoformat()
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE timer_followups SET status=?, cancel_reason=?, executed_at=? WHERE id=?",
                        ("executed" if status == "success" else "failed", error, fin, fu["id"]),
                    )
                    conn.commit()
                timer_ref = self.get_timer(fu["timer_id"])
                self._record_run(
                    run_id=uuid.uuid4().hex[:12],
                    timer_id=fu["timer_id"],
                    timer_name=f"{(timer_ref or {}).get('name', '定时任务')}（延时后续）",
                    source="followup",
                    planned_at=fu["scheduled_at"],
                    started_at=cur_now.isoformat(),
                    finished_at=fin,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    status=status,
                    confirmed=confirmed,
                    retry_count=0,
                    error=error,
                    results=results,
                )
                processed += 1

            # 3. Process due persistent workflow delay checkpoints (survives restarts)
            for cp in self.list_checkpoints(status="pending"):
                resume_dt = _parse_iso(cp["resume_at"], DEFAULT_TIMEZONE)
                if resume_dt is None or resume_dt > cur_now:
                    continue
                with self._connect() as conn:
                    claimed = conn.execute(
                        "UPDATE timer_workflow_checkpoints SET status='running' WHERE id=? AND status='pending'",
                        (cp["id"],),
                    ).rowcount
                    conn.commit()
                if claimed == 0:
                    continue
                t0 = time.monotonic()
                with _live_run(cp["timer_id"], True), control_context(
                    "workflow_resume", timer_id=cp["timer_id"], run_id=cp["run_id"], task_id=cp["id"]
                ):
                    wf_out = await execute_workflow_nodes(
                        cp["remaining_nodes"],
                        main_module,
                        max_retries=1,
                        prior_results=cp["prior_results"],
                    )
                fin_dt = now or _now_utc()
                fin_iso = fin_dt.isoformat()
                next_cp = wf_out.get("paused_checkpoint")
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE timer_workflow_checkpoints SET status=?, cancel_reason=?, resumed_at=? WHERE id=?",
                        ("executed" if wf_out["status"] != "failed" else "failed", wf_out["error"], fin_iso, cp["id"]),
                    )
                    if next_cp:
                        new_cp_id = uuid.uuid4().hex[:12]
                        next_resume = (fin_dt + timedelta(seconds=int(next_cp["resume_after_seconds"]))).isoformat()
                        conn.execute(
                            """
                            INSERT INTO timer_workflow_checkpoints (
                                id, timer_id, timer_name, run_id, remaining_nodes_json,
                                prior_results_json, resume_at, status, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                            """,
                            (
                                new_cp_id,
                                cp["timer_id"],
                                cp["timer_name"],
                                cp["run_id"],
                                json.dumps(next_cp["remaining_nodes"], ensure_ascii=False),
                                json.dumps(wf_out["results"], ensure_ascii=False),
                                next_resume,
                                fin_iso,
                            ),
                        )
                    conn.execute(
                        "UPDATE timers SET last_run_at=?, last_status=?, last_error=?, updated_at=? WHERE id=?",
                        (fin_iso, wf_out["status"], wf_out["error"], fin_iso, cp["timer_id"]),
                    )
                    conn.commit()
                self._record_run(
                    run_id=uuid.uuid4().hex[:12],
                    timer_id=cp["timer_id"],
                    timer_name=f"{cp['timer_name']}（工作流续跑）",
                    source="followup",
                    planned_at=cp["resume_at"],
                    started_at=cur_now.isoformat(),
                    finished_at=fin_iso,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    status=wf_out["status"],
                    confirmed=wf_out["confirmed"],
                    retry_count=0,
                    error=wf_out["error"],
                    results=wf_out["results"],
                    workflow=True,
                )
                processed += 1

        return processed

    async def run_loop(self, main_module: Any, interval_seconds: float = 5.0) -> None:
        self._running = True
        try:
            await run_periodic("timers", lambda: self.tick_once(main_module), interval=interval_seconds)
        finally:
            self._running = False


timer_center = TimerCenter()
