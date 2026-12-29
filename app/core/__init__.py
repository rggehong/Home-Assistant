"""Core platform infrastructure for the SmartHome management platform."""
from app.core.config import settings
from app.core.errors import (
    AuthExpiredError,
    CommandUnconfirmedError,
    DeviceOfflineError,
    PrivacyLockedError,
    RateLimitError,
    SmartHomeError,
)
from app.core.logging import get_logger, scrub_secrets

__all__ = [
    "settings",
    "SmartHomeError",
    "DeviceOfflineError",
    "AuthExpiredError",
    "PrivacyLockedError",
    "RateLimitError",
    "CommandUnconfirmedError",
    "get_logger",
    "scrub_secrets",
]
