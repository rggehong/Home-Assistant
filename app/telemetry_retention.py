"""Shanghai measured-only rollups; pruning is an explicitly authorized offline operation."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app import admin_db

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _bucket(timestamp, grain):
    dt = datetime.fromtimestamp(timestamp, SHANGHAI).replace(minute=0, second=0, microsecond=0)
    return int((dt if grain == "hour" else dt.replace(hour=0)).timestamp())


def _store(db, key, grain, rows):
    """Combine sorted tuples (unit, minimum, maximum, total, n, first, last)."""
    device, capability, start = key
    identity = (device, capability, grain, start)
    if not rows:
        db.execute("DELETE FROM rollups WHERE device_id=? AND capability=? AND grain=? AND bucket=?", identity)
        return
    unit = rows[0][0]
    if any(r[0] != unit for r in rows):
        raise ValueError("不能汇总同一时间桶中的不同单位")
    # Non-numeric states retain their exact endpoints and observation count only.
    numeric = all(r[3] is not None for r in rows)
    minimum = min(r[1] for r in rows) if numeric else None
    maximum = max(r[2] for r in rows) if numeric else None
    total = math.fsum(r[3] for r in rows) if numeric else None
    count = sum(r[4] for r in rows)
    db.execute(
        """INSERT INTO rollups (device_id,capability,grain,bucket,unit,minimum,maximum,total,n,first_value,last_value)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(device_id,capability,grain,bucket) DO UPDATE SET
           unit=excluded.unit, minimum=excluded.minimum, maximum=excluded.maximum, total=excluded.total,
           n=excluded.n, first_value=excluded.first_value, last_value=excluded.last_value""",
        (*identity, unit, minimum, maximum, total, count, rows[0][5], rows[-1][6]),
    )


def _sample(unit, raw):
    value = json.loads(raw)
    number = value if type(value) in (float, int) else None
    if (number is None and not isinstance(value, (str, bool))) or (number is not None and not math.isfinite(number)):
        raise ValueError("实测样本必须为有效数值、布尔值或字符串")
    return unit, number, number, number, 1, raw, raw


def rebuild(db: sqlite3.Connection, keys: set[tuple[str, str, int]]) -> None:
    """Recompute touched hours, then days, in the caller's sample transaction."""
    if not keys:
        return
    boundary = db.execute("SELECT raw_before FROM retention_state WHERE id=1").fetchone()
    if boundary and any(t < boundary[0] for _, _, t in keys):
        raise ValueError("拒绝重写已封存时间桶")
    hours = {(d, c, _bucket(t, "hour")) for d, c, t in keys}
    days = {(d, c, _bucket(t, "day")) for d, c, t in hours}
    for key in hours:
        samples = db.execute(
            """SELECT unit,value FROM samples WHERE device_id=? AND capability=? AND quality='measured'
               AND observed_at>=? AND observed_at<? ORDER BY observed_at,id""", (*key, key[2] + 3600)
        )
        _store(db, key, "hour", [_sample(*r) for r in samples])
    for key in days:
        end = int((datetime.fromtimestamp(key[2], SHANGHAI) + timedelta(days=1)).timestamp())
        rows = db.execute(
            """SELECT unit,minimum,maximum,total,n,first_value,last_value FROM rollups
               WHERE device_id=? AND capability=? AND grain='hour' AND bucket>=? AND bucket<? ORDER BY bucket""",
            (*key, end),
        ).fetchall()
        _store(db, key, "day", rows)


def _check_offline_files(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("请先停写并完成数据库检查点；禁止直接移除日志文件")


def _preview(db, path):
    if db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal":
        raise ValueError("维护仅支持离线回滚日志模式的管理库")
    row = db.execute("SELECT raw_days,hour_days,day_days FROM analytics_config WHERE id=1").fetchone()
    if not row or any(type(n) is not int for n in row) or not 1 <= row[0] <= row[1] <= row[2]:
        raise ValueError("保留天数必须为正整数，且原始 ≤ 小时 ≤ 日")
    today = datetime.now(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0)
    report = {"timezone": "Asia/Shanghai", "as_of": today.date().isoformat()}
    for grain, days in zip(("raw", "hour", "day"), row):
        before = today - timedelta(days=days)
        cutoff = int(before.timestamp())
        if grain == "raw":
            count = db.execute("SELECT COUNT(*) FROM samples WHERE observed_at<?", (cutoff,)).fetchone()[0]
        else:
            count = db.execute("SELECT COUNT(*) FROM rollups WHERE grain=? AND bucket<?", (grain, cutoff)).fetchone()[0]
        report[grain] = {"days": days, "before": before.isoformat(), "cutoff": cutoff, "count": count}
    # Bind approval to this database snapshot, not just the deletion count.
    digest = hashlib.sha256(json.dumps([str(path), report], sort_keys=True).encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    report["confirmation"] = digest.hexdigest()
    return report


def preview():
    path = admin_db.database().resolve()
    _check_offline_files(path)
    with admin_db.connection() as db:
        return _preview(db, path)


def prune(*, confirmation: str, save: Path, offline_confirm: bool):
    """Offline only. Hold the reserved lock across preview verification, backup and pruning."""
    if not offline_confirm or not confirmation or not save:
        raise ValueError("请先预览，确认已获授权并停写，再提供确认码和新的备份路径")
    path = admin_db.database().resolve()
    _check_offline_files(path)
    if save.is_symlink() or save.resolve() in {Path(str(path) + x) for x in ("", "-wal", "-shm", "-journal")}:
        raise ValueError("备份路径不能指向管理库或其日志文件")
    with admin_db.connection(write=True) as db:
        report = _preview(db, path)
        if confirmation != report["confirmation"]:
            raise ValueError("预览已失效，请重新预览并确认")
        raw, hour, day = (report[k]["cutoff"] for k in ("raw", "hour", "day"))
        if not any(report[k]["count"] for k in ("raw", "hour", "day")):
            return report
        # Keep the same timezone boundaries as rebuild, including historical offset changes.
        # Never discard samples on a count mismatch or when an aggregate would be incomplete.
        db.create_function("shanghai_bucket", 2, _bucket, deterministic=True)
        # Also check older hours whose raw samples were already pruned on a previous run.
        sample_counts = """SELECT device_id,capability,shanghai_bucket(observed_at,?) AS bucket,COUNT(*) AS n
                           FROM samples WHERE observed_at<? AND quality='measured' GROUP BY device_id,capability,3"""
        hour_counts = """SELECT device_id,capability,shanghai_bucket(bucket,'day') AS day,SUM(n) AS records
                         FROM rollups WHERE grain='hour' AND bucket<? GROUP BY device_id,capability,3"""
        for counts, params in ((sample_counts, ("hour", raw, "hour")), (sample_counts, ("day", raw, "day")),
                               (hour_counts, (hour, "day"))):
            gap = db.execute(
                f"""WITH expected(device_id,capability,bucket,n) AS ({counts})
                    SELECT 1 FROM expected e LEFT JOIN rollups r ON
                      r.device_id=e.device_id AND r.capability=e.capability AND r.bucket=e.bucket AND r.grain=?
                    WHERE r.n IS NULL OR r.n<>e.n OR r.first_value IS NULL OR r.last_value IS NULL LIMIT 1""", params
            ).fetchone()
            if gap:
                raise ValueError("历史汇总缺失或不完整，请先核对原始样本")
        admin_db.backup(path, save)
        removed = [
            db.execute("DELETE FROM samples WHERE observed_at<?", (raw,)).rowcount,
            db.execute("DELETE FROM rollups WHERE grain='hour' AND bucket<?", (hour,)).rowcount,
            db.execute("DELETE FROM rollups WHERE grain='day' AND bucket<?", (day,)).rowcount,
        ]
        if removed != [report[k]["count"] for k in ("raw", "hour", "day")]:
            raise ValueError("实际过期数量与预览不一致，已取消清理")
        db.execute("""INSERT INTO retention_state(id, raw_before) VALUES (1,?)
                      ON CONFLICT(id) DO UPDATE SET raw_before=max(raw_before,excluded.raw_before)""", (raw,))
        return {**report, "backup_verified": True, "removed": sum(removed)}
