"""Durable recurring time-range scheduler for A.O. Smith DR1600HF2 purifier heating."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.water_heater_schedules import CHINA_TZ, REPEAT_LABELS, _hhmm_to_sec, _valid_hhmm, matches_weekday
from app.adapters.purifier_readback import _extract_heating  # compatibility export
from app.control_context import control_context
from app.purifier_safety import PurifierSafety
from app.purifier_storage import atomic_write_json as _atomic_write_json
from app.core.logging import get_logger
from app.domain.models import ClaimedScheduleCommand
from app.scheduling import ClaimBatch, dispatch_claimed, expired_start, run_periodic

logger = get_logger("purifier_scheduler")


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
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _compute_next_run(item: dict[str, Any], now_cn: datetime) -> tuple[str | None, str | None]:
    """Compute next scheduled (ISO time, action) in Asia/Shanghai for an enabled range rule."""
    if not item.get("enabled", True):
        return None, None
    repeat = str(item.get("repeat") or "")
    st = str(item.get("start_time") or "")
    et = str(item.get("end_time") or "")
    if not (re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", st) and re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", et)):
        return None, None
    sh, sm = int(st[:2]), int(st[3:])
    eh, em = int(et[:2]), int(et[3:])
    cross = (eh * 60 + em) < (sh * 60 + sm)
    candidates: list[tuple[datetime, str]] = []
    for day_offset in range(0, 8):
        d = (now_cn + timedelta(days=day_offset)).date()
        wd = d.weekday()
        if matches_weekday(repeat, wd):
            dt_on = datetime(d.year, d.month, d.day, sh, sm, tzinfo=CHINA_TZ)
            if dt_on > now_cn:
                candidates.append((dt_on, "on"))
        end_wd = (d - timedelta(days=1)).weekday() if cross else wd
        if matches_weekday(repeat, end_wd):
            dt_off = datetime(d.year, d.month, d.day, eh, em, tzinfo=CHINA_TZ)
            if dt_off > now_cn:
                candidates.append((dt_off, "off"))
    if not candidates:
        return None, None
    candidates.sort(key=lambda pair: pair[0])
    nxt_dt, nxt_act = candidates[0]
    return nxt_dt.isoformat(timespec="minutes"), nxt_act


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

    def _enrich(self, item: dict[str, Any], *, now_cn: datetime | None = None, all_items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        now = (now_cn or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        next_at, next_act = _compute_next_run(item, now)
        conflict_note = None
        if all_items and item.get("enabled", True):
            et = item.get("end_time")
            for other in all_items:
                if other.get("id") != item.get("id") and other.get("enabled", True) and other.get("start_time") == et:
                    conflict_note = f"结束时间 {et} 与 {other.get('start_time')}~{other.get('end_time')} 衔接，届时将跳过关闭以保持加热连续"
                    break
        return {
            **item,
            **self.safety.flags(item["id"]),
            "is_range": True,
            "repeat_label": REPEAT_LABELS.get(item.get("repeat", ""), item.get("repeat", "")),
            "next_run_at": next_at,
            "next_action": next_act,
            "conflict_note": conflict_note,
            "history": item.get("history") if isinstance(item.get("history"), list) else [],
        }

    def list_rules(self) -> list[dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda x: (x.get("start_time") or "", x.get("end_time") or ""))
        now = datetime.now(CHINA_TZ)
        return [self._enrich(x, now_cn=now, all_items=items) for x in items]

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

    @property
    def safety(self):
        return PurifierSafety(self._path().parent)

    async def _close(self, rule_id, controller, executor, *, immediate=False):
        safety = self.safety
        if not safety.claim_close(rule_id, immediate=immediate):
            return {"status": "skipped", "message": "无独占的加热时段，未操作设备"}
        try:
            with control_context("schedule_stop" if immediate else "protection",
                                 schedule_id=rule_id, guarded=True):
                result = await dispatch_claimed(
                    executor, ClaimedScheduleCommand("purifier", "device_set_value",
                                                     property="heating", value=False),
                    purifier=controller)
            if result.ok and result.confirmed:
                return {"status": "confirmed", "message": "已确认加热开关关闭"}
            status = "unconfirmed" if result.code == "UNCONFIRMED" else "failed"
        except Exception as exc:
            logger.warning("protection error id=%s type=%s", rule_id, type(exc).__name__)
            status = "failed"
        safety.missed(rule_id, "加热关闭未确认，请在设备端核实，不会自动重发")
        return {"status": status, "message": "加热关闭未确认，请检查设备，不会自动重发"}

    async def change_rule(self, rule_id, payload, *, stop_heating, executor, controller):
        if payload is not None and stop_heating and payload.enabled is not False:
            raise ValueError("仅暂停时可选同时关闭加热")
        async with self._lock:
            if payload is None:
                response = {"deleted": self.delete_rule(rule_id)}
            else:
                response = self.update_rule(rule_id, payload)
            if stop_heating:
                try:
                    stop = await self._close(rule_id, controller, executor, immediate=True)
                except OSError:
                    stop = {"status": "failed", "message": "保护记录不可用，请检查设备"}
                if payload is not None:
                    response.update(self.safety.flags(rule_id))
                response["heating_stop"] = stop
            return response

    async def _protect(self, now, controller, executor):
        # Runs even with no remaining schedules. Never replay late or in-flight writes.
        safety = self.safety
        for key, window in list(safety.load()["windows"].items()):
            age = (now - datetime.fromisoformat(window["until"])).total_seconds()
            if window["state"] == "closing":
                safety.missed(key, "上次关闭被中断，请人工核实加热开关")
            elif window["state"] == "released":
                if age > 300:
                    data = safety.load()
                    data["windows"].pop(key, None)
                    safety.save(data)
            elif age > 300:
                safety.missed(key, "已错过加热保护时间，请人工核实设备")
            elif age >= 0:
                stop = await self._close(key, controller, executor)
                logger.info("retained deadline id=%s status=%s", key, stop["status"])

    async def tick(self, controller: Any, *, executor: Any = None, now_cn: datetime | None = None) -> list[dict[str, Any]]:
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
                    if 0 <= (now_sec - st_sec) <= 120 and (cross_midnight or now_sec < et_sec):
                        due.append((item, "on"))

                end_wd = yesterday_weekday if cross_midnight else weekday
                if item.get("last_off_date") != today and matches_weekday(repeat, end_wd):
                    if 0 <= (now_sec - et_sec) <= 300:
                        due.append((item, "off"))

            if not due:
                await self._protect(now, controller, executor)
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
            batch = ClaimBatch(self, items)

            due.sort(key=lambda pair: 1 if pair[1] == "off" else 0)
            has_due_on = False
            for item, action in due:
                if not batch.current(item):
                    continue
                want_on = action == "on"
                t0 = time.monotonic()
                confirmed_heating: bool | None = None

                rid = item["id"]
                windows = self.safety.load()["windows"]
                window = windows.get(rid)
                guarded = not want_on and window is not None
                # Contiguous heating window guard: if another enabled rule turns ON in the same tick,
                # skip turning OFF so heating remains continuous instead of colliding ON -> OFF.
                hh, mm = map(int, item["end_time"].split(":"))
                until = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if want_on and item["end_time"] < item["start_time"]:
                    until += timedelta(days=1)
                live_now = now if now_cn else datetime.now(CHINA_TZ)
                if want_on and (expired_start(now, item["start_time"], live_now) or live_now >= until):
                    status_val, err_val = "skipped", "不在启动时间窗口，未补开"
                    dur_ms = int((time.monotonic() - t0) * 1000)
                elif not want_on and (has_due_on or (
                        not guarded and any(w["state"] in ("pending", "owned") for w in windows.values()))):
                    status_val = "skipped"
                    err_val = "与同时间开启时段衔接，已跳过关闭"
                    dur_ms = int((time.monotonic() - t0) * 1000)
                elif guarded and (not 0 <= (live_now - datetime.fromisoformat(window["until"])).total_seconds() <= 300
                                  or not self.safety.claim_close(rid)):
                    status_val, err_val = "skipped", "时段已被接管或仍有其他加热保护"
                    dur_ms = 0
                else:
                    try:
                        command = ClaimedScheduleCommand("purifier", "device_set_value",
                                                         property="heating", value=want_on)
                        with control_context("schedule", schedule_id=rid, guarded=guarded,
                                             until=until.isoformat(),
                                             deadline=until if want_on and now_cn is None else None):
                            result = await dispatch_claimed(executor, command, purifier=controller)
                        if result.ok and result.confirmed:
                            status_val, err_val = "ok", None
                            has_due_on |= want_on
                            confirmed_heating = want_on
                        else:
                            err_val = result.error or result.code
                            if result.offline or "离线" in err_val:
                                status_val = "offline"
                            else:
                                status_val = "unconfirmed" if result.code == "UNCONFIRMED" else "failed"
                    except Exception as exc:
                        msg = str(exc) or type(exc).__name__
                        if "离线" in msg:
                            status_val, err_val = "offline", msg
                        else:
                            status_val, err_val = "failed", msg
                    dur_ms = int((time.monotonic() - t0) * 1000)

                now_iso = datetime.now(CHINA_TZ).isoformat(timespec="seconds")
                item["last_run_at"] = now_iso
                item["last_duration_ms"] = dur_ms
                hist = list(item["history"]) if isinstance(item.get("history"), list) else []
                hist.insert(0, {
                    "at": now_iso,
                    "action": action,
                    "status": status_val,
                    "duration_ms": dur_ms,
                    "error": err_val,
                    "confirmed_heating": confirmed_heating,
                })
                item["history"] = hist[:10]

                if want_on:
                    item["last_on_status"] = status_val
                    item["last_on_error"] = err_val
                else:
                    item["last_off_status"] = status_val
                    item["last_off_error"] = err_val
                if status_val in ("ok", "skipped"):
                    logger.info("purifier heating schedule executed id=%s action=%s status=%s ms=%s", item["id"], action, status_val, dur_ms)
                else:
                    logger.warning("purifier heating schedule failed id=%s action=%s status=%s error=%s ms=%s", item["id"], action, status_val, err_val, dur_ms)
                executed.append({"id": item["id"], "action": action, **self._enrich(item, now_cn=now, all_items=items)})
                batch.finish(item)
            await self._protect(now if now_cn else datetime.now(CHINA_TZ), controller, executor)
        return executed

    async def run_loop(self, controller: Any = None, interval_seconds: int = 20, *, executor: Any = None) -> None:
        await run_periodic("heating", lambda: self.tick(controller, executor=executor),
                           interval=interval_seconds, delay=15)


purifier_schedules = PurifierScheduleStore()
