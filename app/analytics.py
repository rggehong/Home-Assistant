"""PC analytics: SQLite-only observations; no reads from physical devices."""
from __future__ import annotations

import csv
import io
import json
import math
import time
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import chain
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app import admin_db, admin_resources

ZONE = ZoneInfo("Asia/Shanghai")
DAY = 86400
MAX_GAP = 900
ENERGY = ("electric_power", "energy_kwh")
STATES = ("power", "online", "fault")


def window(start=None, end=None, days=366):
    end = int(time.time()) + 1 if end is None else end
    start = end - DAY if start is None else start
    if start < 0 or end > 4_102_444_800 or not 0 < end - start <= days * DAY:
        raise HTTPException(422, f"请选择有效时间区间，最多 {days} 天")
    return start, end


def _local(stamp):
    return datetime.fromtimestamp(stamp, ZONE)


def _day(stamp):
    return _local(stamp).date().isoformat()


def _marks(ids):
    return ",".join("?" for _ in ids) or "NULL"


def selected(db, allowed, device_ids="", room_id=""):
    devices = admin_resources.catalog(db)[0]
    devices = {k: d for k, d in devices.items() if allowed is None or k in allowed}
    if device_ids:
        ids = {k.strip() for k in device_ids.split(",") if k.strip()}
        if not ids or not ids.issubset(devices):
            raise HTTPException(403, "设备不在可见范围")
        devices = {k: d for k, d in devices.items() if k in ids}
    if room_id:
        devices = {k: d for k, d in devices.items() if (d["room_id"] or "none") == room_id}
    return devices


def catalog(allowed):
    with admin_db.connection() as db:
        devices = selected(db, allowed)
        found = defaultdict(list)
        for table in ("samples", "rollups"):
            for did, cap in db.execute(f"SELECT DISTINCT device_id,capability FROM {table} "
                                      f"WHERE device_id IN ({_marks(devices)})", list(devices)):
                if cap not in found[did]:
                    found[did].append(cap)
    rooms = {d["room_id"] or "none": d["room"] for d in devices.values()}
    return dict(devices=[dict(device_id=k, name=d["name"], room=d["room"], room_id=d["room_id"],
                              capabilities=sorted(found[k])) for k, d in devices.items()],
                rooms=[dict(id=k, name=v) for k, v in rooms.items()],
                capabilities=sorted({c for caps in found.values() for c in caps}))


def config(db):
    row = db.execute("SELECT price,raw_days,hour_days,day_days,excluded FROM analytics_config WHERE id=1").fetchone()
    if not row:
        raise HTTPException(503, "尚未初始化分析配置")
    return {**dict(row), "excluded": json.loads(row["excluded"])}


def save_config(data):
    with admin_db.connection(write=True) as db:
        if not set(data["excluded"]).issubset(selected(db, None)):
            raise HTTPException(422, "排除清单包含未知设备")
        db.execute("UPDATE analytics_config SET price=:price,raw_days=:raw_days,hour_days=:hour_days,"
                   "day_days=:day_days,excluded=:excluded WHERE id=1",
                   {**data, "excluded": json.dumps(sorted(set(data["excluded"])))})
        return config(db)


def _raw(row):
    return {**dict(row), "value": json.loads(row["value"]), "n": 1,
            "minimum": None, "maximum": None, "average": None}


def latest(allowed, device_ids="", room_id="", capability=""):
    with admin_db.connection() as db:
        devices = selected(db, allowed, device_ids, room_id)
        where = f"device_id IN ({_marks(devices)})" + (" AND capability=?" if capability else "")
        args = [*devices, *([capability] if capability else [])]
        rows = db.execute(f"""SELECT * FROM samples WHERE id IN (
            SELECT (SELECT id FROM samples AS s WHERE s.device_id = d.device_id AND s.capability=d.capability
                    ORDER BY observed_at DESC,id DESC LIMIT 1)
            FROM (SELECT DISTINCT device_id,capability FROM samples WHERE {where}) AS d)
            ORDER BY observed_at DESC,id DESC""", args)
        return dict(items=[_raw(row) for row in rows], more=False, grain="raw")


def _aggregate(db, grain, where, args, start, end, limit, offset):
    # Read complete measured buckets once; recompute only partially selected edges from raw.
    base, step = ("hour", 3600) if grain == "hour" else ("day", DAY)
    first = (start + 28800 + step - 1) // step * step - 28800
    last = (end + 28800) // step * step - 28800
    key = {
        "hour": "(stamp / 3600) * 3600",
        "day": "((stamp + 28800) / 86400) * 86400 - 28800",
        "week": "unixepoch(stamp,'unixepoch','+8 hours','start of day','-6 days','weekday 1','-8 hours')",
        "month": "unixepoch(stamp,'unixepoch','+8 hours','start of month','-8 hours')",
    }[grain]
    raw = "CASE WHEN json_type(value) IN ('integer','real') THEN json_extract(value,'$') END"
    rows = db.execute(f"""
        WITH combined AS (
            SELECT device_id,capability,unit,bucket stamp,minimum,maximum,total,n,first_value,last_value,0 seq
              FROM rollups WHERE {where} AND grain=? AND bucket>=? AND bucket<?
            UNION ALL
            SELECT device_id,capability,unit,observed_at,{raw},{raw},{raw},1,value,value,id
              FROM samples WHERE {where} AND quality='measured' AND observed_at>=? AND observed_at<?
            UNION ALL
            SELECT device_id,capability,unit,observed_at,{raw},{raw},{raw},1,value,value,id
              FROM samples WHERE {where} AND quality='measured' AND observed_at>=? AND observed_at<?
        ), sliced AS (
            SELECT *,{key} AS period FROM combined
        ), ranked AS (
            SELECT *,ROW_NUMBER() OVER (PARTITION BY period,device_id,capability,unit ORDER BY stamp DESC,seq DESC) tail,
                     ROW_NUMBER() OVER (PARTITION BY period,device_id,capability,unit ORDER BY stamp,seq) head FROM sliced
        )
        SELECT device_id,capability,unit,period AS observed_at, SUM(n) n, MIN(minimum) minimum,
               MAX(maximum) maximum, SUM(total)*1.0/SUM(n) average,
               MAX(CASE WHEN head=1 THEN first_value END) first_value,
               MAX(CASE WHEN tail=1 THEN last_value END) last_value
          FROM ranked GROUP BY period,device_id,capability,unit
          ORDER BY period,device_id,capability,unit LIMIT ? OFFSET ?
    """, [*args, base, first, last, *args, start, min(first, end), *args, max(last, first), end,
          limit, offset])
    for row in rows:
        value = json.loads(row["last_value"])
        result = dict(row)
        if row["capability"] in {"mode", "wind_speed", "fault"}:
            result.update(average=None, minimum=None, maximum=None)
        result.update(source="rollup", quality="derived", received_at=None,
                      value=result["average"] if result["average"] is not None else value,
                      first_value=json.loads(row["first_value"]), last_value=value)
        yield result


def history(allowed, *, device_ids="", room_id="", capability="", start=None, end=None,
            grain="raw", limit=2000, offset=0):
    start, end = window(start, end, 366 if grain == "raw" else 3660)
    with admin_db.connection() as db:
        devices = selected(db, allowed, device_ids, room_id)
        where = f"device_id IN ({_marks(devices)})" + (" AND capability=?" if capability else "")
        args = [*devices, *([capability] if capability else [])]
        if grain == "raw":
            rows = db.execute(f"SELECT * FROM samples WHERE {where} AND observed_at>=? AND observed_at<? "
                              "ORDER BY observed_at,id LIMIT ? OFFSET ?", [*args, start, end, limit + 1, offset])
            items = [_raw(r) for r in rows]
        else:
            items = list(_aggregate(db, grain, where, args, start, end, limit + 1, offset))
    return dict(items=items[:limit], start=start, end=end, grain=grain, more=len(items) > limit)


def _csv_cell(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or
                                   value.lstrip().startswith(("=", "-", "+", "@", "＝", "＋", "－", "＠"))):
        return "'" + value
    return value


def export(allowed, **filters):
    result = history(allowed, **filters, limit=50000)
    if result["more"]:
        raise HTTPException(422, "导出超过五万行，请缩短区间或使用聚合")
    output = io.StringIO(newline="")
    fields = ("device_id", "capability", "unit", "value", "observed_at", "received_at", "source", "quality",
              "minimum", "maximum", "average", "n", "first_value", "last_value")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(fields)
    for item in result["items"]:
        for key in ("observed_at", "received_at"):
            if item.get(key) is not None:
                item[key] = _local(item[key]).isoformat()
        writer.writerow([_csv_cell(item.get(f)) for f in fields])
    return "\ufeff" + output.getvalue()



def _rows(db, did, caps, start, end):
    """Keep one device in memory. Prefer explicit connectivity before same-timestamp states."""
    return db.execute(f"""SELECT observed_at, capability, value, quality, unit FROM samples
        WHERE device_id=? AND capability IN ({_marks(caps)}) AND observed_at>=? AND observed_at<?
        ORDER BY observed_at, CASE capability WHEN 'online' THEN 0 WHEN 'power' THEN 1 ELSE 2 END,id""",
        [did, *caps, start, end])


def _number(raw, unit, cap):
    if type(raw) not in (float, int) or not math.isfinite(raw) or raw < 0:
        return None
    factor = {"electric_power": {"W": 1, "kW": 1000, "mW": 0.001},
              "energy_kwh": {"kWh": 1, "Wh": 0.001, "MWh": 1000}}[cap].get(unit)
    return raw * factor if factor else None


def _intervals(rows, start, end, now):
    """Split the stream at invalid samples; never extrapolate beyond a measurement."""
    previous = {}
    intervals = defaultdict(list)
    events = defaultdict(list)
    online = None
    power = None
    standby = []
    current = None
    for stamp, cap, raw, quality, unit in rows:
        value = json.loads(raw) if quality == "measured" else None
        if cap == "online":
            online = value if type(value) is bool else None
            if online is not True:
                for key in previous:
                    events[key].append((stamp, "gaps"))
                previous.clear()
                power = current = None
            continue
        if cap == "power":
            power = (stamp, value) if type(value) is bool and online is not False else None
            continue
        number = _number(value, unit, cap) if online is not False else None
        if cap == "electric_power":
            current = number if stamp >= now - MAX_GAP else None
            if number is not None and start <= stamp < end and power and not power[1] and stamp - power[0] <= MAX_GAP:
                standby.append(number)
        prev = previous.get(cap)
        if number is None:
            previous.pop(cap, None)
            events[cap].append((stamp, "gaps"))
            continue
        previous[cap] = (stamp, number)
        if prev and stamp > prev[0]:
            if cap == "energy_kwh" and number < prev[1]:
                events[cap].append((stamp, "resets"))
            elif stamp - prev[0] > MAX_GAP:
                events[cap].append((stamp, "gaps"))
            else:
                intervals[cap].append((*prev, stamp, number))
    return intervals, events, current, sum(standby) / len(standby) if standby else None


def _calendar(start, end):
    stamp = int(_local(start).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    while stamp < end:
        yield _day(stamp), (max(stamp, start), min(stamp + DAY, end))
        stamp += DAY


def _metric(price, measured=None, estimated=None, partial=False, resets=0, gaps=0):
    total = sum(v for v in (measured, estimated) if v is not None)
    quality = ("measured" if estimated is None else "mixed") if measured is not None else (
        "estimated" if estimated is not None else "missing")
    return dict(kwh=total if quality != "missing" else None,
                cost=total * price if quality != "missing" and price is not None else None,
                measured_kwh=measured, estimated_kwh=estimated, quality=quality,
                partial=partial or quality == "missing", resets=resets, gaps=gaps)


def _summed(numbers):
    valid = [v for v in numbers if v is not None]
    return sum(valid) if valid else None


def _combine(rows, price):
    return _metric(price, _summed(m["measured_kwh"] for m in rows), _summed(m["estimated_kwh"] for m in rows),
                   any(m["partial"] for m in rows), sum(m["resets"] for m in rows), sum(m["gaps"] for m in rows))


def _usage(intervals, events, price, windows):
    """Choose one meter per device/window. Clock-boundary counter deltas follow their end sample."""
    def between(series, a, b, index):
        # Each series is chronological. Daily trends must not rescan a year's data for every day.
        lo = bisect_left(series, a, key=lambda p: p[index])
        hi = bisect_left(series, b, key=lambda p: p[index])
        return series[lo:hi]

    values = {}
    for key, (a, b) in windows.items():
        measured = estimated = None
        elapsed = 0
        for left, previous, right, value in between(intervals["energy_kwh"], a, b, 2):
            measured = (measured or 0) + (value - previous)
            elapsed += right - max(a, left)
        cap = "energy_kwh"
        if measured is None:
            cap = "electric_power"
            for left, previous, right, value in between(intervals[cap], a - MAX_GAP, b, 0):
                lo, hi = max(left, a), min(right, b)
                if hi <= lo:
                    continue
                # Linear interpolation at both clipped endpoints, W*s -> kWh.
                mean = previous + (value - previous) * ((lo - left) + (hi - left)) / (2 * (right - left))
                estimated = (estimated or 0) + mean * (hi - lo) / 3_600_000
                elapsed += hi - lo
        resets = sum(kind == "resets" for _, kind in between(events["energy_kwh"], a, b, 0))
        gaps = sum(kind == "gaps" for _, kind in between(events[cap], a, b, 0))
        values[key] = _metric(price, measured, estimated, elapsed < b - a or bool(gaps or resets), resets, gaps)
    return values


def energy(allowed, *, device_ids="", room_id="", start=None, end=None):
    now = int(time.time())
    start, end = window(start, end)
    today = _local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight = int(today.timestamp())
    windows = {"today": (midnight, now + 1), "yesterday": (midnight - DAY, midnight),
               "week": (int((today - timedelta(days=today.weekday())).timestamp()), now + 1),
               "month": (int(today.replace(day=1).timestamp()), now + 1), "selected": (start, end)}
    days = dict(_calendar(start, end))
    totals = defaultdict(list)
    by_room = defaultdict(list)
    results = []
    with admin_db.connection() as db:
        devices = selected(db, allowed, device_ids, room_id)
        cfg = config(db)
        price = cfg["price"]
        excluded = sorted(set(devices).intersection(cfg["excluded"]))
        for did, device in devices.items():
            if did in excluded or not db.execute(
                    "SELECT 1 FROM samples WHERE device_id=? AND capability IN ('energy_kwh','electric_power') LIMIT 1",
                    (did,)).fetchone():
                continue
            lo = min(left for key, (left, _) in windows.items() if key != "selected") - MAX_GAP
            caps = (*ENERGY, "power", "online")
            if end + MAX_GAP < lo:
                rows = chain(_rows(db, did, caps, start - MAX_GAP, end + MAX_GAP),
                             _rows(db, did, caps, lo, now + 1))
            else:
                rows = _rows(db, did, caps, min(start - MAX_GAP, lo), now + 1)
            intervals, events, current, standby = _intervals(rows, start, end, now)
            metrics = _usage(intervals, events, price, windows)
            # Use the same source as the selected-period total for all days.
            if metrics["selected"]["measured_kwh"] is not None:
                intervals["electric_power"] = []
            metrics.update(_usage(intervals, events, price, days))
            for key, value in metrics.items():
                totals[key].append(value)
            row = dict(device_id=did, name=device["name"], room=device["room"], current_w=current,
                       standby_w=standby, **metrics["selected"])
            results.append(row)
            by_room[row["room"]].append(row)
    results.sort(key=lambda r: r["kwh"] if r["kwh"] is not None else -1, reverse=True)
    return dict(start=start, end=end, price=price, excluded=excluded, devices=results,
                current_w=_summed(r["current_w"] for r in results),
                current_partial=not results or any(r["current_w"] is None for r in results),
                trend=[dict(day=day, **_combine(totals[day], price)) for day in days],
                rooms=[dict(room=room, **_combine(rows, price)) for room, rows in by_room.items()],
                **{key: _combine(totals[key], price) for key in windows})


def _counts(rows, did, start, end):
    days = {}
    previous = {}
    online = last_online = None
    for stamp, cap, raw, quality, _ in rows:
        value = json.loads(raw) if quality == "measured" else None
        prev = previous.get(cap)
        if type(value) is not bool:
            previous.pop(cap, None)
            if cap == "online":
                online = None
                previous.clear()
            continue
        if cap == "online":
            online = value
            if not value:
                previous.pop("power", None)
                previous.pop("fault", None)
            elif start <= stamp < end:
                last_online = stamp
        elif online is False:
            continue
        previous[cap] = (stamp, value)
        if not prev or not 0 < stamp - prev[0] <= MAX_GAP:
            continue
        if start <= stamp < end:
            field = {"online": "offline_count", "power": "switches", "fault": "fault_count"}[cap]
            count = value != prev[1] and (cap == "power" or value == (cap == "fault"))
            day = days.setdefault(_day(stamp), {})
            day[field] = day.get(field, 0) + int(count)
        if cap == "power" and stamp > start and prev[0] < end:
            for date, (a, b) in _calendar(max(start, prev[0]), min(end, stamp)):
                day = days.setdefault(date, {})
                day["runtime_seconds"] = day.get("runtime_seconds", 0) + int(prev[1]) * (b - a)
    keys = ("runtime_seconds", "switches", "offline_count", "fault_count")
    summary = {k: _summed(d.get(k) for d in days.values()) for k in keys}
    return dict(last_online=last_online, **summary), [
        dict(day=date, device_id=did, **{k: d.get(k) for k in keys}) for date, d in sorted(days.items())]


def performance(allowed, *, device_ids="", room_id="", start=None, end=None):
    from app.telemetry import operations

    start, end = window(start, end)
    results, daily = [], []
    with admin_db.connection() as db:
        devices = selected(db, allowed, device_ids, room_id)
        for did, device in devices.items():
            rows = _rows(db, did, STATES, start - MAX_GAP, min(end + MAX_GAP, int(time.time()) + 1))
            summary, detail = _counts(rows, did, start, end)
            results.append(dict(device_id=did, name=device["name"], room=device["room"], **summary))
            daily.extend(detail)
    return dict(start=start, end=end, devices=results, daily=daily, operations=operations(set(devices), start, end))
