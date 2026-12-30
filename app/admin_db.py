"""Versioned administration sidecar. Only explicit CLI migrations create files."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException
from app.core.config import settings

VERSION = 13


def database() -> Path:
    return settings.data_dir / "admin.db"


@contextmanager
def open_db(file: Path, mode: str):
    conn = sqlite3.connect(file.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        if mode == "ro":
            conn.execute("PRAGMA query_only=ON")
        else:
            conn.execute("PRAGMA journal_mode=WAL")
        yield conn
    finally:
        conn.close()


def version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


@contextmanager
def connection(write=False):
    path = database()
    if not path.is_file():
        raise HTTPException(503, "管理库尚未迁移")
    with open_db(path, "rw" if write else "ro") as conn:
        if version(conn) != VERSION:
            raise HTTPException(503, "管理库版本不匹配")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def inspect(path: Path):
    if not path.is_file():
        return {"version": 0, "tables": {}}
    with open_db(path, "ro") as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("管理库完整性校验失败")
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        if not all(t.isidentifier() for t in tables):
            raise ValueError("非法表名")
        return {"version": version(db), "tables": {t: db.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}}


def backup(source: Path, dest: Path):
    before = inspect(source)
    if not before["version"]:
        raise ValueError("请指定已迁移的备份源")
    exclusive(dest)
    with open_db(source, "ro") as src, open_db(dest, "rw") as out:
        src.backup(out)
    if inspect(dest) != before:
        raise ValueError("备份校验不一致，请停止写入后重试")
    return before


def exclusive(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


def migrate(path: Path, save: Path | None = None):
    from app.admin_resources import SCHEMA
    from app.telemetry import SCHEMA as metrics
    from app.admin_identity import SCHEMA as accounts
    from app.admin_audit import SCHEMA as journal
    from app.admin_policy import SCHEMA as grants
    migrations = {11: SCHEMA, 12: metrics, 13: accounts + journal + grants}
    before = inspect(path)
    if path.exists():
        if before["version"] == VERSION:
            return before
        if before["version"] not in migrations or not save:
            raise ValueError("未知版本或未提供升级前备份路径")
        backup(path, save)
    else:
        exclusive(path)
    with open_db(path, "rw") as db:
        try:
            sql = "\n".join(x for v, x in migrations.items() if before["version"] < v <= VERSION)
            db.executescript("BEGIN IMMEDIATE;\n" + sql + f"\nPRAGMA user_version={VERSION};")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("关联一致性检查失败")
            for table, count in before["tables"].items():
                if db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] != count:
                    raise ValueError("升级未保持原记录数")
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return inspect(path)
