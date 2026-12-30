"""Append-only operation audit and read-through view of safety records."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
import time
from datetime import datetime
from uuid import uuid4

from app import admin_db, realtime
from app.control_context import audit_context, audit_refs, provenance
from app.core.config import settings
from app.core.logging import get_logger

SCHEMA = """
CREATE TABLE admin_audit(
 id TEXT PRIMARY KEY, at INTEGER NOT NULL, user TEXT NOT NULL, actor_id TEXT NOT NULL, role TEXT NOT NULL,
 category TEXT NOT NULL, action TEXT NOT NULL, result TEXT NOT NULL,
 device_id TEXT NOT NULL, source TEXT NOT NULL, duration_ms INTEGER, status INTEGER,
 request_id TEXT NOT NULL, command_id TEXT NOT NULL,
 rule_id TEXT NOT NULL, timer_id TEXT NOT NULL, workflow_id TEXT NOT NULL,
 scene_id TEXT NOT NULL, task_id TEXT NOT NULL, detail TEXT NOT NULL CHECK(json_valid(detail)));
CREATE INDEX audit_at ON admin_audit(at DESC,id DESC);
CREATE INDEX audit_device ON admin_audit(device_id,at DESC);
CREATE INDEX audit_category ON admin_audit(category,at DESC);
CREATE INDEX audit_request ON admin_audit(request_id);
CREATE INDEX audit_command ON admin_audit(command_id);
"""

log = get_logger("admin.audit")
_FIELDS = ("id", "at", "user", "actor_id", "role", "category", "action", "result", "device_id",
           "source", "duration_ms", "status", "request_id", "command_id", "rule_id", "timer_id",
           "workflow_id", "scene_id", "task_id", "detail")
_VALUES = frozenset("""
    online power on enabled heating heater_running heating_enabled water_c keep_warm refill looping
    burning light temperature current_temperature target_temperature set_temperature volume mute brightness
    privacy_mask defence indicator_light speed max_seconds duration duration_minutes minutes wind_speed
    mode fan_speed fan temperature_c target_c sleep quiet horizontal_swing vertical_swing
    direction quality source action command switch preheat power_level status delay_minutes linkage cleaning_lock
    work_model external_light turbo xfan lower_outlet anti_direct health auxiliary_heat auxiliary_heat_mode
""".split())
_ENUM = frozenset("""
    heat cool auto dry fan fan_only eco sleep off on open close stop resume pause start toggle
    up down left right up_left up_right down_left down_right zoom_in zoom_out center horizontal
    vertical reset cloud local local_rtsp hd sub true false high medium low normal quiet turbo
    power volume_up volume_down mute standby play home clean light heating power_on power_off light_on light_off
""".split())


def _id(value):
    value = str(value or "")
    return value if re.fullmatch(r"[\w:.@-]{1,128}", value) else ""


def _safe(data):
    clean = {}
    if isinstance(data, dict):
        for key in _VALUES.intersection(data):
            value = data[key]
            if isinstance(value, (bool, int, float)) and abs(value) < 1e15:
                clean[key] = value
            elif isinstance(value, str) and value in _ENUM:
                clean[key] = value
    return clean


def _failure(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{1,48}", value) else ""


def _refs(context):
    return dict(rule_id=_id(context.get("automation_id") or context.get("rule_id")),
                timer_id=_id(context.get("timer_id") or context.get("schedule_id")),
                workflow_id=_id(context.get("workflow_id") or context.get("run_id") or context.get("execution_id")),
                scene_id=_id(context.get("scene_id")), task_id=_id(context.get("task_id")))


def _write(*, category, action, result, source, device_id="", command_id="", status=None,
           duration_ms=None, params=None, before=None, after=None, failure="", attempts=None, **refs):
    ctx = audit_refs()
    state = ctx.get("request_state") or {}
    principal = state.get("principal") or {}
    detail = dict(before=_safe(before), after=_safe(after), params=_safe(params), failure=_failure(failure),
                  attempts=attempts if type(attempts) is int else None)
    event = dict(id=uuid4().hex, at=int(time.time()), user=_id(principal.get("username") or state.get("login_name")),
                 actor_id=_id(principal.get("id")), role=_id(principal.get("role")), category=category,
                 action=action, result=result, device_id=_id(device_id), source=_id(source) or "unknown",
                 duration_ms=duration_ms, status=status, request_id=ctx.get("request_id", ""),
                 command_id=_id(command_id), **_refs(refs), detail=json.dumps(detail, allow_nan=False))
    if not admin_db.database().is_file():
        return False
    with admin_db.connection(write=True) as db:
        if not event["actor_id"] and category == "command":
            kind, job = ("automation", event["rule_id"]) if event["rule_id"] else ("timer", event["timer_id"])
            if job and source not in ("schedule", "schedule_stop", "protection"):
                owner = db.execute("""SELECT u.id,u.username,u.role FROM job_grants g
                                      JOIN admin_users u ON u.id=g.user_id
                                      WHERE g.kind=? AND g.job_id=?""", (kind, job)).fetchone()
                if owner:
                    event.update(actor_id=owner[0], user=owner[1], role=owner[2])
        db.execute("INSERT INTO admin_audit (" + ",".join(_FIELDS) + ") VALUES ("
                   + ",".join(":" + k for k in _FIELDS) + ")", event)
    realtime.emit("audit.created")
    return True


def record_command(*, device_id, action, result, source="unknown", command_id="", **kwargs):
    """Record an observed logical command, without raising into a safety/control path."""
    try:
        ctx = audit_refs()
        refs = provenance()
        origin = refs.get("source") or source
        if refs.get("trigger") == "retry":
            origin = "retry"
        if origin in ("api", "manual", "unknown", "home_quick"):
            origin = ctx.get("surface") or origin
        identifier = _id(ctx.get("native_command_id") or command_id) or uuid4().hex
        if ctx.get("request_state") is not None:
            ctx["request_state"]["recorded_command"] = identifier
        realtime.emit("device.command_updated", device_id, status=result if result in (
            "confirmed", "accepted", "failed", "denied", "unchanged") else "unknown")
        return _write(category="command", device_id=device_id, action=_id(action) or "command",
                      result=result if result in ("confirmed", "accepted", "failed", "denied", "unchanged") else "unknown",
                      source=origin, command_id=identifier, **{**_refs(refs), **kwargs})
    except Exception as exc:
        log.warning("command audit unavailable: %s", type(exc).__name__)
        return False


def record_execution(command, outcome, duration_ms):
    try:
        if outcome is None:
            result, code = "unknown", "CANCELLED"
        else:
            code = outcome.code
            if outcome.ok and outcome.confirmed:
                result = "confirmed"
            elif outcome.ok or code in ("COMMAND_TIMEOUT", "UNCONFIRMED", "COMMAND_UNCONFIRMED"):
                result = "unknown"
            else:
                result = "failed"
        params = dict(command.params or {})
        if command.property:
            params[command.property] = command.value
        record_command(device_id=command.device_id, action=command.action_type + (
            ":" + command.property if command.property in _VALUES else ""), result=result, source=command.source,
            before=audit_refs().get("before"), after=getattr(outcome, "state", {}), duration_ms=duration_ms,
            params=params, failure=code if code != "OK" else "", attempts=getattr(outcome, "attempts", None))
    except Exception as exc:
        log.warning("execution audit unavailable: %s", type(exc).__name__)


def _journal():
    from app.purifier_safety import PurifierSafety
    try:
        records = PurifierSafety(settings.data_dir).load()["commands"]
    except OSError:
        return [], False
    rows = []
    for cmd in records:
        stamp = datetime.fromisoformat(cmd["at"])
        finished = datetime.fromisoformat(cmd["finished_at"]) if cmd.get("finished_at") else None
        result = {"confirmed": "confirmed", "unchanged": "unchanged", "blocked": "denied",
                  "rejected": "failed"}.get(cmd.get("result"), "unknown")
        field = _id(cmd.get("field"))
        identifier = _id(cmd["command_id"])
        if not identifier:
            continue
        rows.append(dict(id="native-"+identifier, at=int(stamp.timestamp()), user=_id(cmd.get("actor")),
                         actor_id="", role="", category="purifier", action=field, result=result, device_id="purifier",
                         source=_id(cmd.get("surface") or cmd.get("source")) or "unknown",
                         duration_ms=int((finished-stamp).total_seconds()*1000) if finished else None, status=None,
                         request_id="", command_id=identifier, **_refs(cmd),
                         detail=json.dumps(dict(params=_safe({field: cmd.get("target")}), before=_safe(cmd.get("before")),
                                                after=_safe(cmd.get("after")), failure="" if result in ("unchanged", "confirmed")
                                                else _failure(str(cmd.get("result")).upper())))))
    return rows, True


# Native DR entries share the same command ID on new controls. Never correlate by proximity.
_NATIVE = "SELECT " + ",".join(f"json_extract(value,'$.{key}') AS {key}" for key in _FIELDS) + " FROM json_each(?)"
_UNION = f"""WITH native AS ({_NATIVE}), events AS (
    SELECT * FROM admin_audit UNION ALL SELECT * FROM native n WHERE NOT EXISTS (
    SELECT 1 FROM admin_audit a WHERE a.command_id=n.command_id AND a.category='command')) """


def _sources():
    try:
        rows, available = _journal()
        return json.dumps(rows), available
    except Exception as exc:
        log.warning("native audit unavailable: %s", type(exc).__name__)
        return "[]", False


def command_stats(device_ids: set[str], start, end):
    empty = dict(commands=None, confirmed_rate=None, avg_ms=None)
    if not device_ids:
        return empty
    try:
        native, available = _sources() if "purifier" in device_ids else ("[]", True)
        if not available:
            return empty
        with admin_db.connection() as db:
            n, rate, avg = db.execute(_UNION + """
                SELECT count(*), 100.0*avg(result='confirmed'),avg(duration_ms)
                FROM events WHERE category IN ('command','purifier') AND at>=? AND at<?
                AND device_id IN (SELECT value FROM json_each(?)) AND result NOT IN ('denied','ok','unchanged')
                """, (native, start, end, json.dumps(sorted(device_ids)))).fetchone()
        return dict(commands=n, confirmed_rate=rate, avg_ms=avg)
    except Exception as exc:
        log.warning("operation statistics unavailable: %s", type(exc).__name__)
        return empty

def query(*, user="", device_id="", category="", source="", action="", result="", task="",
          start=None, end=None, offset=0, limit=50):
    native, available = _sources()
    terms, args = ["1"], [native]
    for col, value in (("device_id", device_id), ("category", category), ("result", result)):
        if value:
            terms.append(col + "=?")
            args.append(value)
    for expression, value in (("user||' '||actor_id", user), ("source", source), ("action", action),
                              ("rule_id||' '||timer_id||' '||workflow_id||' '||task_id||' '||scene_id", task)):
        if value:
            terms.append(f"instr(lower({expression}),lower(?))>0")
            args.append(value)
    if start is not None:
        terms.append("at>=?")
        args.append(start)
    if end is not None:
        terms.append("at<?")
        args.append(end)
    clause = " FROM events WHERE " + " AND ".join(terms)
    with admin_db.connection() as db:
        total = db.execute(_UNION + "SELECT COUNT(*)" + clause, args).fetchone()[0]
        items = [dict(r) for r in db.execute(_UNION + "SELECT " + ",".join(_FIELDS[:-1]) + clause +
                                             " ORDER BY at DESC,id DESC LIMIT ? OFFSET ?", (*args, limit, offset))]
    return dict(items=items, total=total, more=offset + len(items) < total,
                offset=offset, limit=limit, journal_available=available)


def detail(event_id):
    from app.telemetry import UNITS

    native, available = _sources()
    with admin_db.connection() as db:
        row = db.execute(_UNION + "SELECT * FROM events WHERE id=?", (native, event_id)).fetchone()
        if not row:
            return None
        item = dict(row)
        item.update(json.loads(item.pop("detail")))
        item["journal_available"] = available
        item["timeline"] = [dict(r) for r in db.execute(
            _UNION + "SELECT " + ",".join(_FIELDS[:-1]) +
            """ FROM events WHERE id=? OR (request_id<>'' AND request_id=?)
                OR (command_id<>'' AND command_id=?) ORDER BY at,id LIMIT 200""",
            (native, event_id, item["request_id"], item["command_id"]))]
        item["states"] = []
        if item["device_id"]:
            for r in db.execute("""SELECT observed_at AS at,capability,value,unit,quality,source FROM samples
                                   WHERE device_id=? AND observed_at BETWEEN ? AND ?
                                   ORDER BY observed_at,id LIMIT 80""",
                                (item["device_id"], item["at"] - 120, item["at"] + 120)):
                if r["capability"] not in UNITS:
                    continue
                value = json.loads(r["value"])
                if isinstance(value, (int, float)) or isinstance(value, str) and value in _ENUM:
                    item["states"].append({**dict(r), "value": value, "unit": UNITS[r["capability"]]})
        if item["command_id"]:
            for original in json.loads(native):
                if original["command_id"] == item["command_id"]:
                    extra = json.loads(original["detail"])
                    for name in ("before", "after", "params"):
                        item[name].update(extra[name])
                    item["native_result"] = original["result"]
                    break
        return item


def export(**filters):
    data = query(**filters, limit=10000)
    if data["more"]:
        raise ValueError("导出超过 10000 条，请缩小筛选范围")
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=_FIELDS[:-1])
    writer.writeheader()
    for item in data["items"]:
        writer.writerow({k: "'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x
                         for k, x in item.items()})
    return "\ufeff" + out.getvalue()


def client_export(kind):
    """Only authorize a client-side export declaration once it was persisted."""
    context = audit_refs()
    if not context.get("request_state"):
        return False
    try:
        if _write(category="export", action="POST /api/admin/export:" + kind, result="accepted",
                  source=context["surface"], status=200):
            context["request_state"]["declared_export"] = True
            return True
    except Exception as exc:
        log.warning("export declaration unavailable: %s", type(exc).__name__)
    return False


def _category(path):
    if path == "/api/auth/login" or path == "/api/auth/logout":
        return "login"
    if path.endswith((".csv", "/export")):
        return "export"
    if "/ezviz/" in path or path.endswith("/screenshot"):
        return "camera"
    if "/automations" in path:
        return "automation"
    if "/timers" in path or "/schedules" in path or path.endswith("/timed-mode"):
        return "schedule"
    if "/scenes" in path:
        return "scene"
    if path.startswith(("/api/admin/users", "/api/admin/sessions", "/api/admin/roles")):
        return "account"
    if path.startswith(("/api/system/", "/api/admin/")):
        return "admin"
    if any(s in path for s in ("/auth/", "/login", "/bind", "/qr/", "/captcha")):
        return "security"
    return "device"


def _control(path):
    return path.endswith(("/command", "/setting", "/timed-mode", "/cleanup")) or "/tv/apps/" in path or (
        "/ezviz/" in path and path.endswith(("/ptz/start", "/ptz/stop", "/privacy", "/defence", "/indicator-light",
                                             "/capture", "/mirror", "/move")))


def _surface(scope):
    headers = dict(scope.get("headers", ()))
    signal = headers.get(b"x-control-surface", b"")
    if signal in (b"desktop", b"admin"):
        return "desktop"
    if signal in (b"home", b"detail", b"h5"):
        return "mobile"
    path = headers.get(b"referer", b"").split(b"?", 1)[0].split(b"/", 3)
    if len(path) == 4:
        page = path[3].split(b"/")[0]
        if page in (b"admin", b"desktop"):
            return "desktop"
        if page in (b"home", b"h5"):
            return "mobile"
    return "api"


def _json(raw):
    try:
        obj = json.loads(raw) if raw else None
        return obj if isinstance(obj, dict) else {}
    except (TypeError, ValueError, RecursionError):
        return {}


def _http(scope, status, duration, payload, response):
    # Route patterns only; literal paths may contain session or invitation identifiers.
    path = getattr(scope.get("route"), "path", "")
    if not path.startswith("/api/"):
        return
    method, state = scope["method"], scope["state"]
    category = _category(path)
    if method in ("GET", "HEAD") and status < 400 and category not in ("camera", "export", "security"):
        return
    if method == "OPTIONS":
        return
    refs = _refs(scope.get("path_params") or {})
    surface = audit_refs()["surface"]
    device = state.get("device_id") or ""
    if method not in ("GET", "HEAD") and 200 <= status < 300:
        topic = {"automation": "automation", "schedule": "schedule", "account": "access",
                 "login": "access", "scene": "scene"}.get(category)
        if path.startswith("/api/admin/resources"):
            topic = "resource"
        if topic:
            realtime.emit(topic + ".updated")
        if path == "/api/discover":
            realtime.emit("resource.updated")
    action = method + " " + path
    if path == "/api/admin/export" and state.get("declared_export"):
        return
    if path.startswith("/api/admin/resources/devices"):
        device = scope.get("path_params", {}).get("device_id") or _json(response).get("id") or ""
    if path.startswith("/api/admin/"):
        for field in ("user_id", "role_id", "room_id", "category_id"):
            target = _id(scope.get("path_params", {}).get(field))
            if target:
                action += ":" + target
    if category in ("automation", "schedule") and method == "POST":
        target = _id(_json(response).get("id"))
        if target and path.endswith(("/automations", "/timers", "/schedules")):
            refs["timer_id" if category == "schedule" else "rule_id"] = target
    result = "denied" if status in (401, 403, 429) else "failed" if status >= 400 else "ok"
    if method == "POST" and _control(path) and status not in (401, 403, 422, 429) and not (
            state.get("executor_used") or state.get("recorded_command")):
        body = _json(response)
        stage = body.get("result")
        if status >= 400:
            outcome = "failed"
        elif stage == "unchanged":
            outcome = "unchanged"
        elif stage in ("rejected", "failed", "blocked") or body.get("ok") is False:
            outcome = "failed"
        elif body.get("confirmed") is True or stage == "confirmed":
            outcome = "confirmed"
        elif stage in ("unconfirmed", "interrupted") or body.get("confirmed") is False:
            outcome = "unknown"
        else:
            outcome = "accepted"
        record_command(device_id=device, action=path.rsplit("/", 1)[-1], result=outcome, duration_ms=duration,
                       status=status, params=_json(payload), after=body.get("status") or body,
                       failure=f"HTTP_{status}" if status >= 400 else "",
                       source=surface, **refs)
        result = "failed" if outcome == "failed" else "accepted"
    _write(category=category, action=action, source=surface, device_id=device, result=result,
           command_id=state.get("recorded_command", ""), status=status, duration_ms=duration,
           failure=f"HTTP_{status}" if status >= 400 else "", **refs)


class AuditMiddleware:
    """Do not consume bodies early, buffer streams or retain credentials and literal URLs."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        state = scope.setdefault("state", {})
        request_id = state["request_id"] = uuid4().hex
        started = time.monotonic()
        status = 500
        payload, reply = bytearray(), bytearray()
        capture = scope["method"] == "POST" and _control(scope["path"])
        inspect_reply = capture or scope["method"] == "POST" and scope["path"].endswith(
            ("/admin/resources/devices", "/automations", "/timers", "/schedules"))

        async def recv():
            msg = await receive()
            if capture and msg["type"] == "http.request" and len(payload) <= 16384:
                payload.extend(msg.get("body", b"")[:16385-len(payload)])
            return msg

        async def emit(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
                msg["headers"] = [*msg.get("headers", ()), (b"x-request-id", request_id.encode())]
            elif inspect_reply and msg["type"] == "http.response.body" and len(reply) <= 65536:
                reply.extend(msg.get("body", b"")[:65537-len(reply)])
            await send(msg)

        with audit_context(read_started=time.time() if scope["method"] == "GET" else None,
                           request_state=state, request_id=request_id, surface=_surface(scope), native_command_id=""):
            try:
                await self.app(scope, recv, emit)
            finally:
                try:
                    if scope["method"] != "GET" or status >= 400 or _category(scope["path"]) in ("camera", "export", "security"):
                        await asyncio.to_thread(_http, scope, status, int((time.monotonic()-started)*1000), payload, reply)
                except Exception as exc:
                    log.warning("request audit unavailable: %s", type(exc).__name__)


def prune_old_audit(*, keep_days: int = 30, max_rows: int = 10000) -> int:
    """Prune old admin_audit rows beyond retention window or row cap."""
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, keep_days))).isoformat()
    with admin_db.connect() as conn:
        deleted = conn.execute("DELETE FROM admin_audit WHERE at < ?", (cutoff,)).rowcount
        deleted += conn.execute(
            """
            DELETE FROM admin_audit
            WHERE id NOT IN (SELECT id FROM admin_audit ORDER BY at DESC, id DESC LIMIT ?)
            """,
            (max(500, max_rows),),
        ).rowcount
        conn.commit()
    return int(deleted or 0)
