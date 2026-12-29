"""Read-only runtime & SQLite integrity health check utility for SmartHome Platform."""
from __future__ import annotations

import json
import sqlite3
import sys
import urllib.request
from pathlib import Path
from typing import Any


def check_sqlite_readonly(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return {"path": str(db_path), "exists": False, "ok": False, "detail": "file not found"}
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=3.0)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        ok = bool(row and str(row[0]).lower() == "ok")
        return {"path": db_path.name, "exists": True, "ok": ok, "detail": str(row[0] if row else "unknown")}
    finally:
        conn.close()


def check_http_health(url: str = "http://127.0.0.1:8765/health", timeout: float = 3.0) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return {"ok": bool(payload.get("ok")), "status": resp.status, "payload": payload}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main() -> int:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    dbs = sorted(data_dir.glob("*.db")) if data_dir.exists() else []
    db_results = [check_sqlite_readonly(p) for p in dbs]
    http_res = check_http_health()
    report = {
        "ok": http_res.get("ok", False) and all(item["ok"] for item in db_results),
        "http": http_res,
        "databases": db_results,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
