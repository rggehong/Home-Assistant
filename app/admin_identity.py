"""Named household accounts and revocable sessions; no seeded password or API secrets."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException

from app import admin_db, admin_resources

SCHEMA = """
CREATE TABLE admin_roles(
 id TEXT PRIMARY KEY, permissions TEXT NOT NULL CHECK(json_valid(permissions)));
CREATE TABLE admin_users(
 id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL,
 enabled INTEGER NOT NULL, expires_at INTEGER, last_login INTEGER,
 devices TEXT NOT NULL, rooms TEXT NOT NULL, scenes TEXT NOT NULL,
 CHECK(role IN ('super','manager','member','guest','viewer')),
 CHECK(role!='guest' OR expires_at IS NOT NULL), CHECK(role!='super' OR expires_at IS NULL));
CREATE TABLE admin_sessions(
 id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, user_id TEXT NOT NULL,
 created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE INDEX admin_session_owner ON admin_sessions(user_id,expires_at);
CREATE TABLE legacy_revocations(digest TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
CREATE TABLE legacy_identity(id INTEGER PRIMARY KEY CHECK(id=1), last_login INTEGER);
"""

ROLE_NAMES = {"super": "超级管理员", "manager": "家庭管理员", "member": "普通家庭成员",
              "guest": "访客", "viewer": "只读用户"}
VIDEO = {"video.live", "video.playback", "video.privacy", "video.ptz", "video.audio", "video.capture",
         "video.events", "video.settings"}
LOCK = {"lock.view", "lock.manage", "lock.remote_unlock"}
READ = {"device.view", "data.read"}
BASIC = READ | {"device.control", "scene.run"}
HOUSE = BASIC | {"device.configure", "resource.manage", "automation.manage", "timer.manage",
                 "data.export", "user.manage"}
PERMISSIONS = HOUSE | VIDEO | LOCK | {"system.manage", "role.manage", "audit.read", "health.read"}
ALLOWED = {
    "super": PERMISSIONS,
    "manager": HOUSE | VIDEO | LOCK | {"health.read"},
    "member": BASIC | VIDEO | {"lock.view", "lock.remote_unlock", "data.export", "health.read"},
    "guest": BASIC | {"video.live"},
    "viewer": READ | {"lock.view"},
}
DEFAULT = {"super": PERMISSIONS, "manager": HOUSE | {"lock.view", "lock.manage"}, "member": BASIC | {"lock.view"},
           "guest": {"device.view", "device.control"}, "viewer": READ}
FAMILY = {"super", "manager"}


def _permissions(db, role):
    if role == "super":
        return sorted(PERMISSIONS)
    row = db.execute("SELECT permissions FROM admin_roles WHERE id=?", (role,)).fetchone()
    return sorted(ALLOWED[role].intersection(json.loads(row[0]))) if row else sorted(DEFAULT[role])


def _legacy(last_login=None):
    return dict(id="legacy", name="原家庭管理员", username="legacy", role="super", enabled=True,
                permissions=sorted(PERMISSIONS), all_devices=True, devices=[], rooms=[], scenes=[],
                last_login=last_login, expires_at=None)


def _principal(db, row):
    role = row["role"]
    return dict(id=row["id"], username=row["username"], name=row["name"], role=role, enabled=bool(row["enabled"]),
                expires_at=row["expires_at"], last_login=row["last_login"],
                permissions=_permissions(db, role), all_devices=role in FAMILY,
                **{k: json.loads(row[k]) for k in ("devices", "rooms", "scenes")})


def _load(db, user_id):
    if user_id == "legacy":
        record = db.execute("SELECT last_login FROM legacy_identity WHERE id=1").fetchone()
        return _legacy(record[0] if record else None)
    row = db.execute("SELECT * FROM admin_users WHERE id=? AND enabled=1 AND (expires_at IS NULL OR expires_at>?)",
                     (user_id, int(time.time()))).fetchone()
    return _principal(db, row) if row else None


def load_principal(user_id: str) -> dict | None:
    if user_id == "legacy":
        return _legacy()
    with admin_db.connection() as db:
        return _load(db, user_id)


def visible_devices(principal: dict) -> set[str] | None:
    if principal["all_devices"]:
        return None
    with admin_db.connection() as db:
        devices, rooms, _ = admin_resources.catalog(db)
        return {did for did, row in devices.items()
                if (did in principal["devices"] or row["room_id"] in principal["rooms"])
                and row["enabled"] and not row["hidden"] and not row["removed"]
                and (row["room_id"] is None or rooms.get(row["room_id"], {}).get("enabled"))}


def _derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000).hex()


def password_hash(password):
    classes = (str.islower, str.isupper, str.isdigit, lambda c: not c.isalnum() and not c.isspace())
    if not 12 <= len(password) <= 128 or sum(any(f(c) for c in password) for f in classes) < 3:
        raise HTTPException(422, "密码需 12 至 128 个字符，至少包含大写、小写、数字和特殊字符中的三类")
    salt = secrets.token_bytes(16)
    return "pbkdf2_sha256$600000$" + salt.hex() + "$" + _derive(password, salt)


def _digest(cookie):
    return hashlib.sha256(cookie.encode("utf-8")).hexdigest()


def login(username, password, ttl):
    """Verify outside the write lock, then check the identical account in a transaction."""
    from app.core import auth
    if username.casefold() in {"", "legacy"}:
        if not auth._same_secret(password, auth._login_password()):
            return None
        if not admin_db.database().is_file():
            expires = int(time.time()) + ttl
            return _legacy(), auth._session_value(expires), expires
        user_id = "legacy"
    else:
        if not admin_db.database().is_file():
            return None
        with admin_db.connection() as db:
            user = db.execute("SELECT id,password_hash FROM admin_users WHERE username=?", (username,)).fetchone()
        if not user:
            # Match the normal work factor for an unknown username.
            _derive(password, secrets.token_bytes(16))
            return None
        user_id, encoded = user
        scheme, rounds, salt, digest = encoded.split("$")
        if scheme != "pbkdf2_sha256" or rounds != "600000" or not hmac.compare_digest(
                _derive(password, bytes.fromhex(salt)), digest):
            return None
    with admin_db.connection(write=True) as db:
        now = int(time.time())
        principal = _load(db, user_id)
        if not principal:
            return None
        if user_id == "legacy":
            db.execute("INSERT OR REPLACE INTO legacy_identity VALUES(1,?)", (now,))
        else:
            updated = db.execute("UPDATE admin_users SET last_login=? WHERE id=? AND username=? AND password_hash=?",
                                 (now, user_id, username, encoded))
            if updated.rowcount != 1:
                return None
        cookie = "v2:" + secrets.token_urlsafe(32)
        expires = min(now + ttl, principal["expires_at"] or now + ttl)
        db.execute("DELETE FROM admin_sessions WHERE expires_at<=?", (now,))
        db.execute("DELETE FROM legacy_revocations WHERE expires_at<=?", (now,))
        db.execute("INSERT INTO admin_sessions VALUES(?,?,?,?,?)", (uuid4().hex, _digest(cookie), user_id, now, expires))
        return principal, cookie, expires


def session(cookie, *, logout=False):
    if not isinstance(cookie, str):
        return None
    if cookie.startswith("v1:"):
        from app.core import auth
        if not auth._valid_session(cookie):
            return None
        if not admin_db.database().is_file():
            return _legacy()
        with admin_db.connection(write=logout) as db:
            digest = _digest(cookie)
            if db.execute("SELECT 1 FROM legacy_revocations WHERE digest=?", (digest,)).fetchone():
                return None
            if logout:
                db.execute("INSERT INTO legacy_revocations VALUES(?,?)", (digest, int(cookie.split(":")[1])))
            return _load(db, "legacy")
    if not cookie.startswith("v2:") or not admin_db.database().is_file():
        return None
    with admin_db.connection(write=logout) as db:
        row = db.execute("SELECT id,user_id FROM admin_sessions WHERE digest=? AND expires_at>?",
                         (_digest(cookie), int(time.time()))).fetchone()
        if not row:
            return None
        if logout:
            db.execute("DELETE FROM admin_sessions WHERE id=?", (row["id"],))
        principal = _load(db, row["user_id"])
        if principal:
            principal["session_id"] = row["id"]
        return principal



def _deny():
    raise HTTPException(403, "无权管理该用户或授权范围")


def _actor(db, principal, permission):
    # Recheck every management mutation under the same transaction as the write.
    actor = _load(db, principal["id"])
    if not actor or actor["role"] not in FAMILY or permission not in actor["permissions"]:
        _deny()
    if principal.get("session_id") and not db.execute(
        "SELECT 1 FROM admin_sessions WHERE id=? AND user_id=? AND expires_at>?",
        (principal["session_id"], actor["id"], int(time.time()))
    ).fetchone():
        _deny()
    return actor


def _may_delegate(actor, target):
    return actor["role"] == "super" or (target["role"] not in FAMILY
                                         and set(target["permissions"]).issubset(actor["permissions"]))


def _target(db, actor, user_id):
    if user_id in {"legacy", actor["id"]}:
        _deny()
    row = db.execute("SELECT * FROM admin_users WHERE id=?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "账号不存在")
    target = _principal(db, row)
    if not _may_delegate(actor, target):
        _deny()
    return target


def _choices(db):
    from app.scenes import SCENE_DEFINITIONS
    devices, rooms, _ = admin_resources.catalog(db)
    return dict(devices=[dict(id=k, name=d["name"]) for k, d in devices.items()
                         if not d["removed"] and not d["hidden"] and d["enabled"]],
                rooms=[dict(id=k, name=r["name"]) for k, r in rooms.items() if r["enabled"]],
                scenes=[dict(id=s["id"], name=s["name"]) for s in SCENE_DEFINITIONS])


def directory(principal):
    with admin_db.connection() as db:
        actor = _actor(db, principal, "user.manage" if "user.manage" in principal["permissions"] else "role.manage")
        users = [_load(db, "legacy")] + [_principal(db, row) for row in db.execute(
            "SELECT * FROM admin_users ORDER BY username")]
        users = [u for u in users if u["id"] == actor["id"] or _may_delegate(actor, u)]
        roles = [dict(id=r, name=name, permissions=_permissions(db, r), allowed=sorted(ALLOWED[r]))
                 for r, name in ROLE_NAMES.items()]
        active = {u["id"] for u in users if u["enabled"] and (not u["expires_at"] or u["expires_at"] > time.time())}
        sessions = [{**dict(row), "current": row["id"] == principal.get("session_id")} for row in db.execute(
            "SELECT id,user_id,created_at,expires_at FROM admin_sessions WHERE expires_at>? ORDER BY created_at DESC",
            (int(time.time()),)) if row["user_id"] in active]
        return dict(users=users, roles=roles, permissions=sorted(PERMISSIONS), sessions=sessions, **_choices(db))


def save_user(principal, fields, user_id=None):
    fields = dict(fields)
    creating = user_id is None
    encoded = password_hash(fields.pop("password")) if creating else None
    with admin_db.connection(write=True) as db:
        actor = _actor(db, principal, "user.manage")
        old = {} if creating else _target(db, actor, user_id)
        data = {**old, **fields}
        role = data["role"]
        if not _may_delegate(actor, dict(role=role, permissions=_permissions(db, role))):
            _deny()
        if data["username"].casefold() == "legacy" or db.execute(
            "SELECT 1 FROM admin_users WHERE username=? AND id!=?", (data["username"], user_id or "")
        ).fetchone():
            raise HTTPException(409, "账号名已被占用")
        expires = data.get("expires_at")
        if (role == "guest" and not expires) or (role == "super" and expires is not None):
            raise HTTPException(422, "访客必须设置有效期，超级管理员不能设置有效期")
        if expires is not None and expires <= time.time() and data["enabled"]:
            raise HTTPException(422, "有效期必须晚于当前时间")
        for key, options in _choices(db).items():
            ids = set(data[key]) if role not in FAMILY else set()
            if ids.difference(o["id"] for o in options) - set(old.get(key, ())):
                raise HTTPException(422, "存在不可分配的设备、房间或场景")
            data[key] = json.dumps(sorted(ids))
        if creating:
            user_id = uuid4().hex
            db.execute("""INSERT INTO admin_users(id,username,name,password_hash,role,enabled,expires_at,
                        devices,rooms,scenes) VALUES(:id,:username,:name,:password_hash,:role,:enabled,
                        :expires_at,:devices,:rooms,:scenes)""", {**data, "id": user_id, "password_hash": encoded})
        else:
            if old["role"] == "super" and old["enabled"] and (role != "super" or not data["enabled"]):
                from app.core import auth
                legacy = auth._env_with_fallback("SMARTHOME_WEB_PASSWORD", "GREE_WEB_PASSWORD") or (
                    auth._env_with_fallback("SMARTHOME_API_TOKEN", "GREE_API_TOKEN"))
                if not legacy and not db.execute(
                    "SELECT 1 FROM admin_users WHERE role='super' AND enabled=1 AND id!=?", (user_id,)
                ).fetchone():
                    raise HTTPException(409, "不能停用最后一个有效超级管理员")
            db.execute("""UPDATE admin_users SET username=:username,name=:name,role=:role,enabled=:enabled,
                        expires_at=:expires_at,devices=:devices,rooms=:rooms,scenes=:scenes WHERE id=:id""", data)
            if fields.keys() - {"name"}:
                db.execute("DELETE FROM admin_sessions WHERE user_id=?", (user_id,))
        return {"ok": True, "id": user_id}


def reset_password(principal, user_id, password):
    encoded = password_hash(password)
    with admin_db.connection(write=True) as db:
        _target(db, _actor(db, principal, "user.manage"), user_id)
        db.execute("UPDATE admin_users SET password_hash=? WHERE id=?", (encoded, user_id))
        db.execute("DELETE FROM admin_sessions WHERE user_id=?", (user_id,))
    return {"ok": True, "id": user_id}


def revoke(principal, session_id):
    with admin_db.connection(write=True) as db:
        actor = _actor(db, principal, "user.manage")
        row = db.execute("SELECT user_id FROM admin_sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(404, "会话不存在或已注销")
        if row["user_id"] != actor["id"] and actor["role"] != "super":
            _target(db, actor, row["user_id"])
        db.execute("DELETE FROM admin_sessions WHERE id=?", (session_id,))
    return {"ok": True, "id": session_id}


def save_role(principal, role, permissions):
    grants = set(permissions)
    with admin_db.connection(write=True) as db:
        if _actor(db, principal, "role.manage")["role"] != "super" or role == "super":
            _deny()
        if role not in ALLOWED or not grants.issubset(ALLOWED[role]):
            raise HTTPException(422, "权限超出角色上限")
        if (grants or role == "manager") and "device.view" not in grants:
            raise HTTPException(422, "请保留设备查看基础权限")
        if "data.export" in grants and "data.read" not in grants:
            raise HTTPException(422, "导出需要数据查询权限")
        db.execute("INSERT INTO admin_roles VALUES(?,?) ON CONFLICT(id) DO UPDATE SET permissions=excluded.permissions",
                   (role, json.dumps(sorted(grants))))
        db.execute("DELETE FROM admin_sessions WHERE user_id IN (SELECT id FROM admin_users WHERE role=?)", (role,))
    return {"ok": True, "id": role}
