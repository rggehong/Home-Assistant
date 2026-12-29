"""Offline admin.db retention. Run preview first; never prune on app startup."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from app.telemetry_retention import preview, prune


def main():
    parser = argparse.ArgumentParser(description="历史数据过期维护：按完整上海自然日保留，执行前须取得授权、停写并预览。")
    parser.add_argument("action", choices=("preview", "apply"), nargs="?", default="preview")
    parser.add_argument("--offline-confirm", action="store_true", help="仅维护管理员：确认已经授权并停止写入")
    parser.add_argument("--confirm", help="本次预览返回的 confirmation；库或截止日期变化须重新预览")
    parser.add_argument("--save", type=Path, help="新的完整管理库备份文件，禁止覆盖现有备份")
    args = parser.parse_args()
    try:
        if args.action == "preview":
            result = preview()
        else:
            result = prune(confirmation=args.confirm, save=args.save, offline_confirm=args.offline_confirm)
    except HTTPException as exc:
        parser.error(str(exc.detail))
    except (OSError, sqlite3.Error) as exc:
        parser.error("文件、数据库锁或备份校验异常，未完成清理：" + type(exc).__name__)
    except (ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
