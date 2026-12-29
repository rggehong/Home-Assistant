"""Durable recurring time-range scheduler for A.O. Smith DR1600HF2 purifier heating."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.water_heater_schedules import CHINA_TZ, REPEAT_LABELS, _hhmm_to_sec, _valid_hhmm, matches_weekday
from app.core.logging import get_logger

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


def _extract_heating(st_obj: Any) -> bool | None:
    """Extract heating boolean from either nested status['control']['heating'] or flat status['heating']."""
    if not isinstance(st_obj, dict):
        return None
    ctrl = st_obj.get("control")
    if isinstance(ctrl, dict) and isinstance(ctrl.get("heating"), bool):
        return ctrl["heating"]
    if isinstance(st_obj.get("heating"), bool):
        return st_obj["heating"]
    return None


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


async def _read_controller_status(controller: Any) -> dict[str, Any] | None:
    if not hasattr(controller, "status"):
        return None
    fn = controller.status
    try:
        sig = inspect.signature(fn)
        if "force" in sig.parameters:
            res = await fn(refresh=True, force=True)
        else:
            res = await fn(refresh=True)
        return res if isinstance(res, dict) else None
    except Exception:
        return None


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
            has_due_on = any(act == "on" for _, act in due)
            for item, action in due:
                want_on = action == "on"
                t0 = time.monotonic()
                confirmed_heating: bool | None = None

                # Contiguous heating window guard: if another enabled rule turns ON in the same tick,
                # skip turning OFF so heating remains continuous instead of colliding ON -> OFF.
                if not want_on and has_due_on:
                    status_val = "skipped"
                    err_val = "与同时间开启时段衔接，已跳过关闭"
                    dur_ms = int((time.monotonic() - t0) * 1000)
                else:
                    try:
                        reply = await controller.set_heating(want_on)
                        res = reply.get("result") if isinstance(reply, dict) else "confirmed"
                        st_obj = reply.get("status") if isinstance(reply, dict) else None
                        if res in ("confirmed", "unchanged"):
                            status_val, err_val = "ok", None
                            confirmed_heating = want_on
                        elif res == "rejected":
                            st_state = st_obj.get("state") if isinstance(st_obj, dict) else None
                            if st_state == "auth_expired":
                                status_val, err_val = "failed", "AI-LiNK 授权已过期"
                            else:
                                status_val, err_val = "failed", "设备拒绝操作"
                        else:
                            # Fix: read nested status['control']['heating'] instead of non-existent top-level status['heating']
                            obs = _extract_heating(st_obj)
                            if obs is want_on:
                                status_val, err_val = "ok", None
                                confirmed_heating = obs
                            else:
                                # Bounded fresh cloud readback (bypass stale cache).
                                # Cloud OFF propagation occasionally exceeds 12s; use staged windows up to +20s.
                                status_val, err_val = "unconfirmed", "指令已下发，等待设备上报确认"
                                wait_schedule = (3.0, 4.0, 5.0) if want_on else (3.0, 4.0, 6.0, 7.0)
                                last_observed = obs
                                for wait_s in wait_schedule:
                                    await asyncio.sleep(wait_s)
                                    latest = await _read_controller_status(controller)
                                    if not latest:
                                        continue
                                    if latest.get("state") == "auth_expired":
                                        status_val, err_val = "failed", "AI-LiNK 授权已过期"
                                        break
                                    if latest.get("online") is False or latest.get("state") == "offline":
                                        status_val, err_val = "offline", "净水机当前离线"
                                        break
                                    obs_latest = _extract_heating(latest)
                                    if obs_latest is not None:
                                        last_observed = obs_latest
                                    if obs_latest is want_on:
                                        status_val, err_val = "ok", None
                                        confirmed_heating = obs_latest
                                        break
                                if status_val == "unconfirmed" and last_observed is not None:
                                    err_val = f"指令已下发，回读仍为{'开启' if last_observed else '关闭'}"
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
                hist = item.get("history") if isinstance(item.get("history"), list) else []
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
