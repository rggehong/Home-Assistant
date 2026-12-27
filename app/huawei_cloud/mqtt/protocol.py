"""Decode the application-level Huawei SmartHome MQTT envelope."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any


_STATE_REPORT_NOTIFY_TYPES = frozenset(
    {
        "deviceDataChanged",
        "deviceDataChange",
        "propertiesChanged",
        "serviceDataChanged",
        "stateReport",
        "deviceStatus",
    }
)


def parse_protocol_timestamp(value: Any) -> float | None:
    """Normalize a Huawei SmartHome timestamp into UTC epoch seconds.

    Handles epoch seconds, epoch milliseconds (>= 1e12), compact UTC format
    (``YYYYmmddTHHMMSSZ``), and ISO 8601 strings. Returns ``None`` for invalid
    or boolean values.
    """

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        if num != num or num <= 0:
            return None
        return num / 1000.0 if num >= 1e12 else num
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        num = None
    if num is not None:
        if num != num or num <= 0:
            return None
        return num / 1000.0 if num >= 1e12 else num
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S.%fZ"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


@dataclass(frozen=True, slots=True)
class HuaweiMqttMessage:
    """One decoded SmartHome application message."""

    body: Mapping[str, Any]
    header: Mapping[str, Any]

    @property
    def notify_type(self) -> str | None:
        value = self.header.get("notifyType")
        return value if isinstance(value, str) else None

    @property
    def message_id(self) -> str | None:
        for container in (self.header, self.body):
            for key in ("msgId", "messageId", "mid"):
                val = container.get(key)
                if isinstance(val, (str, int)) and not isinstance(val, bool):
                    text = str(val).strip()
                    if text:
                        return text
        return None

    @property
    def request_id(self) -> str | None:
        for container in (self.header, self.body):
            val = container.get("requestId")
            if isinstance(val, str):
                text = val.strip()
                if text:
                    return text
        return None

    @property
    def timestamp_seconds(self) -> float | None:
        for container in (self.header, self.body):
            for key in ("timestamp", "msgTime"):
                if key in container:
                    parsed = parse_protocol_timestamp(container.get(key))
                    if parsed is not None:
                        return parsed
        return None

    @property
    def sequence(self) -> int | None:
        """Return a non-negative message sequence number, or ``None``.

        ``-1`` is treated as Huawei's sentinel for an unsequenced envelope.
        """

        for container in (self.header, self.body):
            for key in ("seq", "sequence"):
                val = container.get(key)
                if isinstance(val, bool) or val is None:
                    continue
                try:
                    num = int(val)
                except (TypeError, ValueError):
                    continue
                if num >= 0:
                    return num
        return None

    @property
    def event_kind(self) -> str:
        """Classify message as ``command_ack``, ``state_report``, or ``event``."""

        nt = self.notify_type
        if nt == "commandRsp":
            return "command_ack"
        if nt in _STATE_REPORT_NOTIFY_TYPES:
            return "state_report"
        src = self.header.get("from")
        if isinstance(src, str) and "/services/" in src and "errcode" not in self.body:
            return "state_report"
        if isinstance(self.body.get("services"), (list, dict)):
            return "state_report"
        return "event"


def decode_message(payload: bytes) -> HuaweiMqttMessage | None:
    """Decode a valid SmartHome JSON envelope, otherwise return ``None``."""

    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, Mapping):
        return None
    body = value.get("body")
    header = value.get("header")
    if not isinstance(body, Mapping) or not isinstance(header, Mapping):
        return None
    return HuaweiMqttMessage(body=body, header=header)
