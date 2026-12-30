#!/usr/bin/env python3
"""Safe online backup of SmartHome SQLite databases and JSON state files."""
from __future__ import annotations

import datetime
import shutil
import sqlite3
import sys
from pathlib import Path

DATA_DIR = Path("/opt/smarthome/data")
BACKUP_ROOT = DATA_DIR / "backups"


def run_backup(tag: str | None = None) -> Path:
    stamp = tag or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_ROOT / stamp
    dest.mkdir(parents=True, exist_ok=True)
    db_count = 0
    for db in sorted(DATA_DIR.glob("*.db")):
        src_conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        dst_conn = sqlite3.connect(dest / db.name)
        try:
            src_conn.backup(dst_conn)
            db_count += 1
        finally:
            dst_conn.close()
            src_conn.close()
    json_count = 0
    for jf in sorted(DATA_DIR.glob("*.json")):
        shutil.copy2(jf, dest / jf.name)
        json_count += 1
    print(f"Backup complete: {dest} (dbs={db_count}, json={json_count})")
    return dest


if __name__ == "__main__":
    run_backup(sys.argv[1] if len(sys.argv) > 1 else None)
