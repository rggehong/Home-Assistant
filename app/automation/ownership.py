"""Per-attribute dispatch fences. No credentials or device commands live here."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager, AsyncExitStack
from contextvars import ContextVar
from collections import Counter
from weakref import WeakValueDictionary

from app.automation.device_hub import resource_key_for

_guard = ContextVar("automation_dispatch_guard", default=None)


@contextmanager
def guarded(check):
    token = _guard.set(check)
    try:
        yield
    finally:
        _guard.reset(token)


def dispatch_allowed():
    check = _guard.get()
    return check is None or check()


def owner_label(owner, aid):
    if not owner:
        return "none"
    if owner["owner_type"] == "manual":
        return "manual"
    if owner["owner_type"] == "external":
        return "other"
    if owner["owner_type"] != "automation":
        return "invalid"
    return "automation" if owner["automation_id"] == aid else "other"


def action_keys(actions):
    for action in actions:
        if action.get("device_id") and action.get("type", "").startswith("device_"):
            yield resource_key_for(action["device_id"], action.get("property"), action["type"])
        for field in ("actions", "then_actions", "else_actions"):
            yield from action_keys(action.get(field) or [])


class ResourceFences:
    """One event loop per service. A manual intent preempts even an in-flight read."""
    def __init__(self):
        self.locks = WeakValueDictionary()
        self.changes = Counter()
        self.proofs = {}

    def lock(self, key):
        return self.locks.setdefault(key, asyncio.Lock())

    def invalidate(self, key):
        self.changes[key] += 1
        self.proofs.pop(key, None)


@asynccontextmanager
async def external_write(engine, device_id, fields, *, source="manual"):
    """Reserve in sorted order. Announce overrides BEFORE waiting behind an automation."""
    keys = sorted({resource_key_for(device_id, "power" if f == "on" else f, "device_set_value")
                   for f in fields if f})
    if engine is None or not keys:
        yield
        return
    engine.on_manual_control(device_id, [k.rsplit(":", 1)[-1] for k in keys], source=source)
    async with AsyncExitStack() as stack:
        for key in keys:
            await stack.enter_async_context(engine.fences.lock(key))
        # Another queued automatic operation may have taken ownership while
        # this multi-property request was waiting. Revoke it before dispatch.
        acquired = [k.rsplit(":", 1)[-1] for k in keys
                    if (engine.store.get_ownership(k) or {}).get("owner_type") == "automation"]
        if acquired:
            engine.on_manual_control(device_id, acquired, source=source)
        yield


@asynccontextmanager
async def command_reservation(engine, command):
    """Only a guarded rule already holds the resource lock; a source string is not proof."""
    if engine is None or (_guard.get() is not None and command.source == "automation"):
        yield True
        return
    key = resource_key_for(command.device_id, command.property, command.action_type)
    field = key.rsplit(":", 1)[-1]
    if field == "privacy_mask" and command.value is not True:
        yield False
        return
    source = "manual" if command.source in ("api", "manual", "home_quick") else command.source
    async with external_write(engine, command.device_id, [field], source=source):
        yield True


async def manual_command(services, device_id, fn, payload, *args, **kwargs):
    import time
    from app.domain.events import DomainEvent, event_bus

    fields = payload.model_dump(exclude_none=True, exclude_unset=True)
    if "action" in fields and fields["action"] in ("disinfection", "light"):
        fields = [fields["action"]]
    field_list = list(fields) if isinstance(fields, (list, tuple, set)) else list(fields.keys())
    started = time.monotonic()
    ok = False
    err_name = None
    try:
        async with external_write(getattr(services, "automation_engine", None), device_id, fields):
            res = await fn(*args, payload, **kwargs)
            ok = True
            return res
    except Exception as exc:
        err_name = type(exc).__name__
        raise
    finally:
        duration_ms = round((time.monotonic() - started) * 1000.0, 1)
        try:
            await event_bus.publish(
                DomainEvent(
                    event_type="action_executed",
                    device_id=str(device_id),
                    payload={
                        "fields": field_list,
                        "ok": ok,
                        "duration_ms": duration_ms,
                        **({"error": err_name} if err_name else {}),
                    },
                    source="manual",
                )
            )
        except Exception as pub_exc:
            _ = pub_exc
