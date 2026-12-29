"""Offline preview, forward migration, backup and rollback; never overwrite a backup."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.admin_db import VERSION, backup, database, inspect, migrate


def rollback(path, preserve, restore=None):
    if not path.is_file() or not preserve or preserve.exists():
        raise ValueError("需要新的同目录保留路径")
    if preserve.parent.resolve() != path.parent.resolve():
        raise ValueError("保留路径须与管理库同目录")
    if any(Path(str(path)+s).exists() for s in ("-wal", "-shm", "-journal")):
        raise ValueError("管理库仍在使用或未完成检查点")
    current = inspect(path)
    if restore and (not inspect(restore)["version"] or restore.resolve() == path.resolve()):
        raise ValueError("备份无效")
    # No-clobber hard link: even a competing backup can never be overwritten.
    preserve.hardlink_to(path)
    path.unlink()
    if restore:
        backup(restore, path)
    return {"preserved": current, "active": inspect(path)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["preview", "apply", "backup", "rollback", "verify"])
    p.add_argument("--db", type=Path, default=database())
    p.add_argument("--save", type=Path)
    p.add_argument("--restore", type=Path)
    p.add_argument("--offline-confirm", action="store_true")
    args = p.parse_args()
    path = args.db.resolve()
    if args.action in ("preview", "verify"):
        result = inspect(path)
        result["target"] = VERSION
        if args.action == "verify" and result["version"] != VERSION:
            p.error("版本不匹配")
    elif not args.offline_confirm:
        p.error("请先停写并备份，再使用 --offline-confirm")
    elif path.name != "admin.db":
        p.error("仅支持 admin.db")
    elif args.action == "apply":
        result = migrate(path, args.save)
    elif not args.save:
        p.error("必须提供 --save")
    elif args.action == "backup":
        result = backup(path, args.save)
    else:
        result = rollback(path, args.save, args.restore)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
