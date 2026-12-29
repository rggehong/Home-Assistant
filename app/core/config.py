"""Centralized platform configuration with SMARTHOME_* primary keys and GREE_* legacy fallback.

All non-brand platform settings MUST be read through this module rather than scattering
raw os.getenv("GREE_*") calls across domain modules.
"""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def get_env(primary: str, legacy: str | None = None, default: str = "") -> str:
    """Read primary SMARTHOME_* env var, transparently falling back to legacy GREE_*."""
    val = os.getenv(primary)
    if val is not None and val.strip() != "":
        return val.strip()
    if legacy:
        lval = os.getenv(legacy)
        if lval is not None and lval.strip() != "":
            return lval.strip()
    return default


class PlatformSettings:
    """Dynamic property-based settings so tests using os.environ patches take effect immediately."""

    @property
    def app_name(self) -> str:
        return get_env("SMARTHOME_APP_NAME", None, "SmartHome 智能家居平台")

    @property
    def data_dir(self) -> Path:
        raw = get_env("SMARTHOME_DATA_DIR", "GREE_DATA_DIR", str(PROJECT_ROOT / "data"))
        return Path(raw)

    @property
    def timezone_name(self) -> str:
        return get_env("SMARTHOME_TIMEZONE", "GREE_TIMEZONE", "Asia/Shanghai")

    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone_name)
        except Exception:
            return ZoneInfo("Asia/Shanghai")

    @property
    def api_token(self) -> str:
        return get_env("SMARTHOME_API_TOKEN", "GREE_API_TOKEN", "")

    @property
    def web_password(self) -> str:
        return get_env("SMARTHOME_WEB_PASSWORD", "GREE_WEB_PASSWORD", "")

    @property
    def session_secret(self) -> str:
        return get_env("SMARTHOME_SESSION_SECRET", "GREE_SESSION_SECRET", "")

    @property
    def public_url(self) -> str:
        return get_env("SMARTHOME_PUBLIC_URL", "GREE_PUBLIC_URL", "")

    @property
    def trusted_origins(self) -> tuple[str, ...]:
        raw = get_env("SMARTHOME_TRUSTED_ORIGINS", "GREE_TRUSTED_ORIGINS", "")
        return tuple(x.strip() for x in raw.split(",") if x.strip())

    @property
    def trusted_proxies(self) -> tuple[str, ...]:
        raw = get_env("SMARTHOME_TRUSTED_PROXIES", "GREE_TRUSTED_PROXIES", "127.0.0.1,::1")
        return tuple(x.strip() for x in raw.split(",") if x.strip())

    def safe_summary(self) -> dict[str, object]:
        """Return sanitized diagnostic config summary (never includes secrets)."""
        return {
            "app_name": self.app_name,
            "data_dir": str(self.data_dir),
            "timezone": self.timezone_name,
            "api_token_configured": bool(self.api_token),
            "web_password_configured": bool(self.web_password),
            "public_url_configured": bool(self.public_url),
            "trusted_origins_count": len(self.trusted_origins),
        }


settings = PlatformSettings()
