"""Unified logging helper with automatic secret scrubbing."""
from __future__ import annotations

import logging
import re

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(accessToken|appSecret|client_secret|password|token|authorization)([=:\s]+)([^\s,&\"'}]+)", re.I), r"\1\2***"),
    (re.compile(r"(rtsp://)([^:@/\s]+):([^@/\s]+)@", re.I), r"\1\2:***@"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I), r"\1***"),
)


def scrub_secrets(text: str) -> str:
    """Redact credentials, tokens, and RTSP passwords before logging or diagnostics export."""
    out = str(text or "")
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


class SecretScrubFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(scrub_secrets(a) if isinstance(a, str) else a for a in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: (scrub_secrets(v) if isinstance(v, str) else v) for k, v in record.args.items()}
        return True


_FILTER = SecretScrubFilter()


def get_logger(component: str) -> logging.Logger:
    """Return a platform-namespaced logger (`smarthome.<component>`) with secret scrubbing attached."""
    clean = component.removeprefix("gree_home.").removeprefix("smarthome.").strip(".")
    name = f"smarthome.{clean}" if clean else "smarthome"
    log = logging.getLogger(name)
    if _FILTER not in log.filters:
        log.addFilter(_FILTER)
    return log
