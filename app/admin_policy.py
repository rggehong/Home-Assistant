"""Shared HTTP and scheduler policy. A surface label is never an identity."""
from __future__ import annotations

import time
from contextvars import ContextVar

from fastapi import HTTPException

from app import admin_db, admin_identity, admin_resources
from app.control_context import provenance

SCHEMA = """
CREATE TABLE job_grants(kind TEXT NOT NULL, job_id TEXT NOT NULL, user_id TEXT NOT NULL,
 PRIMARY KEY(kind, job_id));
CREATE TABLE job_editors(kind TEXT NOT NULL, job_id TEXT NOT NULL, user_id TEXT NOT NULL,
 PRIMARY KEY(kind,job_id,user_id));
"""
_request = ContextVar("admin_request", default=None)


def state():
    return _request.get() or {}


def allowed():
    return state().get("allowed_devices")


def principal():
    return state().get("principal")


def check(value):
    if not value:
        raise HTTPException(403, "不在授权范围内")


def has(actor, permission):
    return actor and (actor["role"] == "super" or permission in actor["permissions"])


def available(ids):
    if not ids or not admin_db.database().is_file():
        return True
    policies = admin_resources.get_policy()
    return all(did not in policies or policies[did]["enabled"] and not policies[did]["removed"] for did in ids)


def scene_allowed(actor, sid, scope):
    targets = admin_resources.scene_targets(sid)
    return bool(targets and has(actor, "scene.run") and has(actor, "device.control") and
                (scope is None or sid in actor["scenes"] and targets <= scope) and available(targets))


def _media(request, actor, scope, path):
    key = request.path_params.get("camera_id") or request.query_params.get("camera_id")
    capture = request.path_params.get("capture_id")
    if capture and scope is not None:
        from app.core.container import container
        key = container.ezviz.cloud.store.capture_owner(capture)
        check(key)
    pb_session = request.path_params.get("session_id")
    if pb_session and scope is not None:
        from app.core.container import container
        key = container.ezviz.playback.session_owner(pb_session)
        check(key)
    if key:
        did = "ezviz:" + key
        request.state.device_id = did
        check(scope is None or did in scope)
        check(available({did}))
    if path == "ezviz":
        check(any(has(actor, k) for k in admin_identity.VIDEO))
        return
    if path in ("ezviz/stats", "ezviz/templates", "ezviz/events/ack"):
        check(scope is None)
    leaf = path.split("/")[-1]
    permission = {
        "live.mp3": "audio", "live.mjpeg": "live", "live.mp4": "live", "stream-info": "live",
        "snapshot": "capture", "capture": "capture", "playback": "playback",
        "recordings": "playback", "sessions": "live",
        "privacy": "privacy", "indicator-light": "settings", "mirror": "settings",
        "defence": "settings", "stats": "settings", "events": "events", "ack": "events",
    }.get(leaf)
    if path.endswith("/playback/session") or path.startswith("ezviz/playback/sessions"):
        permission = "playback" 
    if path.startswith("ezviz/captures"):
        permission = "capture"
        if request.method == "DELETE":
            check(has(actor, "video.settings"))
    if "/ptz/" in path or "/presets" in path:
        permission = "ptz"
    if leaf == "templates":
        check(has(actor, "automation.manage"))
        return
    check(permission and has(actor, "video." + permission))
    if leaf == "playback" or path.endswith("/playback/session") or (path.startswith("ezviz/playback/sessions") and request.method == "GET"):
        # Playback HLS streams include an inseparable audio track.
        check(has(actor, "video.audio"))
    if leaf == "live.mp3":
        check(has(actor, "video.live"))
    if leaf == "live.mp4" and not has(actor, "video.audio"):
        check(request.query_params.getlist("audio") in (["false"], ["0"]))


DEVICES = {"tv", "aupu", "water-heater", "plug", "purifier", "hotata", "opple", "dreame",
           "oven", "hood", "xiaomi-scale", "ais-light", "tmall"}


def authorize(request, principal):
    actor = request.state.principal = principal
    scope = request.state.allowed_devices = admin_identity.visible_devices(actor)
    full = scope is None
    path = request.scope["route"].path.removeprefix("/api/")
    head = path.split("/", 1)[0]
    write = request.method != "GET"

    def require(p, household=False):
        check(has(actor, p) and (full or not household))

    if path in {"admin/me", "realtime/events", "realtime/snapshot"} and not write:
        return
    if head == "admin":
        part = path.split("/")[1]
        if part == "analytics":
            require("system.manage" if path.endswith("/config") else "data.read")
            if path.endswith(".csv"):
                require("data.export")
        elif part == "resources":
            require("device.view" if path == "admin/resources" and not write else "resource.manage")
        elif part in ("users", "sessions"):
            check(has(actor, "user.manage") or (not write and has(actor, "role.manage")))
        elif part == "roles":
            require("role.manage", True)
        elif part == "export":
            require("data.export")
        elif part in ("audit", "audit.csv"):
            require("audit.read", True)
            if path.endswith(".csv"):
                require("data.export")
        else:
            check(False)
        return
    if head == "ezviz":
        require("device.view")
        return _media(request, actor, scope, path)
    if path in {"capabilities", "devices", "system/connectivity"}:
        require("device.view")
    elif head == "energy":
        if write:
            require("system.manage", True)
        elif path.endswith("/export.csv"):
            require("data.export")
        else:
            require("device.view")
    elif head == "lock":
        if path.startswith("lock/auth/"):
            require("system.manage", True)
            require("lock.manage", True)
        elif path == "lock/policy" and write:
            require("system.manage", True)
            require("lock.manage", True)
        elif path == "lock/grants" or path.startswith("lock/grants/"):
            if write:
                require("system.manage", True)
            require("lock.manage", True)
        elif path == "lock/audit":
            check(full and (has(actor, "lock.manage") or has(actor, "audit.read")))
        elif path.startswith("lock/webauthn/") or path.startswith("lock/calls/"):
            require("lock.view")
            check(full or "lock" in scope)
        elif path.startswith("lock/devices/") and path.endswith(("/live/start", "/live/stop")):
            require("lock.view")
            check(full or "lock" in scope)
        elif path.startswith("lock/devices/") and (
            path.endswith(("/settings", "/ringtones", "/members", "/snapshot", "/sync-alias", "/temp-passwords"))
            or "/temp-passwords/" in path
        ):
            if write:
                require("lock.manage", True)
            else:
                require("lock.view")
                check(full or "lock" in scope)
        elif write:
            require("lock.manage", True)
        else:
            require("lock.view")
            check(full or "lock" in scope)
    elif head == "scenes":
        require("scene.run")
        if write and (not full or admin_resources.scene_targets(request.path_params["scene_id"])):
            check(scene_allowed(actor, request.path_params["scene_id"], scope))
    elif head in {"timers", "automations"}:
        require("timer.manage" if head == "timers" else "automation.manage", True)
        if write:
            require("device.control")
            if "/merge/" in path:
                check(actor["role"] == "super")
    elif head == "schedules" or "/schedules" in path:
        require("timer.manage", True)
        if write:
            check(actor["id"] == "legacy")
    elif path == "discover":
        require("device.configure", True)
    elif head == "devices" or head in DEVICES:
        did = "ac:" + request.path_params["device_id"] if head == "devices" else head
        request.state.device_id = did
        require("device.view")
        check(full or did in scope)
        if head == "xiaomi-scale":
            require("health.read")
            if path.endswith("/export"):
                require("data.export")
        if path == "tv/screenshot":
            require("video.capture")
        if write:
            check(available({did}))
            if path == "aupu/timed-mode":
                check(actor["id"] == "legacy")
            if path.endswith("/command") or path == "aupu/timed-mode" or path.startswith("tv/apps/") or path == "tv/cleanup":
                require("device.control")
            else:
                require("device.configure", True)
        elif "/qr/" in path:
            require("device.configure", True)
    elif head in {"alerts", "system", "overview", "aligenie"}:
        require("system.manage", True)
    else:
        check(actor["role"] == "super")


class PolicyContext:
    """Expose only the authenticated scope in this ASGI task (also visible to sync dependencies)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        binding = _request.set(scope.setdefault("state", {}))
        deadline = time.monotonic() + 5

        async def guarded(message):
            nonlocal deadline
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders
                headers = MutableHeaders(scope=message)
                if "no-store" not in headers.get("cache-control", ""):
                    headers["cache-control"] = "private, no-store"
            if (message["type"] == "http.response.body" and message.get("more_body")
                    and "/live." in scope["path"] and time.monotonic() >= deadline):
                deadline = time.monotonic() + 5
                actor = principal()
                if actor and actor.get("session_id"):
                    from app.core.auth import SESSION_COOKIE
                    from starlette.requests import Request
                    request = Request(scope)
                    fresh = admin_identity.session(request.cookies.get(SESSION_COOKIE))
                    if not fresh:
                        raise OSError("media session expired")
                    try:
                        authorize(request, fresh)
                    except HTTPException as exc:
                        raise OSError("media scope revoked") from exc
            await send(message)

        try:
            await self.app(scope, receive, guarded)
        finally:
            _request.reset(binding)


def job_actor(kind, job_id):
    if not admin_db.database().is_file():
        return admin_identity.load_principal("legacy")
    with admin_db.connection() as db:
        row = db.execute("SELECT user_id FROM job_grants WHERE kind=? AND job_id=?", (kind, job_id)).fetchone()
    return admin_identity.load_principal(row[0] if row else "legacy")


def eligible(actor, kind):
    return bool(actor and actor["all_devices"] and has(actor, kind + ".manage")
                and has(actor, "device.control"))


def camera_permission(prop):
    return {"privacy_mask": "video.privacy", "capture": "video.capture",
            "ptz": "video.ptz", "preset_index": "video.ptz", "last_event_type": "video.events"}.get(prop, "video.settings")


def validate_nodes(actor, node):
    if isinstance(node, list):
        for item in node:
            validate_nodes(actor, item)
    if not isinstance(node, dict):
        return
    did = node.get("device_id") or node.get("deviceId")
    if isinstance(did, str):
        check(available({did}))
        if did.startswith("ezviz"):
            check(has(actor, camera_permission(node.get("property"))))
        if did == "xiaomi-scale":
            check(has(actor, "health.read"))
    sid = node.get("scene_id") or node.get("sceneId")
    if sid:
        check(scene_allowed(actor, sid, None))
    for value in node.values():
        if isinstance(value, (list, dict)):
            validate_nodes(actor, value)


def bind(kind, job_id, data, *, new=False):
    """Called before the scheduling store commits. Do not reassign pending jobs."""
    actor = principal()
    if not actor or not admin_db.database().is_file():
        return
    actor = admin_identity.load_principal(actor["id"])
    check(eligible(actor, kind))
    validate_nodes(actor, data)
    if not new:
        owner = job_actor(kind, job_id)
        # Even a superuser cannot silently re-enable another member's revoked execution grant.
        check(eligible(owner, kind))
        validate_nodes(owner, data)
        if actor["id"] != owner["id"]:
            with admin_db.connection(write=True) as db:
                db.execute("INSERT OR IGNORE INTO job_editors VALUES(?,?,?)", (kind, job_id, actor["id"]))
        return
    with admin_db.connection(write=True) as db:
        db.execute("DELETE FROM job_editors WHERE kind=? AND job_id=?", (kind, job_id))
        db.execute("INSERT INTO job_grants VALUES(?,?,?) ON CONFLICT(kind,job_id) DO UPDATE "
                   "SET user_id=excluded.user_id", (kind, job_id, actor["id"]))


def validate_invoker(kind, nodes):
    actor = principal()
    if actor and admin_db.database().is_file():
        current = admin_identity.load_principal(actor["id"])
        check(eligible(current, kind))
        validate_nodes(current, nodes)


def executable(kind, job_id, nodes=None):
    if not admin_db.database().is_file():
        return True
    try:
        owner = job_actor(kind, job_id)
        if not eligible(owner, kind):
            return False
        validate_nodes(owner, nodes)
        # A revoked editor must not retain control through an older, more privileged owner's job.
        with admin_db.connection() as db:
            editors = db.execute("SELECT user_id FROM job_editors WHERE kind=? AND job_id=?",
                                 (kind, job_id)).fetchall()
        for row in editors:
            editor = admin_identity.load_principal(row[0])
            if not eligible(editor, kind):
                return False
            validate_nodes(editor, nodes)
        return True
    except Exception:
        return False


def may_replace_legacy_timer():
    actor = principal()
    if actor and actor["id"] != "legacy":
        return False
    refs = provenance()
    for kind in ("timer", "automation"):
        job_id = refs.get(kind + "_id")
        if job_id and admin_db.database().is_file():
            with admin_db.connection() as db:
                named = db.execute(
                    "SELECT 1 FROM job_grants WHERE kind=? AND job_id=? AND user_id!='legacy' "
                    "UNION ALL SELECT 1 FROM job_editors WHERE kind=? AND job_id=? AND user_id!='legacy'",
                    (kind, job_id, kind, job_id),
                ).fetchone()
            if named:
                return False
    return True


def permit_action(device_id, action_type, prop, value):
    if isinstance(device_id, str) and (device_id == "lock" or device_id.startswith("lock:")):
        return False
    refs = provenance()
    if refs.get("source") in {"delay", "automation_exit", "followup", "workflow_resume"} and (
        action_type == "device_off" or (action_type == "device_set_value"
        and prop in {"power", "heating", "preheat", "light"} and value is False)
    ):
        return True
    if not admin_db.database().is_file():
        return True
    for kind in ("automation", "timer"):
        key = refs.get(kind + "_id")
        if key:
            return executable(kind, key, {"device_id": device_id, "property": prop})
    return available({device_id})


def guard_scene(sid):
    if not admin_db.database().is_file():
        return
    refs = provenance()
    for kind in ("automation", "timer"):
        key = refs.get(kind + "_id")
        if key:
            check(executable(kind, key, {"scene_id": sid}))
            return
    actor = principal()
    if actor:
        current = admin_identity.load_principal(actor["id"])
        check(current and scene_allowed(current, sid, admin_identity.visible_devices(current)))
