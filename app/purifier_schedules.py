"""Durable recurring time-range scheduler for A.O. Smith DR1600HF2 purifier heating."""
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

from pydantic import BaseModel, Field, field_validator, model_validator

from app.water_heater_schedules import CHINA_TZ, REPEAT_LABELS, _hhmm_to_sec, _valid_hhmm, matches_weekday

logger = logging.getLogger("gree_home.purifier_scheduler")


class PurifierScheduleCreate(BaseModel):
    start_time: str = Field(description="Start HH:MM (turn ON heating)")
    end_time: str = Field(description="End HH:MM (turn OFF heating)")
    repeat: Literal["workdays", "weekends", "daily"] = "workdays"
    enabled: bool = True

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_times(cls, value: str) -> str:
        return _valid_hhmm(value)

    @model_validator(mode="after")
    def validate_distinct(self) -> "PurifierScheduleCreate":
        if self.start_time == self.end_time:
            raise ValueError("开启时间和关闭时间不能相同")
        return self


class PurifierScheduleUpdate(BaseModel):
    enabled: bool | None = None
    start_time: str | None = None
    end_time: str | None = None
    repeat: Literal["workdays", "weekends", "daily"] | None = None

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_times(cls, value: str | None) -> str | None:
        return _valid_hhmm(value) if value is not None else None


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


class PurifierScheduleStore:
    """Persists and executes recurring heating time-range schedules for DR1600HF2."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    def _path(self) -> Path:
        return _data_dir() / "purifier_schedules.json"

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
            "is_range": True,
            "repeat_label": REPEAT_LABELS.get(item.get("repeat", ""), item.get("repeat", "")),
        }

    def list_rules(self) -> list[dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda x: (x.get("start_time") or "", x.get("end_time") or ""))
        return [self._enrich(x) for x in items]

    def add_rule(self, payload: PurifierScheduleCreate) -> dict[str, Any]:
        items = self._load()
        rule = {
            "id": uuid.uuid4().hex[:12],
            "start_time": payload.start_time,
            "end_time": payload.end_time,
            "repeat": payload.repeat,
            "enabled": payload.enabled,
            "created_at": datetime.now(CHINA_TZ).isoformat(),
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

    def update_rule(self, rule_id: str, payload: PurifierScheduleUpdate) -> dict[str, Any]:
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
        if target.get("start_time") == target.get("end_time"):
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

    async def tick(self, controller: Any, *, now_cn: datetime | None = None) -> list[dict[str, Any]]:
        now = (now_cn or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        today = now.strftime("%Y-%m-%d")
        weekday = now.weekday()
        yesterday_weekday = (now - timedelta(days=1)).weekday()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second

        executed: list[dict[str, Any]] = []
        async with self._lock:
            items = self._load()
            due: list[tuple[dict[str, Any], str]] = []
            for item in items:
                if not item.get("enabled", True):
                    continue
                repeat = str(item.get("repeat") or "")
                st = str(item.get("start_time") or "")
                et = str(item.get("end_time") or "")
                if not (re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", st) and re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", et)):
                    continue
                st_sec = _hhmm_to_sec(st)
                et_sec = _hhmm_to_sec(et)
                cross_midnight = et_sec < st_sec

                if item.get("last_on_date") != today and matches_weekday(repeat, weekday):
                    if 0 <= (now_sec - st_sec) <= 120:
                        due.append((item, "on"))

                end_wd = yesterday_weekday if cross_midnight else weekday
                if item.get("last_off_date") != today and matches_weekday(repeat, end_wd):
                    if 0 <= (now_sec - et_sec) <= 300:
                        due.append((item, "off"))

            if not due:
                return executed

            for item, action in due:
                if action == "on":
                    item["last_on_date"] = today
                    item["last_on_status"] = "running"
                    item["last_on_error"] = None
                else:
                    item["last_off_date"] = today
                    item["last_off_status"] = "running"
                    item["last_off_error"] = None
            self._save(items)

            due.sort(key=lambda pair: 1 if pair[1] == "off" else 0)
            for item, action in due:
                want_on = action == "on"
                try:
                    reply = await controller.set_heating(want_on)
                    res = reply.get("result") if isinstance(reply, dict) else "confirmed"
                    if res in ("confirmed", "unchanged"):
                        status_val, err_val = "ok", None
                    elif res == "rejected":
                        status_val, err_val = "failed", "设备拒绝操作"
                    else:
                        st_obj = reply.get("status") if isinstance(reply, dict) else None
                        if isinstance(st_obj, dict) and st_obj.get("heating") is want_on:
                            status_val, err_val = "ok", None
                        elif hasattr(controller, "status"):
                            await asyncio.sleep(3)
                            latest = await controller.status(refresh=True)
                            if isinstance(latest, dict) and latest.get("heating") is want_on:
                                status_val, err_val = "ok", None
                            else:
                                status_val, err_val = "failed", "等待设备上报确认"
                        else:
                            status_val, err_val = "failed", "等待设备上报确认"
                except Exception as exc:
                    status_val = "failed"
                    err_val = str(exc) or type(exc).__name__

                if want_on:
                    item["last_on_status"] = status_val
                    item["last_on_error"] = err_val
                else:
                    item["last_off_status"] = status_val
                    item["last_off_error"] = err_val
                if status_val == "ok":
                    logger.info("purifier heating schedule executed id=%s action=%s", item["id"], action)
                else:
                    logger.warning("purifier heating schedule failed id=%s action=%s error=%s", item["id"], action, err_val)
                executed.append({"id": item["id"], "action": action, **self._enrich(item)})
            self._save(items)
        return executed

    async def run_loop(self, controller: Any, interval_seconds: int = 20) -> None:
        await asyncio.sleep(15)
        while True:
            try:
                await self.tick(controller)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("purifier scheduler tick failed: %s", exc)
            await asyncio.sleep(interval_seconds)


purifier_schedules = PurifierScheduleStore()
