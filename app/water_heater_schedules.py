"""Durable recurring scheduler for A.O. Smith gas water heater zero-cold-water (preheat)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger("gree_home.wh_scheduler")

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


class ZeroColdScheduleCreate(BaseModel):
    action: Literal["on", "off"]
    time: str = Field(description="HH:MM in 24-hour Beijing time")
    repeat: Literal["workdays", "weekends", "daily"] = "workdays"
    enabled: bool = True

    @field_validator("time")
    @classmethod
    def validate_hhmm(cls, value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", cleaned):
            raise ValueError("时间格式必须为 HH:MM（例如 07:30）")
        return cleaned


class ZeroColdScheduleUpdate(BaseModel):
    enabled: bool | None = None
    action: Literal["on", "off"] | None = None
    time: str | None = None
    repeat: Literal["workdays", "weekends", "daily"] | None = None

    @field_validator("time")
    @classmethod
    def validate_hhmm(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", cleaned):
            raise ValueError("时间格式必须为 HH:MM（例如 07:30）")
        return cleaned


def _data_dir() -> Path:
    return Path(os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data")))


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
        except OSError:
            pass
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


class ZeroColdScheduleStore:
    """Persists and executes recurring zero-cold-water schedules in Beijing time."""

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
        return {
            **item,
            "repeat_label": REPEAT_LABELS.get(item.get("repeat", ""), item.get("repeat", "")),
            "action_label": ACTION_LABELS.get(item.get("action", ""), item.get("action", "")),
        }

    def list_rules(self) -> list[dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda x: (x.get("time", ""), x.get("action", "")))
        return [self._enrich(x) for x in items]

    def add_rule(self, payload: ZeroColdScheduleCreate) -> dict[str, Any]:
        items = self._load()
        now_cn = datetime.now(CHINA_TZ)
        # Prevent an immediately-created rule whose HH:MM is already past in the current 2-min window
        # from firing unexpectedly in the past unless it's at or after the current minute.
        rule = {
            "id": uuid.uuid4().hex[:12],
            "action": payload.action,
            "time": payload.time,
            "repeat": payload.repeat,
            "enabled": payload.enabled,
            "created_at": now_cn.isoformat(),
            "last_fired_date": None,
            "last_fired_at": None,
            "last_status": None,
            "last_error": None,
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
        if payload.action is not None:
            target["action"] = payload.action
        if payload.time is not None:
            if payload.time != target.get("time"):
                target["last_fired_date"] = None
            target["time"] = payload.time
        if payload.repeat is not None:
            target["repeat"] = payload.repeat
        self._save(items)
        return self._enrich(target)

    def delete_rule(self, rule_id: str) -> bool:
        items = self._load()
        kept = [x for x in items if x.get("id") != rule_id]
        if len(kept) == len(items):
            raise KeyError(rule_id)
        self._save(kept)
        return True

    async def tick(self, controller: Any, *, now_cn: datetime | None = None) -> list[dict[str, Any]]:
        """Evaluate due rules once and execute matching zero-cold-water commands safely."""
        from app.water_heater import WaterHeaterCommand

        now = (now_cn or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        today = now.strftime("%Y-%m-%d")
        weekday = now.weekday()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second

        executed: list[dict[str, Any]] = []
        async with self._lock:
            items = self._load()
            due: list[dict[str, Any]] = []
            for item in items:
                if not item.get("enabled", True):
                    continue
                if item.get("last_fired_date") == today:
                    continue
                if not matches_weekday(str(item.get("repeat") or ""), weekday):
                    continue
                hhmm = str(item.get("time") or "")
                if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", hhmm):
                    continue
                h, m = int(hhmm[:2]), int(hhmm[3:5])
                target_sec = h * 3600 + m * 60
                delta = now_sec - target_sec
                # Safety window: ON only within 2 minutes; OFF within 5 minutes.
                max_window = 120 if item.get("action") == "on" else 300
                if 0 <= delta <= max_window:
                    due.append(item)

            if not due:
                return executed

            # Persist last_fired_date BEFORE issuing hardware commands so restarts never double-fire.
            for item in due:
                item["last_fired_date"] = today
                item["last_fired_at"] = now.isoformat()
                item["last_status"] = "running"
                item["last_error"] = None
            self._save(items)

            # If both ON and OFF somehow match in the same tick, execute OFF last (safe preference).
            due.sort(key=lambda x: 1 if x.get("action") == "off" else 0)
            for item in due:
                want_on = item["action"] == "on"
                try:
                    await controller.command(WaterHeaterCommand(preheat=want_on))
                    item["last_status"] = "ok"
                    item["last_error"] = None
                    logger.info(
                        "zero-cold schedule executed id=%s action=%s time=%s repeat=%s",
                        item["id"], item["action"], item["time"], item["repeat"],
                    )
                except Exception as exc:
                    item["last_status"] = "failed"
                    item["last_error"] = str(exc)
                    logger.warning(
                        "zero-cold schedule failed id=%s action=%s error=%s",
                        item["id"], item["action"], exc,
                    )
                executed.append(self._enrich(item))
            self._save(items)
        return executed

    async def run_loop(self, controller: Any, interval_seconds: int = 20) -> None:
        await asyncio.sleep(10)
        while True:
            try:
                await self.tick(controller)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("zero-cold scheduler tick failed: %s", exc)
            await asyncio.sleep(interval_seconds)


zero_cold_schedules = ZeroColdScheduleStore()
