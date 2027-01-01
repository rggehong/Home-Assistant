"""PC-15: process-local, bounded, replayable invalidations; never dispatch commands."""
from __future__ import annotations

from collections import deque
from threading import RLock
from time import time
from uuid import uuid4
import math
import re
import sys

from app.realtime_state import safe_values

STREAM = uuid4().hex
LOCK = RLock()
JOURNAL = deque(maxlen=512)
DEVICES = {}
_revision = 0
SIMPLE = re.compile(r"[\w.:-]{1,100}")
PAYLOAD = {"status", "step", "action", "duration_ms", "timer_id", "automation_id", "scene_id", "severity",
           "call_id", "expires_at", "resolution", "handled_by", "has_snapshot", "media_id"}
STALE_SECONDS = 600


def _safe(value):
    return (type(value) in (bool, int) or isinstance(value, str) and SIMPLE.fullmatch(value)
            or isinstance(value, float) and math.isfinite(value))


def emit(kind, resource_id="", **params):
    """Producers pass only internal identifiers and enum/progress fields, not errors or request bodies."""
    global _revision
    try:
        key = str(resource_id or "")
        if not SIMPLE.fullmatch(kind) or (key and not SIMPLE.fullmatch(key)):
            return
        payload = {k: v for k, v in params.items() if k in PAYLOAD and _safe(v)}
        with LOCK:
            _revision += 1
            assigned = _revision
            JOURNAL.append(dict(event_id=f"{STREAM}:{_revision}", event_type=kind, timestamp=time(),
                                resource_id=key, revision=_revision, payload=payload))
        metrics = sys.modules.get("app.realtime_metrics")
        if metrics and kind.startswith(("automation.", "schedule.", "workflow.", "notification.", "resource.", "system.")):
            metrics.invalidate_metrics(kind)
        return assigned
    except Exception:
        # Optional observer, cannot turn a successful physical action into a failure/retry.
        return None


def observe(device_id, state, **kwargs):
    try:
        _observe(device_id, state, **kwargs)
    except Exception:
        # A malformed vendor payload cannot affect the caller's control path.
        return


def _observe(device_id, state, *, at=None, started=None, cached=False):
    """Only confirmed reads/reports enter this cache; never a desired command."""
    if not isinstance(state, dict) or not device_id or not SIMPLE.fullmatch(str(device_id)):
        return
    key = str(device_id)
    now = time()
    at = float(at) if type(at) in (int, float) and 0 < at <= now else now
    cached = cached or any(state.get(k) for k in ("cached", "from_cache", "stale"))
    if state.get("configured") is False:
        state = {"online": None}
    online, fields = safe_values(state)
    if online is None and not fields and "online" not in state:
        return
    with LOCK:
        prev = DEVICES.get(key)
        if prev and (cached or prev["observed_at"] > min(at, started or at)):
            return
        quality = "unknown" if not fields and online is None else "reported"
        if cached:
            quality = "cached"
        if state.get("stale") or now - at > STALE_SECONDS:
            quality = "stale"
        if prev and (prev["state"], prev["online"], prev["quality"]) == (fields, online, quality):
            prev["observed_at"] = at
            return
        kind = "device.state_changed"
        if not prev or prev["online"] != online:
            kind = {True: "device.online", False: "device.offline", None: "device.status_unknown"}[online]
        rev = emit(kind, key)
        DEVICES[key] = dict(revision=rev, observed_at=at, online=online, state=fields, quality=quality)


_reachability = {}


def invalidate_privacy(key):
    """A switch acknowledgment invalidates the old observation, never confirms the requested value."""
    with LOCK:
        prev = DEVICES.get(key, {})
        rev = emit("device.status_unknown", key)
        DEVICES[key] = dict(revision=rev, observed_at=time(), online=prev.get("online"),
                            quality="unknown", state={"privacy_mask": None})


def camera_connectivity(key, value):
    if type(value) is not bool:
        return
    with LOCK:
        if _reachability.get(key) != value:
            _reachability[key] = value
            rev = emit("device.online" if value else "device.offline", key)
            if key in DEVICES:
                DEVICES[key]["revision"] = rev


def snapshot(visible):
    with LOCK:
        devices = {k: v.copy() for k, v in DEVICES.items() if visible(k)}
        for row in devices.values():
            if time() - row["observed_at"] > STALE_SECONDS:
                row["quality"] = "stale"
        return dict(devices=devices, stream_id=STREAM, revision=_revision)


def since(cursor):
    """None signals a lost history or restart; the consumer must request a snapshot."""
    with LOCK:
        if cursor == _revision:
            return _revision, []
        if cursor is None or cursor > _revision or not JOURNAL or cursor < JOURNAL[0]["revision"] - 1:
            return _revision, None
        return _revision, [item for item in JOURNAL if item["revision"] > cursor]
