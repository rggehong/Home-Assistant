"""Per-operation provenance. Never use attribution metadata for authorization."""
from contextlib import contextmanager
from contextvars import ContextVar

_current = ContextVar("control_context", default=None)
_audit = ContextVar("audit_context", default=None)


@contextmanager
def audit_context(**fields):
    """Carry correlation only, separately from control/protection semantics."""
    context = {**(_audit.get() or {}), **fields}
    token = _audit.set(context)
    try:
        yield context
    finally:
        _audit.reset(token)


def audit_refs():
    return _audit.get() or {}


def native_command_id(value):
    # The per-command dict is shared with asyncio.wait_for's child task.
    if _audit.get() is not None:
        _audit.get()["native_command_id"] = value


def provenance():
    return dict(_current.get() or {})


@contextmanager
def control_context(source, **refs):
    parent = provenance()
    # A scene called from a timer/automation retains the initiating source.
    if source != "scene" or "source" not in parent:
        parent = {"source": source}
    token = _current.set({**parent, **refs})
    try:
        yield
    finally:
        _current.reset(token)
