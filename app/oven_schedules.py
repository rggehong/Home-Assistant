"""Recurring & one-shot cooking schedule engine for A.O. Smith Steam Oven (KZQ45-M1Wi)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictInt, field_validator, model_validator

from app.ailink_kitchen import OVEN_MODES
from app.water_heater_schedules import CHINA_TZ, _hhmm_to_sec, _valid_hhmm, matches_weekday
from app.core.logging import get_logger
from app.domain.models import ClaimedScheduleCommand
from app.scheduling import ClaimBatch, dispatch_claimed, expired_start, run_periodic

logger = get_logger("oven_scheduler")

OVEN_REPEAT_LABELS: dict[str, str] = {
    "once": "仅一次",
    "workdays": "工作日（周一~五）",
    "weekends": "周末（周六~日）",
    "daily": "每天",
}


class OvenScheduleCreate(BaseModel):
    start_time: str = Field(..., description="启动时间 HH:MM (北京时间)")
    repeat: Literal["once", "workdays", "weekends", "daily"] = "once"
    work_model: StrictInt = Field(..., ge=1, le=19)
    temperature: StrictInt | None = Field(default=None, ge=28, le=230)
    minutes: StrictInt = Field(default=20, ge=1, le=180)
    enabled: bool = True

    @field_validator("start_time")
    @classmethod
    def check_time(cls, v: str) -> str:
        return _valid_hhmm(v)

    @model_validator(mode="after")
    def validate_mode(self) -> "OvenScheduleCreate":
        if self.work_model not in OVEN_MODES:
            raise ValueError("请选择受支持的蒸烤箱烹饪模式")
        spec = OVEN_MODES[self.work_model]
        temp = spec["default_temp"] if self.temperature is None else self.temperature
        if not (spec["min_temp"] <= temp <= spec["max_temp"]):
            raise ValueError(f"{spec['name']}温度范围应为 {spec['min_temp']}–{spec['max_temp']}℃")
        self.temperature = temp
        return self


class OvenScheduleUpdate(BaseModel):
    start_time: str | None = None
    repeat: Literal["once", "workdays", "weekends", "daily"] | None = None
    work_model: StrictInt | None = Field(default=None, ge=1, le=19)
    temperature: StrictInt | None = Field(default=None, ge=28, le=230)
    minutes: StrictInt | None = Field(default=None, ge=1, le=180)
    enabled: bool | None = None

    @field_validator("start_time")
    @classmethod
    def check_time(cls, v: str | None) -> str | None:
        return None if v is None else _valid_hhmm(v)


def _data_dir() -> Path:
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError as fallback_error:
                logger.debug("temporary file cleanup: %s", type(fallback_error).__name__)


class OvenScheduleStore:
    """Manages persistent cooking schedules for the Steam Oven."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return _data_dir() / "oven_schedules.json"

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [item for item in raw if isinstance(item, dict) and item.get("id")]
        except (OSError, ValueError) as fallback_error:
            logger.debug("schedule load; using empty list: %s", type(fallback_error).__name__)
        return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        _atomic_write_json(self.path, items)

    @staticmethod
    def _enrich(item: dict[str, Any]) -> dict[str, Any]:
        out = dict(item)
        out["repeat_label"] = OVEN_REPEAT_LABELS.get(str(out.get("repeat")), str(out.get("repeat")))
        mode_spec = OVEN_MODES.get(int(out.get("work_model") or 0))
        out["mode_name"] = mode_spec["name"] if mode_spec else f"模式 {out.get('work_model')}"
        return out

    def list_rules(self) -> list[dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda r: (str(r.get("start_time") or "99:99"), str(r.get("created_at") or "")))
        return [self._enrich(i) for i in items]

    def add_rule(self, payload: OvenScheduleCreate) -> dict[str, Any]:
        items = self._load()
        rule = {
            "id": uuid.uuid4().hex[:12],
            "start_time": payload.start_time,
            "repeat": payload.repeat,
            "work_model": payload.work_model,
            "temperature": payload.temperature,
            "minutes": payload.minutes,
            "enabled": payload.enabled,
            "created_at": datetime.now(CHINA_TZ).isoformat(),
            "last_run_date": None,
            "last_status": None,
            "last_error": None,
        }
        items.append(rule)
        self._save(items)
        return self._enrich(rule)

    def update_rule(self, rule_id: str, payload: OvenScheduleUpdate) -> dict[str, Any]:
        items = self._load()
        for item in items:
            if item.get("id") == rule_id:
                changes = payload.model_dump(exclude_none=True)
                mode_id = int(changes.get("work_model", item.get("work_model") or 4))
                if mode_id not in OVEN_MODES:
                    raise ValueError("请选择受支持的蒸烤箱烹饪模式")
                spec = OVEN_MODES[mode_id]
                temp = int(changes.get("temperature", item.get("temperature") or spec["default_temp"]))
                if not (spec["min_temp"] <= temp <= spec["max_temp"]):
                    raise ValueError(f"{spec['name']}温度范围应为 {spec['min_temp']}–{spec['max_temp']}℃")
                changes["work_model"] = mode_id
                changes["temperature"] = temp
                if any(k in changes for k in ("start_time", "repeat", "enabled")) and changes.get("enabled", item.get("enabled")):
                    item["last_run_date"] = None
                item.update(changes)
                self._save(items)
                return self._enrich(item)
        raise KeyError(rule_id)

    def delete_rule(self, rule_id: str) -> None:
        items = self._load()
        filtered = [i for i in items if i.get("id") != rule_id]
        if len(filtered) == len(items):
            raise KeyError(rule_id)
        self._save(filtered)

    async def tick(self, controller: Any, *, executor: Any = None, now: datetime | None = None) -> list[dict[str, Any]]:
        now_cn = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        today = now_cn.strftime("%Y-%m-%d")
        weekday = now_cn.weekday()
        now_sec = now_cn.hour * 3600 + now_cn.minute * 60 + now_cn.second
        executed: list[dict[str, Any]] = []

        async with self._lock:
            items = self._load()
            due: list[dict[str, Any]] = []
            for item in items:
                if not item.get("enabled", True):
                    continue
                st = str(item.get("start_time") or "")
                if not re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", st):
                    continue
                repeat = str(item.get("repeat") or "once")
                if item.get("last_run_date") == today:
                    continue
                if repeat != "once" and not matches_weekday(repeat, weekday):
                    continue
                st_sec = _hhmm_to_sec(st)
                if 0 <= (now_sec - st_sec) <= 120:
                    due.append(item)

            if not due:
                return executed

            for item in due:
                item["last_run_date"] = today
                item["last_status"] = "running"
                item["last_error"] = None
                if item.get("repeat") == "once":
                    item["enabled"] = False
            batch = ClaimBatch(self, items)

            for item in due:
                if not batch.current(item):
                    continue
                if expired_start(now_cn, item["start_time"], now_cn if now else datetime.now(CHINA_TZ)):
                    item.update(last_status="skipped", last_error="不在启动时间窗口，未补开")
                    batch.finish(item)
                    executed.append(self._enrich(item))
                    continue
                try:
                    command = ClaimedScheduleCommand("oven", "scheduled_cook", params={
                        key: int(item[key]) for key in ("work_model", "temperature", "minutes")
                    })
                    result = await dispatch_claimed(executor, command, steam_oven=controller)
                    if not (result.ok and result.confirmed):
                        raise RuntimeError(result.error or result.code)
                    item["last_status"] = "ok"
                    item["last_error"] = None
                    logger.info("oven schedule executed id=%s mode=%s", item["id"], item["work_model"])
                except Exception as exc:
                    item["last_status"] = "failed"
                    item["last_error"] = str(exc) or type(exc).__name__
                    logger.warning("oven schedule failed id=%s error=%s", item["id"], item["last_error"])
                executed.append(self._enrich(item))
                batch.finish(item)
        return executed

    async def run_loop(self, controller: Any = None, interval_seconds: int = 20, *, executor: Any = None) -> None:
        await run_periodic("cooking", lambda: self.tick(controller, executor=executor),
                           interval=interval_seconds, delay=16,
                           is_idle=lambda: not any(x.get("enabled") for x in self._load()))


oven_schedules = OvenScheduleStore()
