"""Opt-in passive telemetry. No device IO, polling or command dispatch."""
import asyncio
import json
from app.core.logging import get_logger
import sqlite3
import time
from datetime import datetime
from app.domain.events import event_bus

from app import admin_db
from app.core.config import settings

SCHEMA = """
CREATE TABLE samples(
 id INTEGER PRIMARY KEY, device_id TEXT NOT NULL, capability TEXT NOT NULL,
 value TEXT NOT NULL CHECK(json_valid(value)), unit TEXT NOT NULL,
 observed_at INTEGER NOT NULL, received_at INTEGER NOT NULL, source TEXT NOT NULL, quality TEXT NOT NULL,
 UNIQUE(device_id,capability,observed_at));
CREATE INDEX sample_time ON samples(observed_at, device_id);
CREATE TABLE rollups(device_id TEXT NOT NULL, capability TEXT NOT NULL, unit TEXT NOT NULL,
 bucket INTEGER NOT NULL, grain TEXT NOT NULL CHECK(grain IN ('hour','day')), minimum REAL, maximum REAL,
 total REAL, n INTEGER NOT NULL, first_value TEXT, last_value TEXT,
 PRIMARY KEY(device_id,capability,grain,bucket));
CREATE INDEX rollup_time ON rollups(grain,bucket);
CREATE TABLE analytics_config(id INTEGER PRIMARY KEY CHECK(id=1), price REAL CHECK(price >= 0),
 raw_days INTEGER NOT NULL DEFAULT 90, hour_days INTEGER NOT NULL DEFAULT 365,
 day_days INTEGER NOT NULL DEFAULT 1095, excluded TEXT NOT NULL DEFAULT '[]',
 CHECK(raw_days>0 AND hour_days>=raw_days AND day_days>=hour_days));
INSERT INTO analytics_config(id) VALUES(1);
CREATE TABLE retention_state(id INTEGER PRIMARY KEY CHECK(id=1),raw_before INTEGER NOT NULL);
INSERT INTO retention_state VALUES(1,0);
"""


log = get_logger("telemetry")
UNITS = {
    **dict.fromkeys(("online", "power", "mode", "fault", "burning", "looping", "preheat",
                     "heating_enabled", "light", "wind_speed", "mute", "volume"), ""),
    **dict.fromkeys(("temperature", "current_temperature", "target_temperature", "hot_water_temperature"), "℃"),
    **dict.fromkeys(("composite_filter", "ro_filter", "battery", "main_brush_left",
                     "side_brush_left", "filter_left", "brightness"), "%"),
    "electric_power": "W", "energy_kwh": "kWh", "water_today": "L", "clean_tds": "ppm",
    "raw_tds": "ppm", "cleaned_area": "㎡", "cleaning_time": "min",
}
EVENTS = ("device_state_changed", "device_online", "device_offline")
_queue = None


def extract(key, state, source, received, observed=None):
    if not isinstance(state, dict) or state.get("configured") is False or not key:
        return []
    if key.startswith(("ezviz", "scale", "xiaomi-scale", "camera", "health")):
        return []
    if state.get("stale") or state.get("cached") or state.get("from_cache"):
        source = "cache"
    values = {k: state[k] for k in UNITS if k in state}
    if key == "plug" and isinstance(state.get("fault"), int):
        values["fault"] = bool(state["fault"])
    if "muted" in state:
        values["mute"] = state["muted"]
    if "on" in state:
        values.setdefault("power", state["on"])
    if key == "purifier":
        control = state.get("control")
        if isinstance(control, dict):
            values["heating_enabled"] = control.get("heating")
        for m in state.get("metrics") or ():
            if isinstance(m, dict) and m.get("key") in ("clean_tds", "raw_tds", "water_today",
                                                       "hot_water_temperature", "composite_filter", "ro_filter"):
                values[m["key"]] = m.get("value")
    if state.get("online") is False:
        values = {"online": False}
    rows = []
    for name, value in values.items():
        if name in ("online", "power", "burning", "looping", "heating_enabled", "preheat", "mute", "light"):
            if value not in (0, 1):
                continue
            value = bool(value)
        elif isinstance(value, str) and name in ("mode", "wind_speed"):
            if not value or len(value) > 32:
                continue
        elif type(value) not in (int, float) or not -1e12 < value < 1e12:
            if not (name == "fault" and isinstance(value, bool)):
                continue
        if name in ("energy_kwh", "electric_power") and value < 0:
            continue
        rows.append((key, name, json.dumps(value, ensure_ascii=False), UNITS[name], observed or received,
                     received, source, "cached" if source == "cache" else "measured"))
    return rows


def observe(key, state, source="lan", observed=None):
    from app import realtime
    from app.control_context import audit_refs
    # Camera summary may contain optimistic setting acknowledgements.
    # Only cloud readback is allowed to publish privacy and defence.
    if isinstance(key, str) and key.startswith("ezviz:") and isinstance(state, dict):
        realtime.camera_connectivity(key, state.get("online"))
    elif isinstance(key, str):
        # Some controllers return their last payload without a cache marker.
        # Fresh successful reads are captured in the controller, not on cache access.
        fallback = (key in {"hotata", "water-heater", "purifier", "hood", "oven"}
                    and source not in {"event", "cache"} and isinstance(state, dict)
                    and state.get("online") is True)
        realtime.observe(key, state, at=observed, cached=source == "cache" or fallback,
                         started=audit_refs().get("read_started") if source != "event" else None)
    if _queue is None:
        return
    try:
        rows = extract(key, state, source, int(time.time()), observed)
        if rows:
            _queue.put_nowait(rows)
    except asyncio.QueueFull:
        log.warning("telemetry backlog full; dropping observation")
    except Exception:
        log.warning("invalid telemetry observation")


def on_event(event):
    state = event.payload.get("state", event.payload)
    if event.event_type != "device_state_changed":
        state = {"online": event.event_type == "device_online"}
    observed = int(datetime.fromisoformat(event.occurred_at).timestamp())
    if 0 < observed <= time.time() + 60:
        observe(event.device_id, state, "event", observed)


def persist(batch):
    from app.telemetry_retention import rebuild
    with admin_db.connection(write=True) as db:
        cutoff = db.execute("SELECT raw_before FROM retention_state WHERE id=1").fetchone()[0]
        changed = set()
        saved = set()
        for row in batch:
            device, metric, value, _, stamp, received, source, quality = row
            if stamp < cutoff:
                continue
            last = db.execute("SELECT observed_at,value,quality FROM samples WHERE device_id=? AND capability=? "
                              "AND observed_at<=? ORDER BY observed_at DESC LIMIT 1", (device, metric, stamp)).fetchone()
            if last and last[1] == value and quality == last[2] and stamp - last[0] < 300:
                continue
            if last and last[0] == stamp and quality != "measured" and last[2] == "measured":
                continue
            db.execute("INSERT INTO samples(device_id,capability,value,unit,observed_at,received_at,source,quality) "
                       "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(device_id,capability,observed_at) DO UPDATE SET "
                       "value=excluded.value,source=excluded.source,quality=excluded.quality,received_at=excluded.received_at", row)
            saved.add(device)
            if quality == "measured":
                changed.add((device, metric, stamp))
        if changed:
            rebuild(db, changed)
    from app.realtime import emit
    for device in saved:
        emit("telemetry.persisted", device)


async def _writer(queue):
    while True:
        rows = await queue.get()
        if rows is None:
            return
        await asyncio.sleep(.15)
        stop = False
        while not queue.empty() and len(rows) < 512:
            item = queue.get_nowait()
            if item is None:
                stop = True
                break
            rows.extend(item)
        try:
            await asyncio.to_thread(persist, rows)
        except Exception as exc:
            log.warning("telemetry unavailable: %s", type(exc).__name__)
        if stop:
            return


def start():
    global _queue
    if _queue is not None or not admin_db.database().is_file():
        return None
    _queue = asyncio.Queue(maxsize=256)
    for kind in EVENTS:
        event_bus.subscribe(kind, on_event)
    return asyncio.create_task(_writer(_queue))


async def stop(task):
    global _queue
    if task is None:
        return
    for kind in EVENTS:
        event_bus.unsubscribe(kind, on_event)
    queue, _queue = _queue, None
    await queue.put(None)
    await task


def operations(device_ids, start, end):
    result = dict(automation_count=None, timer_count=None, timer_success_rate=None,
                  commands=None, confirmed_rate=None, avg_ms=None)
    if not device_ids:
        return result
    marks = ",".join("?" for _ in device_ids)
    queries = {
        "automations": f"""SELECT COUNT(DISTINCT execution_id) FROM automation_logs
            WHERE unixepoch(created_at) >= ? AND unixepoch(created_at) < ? AND device_id IN ({marks})""",
        "timers": f"""SELECT COUNT(*), AVG(confirmed)*100 FROM timer_runs AS r
            WHERE unixepoch(started_at) >= ? AND unixepoch(started_at) < ?
            AND EXISTS (SELECT 1 FROM json_each(r.results_json) AS j
                        WHERE json_extract(j.value,'$.device_id') IN ({marks}))
            AND NOT EXISTS (SELECT 1 FROM json_each(r.results_json) AS x
                        WHERE COALESCE(json_extract(x.value,'$.device_id'),'') NOT IN ({marks}))"""
    }
    for name, sql in queries.items():
        try:
            with admin_db.open_db(settings.data_dir / f"{name}.db", "ro") as db:
                args = (start, end, *device_ids)
                if name == "timers":
                    count, rate = db.execute(sql, (*args, *device_ids)).fetchone()
                    result.update(timer_count=count, timer_success_rate=rate)
                else:
                    result.update(automation_count=db.execute(sql, args).fetchone()[0])
        except sqlite3.Error:
            continue
    from app.admin_audit import command_stats
    if admin_db.database().is_file():
        result.update(command_stats(device_ids, start, end))
    return result
