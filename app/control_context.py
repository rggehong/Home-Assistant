"""Per-operation provenance. Never use attribution metadata for authorization."""
from contextlib import contextmanager
from contextvars import ContextVar

_current = ContextVar("control_context", default=None)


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
