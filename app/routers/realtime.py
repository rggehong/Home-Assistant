"""Authenticated admin invalidations. No device reads or per-subscriber sampler."""
import asyncio
import json
from time import monotonic

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from app import admin_identity, admin_policy, realtime
from app.core import auth
from app.core.container import container
from app.realtime_metrics import metrics_snapshot

router = APIRouter(prefix="/api/realtime", dependencies=[Depends(auth.require_token)])
HEADERS = {"Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no"}
PERMISSIONS = {"automation": "automation.manage", "schedule": "timer.manage", "workflow": "timer.manage",
               "scene": "scene.run", "alert": "system.manage", "notification": "system.manage",
               "system": "system.manage", "audit": "audit.read", "access": "user.manage"}


class Audience:
    def __init__(self, actor, scope):
        self.actor, self.scope = actor, scope
        self.signature = (actor["id"], actor["role"], sorted(actor["permissions"]), scope, actor["scenes"])

    def can(self, permission):
        return bool(admin_policy.has(self.actor, permission))

    def device(self, key):
        if not self.can("device.view") or self.scope is not None and key not in self.scope:
            return False
        if key.startswith("ezviz:"):
            return any(map(self.can, admin_identity.VIDEO))
        return key != "xiaomi-scale" or self.can("health.read")

    def allows(self, event):
        group = event["event_type"].partition(".")[0]
        if group == "device":
            return self.device(event["resource_id"])
        if group == "telemetry":
            return self.can("data.read") and self.device(event["resource_id"])
        if group == "resource":
            return self.can("device.view")
        if group == "lock":
            return self.can("lock.view") and (self.scope is None or "lock" in self.scope)
        return self.scope is None and group in PERMISSIONS and self.can(PERMISSIONS[group])


def _current(request):
    actor = (admin_identity.load_principal("legacy") if auth._has_valid_api_token_header(request)
             else admin_identity.session(request.cookies.get(auth.SESSION_COOKIE)))
    return Audience(actor, admin_identity.visible_devices(actor)) if actor else None


def _audience(request):
    return Audience(request.state.principal, request.state.allowed_devices)


@router.get("/snapshot")
async def snapshot(request: Request, response: Response):
    response.headers.update(HEADERS)
    viewer = _audience(request)
    full = viewer.scope is None
    system = full and viewer.can("system.manage")
    overview = full and viewer.can("automation.manage") and viewer.can("device.view")
    base = realtime.snapshot(viewer.device)
    # No identity secrets. Enables polling-only clients to invalidate obsolete grants.
    base["audience"] = {"id": viewer.actor["id"], "role": viewer.actor["role"],
                        "permissions": sorted(viewer.actor["permissions"]),
                        "devices": sorted(viewer.scope) if viewer.scope is not None else None,
                        "scenes": sorted(viewer.actor["scenes"])}
    cached = dict(container.alert_monitor.cached_connectivity())
    for ac in container.registry.cached():
        if ac.get("id") and isinstance(ac.get("online"), bool):
            cached[f"ac:{ac['id']}"] = ac["online"]
    for key, online in cached.items():
        if viewer.device(key):
            sample = base["devices"].setdefault(key, dict(revision=0, observed_at=None, quality="cached",
                                                           online=online, state={}))
            if key.startswith("ezviz:") and sample["online"] is None:
                sample["online"] = online
    return {**base, **await metrics_snapshot(system=system, overview=overview, alerts=system, devices=base["devices"], principal_id=viewer.actor["id"])}


def _frame(kind, revision, events=()):
    key = f"{realtime.STREAM}:{revision}"
    data = json.dumps(dict(type=kind, revision=revision, stream_id=realtime.STREAM,
                           events=events), separators=(",", ":"))
    return f"id: {key}\ndata: {data}\n\n"


def _cursor(value):
    stream, _, number = value.partition(":")
    if stream == realtime.STREAM and number.isascii() and number.isdigit() and len(number) <= 18:
        return int(number)
    return None


async def frames(request, after):
    viewer = _audience(request)
    cursor = _cursor(after)
    checked = heartbeat = 0
    while True:
        revision, items = realtime.since(cursor)
        now = monotonic()
        if items or now - checked >= 5:
            fresh = await asyncio.to_thread(_current, request)
            if not fresh or fresh.signature != viewer.signature:
                yield _frame("auth.changed", revision)
                return
            checked = now
        visible = [e for e in items or () if viewer.allows(e)]
        if items is None or visible or now - heartbeat >= 10:
            kind = "reset" if items is None else "batch" if visible else "heartbeat"
            yield _frame(kind, revision, visible)
            heartbeat = now
        cursor = revision
        await asyncio.sleep(0.25)


@router.get("/events")
async def events(request: Request, after: str = ""):
    after = request.headers.get("last-event-id") or after
    return StreamingResponse(frames(request, after), media_type="text/event-stream", headers=HEADERS)
