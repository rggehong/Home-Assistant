"""Unified platform exception hierarchy and standardized API error payloads."""
from __future__ import annotations

from typing import Any


class SmartHomeError(RuntimeError):
    """Base structured error with machine-readable code, HTTP status, and user-safe message."""

    default_code = "SMARTHOME_ERROR"
    default_status = 500

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        device_id: str | None = None,
        retryable: bool = False,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = str(code or self.default_code)
        self.status_code = int(status_code if status_code is not None else self.default_status)
        self.device_id = device_id
        self.retryable = bool(retryable)
        self.detail = detail or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "device_id": self.device_id,
            "retryable": self.retryable,
            **({"detail": self.detail} if self.detail else {}),
        }


class DeviceOfflineError(SmartHomeError):
    default_code = "DEVICE_OFFLINE"
    default_status = 503


class AuthExpiredError(SmartHomeError):
    default_code = "AUTH_EXPIRED"
    default_status = 401


class PrivacyLockedError(SmartHomeError):
    default_code = "PRIVACY_LOCKED"
    default_status = 409


class RateLimitError(SmartHomeError):
    default_code = "RATE_LIMITED"
    default_status = 429


class CommandUnconfirmedError(SmartHomeError):
    default_code = "COMMAND_UNCONFIRMED"
    default_status = 504
