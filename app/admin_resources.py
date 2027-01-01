"""Admin metadata overlays. Never probe devices or rewrite driver configuration."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import HTTPException

from app import admin_db
from app.automation.capabilities import build_capability_registry
from app.core.container import container

SCHEMA = """
CREATE TABLE admin_rooms (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, icon TEXT NOT NULL,
    sort_order INTEGER NOT NULL, notes TEXT NOT NULL, enabled INTEGER NOT NULL,
    removed INTEGER NOT NULL DEFAULT 0, household_id TEXT NOT NULL DEFAULT 'home',
    residence_id TEXT NOT NULL DEFAULT 'main', floor_id TEXT
);
CREATE UNIQUE INDEX admin_room_name ON admin_rooms(household_id,residence_id,name COLLATE NOCASE) WHERE removed=0;
CREATE TABLE admin_categories (
    id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    icon TEXT NOT NULL, sort_order INTEGER NOT NULL
);
CREATE TABLE admin_devices (
    device_id TEXT PRIMARY KEY, name TEXT NOT NULL, device_type TEXT NOT NULL,
    room_id TEXT REFERENCES admin_rooms(id),
    category_id TEXT NOT NULL REFERENCES admin_categories(id),
    enabled INTEGER NOT NULL, hidden INTEGER NOT NULL, removed INTEGER NOT NULL,
    favorite INTEGER NOT NULL, sort_order INTEGER NOT NULL, notes TEXT NOT NULL,
    household_id TEXT NOT NULL DEFAULT 'home'
);
CREATE INDEX admin_devices_room ON admin_devices(room_id);
CREATE TABLE admin_brand_aliases (brand_id TEXT PRIMARY KEY, alias TEXT NOT NULL);
"""

TYPES = {
    "ac": "空调", "tv": "电视", "bath_heater": "浴霸", "light": "照明", "purifier": "净水机",
    "water_heater": "热水器", "plug": "插座", "vacuum": "扫地机", "drying_rack": "晾衣机",
    "hood": "油烟机", "oven": "蒸烤箱", "camera": "摄像机", "scale": "体脂秤", "tmall": "语音服务", "smart_lock": "智能门锁",
}
BRANDS = {
    "ac": ("gree", "格力", "discovery"), "tv": ("sony", "索尼", "manual"),
    "aupu": ("aupu", "奥普", "qr"), "plug": ("mijia", "米家", "qr"),
    "opple": ("opple", "欧普", "manual"), "ais-light": ("ais", "AIS 蓝牙灯", "configured"),
    "purifier": ("aos", "史密斯 AI-LiNK", "login"),
    "water-heater": ("huawei", "史密斯 · 华为智慧生活", "login"),
    "hotata": ("hotata", "好太太", "login"), "dreame": ("dreame", "追觅", "login"),
    "xiaomi-scale": ("xiaomi", "小米", "configured"), "ezviz": ("ezviz", "萤石", "manual"),
    "tmall": ("tmall", "天猫精灵", "configured"), "lock": ("kiwiot", "星月神 · 优智云家", "login"),
}
BRANDS["hood"] = BRANDS["oven"] = BRANDS["purifier"]
FLAGS = ("enabled", "hidden", "favorite", "removed")
FIELDS = ("device_id", "name", "device_type", "room_id", "category_id", *FLAGS, "sort_order", "notes")


def _devices(db):
    return {r["device_id"]: {**dict(r), **{f: bool(r[f]) for f in FLAGS}}
            for r in db.execute("SELECT * FROM admin_devices")}


def get_policy():
    """Explicit overrides only, including removal tombstones."""
    with admin_db.connection() as db:
        return _devices(db)


def catalog(db, *, seed=False):
    """Overlay the in-process capability catalogue; GET never seeds rows."""
    rooms = {r["id"]: {**dict(r), "enabled": bool(r["enabled"])}
             for r in db.execute("SELECT * FROM admin_rooms")}
    categories = {r["id"]: dict(r) for r in db.execute("SELECT * FROM admin_categories")}
    records = _devices(db)
    specs = {s.device_id: s for s in build_capability_registry(container) if s.device_id != "ezviz"}
    specs["tmall"] = None
    specs.setdefault("lock", None)
    for did, spec in specs.items():
        kind = spec.device_type if spec else ("smart_lock" if did == "lock" else "tmall")
        if kind not in categories:
            # A room/category may have been created while a dynamic adapter was absent.
            # Keep a distinct type ID instead of hijacking a custom category by label.
            name = TYPES.get(kind, kind)
            used = {v["name"].casefold() for v in categories.values()}
            if name.casefold() in used:
                name = f"{name} ({kind})"
                while name.casefold() in used:
                    name += "*"
            categories[kind] = dict(id=kind, name=name, icon="device", sort_order=len(categories))
            if seed:
                db.execute("INSERT INTO admin_categories VALUES(:id,:name,:icon,:sort_order)", categories[kind])
        room = spec.room.strip() if spec and spec.room else ""
        rid = None
        if room and room != "未分配":
            rid = uuid5(NAMESPACE_URL, "smarthome:room:" + room).hex
            if rid not in rooms:
                rid = next((k for k, v in rooms.items() if not v["removed"] and
                            v["name"].casefold() == room.casefold()), rid)
            if rid not in rooms:
                rooms[rid] = dict(id=rid, name=room, icon="home", sort_order=len(rooms),
                                  notes="", enabled=True, removed=False)
                if seed:
                    db.execute("INSERT INTO admin_rooms(id,name,icon,sort_order,notes,enabled) "
                               "VALUES(:id,:name,:icon,:sort_order,:notes,:enabled)", rooms[rid])
            if rooms[rid]["removed"]:
                rid = None
        records.setdefault(did, dict(device_id=did, name=spec.name if spec else ("入户门智能门锁" if did == "lock" else "天猫精灵"),
                                     device_type=kind, room_id=rid, category_id=kind, favorite=False,
                                     hidden=False, removed=False, enabled=True, notes="",
                                     sort_order=len(records), registered=False))
    for did, item in records.items():
        spec = specs.get(did)
        item.update(available=did in specs, room=rooms.get(item["room_id"], {}).get("name", "未分配"),
                    protocol=spec.protocol if spec else ("AliGenie / HTTP" if did == "tmall" else "未知"))
        item.setdefault("registered", not item["removed"])
    return records, {k: v for k, v in rooms.items() if not v["removed"]}, categories


def _authorization(brand):
    """Only read local presence/expiry; never refresh credentials or return payloads."""
    try:
        if brand in {"dreame", "hotata"}:
            cfg = getattr(container, brand)._load()
            if not cfg.get("access_token"):
                return "required", "required"
            if cfg.get("expires_at"):
                state = "expired" if float(cfg["expires_at"]) <= time.time() else "authorized"
                return state, state
            return "authorized", "unknown"
        if brand in {"aupu", "mijia", "aos"}:
            source = {"aupu": container.aupu, "mijia": container.plug, "aos": container.purifier}[brand]
            present = source._load_config().get("token")
        elif brand == "huawei":
            store = container.water_heater._load_store()
            present = store.get("session") or store.get("oauth_access_token")
        elif brand == "sony":
            present = container.sony_tv.configured
        elif brand == "ezviz":
            present = container.ezviz.cloud.configured
        elif brand in {"gree", "ais", "xiaomi"}:
            return "not_required", "not_required"
        else:
            return "unknown", "unknown"
        return ("authorized", "unknown") if present else ("required", "required")
    except (AttributeError, ValueError, OSError, TypeError):
        return "unknown", "unknown"


def _connection(states):
    return "partial" if len(states) > 1 else next(iter(states), "unknown")


def overview():
    with admin_db.connection() as db:
        devices, rooms, categories = catalog(db)
        aliases = dict(db.execute("SELECT brand_id,alias FROM admin_brand_aliases"))
    monitor = container.alert_monitor
    connectivity = monitor.cached_connectivity() if monitor else {}
    if container.registry:
        connectivity.update({"ac:" + d["id"]: d["online"] for d in container.registry.cached()
                             if isinstance(d.get("online"), bool)})
    from app.realtime import snapshot
    samples = snapshot(lambda key: key in devices)["devices"]
    brands = dict(gree=dict(id="gree", name="格力", alias=aliases.get("gree", ""), setup="discovery",
                            authorization="not_required", token_status="not_required"))
    for did, item in devices.items():
        key = did.split(":")[0]
        bid, name, setup = BRANDS.get(key, (key, key, "configured"))
        if bid not in brands:
            authorization, token_status = _authorization(bid)
            brands[bid] = dict(id=bid, name=name, alias=aliases.get(bid, ""), setup=setup,
                               authorization=authorization, token_status=token_status)
        brand = brands[bid]
        adapter = container.adapter_registry.resolve(did)
        sample = samples.get(did)
        connected = connectivity.get(did)
        if sample and not did.startswith("ezviz:"):
            connected = sample["online"] if sample["quality"] == "reported" else (
                connected if sample["quality"] == "cached" else None)
        state = {True: "online", False: "offline"}.get(connected, "unknown")
        stamp = getattr(monitor, "_connectivity", {}).get(did)
        sync = None
        if stamp:
            seen = time.time() - (time.monotonic() - stamp[0])
            sync = datetime.fromtimestamp(seen, tz=timezone.utc).isoformat()
        if sample and sample["quality"] == "reported" and not did.startswith("ezviz:"):
            sync = datetime.fromtimestamp(sample["observed_at"], tz=timezone.utc).isoformat()
        error = {"offline": "最近观测离线"}.get(state, "")
        if brand["authorization"] == "expired":
            error = "本地授权已过期"
        item.update(brand=name, brand_id=bid, setup=setup,
                    adapter=adapter.adapter_id if adapter else ("AliGenie" if did == "tmall" else "未注册"),
                    connection=state, authorization=brand["authorization"], last_sync=sync,
                    last_connection=sync if connected is True else None, error=error)
    for bid, brand in brands.items():
        members = [x for x in devices.values() if x["brand_id"] == bid and not x["removed"]]
        brand.update(count=len(members), connection=_connection({x["connection"] for x in members}))
        for key in ("adapter", "protocol", "error"):
            brand[key] = " / ".join(sorted({m[key] for m in members if m[key]}))
        if bid == "gree" and not members and container.gree_adapter:
            brand.update(adapter=container.gree_adapter.adapter_id, protocol=container.gree_adapter.protocol)
        for key in ("last_sync", "last_connection"):
            brand[key] = max((m[key] for m in members if m[key]), default=None)
    def ordered(items):
        return sorted(items.values(), key=lambda d: (d["sort_order"], d["name"]))
    return dict(devices=ordered(devices), rooms=ordered(rooms), categories=ordered(categories),
                brands=list(brands.values()))



def scene_targets(scene_id: str) -> set[str]:
    """Match scenes.py's driver IDs and physical rooms, never PC display aliases."""
    common = {"tv", "aupu", "opple", "water-heater", "purifier", "hood"}
    if scene_id in {"away", "sleep", "home_cool", "home_heat"}:
        snapshots = container.registry.cached() if container.registry else []
        if scene_id == "away":
            return common | {"oven"} | {"ac:" + d["id"] for d in snapshots}
        living = ["ac:" + d["id"] for d in snapshots if d.get("room") == "客厅"]
        if scene_id == "sleep":
            return common | set(living)
        return {"opple", "purifier", *living[:1]} | ({"water-heater"} if scene_id == "home_heat" else set())
    return {
        "bath_prep": {"water-heater", "aupu"}, "cooking": {"hood", "water-heater", "purifier"},
        "kitchen_clear": {"hood", "oven"}, "cinema": {"tv", "opple", "dreame"},
    }.get(scene_id, set())


def _references(node, did, scenes):
    if isinstance(node, list):
        return any(_references(n, did, scenes) for n in node)
    if not isinstance(node, dict):
        return False
    for key, value in node.items():
        if key in ("device_id", "deviceId") and value == did:
            return True
        if key in ("device_ids", "deviceIds") and isinstance(value, list) and did in value:
            return True
        if key in ("scene_id", "sceneId") and isinstance(value, str) and value in scenes:
            return True
        if key not in {"prior_results", "last_error"} and _references(value, did, scenes):
            return True
    return False


def impact(did):
    from app.scenes import SCENE_DEFINITIONS
    from app.legacy_schedules import AUPU_DEVICE_ID, MIJIA_PLUG_DEVICE_ID, SONY_TV_DEVICE_ID

    result = dict(scenes=[], rules=[], timers=[], workflows=[])
    def add(group, key, name, enabled=True):
        result[group].append(dict(id=key, name=name, enabled=bool(enabled)))
    try:
        scenes = {s["id"] for s in SCENE_DEFINITIONS if did in scene_targets(s["id"])}
        for row in SCENE_DEFINITIONS:
            if row["id"] in scenes:
                add("scenes", row["id"], row["name"])
        store = container.automation_engine.store
        center = container.timer_center
        for row in store.list_rules():
            if _references(row, did, scenes):
                add("rules", row["automation_id"], row["name"], row["enabled"])
        for row in store.list_delayed_tasks(status="pending", limit=-1):
            if _references(row, did, scenes):
                add("rules", "delay:" + row["task_id"], "规则延时 " + row["automation_id"])
        for row in center.list_timers():
            if _references(row, did, scenes):
                add("timers", row["id"], row["name"], row["enabled"])
                if row.get("workflow_nodes"):
                    add("workflows", row["id"], row["name"], row["enabled"])
        for row in center.list_checkpoints(status="pending"):
            if _references(row, did, scenes):
                add("workflows", "checkpoint:" + row["id"], "待恢复 " + row["timer_name"])
        for row in center.list_followups(status="pending"):
            if _references(row, did, scenes):
                add("timers", "followup:" + row["id"], "后续任务 " + row["timer_id"])
        mapping = {AUPU_DEVICE_ID: "aupu", MIJIA_PLUG_DEVICE_ID: "plug", SONY_TV_DEVICE_ID: "tv"}
        for row in list(container.schedules.items.values()):
            target = row["device_id"]
            if mapping.get(target, "ac:" + target) == did and row.get("status") in ("pending", "executing"):
                add("timers", "legacy:" + row["id"], row.get("label") or "传统定时")
        special = {"water-heater": "zero_cold_schedules", "purifier": "purifier_schedules", "oven": "oven_schedules"}
        if did in special:
            for row in getattr(container, special[did]).list_rules():
                add("timers", did + ":" + row["id"], row.get("name") or "设备专属计划 " + row["id"],
                    row.get("enabled", True))
    except Exception as exc:
        raise HTTPException(503, "无法完整读取关联任务，禁止移除设备") from exc
    return result


def require(items, key):
    if key not in items:
        raise HTTPException(404, "资源不存在")
    return items[key]


def check_room(rooms, rid):
    if rid is not None and not require(rooms, rid)["enabled"]:
        raise HTTPException(409, "不能移入停用的房间")


def save_device(db, row, fields):
    values = {**row, **fields}
    db.execute(
        "INSERT INTO admin_devices (" + ",".join(FIELDS) + ") VALUES (" +
        ",".join(":" + k for k in FIELDS) + ") ON CONFLICT(device_id) DO UPDATE SET " +
        ",".join(k + "=excluded." + k for k in FIELDS if k not in {"device_id", "device_type"}),
        values,
    )


def update_device(db, did, fields, *, register=False, remove=False):
    devices, rooms, categories = catalog(db, seed=True)
    row = require(devices, did)
    if register:
        if row["registered"] or not row["available"]:
            raise HTTPException(409, "设备已登记或当前适配器不可用")
        fields = {"enabled": True, "hidden": False, "removed": False, **fields}
    elif row["removed"]:
        raise HTTPException(409, "设备已移除，请重新登记")
    if remove:
        impact(did)
        fields = dict(enabled=False, hidden=True, removed=True)
    if "room_id" in fields and fields["room_id"] != row["room_id"]:
        check_room(rooms, fields["room_id"])
    if "category_id" in fields:
        require(categories, fields["category_id"])
    save_device(db, row, fields)
    return did


def save_group(db, table, group_id, fields):
    _, rooms, categories = catalog(db, seed=True)
    members = rooms if table == "admin_rooms" else categories
    row = require(members, group_id) if group_id else {"id": uuid4().hex}
    values = {**row, **fields}
    if any(r["name"].casefold() == values["name"].casefold() and k != values["id"]
           for k, r in members.items()):
        raise HTTPException(409, "名称已存在")
    if table == "admin_rooms":
        if values["name"] == "未分配":
            raise HTTPException(422, "未分配为保留名称")
        db.execute("INSERT INTO admin_rooms(id,name,icon,sort_order,notes,enabled) "
                   "VALUES(:id,:name,:icon,:sort_order,:notes,:enabled) ON CONFLICT(id) DO UPDATE SET "
                   "name=:name,icon=:icon,sort_order=:sort_order,notes=:notes,enabled=:enabled", values)
    else:
        db.execute("INSERT INTO admin_categories VALUES(:id,:name,:icon,:sort_order) "
                   "ON CONFLICT(id) DO UPDATE SET name=:name,icon=:icon,sort_order=:sort_order", values)
    return values["id"]


def move(db, rid, *, device_ids=None, remove_room=None):
    devices, rooms, _ = catalog(db, seed=True)
    check_room(rooms, rid)
    if remove_room:
        require(rooms, remove_room)
        if rid == remove_room:
            raise HTTPException(409, "不能迁移至同一房间")
        device_ids = [d for d, r in devices.items() if r["room_id"] == remove_room]
        db.execute("UPDATE admin_rooms SET removed=1,enabled=0 WHERE id=?", (remove_room,))
    for did in set(device_ids):
        row = require(devices, did)
        if not remove_room and row["removed"]:
            raise HTTPException(409, "批量移动包含已移除设备")
        save_device(db, row, {"room_id": rid})
    return remove_room or rid
