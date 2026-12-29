"""Phase P12 continuous stability & observability sampler (FD, RSS, CPU, HTTP, SQLite).

Usage:
  python scripts/monitor_stability.py --once     # append one JSONL sample (for cron/timer)
  python scripts/monitor_stability.py --report   # print trend summary from recent samples
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR") or str(ROOT / "data"))
METRICS_LOG = DATA_DIR / "stability_metrics.jsonl"
MAX_SAMPLES = 2000


def _service_pid() -> int | None:
    try:
        out = subprocess.check_output(
            ["systemctl", "show", "-p", "MainPID", "--value", "gree-ac-control.service"],
            text=True,
            timeout=3,
        ).strip()
        pid = int(out)
        return pid if pid > 0 else None
    except Exception:
        return None


def _proc_stats(pid: int | None) -> dict[str, Any]:
    if not pid:
        return {"pid": None, "fd_count": None, "rss_mb": None, "threads": None}
    fd_count = None
    try:
        fd_count = len(os.listdir(f"/proc/{pid}/fd"))
    except Exception:
        pass
    rss_mb = None
    threads = None
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                rss_mb = round(kb / 1024.0, 2)
            elif line.startswith("Threads:"):
                threads = int(line.split()[1])
    except Exception:
        pass
    return {"pid": pid, "fd_count": fd_count, "rss_mb": rss_mb, "threads": threads}


def _http_health(url: str = "http://127.0.0.1:8765/health") -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return {
                "ok": bool(payload.get("ok")),
                "status": resp.status,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "adapter_count": payload.get("adapter_count"),
                "online_count": payload.get("online_count"),
            }
    except Exception as exc:
        return {"ok": False, "latency_ms": int((time.monotonic() - t0) * 1000), "error": str(exc)}


def _db_sizes(data_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for db in sorted(data_dir.glob("*.db")):
        ok = False
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
            try:
                row = conn.execute("PRAGMA quick_check").fetchone()
                ok = bool(row and str(row[0]).lower() == "ok")
            finally:
                conn.close()
        except Exception:
            ok = False
        out[db.name] = {"size_kb": round(db.stat().st_size / 1024.0, 1), "ok": ok}
    return out


def collect_sample(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    pid = _service_pid()
    return {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "process": _proc_stats(pid),
        "http": _http_health(),
        "databases": _db_sizes(data_dir) if data_dir.exists() else {},
    }


def append_sample(sample: dict[str, Any], log_path: Path = METRICS_LOG) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    lines.append(json.dumps(sample, ensure_ascii=False))
    if len(lines) > MAX_SAMPLES:
        lines = lines[-MAX_SAMPLES:]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def summarize_samples(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {"count": 0}
    fds = [s["process"]["fd_count"] for s in samples if (s.get("process") or {}).get("fd_count") is not None]
    rss = [s["process"]["rss_mb"] for s in samples if (s.get("process") or {}).get("rss_mb") is not None]
    http_ok = sum(1 for s in samples if (s.get("http") or {}).get("ok"))
    return {
        "count": len(samples),
        "first_ts": samples[0].get("ts"),
        "last_ts": samples[-1].get("ts"),
        "http_ok_rate_pct": round(100.0 * http_ok / len(samples), 1),
        "fd_min": min(fds) if fds else None,
        "fd_max": max(fds) if fds else None,
        "fd_latest": fds[-1] if fds else None,
        "rss_mb_min": min(rss) if rss else None,
        "rss_mb_max": max(rss) if rss else None,
        "rss_mb_latest": rss[-1] if rss else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SmartHome continuous stability monitor")
    parser.add_argument("--once", action="store_true", help="Collect and append one sample")
    parser.add_argument("--report", action="store_true", help="Print trend summary of recorded samples")
    args = parser.parse_args()

    if args.report:
        if not METRICS_LOG.exists():
            print(json.dumps({"count": 0}, indent=2))
            return 0
        samples = [json.loads(line) for line in METRICS_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
        print(json.dumps(summarize_samples(samples), ensure_ascii=False, indent=2))
        return 0

    sample = collect_sample()
    if args.once:
        append_sample(sample)
    print(json.dumps(sample, ensure_ascii=False, indent=2))
    return 0 if (sample.get("http") or {}).get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
