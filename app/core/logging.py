"""Unified logging helper with automatic secret scrubbing."""
from __future__ import annotations

import logging
import re

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Redact complete quoted values (dict/JSON), then ordinary key=value fields.
    (re.compile(r"""((?:access_?token|refresh_?token|app_?secret|client_secret|password|token|authorization|x-api-token)["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:Bearer\s+|Basic\s+)?[^\s,&"'}]+)""", re.I), r"\1***"),
    (re.compile(r"(accessToken|appSecret|client_secret|password|token|authorization)(\s+)([^\s,&\"'}]+)", re.I), r"\1\2***"),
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
        # Render once. Scrubbing a format string before interpolation can erase
        # placeholders or leave a credential split across message and arguments.
        try:
            record.msg = scrub_secrets(record.getMessage())
        except (TypeError, ValueError, KeyError):
            record.msg = "Invalid log format; arguments omitted"
        record.args = ()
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
