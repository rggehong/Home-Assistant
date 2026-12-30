"""Durable recurring time-range scheduler for A.O. Smith gas water heater zero-cold-water."""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.logging import get_logger
from app.domain.models import ClaimedScheduleCommand
from app.scheduling import ClaimBatch, dispatch_claimed, expired_start, run_periodic

logger = get_logger("wh_scheduler")

CHINA_TZ = timezone(timedelta(hours=8))

REPEAT_LABELS: dict[str, str] = {
    "workdays": "工作日",
    "weekends": "周末",
    "daily": "每天",
}

ACTION_LABELS: dict[str, str] = {
    "on": "开启零冷水",
    "off": "关闭零冷水",
}


def _valid_hhmm(value: str) -> str:
    cleaned = value.strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", cleaned):
        raise ValueError("时间格式必须为 HH:MM（例如 07:30）")
    return cleaned


class ZeroColdScheduleCreate(BaseModel):
    start_time: str = Field(description="Start HH:MM (turn ON zero-cold-water)")
    end_time: str = Field(description="End HH:MM (turn OFF zero-cold-water)")
    repeat: Literal["workdays", "weekends", "daily"] = "workdays"
    enabled: bool = True

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_times(cls, value: str) -> str:
        return _valid_hhmm(value)

    @model_validator(mode="after")
    def validate_distinct(self) -> "ZeroColdScheduleCreate":
        if self.start_time == self.end_time:
            raise ValueError("开启时间和关闭时间不能相同")
        return self


class ZeroColdScheduleUpdate(BaseModel):
    enabled: bool | None = None
    start_time: str | None = None
    end_time: str | None = None
    repeat: Literal["workdays", "weekends", "daily"] | None = None

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_times(cls, value: str | None) -> str | None:
        return _valid_hhmm(value) if value is not None else None


def _data_dir() -> Path:
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError as fallback_error:
            logger.debug("temporary file cleanup: %s", type(fallback_error).__name__)
        raise


def matches_weekday(repeat: str, weekday: int) -> bool:
    """Return True if Python weekday (0=Mon .. 6=Sun) matches repeat rule."""
    if repeat == "workdays":
        return 0 <= weekday <= 4
    if repeat == "weekends":
        return weekday in (5, 6)
    if repeat == "daily":
        return True
    return False


def _hhmm_to_sec(hhmm: str) -> int:
    return int(hhmm[:2]) * 3600 + int(hhmm[3:5]) * 60


class ZeroColdScheduleStore:
    """Persists and executes recurring zero-cold-water time-range schedules in Beijing time."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    def _path(self) -> Path:
        return _data_dir() / "water_heater_schedules.json"

    def _load(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self._path().read_text(encoding="utf-8"))
            items = raw.get("items") if isinstance(raw, dict) else raw
            return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        _atomic_write_json(self._path(), {"items": items})

    def _enrich(self, item: dict[str, Any]) -> dict[str, Any]:
        is_range = bool(item.get("start_time") and item.get("end_time"))
        return {
            **item,
            "is_range": is_range,
            "repeat_label": REPEAT_LABELS.get(item.get("repeat", ""), item.get("repeat", "")),
            "action_label": (
                "零冷水时段"
                if is_range
                else ACTION_LABELS.get(item.get("action", ""), item.get("action", ""))
            ),
        }

    def list_rules(self) -> list[dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda x: (x.get("start_time") or x.get("time") or "", x.get("end_time") or ""))
        return [self._enrich(x) for x in items]

    def add_rule(self, payload: ZeroColdScheduleCreate) -> dict[str, Any]:
        items = self._load()
        now_cn = datetime.now(CHINA_TZ)
        rule = {
            "id": uuid.uuid4().hex[:12],
            "start_time": payload.start_time,
            "end_time": payload.end_time,
            "repeat": payload.repeat,
            "enabled": payload.enabled,
            "created_at": now_cn.isoformat(),
            "last_on_date": None,
            "last_on_status": None,
            "last_on_error": None,
            "last_off_date": None,
            "last_off_status": None,
            "last_off_error": None,
        }
        items.append(rule)
        self._save(items)
        return self._enrich(rule)

    def update_rule(self, rule_id: str, payload: ZeroColdScheduleUpdate) -> dict[str, Any]:
        items = self._load()
        target = next((x for x in items if x.get("id") == rule_id), None)
        if target is None:
            raise KeyError(rule_id)
        if payload.enabled is not None:
            target["enabled"] = payload.enabled
        if payload.start_time is not None:
            if payload.start_time != target.get("start_time"):
                target["last_on_date"] = None
            target["start_time"] = payload.start_time
        if payload.end_time is not None:
            if payload.end_time != target.get("end_time"):
                target["last_off_date"] = None
            target["end_time"] = payload.end_time
        if payload.repeat is not None:
            target["repeat"] = payload.repeat
        if target.get("start_time") and target.get("end_time") and target["start_time"] == target["end_time"]:
            raise ValueError("开启时间和关闭时间不能相同")
        self._save(items)
        return self._enrich(target)

    def delete_rule(self, rule_id: str) -> bool:
        items = self._load()
        kept = [x for x in items if x.get("id") != rule_id]
        if len(kept) == len(items):
            raise KeyError(rule_id)
        self._save(kept)
        return True

    async def tick(self, controller: Any, *, executor: Any = None, now_cn: datetime | None = None) -> list[dict[str, Any]]:
        """Evaluate due range & legacy rules once and execute zero-cold-water commands safely."""

        now = (now_cn or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        today = now.strftime("%Y-%m-%d")
        weekday = now.weekday()
        yesterday_weekday = (now - timedelta(days=1)).weekday()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second

        executed: list[dict[str, Any]] = []
        async with self._lock:
            items = self._load()
            # Collect (item, action, is_range)
            due: list[tuple[dict[str, Any], str, bool]] = []

            for item in items:
                if not item.get("enabled", True):
                    continue
                repeat = str(item.get("repeat") or "")

                if item.get("start_time") and item.get("end_time"):
                    st = str(item["start_time"])
                    et = str(item["end_time"])
                    if not (re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", st) and re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", et)):
                        continue
                    st_sec = _hhmm_to_sec(st)
                    et_sec = _hhmm_to_sec(et)
                    cross_midnight = et_sec < st_sec

                    # Check START (ON) trigger: today's weekday must match; 2-min safety window
                    if item.get("last_on_date") != today and matches_weekday(repeat, weekday):
                        delta_on = now_sec - st_sec
                        if 0 <= delta_on <= 120:
                            due.append((item, "on", True))

                    # Check END (OFF) trigger: if cross-midnight, match yesterday's weekday; 5-min window
                    end_wd = yesterday_weekday if cross_midnight else weekday
                    if item.get("last_off_date") != today and matches_weekday(repeat, end_wd):
                        delta_off = now_sec - et_sec
                        if 0 <= delta_off <= 300:
                            due.append((item, "off", True))
                else:
                    # Backward compatibility for legacy single-action rules
                    if item.get("last_fired_date") == today or not matches_weekday(repeat, weekday):
                        continue
                    hhmm = str(item.get("time") or "")
                    if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", hhmm):
                        continue
                    delta = now_sec - _hhmm_to_sec(hhmm)
                    max_window = 120 if item.get("action") == "on" else 300
                    if 0 <= delta <= max_window:
                        due.append((item, str(item["action"]), False))

            if not due:
                return executed

            # Persist fired markers BEFORE hardware write so restarts never double-fire.
            for item, action, is_range in due:
                if is_range:
                    if action == "on":
                        item["last_on_date"] = today
                        item["last_on_status"] = "running"
                        item["last_on_error"] = None
                    else:
                        item["last_off_date"] = today
                        item["last_off_status"] = "running"
                        item["last_off_error"] = None
                else:
                    item["last_fired_date"] = today
                    item["last_fired_at"] = now.isoformat()
                    item["last_status"] = "running"
                    item["last_error"] = None
            batch = ClaimBatch(self, items)

            # Execute OFF after ON if both match in the same tick
            due.sort(key=lambda pair: 1 if pair[1] == "off" else 0)
            for item, action, is_range in due:
                if not batch.current(item):
                    continue
                want_on = action == "on"
                key = f"last_{action}" if is_range else "last"
                start = item["start_time"] if is_range else item["time"]
                if want_on and expired_start(now, start, now if now_cn else datetime.now(CHINA_TZ)):
                    item[f"{key}_status"] = "skipped"
                    item[f"{key}_error"] = "不在启动时间窗口，未补开"
                    batch.finish(item)
                    executed.append({"id": item["id"], "action": action, **self._enrich(item)})
                    continue
                try:
                    command = ClaimedScheduleCommand("water-heater", "device_set_value",
                                                     property="preheat", value=want_on)
                    result = await dispatch_claimed(executor, command, water_heater=controller)
                    if not (result.ok and result.confirmed):
                        raise RuntimeError(result.error or result.code)
                    item[f"{key}_status"] = "ok"
                    item[f"{key}_error"] = None
                    logger.info("zero-cold schedule executed id=%s action=%s", item["id"], action)
                except Exception as exc:
                    item[f"{key}_status"] = "failed"
                    item[f"{key}_error"] = str(exc) or type(exc).__name__
                    logger.warning("zero-cold schedule failed id=%s action=%s type=%s",
                                   item["id"], action, type(exc).__name__)
                executed.append({"id": item["id"], "action": action, **self._enrich(item)})
                batch.finish(item)
        return executed

    async def run_loop(self, controller: Any = None, interval_seconds: int = 20, *, executor: Any = None) -> None:
        await run_periodic("preheat", lambda: self.tick(controller, executor=executor),
                           interval=interval_seconds, delay=10,
                           is_idle=lambda: not any(x.get("enabled") for x in self._load()))


zero_cold_schedules = ZeroColdScheduleStore()
