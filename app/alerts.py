"""Whole-home status overview and Feishu webhook alert monitor."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from app.alert_state import AlertStateStore
from app.core.logging import get_logger
from app.feishu_media import (
    FeishuImageUploader,
    clear_feishu_app_credentials,
    get_feishu_app_status,
    load_feishu_app_credentials,
    save_feishu_app_credentials,
)

logger = get_logger("alerts")

LOCK_NOTIFY_CATEGORY_DEFAULTS: dict[str, bool] = {
    "doorbell_ring": True,
    "member_home": False,
    "unlocked_outside": False,
    "remote_unlock": True,
    "human_wandering": True,
    "auth_failed": True,
    "tamper_alarm": True,
    "low_battery": True,
    "door_open_too_long": True,
    "offline": True,
}

LOCK_LEGACY_CATEGORY_DEFAULTS: dict[str, bool] = {
    "unlocked_inside": False,
    "alarm": True,
}

LOCK_CATEGORY_COOLDOWNS: dict[str, int] = {
    "doorbell_ring": 20,
    "member_home": 15,
    "unlocked_outside": 15,
    "unlocked_inside": 15,
    "remote_unlock": 10,
    "human_wandering": 180,
    "auth_failed": 60,
    "tamper_alarm": 60,
    "alarm": 60,
    "low_battery": 43200,
    "door_open_too_long": 300,
    "offline": 1800,
}

LOCK_CRITICAL_CATEGORIES: frozenset[str] = frozenset(
    {"alarm", "tamper_alarm", "auth_failed", "doorbell_ring", "remote_unlock"}
)
LOCK_MAX_EVENT_AGE_SECONDS: float = 120.0
LOCK_LIVE_ALERT_TTL_SECONDS: dict[str, float] = {
    "doorbell_ring": 300.0,
    "member_home": 600.0,
    "unlocked_outside": 600.0,
    "unlocked_inside": 600.0,
    "remote_unlock": 1800.0,
    "human_wandering": 1800.0,
    "auth_failed": 3600.0,
    "tamper_alarm": 3600.0,
    "alarm": 3600.0,
    "low_battery": 3600.0,
    "door_open_too_long": 1800.0,
    "offline": 1800.0,
}
_SAFE_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")

_FEISHU_FORBIDDEN_KV_RE = re.compile(
    r"""(?i)\b(?:unlock_nonce|stepup_token|vendor_pin|access_token|refresh_token|client_secret|media_secret|mjif_key|x-kiwik-client-id|authorization|password)\b\s*[:=]\s*(?:"[^"]*"|'[^']*'|Bearer\s+\S+|\S+)""",
)
_FEISHU_URL_RE = re.compile(r"""https?://[^\s\])"'<>]+""", re.IGNORECASE)
_FEISHU_UNLOCK_PATH_RE = re.compile(r"""/api/lock/[^\s\])"'<>]*unlock[^\s\])"'<>]*""", re.IGNORECASE)
_FEISHU_MJIF_RE = re.compile(r"\S+\.mjif\b", re.IGNORECASE)
_FEISHU_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def sanitize_feishu_lock_text(text: str | None) -> str:
    """Strictly scrub unlock links, tokens, vendor PINs, upstream CDN URLs, and .mjif keys from Feishu text."""
    s = str(text or "").strip()
    if not s:
        return ""
    # Strip markdown links completely so no unlock or external CDN link can ever be rendered
    s = _FEISHU_MD_LINK_RE.sub(lambda m: m.group(1), s)
    s = _FEISHU_FORBIDDEN_KV_RE.sub("[已脱敏]", s)
    s = _FEISHU_UNLOCK_PATH_RE.sub("[已脱敏]", s)
    s = _FEISHU_URL_RE.sub("[已脱敏链接]", s)
    s = _FEISHU_MJIF_RE.sub("[已脱敏媒体]", s)
    return s


DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "webhook_url": "",
    "webhook_secret": "",
    "cooldown_minutes": 60,
    "ac_max_hours": 8.0,
    "aupu_max_minutes": 45,
    "purifier_filter_min_pct": 10,
    "notify_offline": True,
    "notify_recovery": True,
    "lock_notify_doorbell_ring": True,
    "lock_notify_member_home": False,
    "lock_notify_unlocked_outside": False,
    "lock_notify_unlocked_inside": False,
    "lock_notify_remote_unlock": True,
    "lock_notify_human_wandering": True,
    "lock_notify_auth_failed": True,
    "lock_notify_tamper_alarm": True,
    "lock_notify_alarm": True,
    "lock_notify_low_battery": True,
    "lock_notify_door_open_too_long": True,
    "lock_notify_offline": True,
    "lock_quiet_hours_enabled": True,
    "lock_quiet_start": "23:00",
    "lock_quiet_end": "07:00",
    "lock_quiet_bypass_critical": True,
    "upload_visitor_photo_to_feishu": False,
}


class AlertConfigUpdate(BaseModel):
    enabled: bool | None = None
    webhook_url: str | None = Field(default=None, max_length=512)
    webhook_secret: str | None = Field(default=None, max_length=256)
    clear_webhook: bool = False
    clear_secret: bool = False
    cooldown_minutes: int | None = Field(default=None, ge=5, le=1440)
    ac_max_hours: float | None = Field(default=None, ge=1.0, le=72.0)
    aupu_max_minutes: int | None = Field(default=None, ge=10, le=240)
    purifier_filter_min_pct: int | None = Field(default=None, ge=1, le=50)
    notify_offline: bool | None = None
    notify_recovery: bool | None = None
    lock_notify_doorbell_ring: bool | None = None
    lock_notify_member_home: bool | None = None
    lock_notify_unlocked_outside: bool | None = None
    lock_notify_unlocked_inside: bool | None = None
    lock_notify_remote_unlock: bool | None = None
    lock_notify_human_wandering: bool | None = None
    lock_notify_auth_failed: bool | None = None
    lock_notify_tamper_alarm: bool | None = None
    lock_notify_alarm: bool | None = None
    lock_notify_low_battery: bool | None = None
    lock_notify_door_open_too_long: bool | None = None
    lock_notify_offline: bool | None = None
    lock_notify_categories: dict[str, bool] | None = None
    lock_quiet_hours_enabled: bool | None = None
    lock_quiet_start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    lock_quiet_end: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    lock_quiet_bypass_critical: bool | None = None
    upload_visitor_photo_to_feishu: bool | None = None
    feishu_app_id: str | None = Field(default=None, max_length=128)
    feishu_app_secret: str | None = Field(default=None, max_length=256)
    clear_feishu_app_credentials: bool = False

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return ""
        parsed = urlsplit(cleaned)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("飞书 Webhook 地址必须使用 https://")
        host = (parsed.hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith("192.168.") or host.startswith("10."):
            raise ValueError("飞书 Webhook 地址不能指向局域网地址")
        return cleaned


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _publish(kind: str, key: str, severity: str) -> None:
    """Invalidate desktop views without coupling notification delivery to a subscriber."""
    try:
        from app.realtime import emit
        emit(kind, key, severity=severity)
    except Exception as exc:
        logger.debug("alert event unavailable: %s", type(exc).__name__)


def _data_dir() -> Path:
    return Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError as fallback_error:
            logger.debug("temporary file cleanup: %s", type(fallback_error).__name__)
        raise


def _mask_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url)
    tail = parsed.path[-6:] if len(parsed.path) > 8 else "****"
    return f"{parsed.scheme}://{parsed.netloc}/...{tail}"


def build_feishu_sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _post_feishu_sync(
    webhook_url: str,
    title: str,
    lines: list[str],
    *,
    secret: str = "",
    level: str = "orange",
    image_key: str | None = None,
) -> None:
    template_map = {"red": "red", "orange": "orange", "green": "green", "blue": "blue"}
    template = template_map.get(level, "orange")
    elements: list[dict[str, Any]] = [
        {
            "tag": "markdown",
            "content": "\n".join(lines),
        }
    ]
    if image_key:
        elements.append(
            {
                "tag": "img",
                "img_key": str(image_key),
                "alt": {"tag": "plain_text", "content": "访客抓拍"},
                "mode": "fit_horizontal",
            }
        )
    body: dict[str, Any] = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": elements,
        },
    }
    if secret:
        ts = str(int(time.time()))
        body["timestamp"] = ts
        body["sign"] = build_feishu_sign(ts, secret)

    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=raw,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp_body = resp.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(resp_body)
        except json.JSONDecodeError:
            parsed = {}
        code = parsed.get("code", parsed.get("StatusCode", 0))
        if code not in (0, None):
            raise RuntimeError(f"飞书返回错误码 {code}: {parsed.get('msg') or parsed.get('StatusMessage') or 'unknown'}")


class AlertMonitor:
    """Tracks whole-home device health, evaluates alert rules, and pushes to Feishu."""

    def __init__(self) -> None:
        self._connectivity: dict[str, tuple[float, bool | None]] = {}
        self._ac_on_since: dict[str, float] = {}
        self._ac_offline_strikes: dict[str, int] = {}
        self._aupu_active_since: float | None = None
        self._last_notified: dict[str, float] = {}
        self._active_alerts: dict[str, dict[str, Any]] = {}
        # Separate from the delivery/cooldown map: an explicit overview read must not
        # consume a recovery that still has to be sent by evaluate_and_notify().
        self._observed_alerts: dict[str, dict[str, Any]] = {}
        self._last_check_at: str | None = None
        self._overview_cache: dict[bool, tuple[float, dict[str, Any]]] = {}
        self._overview_inflight: dict[bool, asyncio.Task[dict[str, Any]]] = {}
        self._last_push_at: str | None = None
        self._last_push_error: str | None = None
        self._lock_last_notified: dict[str, float] = {}
        self._lock_seen_events: OrderedDict[str, float] = OrderedDict()
        self._lock_live_alerts: dict[str, tuple[float, dict[str, Any]]] = {}
        self._feishu_uploader = FeishuImageUploader()
        self._smart_lock_service: Any = None

    def state_store(self) -> AlertStateStore:
        explicit = getattr(self, "path", None)
        if explicit is not None:
            return AlertStateStore(Path(explicit).parent / "alerts_state.db")
        return AlertStateStore()

    def _sync_alert_state(self, alerts: list[dict[str, Any]], *, now_iso: str | None = None) -> None:
        try:
            self.state_store().sync_active_alerts(alerts, now_iso=now_iso)
        except OSError as exc:
            logger.warning("alert state sync failed: %s", type(exc).__name__)

    def decorate_for_principal(
        self,
        alerts: list[dict[str, Any]],
        principal_id: str | None,
        *,
        include_resolved: bool = False,
        read_only: bool = False,
    ) -> dict[str, Any]:
        return self.state_store().decorate_alerts(
            alerts,
            principal_id,
            include_resolved=include_resolved,
            read_only=read_only,
        )

    def decorate_overview(self, overview: dict[str, Any], principal_id: str | None) -> dict[str, Any]:
        decorated = self.decorate_for_principal(overview.get("alerts") or [], principal_id)
        summary = dict(overview.get("summary") or {})
        summary["alert_count"] = decorated["active_count"]
        summary["unread_alert_count"] = decorated["unread_count"]
        summary["unacknowledged_alert_count"] = decorated["unacknowledged_count"]
        return {**overview, "summary": summary, "alerts": decorated["alerts"]}

    def cached_alerts(self) -> dict[str, Any]:
        rows = [dict(item) for item in self._observed_alerts.values()]
        return {"alerts": rows, "checked_at": self._last_check_at,
                "count": len(rows) if self._last_check_at else None,
                "last_push_at": self._last_push_at, "last_push_error": bool(self._last_push_error)}

    def observe_connectivity(self, key: str, state: Any, *, now_mono: float | None = None) -> None:
        """Retain only reachability, never a vendor payload or its credentials."""
        now = time.monotonic() if now_mono is None else now_mono
        if key in self._connectivity and now < self._connectivity[key][0]:
            return
        value = None
        if isinstance(state, dict) and state.get("configured") is not False:
            value = state.get("online")
        self._connectivity[key] = (now, value if isinstance(value, bool) else None)
        from app.telemetry import observe
        observe(key, state, "cloud" if key in {"purifier", "hood", "oven", "water-heater", "dreame"} else "lan")

    def cached_connectivity(self) -> dict[str, bool]:
        # Two normal monitor periods; stale is unknown, not offline.
        now = time.monotonic()
        return {key: online for key, (stamp, online) in self._connectivity.items()
                if online is not None and 0 <= now - stamp < 600}

    def _config_path(self) -> Path:
        return _data_dir() / "alerts_config.json"

    def _load_raw_config(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_CONFIG)
        env_url = os.getenv("FEISHU_WEBHOOK_URL", "").strip()
        env_secret = os.getenv("FEISHU_WEBHOOK_SECRET", "").strip()
        if env_url:
            cfg["webhook_url"] = env_url
        if env_secret:
            cfg["webhook_secret"] = env_secret
        path = self._config_path()
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                for key in DEFAULT_CONFIG:
                    if key in stored and stored[key] is not None:
                        cfg[key] = stored[key]
        except (FileNotFoundError, json.JSONDecodeError, OSError) as fallback_error:
            logger.debug("configuration load; using defaults: %s", type(fallback_error).__name__)
        return cfg

    def _vault_dir(self) -> Path:
        return self._config_path().parent

    def public_config(self) -> dict[str, Any]:
        cfg = self._load_raw_config()
        url = str(cfg.get("webhook_url") or "")
        secret = str(cfg.get("webhook_secret") or "")
        app_status = get_feishu_app_status(self._vault_dir())
        return {
            "enabled": bool(cfg.get("enabled", True)),
            "webhook_configured": bool(url),
            "webhook_preview": _mask_url(url),
            "secret_configured": bool(secret),
            "cooldown_minutes": int(cfg.get("cooldown_minutes", 60)),
            "ac_max_hours": float(cfg.get("ac_max_hours", 8.0)),
            "aupu_max_minutes": int(cfg.get("aupu_max_minutes", 45)),
            "purifier_filter_min_pct": int(cfg.get("purifier_filter_min_pct", 10)),
            "notify_offline": bool(cfg.get("notify_offline", True)),
            "notify_recovery": bool(cfg.get("notify_recovery", True)),
            "lock_notify_categories": {
                cat: bool(cfg.get(f"lock_notify_{cat}", default))
                for cat, default in LOCK_NOTIFY_CATEGORY_DEFAULTS.items()
            },
            "lock_quiet_hours_enabled": bool(cfg.get("lock_quiet_hours_enabled", True)),
            "lock_quiet_start": str(cfg.get("lock_quiet_start") or "23:00"),
            "lock_quiet_end": str(cfg.get("lock_quiet_end") or "07:00"),
            "lock_quiet_bypass_critical": bool(cfg.get("lock_quiet_bypass_critical", True)),
            "upload_visitor_photo_to_feishu": bool(cfg.get("upload_visitor_photo_to_feishu", False)),
            "feishu_app_configured": bool(app_status["configured"]),
            "feishu_app_id_masked": str(app_status["app_id_masked"]),
            "last_check_at": self._last_check_at,
            "last_push_at": self._last_push_at,
            "last_push_error": self._last_push_error,
        }

    def get_config(self) -> dict[str, Any]:
        """Public alias returning sanitized alert & lock notification configuration."""
        return self.public_config()

    def update_config(self, payload: AlertConfigUpdate) -> dict[str, Any]:
        cfg = self._load_raw_config()
        if payload.enabled is not None:
            cfg["enabled"] = payload.enabled
        if payload.clear_webhook:
            cfg["webhook_url"] = ""
        elif payload.webhook_url is not None and payload.webhook_url != "":
            cfg["webhook_url"] = payload.webhook_url
        if payload.clear_secret:
            cfg["webhook_secret"] = ""
        elif payload.webhook_secret is not None and payload.webhook_secret != "":
            cfg["webhook_secret"] = payload.webhook_secret
        if payload.cooldown_minutes is not None:
            cfg["cooldown_minutes"] = payload.cooldown_minutes
        if payload.ac_max_hours is not None:
            cfg["ac_max_hours"] = payload.ac_max_hours
        if payload.aupu_max_minutes is not None:
            cfg["aupu_max_minutes"] = payload.aupu_max_minutes
        if payload.purifier_filter_min_pct is not None:
            cfg["purifier_filter_min_pct"] = payload.purifier_filter_min_pct
        if payload.notify_offline is not None:
            cfg["notify_offline"] = payload.notify_offline
        if payload.notify_recovery is not None:
            cfg["notify_recovery"] = payload.notify_recovery

        if payload.lock_notify_alarm is not None:
            cfg["lock_notify_alarm"] = bool(payload.lock_notify_alarm)
            if payload.lock_notify_tamper_alarm is None:
                cfg["lock_notify_tamper_alarm"] = bool(payload.lock_notify_alarm)
            if payload.lock_notify_auth_failed is None:
                cfg["lock_notify_auth_failed"] = bool(payload.lock_notify_alarm)
        if payload.lock_notify_unlocked_inside is not None:
            cfg["lock_notify_unlocked_inside"] = bool(payload.lock_notify_unlocked_inside)

        for cat in LOCK_NOTIFY_CATEGORY_DEFAULTS:
            attr = f"lock_notify_{cat}"
            val = getattr(payload, attr, None)
            if val is not None:
                cfg[attr] = bool(val)
        if isinstance(payload.lock_notify_categories, dict):
            all_allowed = set(LOCK_NOTIFY_CATEGORY_DEFAULTS) | set(LOCK_LEGACY_CATEGORY_DEFAULTS)
            for cat, enabled_flag in payload.lock_notify_categories.items():
                if cat in all_allowed and isinstance(enabled_flag, bool):
                    cfg[f"lock_notify_{cat}"] = enabled_flag

        if payload.lock_quiet_hours_enabled is not None:
            cfg["lock_quiet_hours_enabled"] = payload.lock_quiet_hours_enabled
        if payload.lock_quiet_start is not None:
            cfg["lock_quiet_start"] = payload.lock_quiet_start
        if payload.lock_quiet_end is not None:
            cfg["lock_quiet_end"] = payload.lock_quiet_end
        if payload.lock_quiet_bypass_critical is not None:
            cfg["lock_quiet_bypass_critical"] = payload.lock_quiet_bypass_critical

        # Opt-in Mode 2 visitor photo upload toggle (defaults to False)
        if payload.upload_visitor_photo_to_feishu is not None:
            cfg["upload_visitor_photo_to_feishu"] = bool(payload.upload_visitor_photo_to_feishu)

        # Encrypted 0o600 Fernet vault for Feishu App credentials (NEVER stored in alerts_config.json)
        vault_dir = self._vault_dir()
        if payload.clear_feishu_app_credentials:
            clear_feishu_app_credentials(vault_dir)
            self._feishu_uploader.invalidate_token()
        elif payload.feishu_app_id is not None or payload.feishu_app_secret is not None:
            clean_id = str(payload.feishu_app_id or "").strip()
            clean_secret = str(payload.feishu_app_secret or "").strip()
            if not clean_id or not clean_secret:
                raise ValueError("配置飞书应用凭据时必须同时提供 App ID 和 App Secret")
            save_feishu_app_credentials(vault_dir, clean_id, clean_secret)
            self._feishu_uploader.invalidate_token()

        # Defense-in-depth: never persist app credentials inside plaintext alerts_config.json
        cfg.pop("feishu_app_id", None)
        cfg.pop("feishu_app_secret", None)

        _atomic_write_json(self._config_path(), cfg)
        _publish("notification.updated", "settings", "info")
        return self.public_config()

    async def send_test(self) -> dict[str, Any]:
        cfg = self._load_raw_config()
        url = str(cfg.get("webhook_url") or "")
        if not url:
            raise ValueError("尚未配置飞书 Webhook 地址")
        secret = str(cfg.get("webhook_secret") or "")
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [
            "**来源**：家庭智能家居控制中心",
            f"**时间**：{now_str}",
            "**状态**：飞书告警通道测试成功，后续将自动推送设备离线、久开与净水机滤芯低寿命提醒。",
        ]
        try:
            await asyncio.to_thread(_post_feishu_sync, url, "智能家居 · 飞书告警测试", lines, secret=secret, level="green")
        except Exception:
            self._last_push_error = "测试推送未成功"
            _publish("notification.created", "test", "error")
            raise
        self._last_push_at = _now_iso()
        self._last_push_error = None
        _publish("notification.created", "test", "info")
        return {"sent": True, "pushed_at": self._last_push_at}

    async def send_notice(
        self,
        title: str,
        lines: list[str],
        *,
        level: str = "blue",
    ) -> dict[str, Any]:
        cfg = self._load_raw_config()
        url = str(cfg.get("webhook_url") or "")
        if not url:
            return {"sent": False, "channel": "feishu", "detail": "未配置飞书 Webhook 地址"}
        secret = str(cfg.get("webhook_secret") or "")
        try:
            await asyncio.to_thread(_post_feishu_sync, url, title, lines, secret=secret, level=level)
        except Exception:
            self._last_push_error = "消息推送未成功"
            _publish("notification.created", "notice", "error")
            raise
        self._last_push_at = _now_iso()
        self._last_push_error = None
        _publish("notification.created", "notice", "info")
        return {"sent": True, "channel": "feishu", "pushed_at": self._last_push_at}

    @staticmethod
    def _local_now(now: datetime | None = None) -> datetime:
        tz = ZoneInfo((os.getenv("SMARTHOME_TIMEZONE") or os.getenv("GREE_TIMEZONE", "Asia/Shanghai")))
        if now is not None:
            return now.astimezone(tz) if now.tzinfo else now.replace(tzinfo=tz)
        return datetime.now(tz)

    @staticmethod
    def _parse_iso_utc(raw: Any) -> datetime | None:
        if isinstance(raw, datetime):
            return raw.astimezone(timezone.utc) if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        if not isinstance(raw, str) or not raw.strip():
            return None
        s = raw.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def _is_in_lock_quiet_hours(self, cfg: dict[str, Any], *, now_local: datetime | None = None) -> bool:
        if not cfg.get("lock_quiet_hours_enabled", True):
            return False
        start_t = str(cfg.get("lock_quiet_start") or "23:00")
        end_t = str(cfg.get("lock_quiet_end") or "07:00")
        from app.automation.evaluator import is_in_time_range

        return is_in_time_range(start_t, end_t, self._local_now(now_local))

    def _record_lock_alert(self, alert_item: dict[str, Any], *, category: str, now_mono: float) -> None:
        ttl = float(LOCK_LIVE_ALERT_TTL_SECONDS.get(category, 1800.0))
        aid = str(alert_item["id"])
        self._lock_live_alerts[aid] = (now_mono + ttl, dict(alert_item))
        # Preserve existing active alerts so we never accidentally resolve unrelated devices
        merged_map = dict(self._observed_alerts)
        merged_map[aid] = dict(alert_item)
        self._observed_alerts = merged_map
        self._sync_alert_state(list(merged_map.values()), now_iso=_now_iso())
        _publish("alert.created", aid, str(alert_item.get("severity") or "info"))

    def _prune_live_lock_alerts(self, now_mono: float) -> list[dict[str, Any]]:
        expired = [aid for aid, (exp, _) in self._lock_live_alerts.items() if exp <= now_mono]
        for aid in expired:
            self._lock_live_alerts.pop(aid, None)
        return [dict(item) for _, item in self._lock_live_alerts.values()]

    def _resolve_smart_lock_service(self, explicit_service: Any = None) -> Any:
        if explicit_service is not None:
            return explicit_service
        if self._smart_lock_service is not None:
            return self._smart_lock_service
        try:
            from app.core.container import container

            return getattr(container, "smart_lock", None)
        except Exception:
            return None

    async def _try_upload_lock_photo_mode2(
        self,
        *,
        cfg: dict[str, Any],
        media_id: str | None,
        smart_lock_service: Any = None,
        timeout_s: float = 5.0,
    ) -> str | None:
        """Opt-in Mode 2 helper: upload ONLY local rotated JPEG bytes via Feishu IM API; fallback to None."""
        if not cfg.get("upload_visitor_photo_to_feishu", False):
            return None
        if not media_id:
            return None
        creds = load_feishu_app_credentials(self._vault_dir())
        if creds is None:
            return None
        lock_svc = self._resolve_smart_lock_service(smart_lock_service)
        if lock_svc is None or not hasattr(lock_svc, "get_media_file"):
            return None
        try:
            media_res = lock_svc.get_media_file(media_id)
        except Exception as exc:
            logger.debug("lock media lookup for Mode 2 skipped: %s", type(exc).__name__)
            return None
        if not isinstance(media_res, tuple) or len(media_res) < 1:
            return None
        jpeg_bytes = media_res[0]
        if not isinstance(jpeg_bytes, (bytes, bytearray)) or not jpeg_bytes:
            return None
        app_id, app_secret = creds
        return await asyncio.to_thread(
            self._feishu_uploader.upload_image_sync,
            bytes(jpeg_bytes),
            app_id,
            app_secret,
            timeout_s=timeout_s,
        )

    @staticmethod
    def _is_category_enabled(cfg: dict[str, Any], category: str) -> bool:
        if category in LOCK_NOTIFY_CATEGORY_DEFAULTS:
            return bool(cfg.get(f"lock_notify_{category}", LOCK_NOTIFY_CATEGORY_DEFAULTS[category]))
        if category in LOCK_LEGACY_CATEGORY_DEFAULTS:
            return bool(cfg.get(f"lock_notify_{category}", LOCK_LEGACY_CATEGORY_DEFAULTS[category]))
        return True

    async def dispatch_lock_notification(
        self,
        *,
        title: str,
        message: str,
        category: str = "tamper_alarm",
        severity: str = "info",
        device_id: str = "lock",
        event_id: str | None = None,
        media_id: str | None = None,
        smart_lock_service: Any = None,
        channels: list[str] | None = None,
        include_preview_link: bool = False,
        bypass_category_toggle: bool = False,
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> dict[str, Any]:
        """Dispatch a strictly sanitized smart-lock notification to Message Center and/or Feishu."""
        now = time.monotonic() if now_mono is None else now_mono
        cfg = self._load_raw_config()
        cat = str(category or "tamper_alarm").strip()
        chan_set = set(channels or ["message_center", "feishu"])

        raw_mid = str(media_id or "").strip()
        clean_media_id = raw_mid if (raw_mid and _SAFE_MEDIA_ID_RE.fullmatch(raw_mid)) else None
        thumb_url = f"/api/lock/media/{clean_media_id}?thumb=1" if clean_media_id else None

        # Deduplicate repeated delivery of the exact same (category, event_id)
        if event_id:
            dedup_key = f"{cat}|{event_id}"
            if dedup_key in self._lock_seen_events:
                self._lock_seen_events.move_to_end(dedup_key)
                return {
                    "sent": False,
                    "message_center_recorded": False,
                    "feishu_sent": False,
                    "feishu_mode": "text",
                    "feishu_image_key": None,
                    "media_id": clean_media_id,
                    "thumb_url": thumb_url,
                    "suppressed_reason": "duplicate",
                    "sanitized_title": "",
                    "sanitized_lines": [],
                }
            self._lock_seen_events[dedup_key] = now
            while len(self._lock_seen_events) > 512:
                self._lock_seen_events.popitem(last=False)

        safe_title = sanitize_feishu_lock_text(title) or "智能门锁提醒"
        safe_msg = sanitize_feishu_lock_text(message) or "智能门锁有新的状态事件，可在 SmartHome 门锁中心查看详情。"
        if include_preview_link and "门锁中心" not in safe_msg:
            safe_msg = f"{safe_msg} 可在 SmartHome 门锁中心查看详情。"

        # 1. Unified Message Center persistence (always sanitized, target_view="lock", includes local thumb_url)
        mc_recorded = False
        if "message_center" in chan_set:
            alert_prefix = {
                "doorbell_ring": "lock_doorbell",
                "member_home": "lock_unlock",
                "unlocked_outside": "lock_unlock",
                "unlocked_inside": "lock_leave_home",
                "remote_unlock": "lock_remote_unlock",
                "human_wandering": "lock_wandering",
                "auth_failed": "lock_alarm",
                "tamper_alarm": "lock_alarm",
                "alarm": "lock_alarm",
                "low_battery": "lock_battery_low",
                "door_open_too_long": "lock_door_open",
                "offline": "lock_offline",
            }.get(cat, "lock_alarm")
            alert_id = f"{alert_prefix}:{device_id or 'lock'}"
            alert_item: dict[str, Any] = {
                "id": alert_id,
                "severity": severity if severity in ("info", "warning", "error") else "info",
                "device": "智能门锁",
                "title": safe_title,
                "detail": safe_msg,
                "target_view": "lock",
                "target_admin_path": "/admin/locks",
            }
            if event_id:
                alert_item["event_id"] = str(event_id)
            if clean_media_id:
                alert_item["media_id"] = clean_media_id
                alert_item["thumb_url"] = thumb_url
            self._record_lock_alert(alert_item, category=cat, now_mono=now)
            mc_recorded = True

        # 2. Feishu push (Mode 1 text-only default; opt-in Mode 2 local JPEG upload; ZERO unlock links/tokens/CDN URLs)
        feishu_lines = [
            sanitize_feishu_lock_text(f"**事件**：{safe_title}"),
            sanitize_feishu_lock_text(f"**详情**：{safe_msg}"),
            "**查看**：请在 SmartHome 门锁中心查看详情（本通知不附带访客照片与开锁链接）",
        ]

        def _ret(
            *,
            sent: bool,
            feishu_sent: bool,
            reason: str | None = None,
            detail: str | None = None,
            mode: str = "text",
            image_key: str | None = None,
            lines_out: list[str] | None = None,
        ) -> dict[str, Any]:
            out: dict[str, Any] = {
                "sent": sent,
                "message_center_recorded": mc_recorded,
                "feishu_sent": feishu_sent,
                "feishu_mode": mode,
                "feishu_image_key": image_key,
                "media_id": clean_media_id,
                "thumb_url": thumb_url,
                "suppressed_reason": reason,
                "sanitized_title": safe_title,
                "sanitized_lines": lines_out if lines_out is not None else feishu_lines,
            }
            if detail is not None:
                out["detail"] = detail
            return out

        if "feishu" not in chan_set:
            return _ret(sent=mc_recorded, feishu_sent=False, reason="feishu_channel_disabled")

        if not cfg.get("enabled", True):
            return _ret(sent=mc_recorded, feishu_sent=False, reason="alerts_disabled")

        if not bypass_category_toggle and not self._is_category_enabled(cfg, cat):
            return _ret(sent=mc_recorded, feishu_sent=False, reason="category_disabled")

        in_quiet = self._is_in_lock_quiet_hours(cfg, now_local=now_local)
        is_critical = cat in LOCK_CRITICAL_CATEGORIES
        if in_quiet and not (is_critical and bool(cfg.get("lock_quiet_bypass_critical", True))):
            return _ret(sent=mc_recorded, feishu_sent=False, reason="quiet_hours")

        cooldown_sec = int(LOCK_CATEGORY_COOLDOWNS.get(cat, 60))
        cooldown_key = f"{device_id or 'lock'}:{cat}"
        last_sent = self._lock_last_notified.get(cooldown_key)
        if last_sent is not None and (now - last_sent) < cooldown_sec:
            return _ret(sent=mc_recorded, feishu_sent=False, reason="cooldown")

        url = str(cfg.get("webhook_url") or "")
        if not url:
            return _ret(sent=mc_recorded, feishu_sent=False, reason="webhook_unconfigured", detail="未配置飞书 Webhook 地址")

        # Opt-in Mode 2: upload local rotated JPEG bytes from LockMediaManager (never upstream CDN URL!)
        uploaded_image_key = await self._try_upload_lock_photo_mode2(
            cfg=cfg,
            media_id=clean_media_id,
            smart_lock_service=smart_lock_service,
            timeout_s=5.0,
        )
        mode_used = "photo" if uploaded_image_key else "text"
        if uploaded_image_key:
            feishu_lines = [
                sanitize_feishu_lock_text(f"**事件**：{safe_title}"),
                sanitize_feishu_lock_text(f"**详情**：{safe_msg}"),
                "**查看**：请在 SmartHome 门锁中心查看详情（本通知不含开锁链接）",
            ]

        level_map = {"error": "red", "warning": "orange", "info": "blue"}
        level = level_map.get(
            severity,
            "orange" if cat in ("human_wandering", "low_battery", "door_open_too_long") else "blue",
        )
        if cat in ("alarm", "tamper_alarm", "auth_failed"):
            level = "red"
        secret = str(cfg.get("webhook_secret") or "")
        try:
            if uploaded_image_key:
                await asyncio.to_thread(
                    _post_feishu_sync,
                    url,
                    f"智能门锁 · {safe_title}",
                    feishu_lines,
                    secret=secret,
                    level=level,
                    image_key=uploaded_image_key,
                )
            else:
                await asyncio.to_thread(
                    _post_feishu_sync,
                    url,
                    f"智能门锁 · {safe_title}",
                    feishu_lines,
                    secret=secret,
                    level=level,
                )
            self._lock_last_notified[cooldown_key] = now
            self._last_push_at = _now_iso()
            self._last_push_error = None
            _publish("notification.created", f"lock:{cat}", "info")
            return _ret(
                sent=True,
                feishu_sent=True,
                reason=None,
                mode=mode_used,
                image_key=uploaded_image_key,
                lines_out=feishu_lines,
            )
        except Exception as exc:
            self._last_push_error = "门锁消息推送未成功"
            logger.warning("Feishu lock push failed: %s", type(exc).__name__)
            _publish("notification.created", f"lock:{cat}", "error")
            return _ret(
                sent=mc_recorded,
                feishu_sent=False,
                reason="push_error",
                detail=type(exc).__name__,
                mode=mode_used,
                image_key=uploaded_image_key,
                lines_out=feishu_lines,
            )

    async def on_lock_event(
        self,
        event: Any,
        *,
        smart_lock_service: Any = None,
        now_utc: datetime | None = None,
        now_local: datetime | None = None,
        now_mono: float | None = None,
    ) -> dict[str, Any]:
        """EventBus subscriber for real-time smart lock notifications (blocks backfill & stale >120s)."""
        payload = dict(getattr(event, "payload", None) or {})
        device_id = str(getattr(event, "device_id", "") or payload.get("device_id") or "").strip()
        etype = str(getattr(event, "event_type", "") or "").strip()
        source = str(getattr(event, "source", "") or "event_bus").strip()

        if not (device_id == "lock" or device_id.startswith("lock:") or etype.startswith("lock.")):
            return {"sent": False, "suppressed_reason": "not_lock_event"}

        # Guard 1: Backfill NEVER triggers real-time notifications
        if payload.get("is_backfill") is True or source.lower() == "backfill":
            return {"sent": False, "suppressed_reason": "backfill"}

        # Guard 2: Stale events (> 120s) NEVER trigger real-time notifications
        raw_ts = (
            payload.get("occurred_at")
            or payload.get("event_created_at")
            or getattr(event, "occurred_at", None)
            or getattr(event, "timestamp", None)
        )
        occurred_dt = self._parse_iso_utc(raw_ts)
        ref_utc = now_utc or datetime.now(timezone.utc)
        if occurred_dt is None or (ref_utc - occurred_dt).total_seconds() > LOCK_MAX_EVENT_AGE_SECONDS:
            return {"sent": False, "suppressed_reason": "stale_event"}

        cfg = self._load_raw_config()
        ntype = str(payload.get("normalized_type") or "").strip().lower()
        vendor_name = str(payload.get("vendor_event_name") or "").strip().upper()
        direction = str(payload.get("direction") or "").strip().lower()
        auth_method = str(payload.get("auth_method") or payload.get("method") or "").strip().upper()
        dev_name = sanitize_feishu_lock_text(payload.get("device_name") or "智能门锁") or "智能门锁"
        actor = sanitize_feishu_lock_text(
            payload.get("actor_name") or payload.get("user_display_name") or payload.get("member_name") or ""
        )

        # Classify into the 10 canonical categories (+ backwards-compatible unlocked_inside)
        if etype in ("lock.remote_unlock", "remote_unlock") or direction == "remote" or auth_method == "REMOTE":
            category = "remote_unlock"
        elif etype in ("lock.unlocked", "unlocked_outside", "unlocked_inside", "member_home") or ntype == "lock_unlocked":
            if etype == "unlocked_inside" or direction == "inside":
                category = "unlocked_inside"
            elif etype == "member_home":
                category = "member_home"
            elif actor:
                if self._is_category_enabled(cfg, "member_home"):
                    category = "member_home"
                elif self._is_category_enabled(cfg, "unlocked_outside"):
                    category = "unlocked_outside"
                else:
                    category = "member_home"
            else:
                category = "unlocked_outside"
        elif etype in ("lock.doorbell_ring", "doorbell_ring") or ntype == "doorbell_ring":
            category = "doorbell_ring"
        elif etype in ("lock.wandering", "human_wandering") or ntype == "human_wandering":
            category = "human_wandering"
        elif etype in ("lock.door_open_too_long", "door_open_too_long") or ntype in ("door_open_too_long", "door_ajar"):
            category = "door_open_too_long"
        elif etype in ("lock.battery_low", "low_battery") or ntype == "alarm_low_battery":
            category = "low_battery"
        elif etype in ("lock.offline", "offline", "device_offline") or ntype == "device_offline":
            category = "offline"
        elif etype in ("lock.auth_failed", "auth_failed") or any(
            kw in ntype or kw in vendor_name.lower()
            for kw in ("try_and_error", "wrong_password", "auth_failed", "failed_attempt", "freeze")
        ):
            category = "auth_failed"
        elif etype in ("lock.tamper_alarm", "tamper_alarm", "lock.alarm", "alarm") or ntype.startswith("alarm_"):
            category = "tamper_alarm"
        else:
            return {"sent": False, "suppressed_reason": "non_notifiable_event"}

        local_dt = self._local_now(now_local)
        ts_label = local_dt.strftime("%H:%M:%S")
        event_id = str(
            payload.get("event_id")
            or getattr(event, "event_id", "")
            or payload.get("dedup_key")
            or payload.get("vendor_event_id")
            or ""
        ).strip() or None
        media_id = str(payload.get("media_id") or "").strip() or None

        title_map = {
            "doorbell_ring": "门口有人按门铃",
            "member_home": "家庭成员回家通知",
            "unlocked_outside": "门外开锁通知",
            "unlocked_inside": "门内开锁通知",
            "remote_unlock": "远程开锁通知",
            "human_wandering": "门口异常徘徊告警",
            "auth_failed": "多次验证失败告警",
            "tamper_alarm": "门锁防撬/安全异常告警",
            "low_battery": "门锁电量偏低提醒",
            "door_open_too_long": "入户门未关闭提醒",
            "offline": "门锁离线提醒",
        }
        sev_map = {
            "doorbell_ring": "info",
            "member_home": "info",
            "unlocked_outside": "info",
            "unlocked_inside": "info",
            "remote_unlock": "warning",
            "human_wandering": "warning",
            "auth_failed": "error",
            "tamper_alarm": "error",
            "low_battery": "warning",
            "door_open_too_long": "warning",
            "offline": "warning",
        }
        title = title_map[category]
        actor_part = f"（成员：{actor}）" if actor and category in ("member_home", "unlocked_outside", "unlocked_inside", "remote_unlock") else ""
        batt_part = f"（当前电量 {payload.get('battery_pct')}%）" if category == "low_battery" and payload.get("battery_pct") is not None else ""
        message = f"{dev_name}于 {ts_label} 发生「{title}」{actor_part}{batt_part}。"

        # Respect category toggle before even creating noisy Message Center entries for disabled categories
        if not self._is_category_enabled(cfg, category):
            return {"sent": False, "message_center_recorded": False, "feishu_sent": False, "suppressed_reason": "category_disabled"}

        return await self.dispatch_lock_notification(
            title=title,
            message=message,
            category=category,
            severity=sev_map[category],
            device_id=device_id or "lock",
            event_id=event_id,
            media_id=media_id,
            smart_lock_service=smart_lock_service,
            channels=["message_center", "feishu"],
            include_preview_link=(category in ("doorbell_ring", "human_wandering", "tamper_alarm", "auth_failed")),
            bypass_category_toggle=False,
            now_local=local_dt,
            now_mono=now_mono,
        )
    async def _safe_call(self, coro: Any, timeout: float = 4.0) -> dict[str, Any] | None:
        try:
            result = await asyncio.wait_for(coro, timeout=timeout)
            return result if isinstance(result, dict) else None
        except Exception:
            return None

    OVERVIEW_CACHE_TTL = 3.0

    async def _gather_device_states(
        self,
        main_module: Any,
        *,
        include_extra: bool = False,
        force_wh: bool = False,
    ) -> dict[str, Any]:
        wh_svc = getattr(main_module, "water_heater", None)
        if wh_svc is not None:
            try:
                wh_coro = wh_svc.status(force_refresh=True) if force_wh else wh_svc.status()
            except TypeError:
                wh_coro = wh_svc.status()
        else:
            wh_coro = None
        hood_coro = main_module.range_hood.status() if hasattr(main_module, "range_hood") else None
        oven_coro = main_module.steam_oven.status() if hasattr(main_module, "steam_oven") else None
        dreame_coro = main_module.dreame.status() if (include_extra and hasattr(main_module, "dreame")) else None
        ezviz_coro = main_module.ezviz.status() if (include_extra and hasattr(main_module, "ezviz")) else None

        async def _opt(coro):
            return await self._safe_call(coro) if coro is not None else None

        tv, aupu, plug, opple, purifier, wh, hood, oven, dreame, ezviz = await asyncio.gather(
            self._safe_call(main_module.sony_tv.status()),
            self._safe_call(main_module.aupu.status()),
            self._safe_call(main_module.plug.status()),
            self._safe_call(main_module.opple_light.status()),
            self._safe_call(main_module.purifier.status()),
            _opt(wh_coro),
            _opt(hood_coro),
            _opt(oven_coro),
            _opt(dreame_coro),
            _opt(ezviz_coro),
        )
        return {
            "tv": tv,
            "aupu": aupu,
            "plug": plug,
            "opple": opple,
            "purifier": purifier,
            "water-heater": wh,
            "hood": hood,
            "oven": oven,
            "dreame": dreame,
            "ezviz": ezviz,
        }

    def _evaluate_ac_states(
        self,
        ac_devices: list[dict[str, Any]],
        cfg: dict[str, Any],
        now: float,
    ) -> tuple[int, list[dict[str, str]], list[dict[str, Any]]]:
        ac_online = 0
        active: list[dict[str, str]] = []
        alerts: list[dict[str, Any]] = []
        ac_max_seconds = float(cfg["ac_max_hours"]) * 3600.0
        for ac in ac_devices:
            dev_id = str(ac.get("id") or "")
            room = str(ac.get("room") or "空调")
            if bool(ac.get("online", True)):
                ac_online += 1
                self._ac_offline_strikes[dev_id] = 0
                if bool(ac.get("power")):
                    started = self._ac_on_since.setdefault(dev_id, now)
                    temp = ac.get("target_temperature")
                    mode = ac.get("mode") or ""
                    active.append({
                        "device": f"{room}空调",
                        "state": f"{mode} {temp}℃" if temp is not None else "运行中",
                    })
                    if (now - started) >= ac_max_seconds:
                        alerts.append({
                            "id": f"ac_long_on:{dev_id}",
                            "severity": "warning",
                            "device": f"{room}空调",
                            "title": f"{room}空调已连续开机 {(now - started) / 3600.0:.1f} 小时",
                            "detail": f"超过设定阈值 {cfg['ac_max_hours']:g} 小时，请确认是否忘记关闭。",
                        })
                else:
                    self._ac_on_since.pop(dev_id, None)
            else:
                self._ac_on_since.pop(dev_id, None)
                strikes = self._ac_offline_strikes.get(dev_id, 0) + 1
                self._ac_offline_strikes[dev_id] = strikes
                if cfg.get("notify_offline") and strikes >= 2:
                    alerts.append({
                        "id": f"ac_offline:{dev_id}",
                        "severity": "error",
                        "device": f"{room}空调",
                        "title": f"{room}空调离线",
                        "detail": "连续多次状态检测未响应，请检查供电或 Wi-Fi 连接。",
                    })
        return ac_online, active, alerts

    def _evaluate_appliance_states(
        self,
        main_module: Any,
        states: dict[str, Any],
        cfg: dict[str, Any],
        now: float,
    ) -> tuple[list[dict[str, str]], list[dict[str, Any]], list[dict[str, Any]]]:
        active: list[dict[str, str]] = []
        alerts: list[dict[str, Any]] = []
        tv, aupu, plug = states["tv"], states["aupu"], states["plug"]
        opple, purifier, wh = states["opple"], states["purifier"], states["water-heater"]
        hood, oven = states["hood"], states["oven"]

        if tv and tv.get("online") and tv.get("power"):
            active.append({"device": "客厅电视", "state": "开机"})

        if aupu and aupu.get("configured") and aupu.get("online") and aupu.get("mode"):
            started = self._aupu_active_since or now
            self._aupu_active_since = started
            active.append({"device": "奥普浴霸", "state": f"模式 {aupu.get('mode')} 运行中"})
            elapsed_min = (now - started) / 60.0
            if elapsed_min >= int(cfg["aupu_max_minutes"]):
                alerts.append({
                    "id": "aupu_long_on",
                    "severity": "warning",
                    "device": "奥普浴霸",
                    "title": f"奥普浴霸已连续运行 {int(elapsed_min)} 分钟",
                    "detail": f"超过设定阈值 {cfg['aupu_max_minutes']} 分钟，请确认是否忘记待机。",
                })
        else:
            self._aupu_active_since = None

        if opple and opple.get("online") and opple.get("power"):
            active.append({"device": "欧普照明", "state": "开启"})
        if wh and wh.get("online") and (wh.get("preheat") or wh.get("burning")):
            active.append({"device": "燃气热水器", "state": "零冷水预热" if wh.get("preheat") else "燃烧加热"})
        if hood and hood.get("online") and (hood.get("power") or hood.get("light")):
            active.append({"device": "史密斯油烟机", "state": str(hood.get("wind_label") or "运行中")})
        if oven and oven.get("online"):
            if oven.get("device_status") == 1:
                active.append({"device": "史密斯蒸烤箱", "state": f"{oven.get('work_model_name') or '烹饪中'} {oven.get('temperature') or ''}℃"})
            if oven.get("descaling_needed"):
                alerts.append({
                    "id": "oven_descaling",
                    "severity": "warning",
                    "device": "史密斯蒸烤箱",
                    "title": "史密斯蒸烤箱提示需要除垢",
                    "detail": "请按提示添加除垢剂并执行除垢程序，保持蒸汽效率。",
                })
        if plug and plug.get("configured") and plug.get("online") and plug.get("on"):
            active.append({"device": "米家插座", "state": "通电"})

        safety = getattr(main_module.purifier, "safety", None)
        if safety is not None:
            alerts.extend(safety.alerts())

        purifier_filters: list[dict[str, Any]] = []
        if purifier and purifier.get("configured"):
            min_pct = int(cfg["purifier_filter_min_pct"])
            for metric in purifier.get("metrics") or []:
                key = str(metric.get("key") or "")
                val = metric.get("value")
                if ("filter" in key or "ro" in key) and isinstance(val, (int, float)):
                    label = str(metric.get("label") or key)
                    purifier_filters.append({"key": key, "label": label, "value": val, "unit": metric.get("unit", "%")})
                    if val <= min_pct:
                        alerts.append({
                            "id": f"purifier_filter:{key}",
                            "severity": "warning",
                            "device": "史密斯净水机",
                            "title": f"净水机{label}仅剩 {val:g}%",
                            "detail": f"低于提醒阈值 {min_pct}%，建议准备更换滤芯。",
                        })
        return active, alerts, purifier_filters

    @staticmethod
    def _build_device_summaries(
        ac_devices: list[dict[str, Any]],
        ac_online: int,
        states: dict[str, Any],
    ) -> list[dict[str, Any]]:
        tv, aupu, plug = states["tv"], states["aupu"], states["plug"]
        opple, purifier, wh = states["opple"], states["purifier"], states["water-heater"]
        hood, oven = states["hood"], states["oven"]
        return [
            {"name": "格力空调", "online": ac_online > 0, "detail": f"{ac_online}/{len(ac_devices)} 在线"},
            {"name": "客厅电视", "online": bool(tv and tv.get("online")), "detail": "开机" if (tv and tv.get("power")) else ("待机" if (tv and tv.get("online")) else "离线")},
            {"name": "奥普浴霸", "online": bool(aupu and aupu.get("online")), "detail": "运行中" if (aupu and aupu.get("mode")) else ("待机" if (aupu and aupu.get("online")) else "未连接")},
            {"name": "欧普照明", "online": bool(opple and opple.get("online")), "detail": "开启" if (opple and opple.get("power")) else ("关闭" if (opple and opple.get("online")) else "离线")},
            {"name": "米家插座", "online": bool(plug and plug.get("online")), "detail": "通电" if (plug and plug.get("on")) else ("断电" if (plug and plug.get("online")) else "离线")},
            {"name": "史密斯净水机", "online": bool(purifier and purifier.get("online")), "detail": "在线" if (purifier and purifier.get("online")) else (purifier.get("state") if purifier else "未知")},
            {"name": "燃气热水器", "online": bool(wh and wh.get("online")), "detail": "零冷水" if (wh and wh.get("preheat")) else ("在线" if (wh and wh.get("online")) else "未连接")},
            {"name": "史密斯油烟机", "online": bool(hood and hood.get("online")), "detail": str(hood.get("wind_label") or "待机") if (hood and hood.get("online")) else "离线"},
            {"name": "史密斯蒸烤箱", "online": bool(oven and oven.get("online")), "detail": str(oven.get("status_label") or "待机") if (oven and oven.get("online")) else "离线"},
        ]


    _AC_MODE_CN = {
        "auto": "自动",
        "cool": "制冷",
        "dry": "除湿",
        "fan": "送风",
        "heat": "制热",
    }

    @staticmethod
    def _join_parts(*parts: Any, limit: int = 3) -> str:
        clean = [str(p).strip() for p in parts if p is not None and str(p).strip()]
        return " · ".join(clean[:limit])

    @staticmethod
    def _device_item(
        *,
        item_id: str,
        kind: str,
        icon: str,
        name: str,
        room: str,
        view: str,
        connection_state: str,
        run_state: str,
        status_label: str,
        detail: str,
        target_id: str | None = None,
        abnormal: bool = False,
        passive: bool = False,
    ) -> dict[str, Any]:
        if run_state == "fault":
            sort_rank = 0
        elif connection_state == "offline":
            sort_rank = 10
        elif abnormal and connection_state == "unknown":
            sort_rank = 20
        elif abnormal:
            sort_rank = 25
        elif connection_state == "online" and run_state == "active":
            sort_rank = 30
        elif connection_state == "online":
            sort_rank = 40
        else:
            sort_rank = 50 if passive else 22
        return {
            "id": item_id,
            "kind": kind,
            "icon": icon,
            "name": name,
            "room": room,
            "view": view,
            "target_id": target_id,
            "online": connection_state == "online",
            "connection_state": connection_state,
            "run_state": run_state,
            "abnormal": bool(abnormal),
            "status_label": status_label,
            "detail": detail,
            "sort_rank": sort_rank,
        }

    @classmethod
    def _item_from_ac(cls, ac: dict[str, Any], alert_ids: set[str]) -> dict[str, Any]:
        dev_id = str(ac.get("id") or "")
        room = str(ac.get("room") or "空调")
        name = f"{room}空调" if not room.endswith("空调") else room
        has_long_on = f"ac_long_on:{dev_id}" in alert_ids
        has_off_alert = f"ac_offline:{dev_id}" in alert_ids
        if not bool(ac.get("online", True)):
            return cls._device_item(
                item_id=f"ac:{dev_id}",
                kind="ac",
                icon="ac",
                name=name,
                room=room,
                view="control",
                target_id=dev_id,
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail=str(ac.get("error") or "设备未响应，请检查供电或 Wi-Fi"),
                abnormal=True,
            )
        raw_room = ac.get("current_temperature")
        if raw_room is None:
            raw_room = ac.get("ambient_temperature")
        room_txt = f"室温 {raw_room}℃" if raw_room is not None else ""
        if ac.get("defrost") is True:
            return cls._device_item(
                item_id=f"ac:{dev_id}",
                kind="ac",
                icon="ac",
                name=name,
                room=room,
                view="control",
                target_id=dev_id,
                connection_state="online",
                run_state="active",
                status_label="化霜中",
                detail=cls._join_parts("化霜中", room_txt),
                abnormal=has_long_on,
            )
        if ac.get("auto_clean") is True:
            return cls._device_item(
                item_id=f"ac:{dev_id}",
                kind="ac",
                icon="ac",
                name=name,
                room=room,
                view="control",
                target_id=dev_id,
                connection_state="online",
                run_state="active",
                status_label="自清洁",
                detail=cls._join_parts("自动清洁中", room_txt),
                abnormal=has_long_on,
            )
        if ac.get("steady_heat") is True:
            return cls._device_item(
                item_id=f"ac:{dev_id}",
                kind="ac",
                icon="ac",
                name=name,
                room=room,
                view="control",
                target_id=dev_id,
                connection_state="online",
                run_state="active",
                status_label="保温中",
                detail=cls._join_parts("8℃保温", room_txt),
                abnormal=has_long_on,
            )
        if bool(ac.get("power")):
            mode_key = str(ac.get("mode") or "").lower()
            mode_cn = cls._AC_MODE_CN.get(mode_key, mode_key or "运行")
            tgt = ac.get("target_temperature")
            if isinstance(tgt, (int, float)):
                tgt_txt = f"{tgt:g}℃"
            elif tgt is not None:
                tgt_txt = f"{tgt}℃"
            else:
                tgt_txt = ""
            primary = f"{mode_cn} {tgt_txt}".strip()
            label = f"{mode_cn}中" if mode_cn in ("制冷", "制热", "除湿", "送风") else "运行中"
            return cls._device_item(
                item_id=f"ac:{dev_id}",
                kind="ac",
                icon="ac",
                name=name,
                room=room,
                view="control",
                target_id=dev_id,
                connection_state="online",
                run_state="active",
                status_label="久开提醒" if has_long_on else label,
                detail=cls._join_parts(primary, room_txt),
                abnormal=has_long_on or has_off_alert,
            )
        return cls._device_item(
            item_id=f"ac:{dev_id}",
            kind="ac",
            icon="ac",
            name=name,
            room=room,
            view="control",
            target_id=dev_id,
            connection_state="online",
            run_state="off",
            status_label="已关闭",
            detail=cls._join_parts("已关闭", room_txt),
            abnormal=has_off_alert,
        )

    @classmethod
    def _item_from_tv(cls, tv: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(tv, dict):
            return cls._device_item(
                item_id="tv",
                kind="tv",
                icon="tv",
                name="客厅电视",
                room="客厅",
                view="tv",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到电视状态",
                abnormal=True,
            )
        if tv.get("configured") is False:
            return cls._device_item(
                item_id="tv",
                kind="tv",
                icon="tv",
                name="客厅电视",
                room="客厅",
                view="tv",
                connection_state="unknown",
                run_state="unknown",
                status_label="待配置",
                detail="尚未配置索尼电视连接",
                passive=True,
            )
        if not tv.get("online"):
            return cls._device_item(
                item_id="tv",
                kind="tv",
                icon="tv",
                name="客厅电视",
                room="客厅",
                view="tv",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="局域网未响应",
                abnormal=True,
            )
        if tv.get("power"):
            inp = tv.get("input_title")
            vol = tv.get("volume")
            vol_txt = "静音" if tv.get("mute") else (f"音量 {vol}" if vol is not None else "")
            return cls._device_item(
                item_id="tv",
                kind="tv",
                icon="tv",
                name="客厅电视",
                room="客厅",
                view="tv",
                connection_state="online",
                run_state="active",
                status_label="已开机",
                detail=cls._join_parts("开机", inp, vol_txt),
            )
        return cls._device_item(
            item_id="tv",
            kind="tv",
            icon="tv",
            name="客厅电视",
            room="客厅",
            view="tv",
            connection_state="online",
            run_state="standby",
            status_label="待机",
            detail="网络待机中",
        )

    @classmethod
    def _item_from_aupu(cls, aupu: dict[str, Any] | None, alert_ids: set[str]) -> dict[str, Any]:
        long_on = "aupu_long_on" in alert_ids
        if not isinstance(aupu, dict):
            return cls._device_item(
                item_id="aupu",
                kind="aupu",
                icon="bath",
                name="奥普浴霸",
                room="卫生间",
                view="aupu",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到浴霸状态",
                abnormal=True,
            )
        if aupu.get("configured") is False:
            return cls._device_item(
                item_id="aupu",
                kind="aupu",
                icon="bath",
                name="奥普浴霸",
                room="卫生间",
                view="aupu",
                connection_state="unknown",
                run_state="unknown",
                status_label="待连接",
                detail="等待连接米家凭据",
                passive=True,
            )
        if not aupu.get("online"):
            return cls._device_item(
                item_id="aupu",
                kind="aupu",
                icon="bath",
                name="奥普浴霸",
                room="卫生间",
                view="aupu",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="浴霸未响应",
                abnormal=True,
            )
        mode_num = aupu.get("mode")
        mode_on = mode_num not in (None, 0)
        light_on = bool(aupu.get("light"))
        if mode_on:
            mode_name = str(aupu.get("mode_name") or f"模式 {mode_num}")
            return cls._device_item(
                item_id="aupu",
                kind="aupu",
                icon="bath",
                name="奥普浴霸",
                room="卫生间",
                view="aupu",
                connection_state="online",
                run_state="active",
                status_label="久开提醒" if long_on else "运行中",
                detail=cls._join_parts(mode_name, "照明开启" if light_on else ""),
                abnormal=long_on,
            )
        if light_on:
            return cls._device_item(
                item_id="aupu",
                kind="aupu",
                icon="bath",
                name="奥普浴霸",
                room="卫生间",
                view="aupu",
                connection_state="online",
                run_state="active",
                status_label="照明中",
                detail="浴霸照明已开启",
            )
        return cls._device_item(
            item_id="aupu",
            kind="aupu",
            icon="bath",
            name="奥普浴霸",
            room="卫生间",
            view="aupu",
            connection_state="online",
            run_state="standby",
            status_label="待机",
            detail="待机中",
        )

    @classmethod
    def _item_from_opple(cls, opple: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(opple, dict):
            return cls._device_item(
                item_id="opple",
                kind="opple",
                icon="light",
                name="欧普照明",
                room="客厅",
                view="opple",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到灯具状态",
                abnormal=True,
            )
        if not opple.get("online"):
            return cls._device_item(
                item_id="opple",
                kind="opple",
                icon="light",
                name="欧普照明",
                room="客厅",
                view="opple",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="局域网未响应",
                abnormal=True,
            )
        if opple.get("power"):
            br = opple.get("brightness")
            ct = opple.get("color_temperature")
            br_txt = f"亮度 {br}%" if br is not None else ""
            ct_txt = f"{ct}K" if ct is not None else ""
            return cls._device_item(
                item_id="opple",
                kind="opple",
                icon="light",
                name="欧普照明",
                room="客厅",
                view="opple",
                connection_state="online",
                run_state="active",
                status_label="已开启",
                detail=cls._join_parts("照明开启", br_txt, ct_txt),
            )
        return cls._device_item(
            item_id="opple",
            kind="opple",
            icon="light",
            name="欧普照明",
            room="客厅",
            view="opple",
            connection_state="online",
            run_state="off",
            status_label="已关闭",
            detail="已关闭",
        )

    @classmethod
    def _item_from_plug(cls, plug: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(plug, dict):
            return cls._device_item(
                item_id="plug",
                kind="plug",
                icon="plug",
                name="米家插座",
                room="客厅",
                view="plug",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到插座状态",
                abnormal=True,
            )
        if plug.get("configured") is False:
            return cls._device_item(
                item_id="plug",
                kind="plug",
                icon="plug",
                name="米家插座",
                room="客厅",
                view="plug",
                connection_state="unknown",
                run_state="unknown",
                status_label="待连接",
                detail="等待连接米家凭据",
                passive=True,
            )
        if not plug.get("online"):
            return cls._device_item(
                item_id="plug",
                kind="plug",
                icon="plug",
                name="米家插座",
                room="客厅",
                view="plug",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="插座未响应",
                abnormal=True,
            )
        fault = plug.get("fault")
        if fault not in (None, 0):
            fault_name = str(plug.get("fault_name") or f"故障 {fault}")
            return cls._device_item(
                item_id="plug",
                kind="plug",
                icon="plug",
                name="米家插座",
                room="客厅",
                view="plug",
                connection_state="online",
                run_state="fault",
                status_label="故障",
                detail=f"异常：{fault_name}",
                abnormal=True,
            )
        if plug.get("on"):
            watts = plug.get("electric_power")
            kwh = plug.get("energy_kwh")
            if isinstance(watts, (int, float)):
                w_txt = f"{watts:g}W"
            elif watts is not None:
                w_txt = f"{watts}W"
            else:
                w_txt = ""
            k_txt = f"{kwh:g}kWh" if isinstance(kwh, (int, float)) else ""
            return cls._device_item(
                item_id="plug",
                kind="plug",
                icon="plug",
                name="米家插座",
                room="客厅",
                view="plug",
                connection_state="online",
                run_state="active",
                status_label="通电中",
                detail=cls._join_parts("通电", w_txt, k_txt),
            )
        return cls._device_item(
            item_id="plug",
            kind="plug",
            icon="plug",
            name="米家插座",
            room="客厅",
            view="plug",
            connection_state="online",
            run_state="off",
            status_label="已断电",
            detail="已断电",
        )

    @classmethod
    def _item_from_purifier(cls, purifier: dict[str, Any] | None, alert_ids: set[str]) -> dict[str, Any]:
        filter_warn = any(aid.startswith("purifier_filter:") for aid in alert_ids)
        if not isinstance(purifier, dict):
            return cls._device_item(
                item_id="purifier",
                kind="purifier",
                icon="purifier",
                name="史密斯净水机",
                room="厨房",
                view="purifier",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到净水机状态",
                abnormal=True,
            )
        state = str(purifier.get("state") or "")
        if purifier.get("configured") is False or state == "unconfigured":
            return cls._device_item(
                item_id="purifier",
                kind="purifier",
                icon="purifier",
                name="史密斯净水机",
                room="厨房",
                view="purifier",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="请先完成 AI-LiNK 家庭授权",
                passive=True,
            )
        if state == "auth_expired":
            return cls._device_item(
                item_id="purifier",
                kind="purifier",
                icon="purifier",
                name="史密斯净水机",
                room="厨房",
                view="purifier",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="AI-LiNK 授权已过期，请重新登录",
                abnormal=True,
            )
        if purifier.get("stale") or state in ("unavailable", "unknown", "family_required", "not_found", "ambiguous"):
            msg_map = {
                "unavailable": "云端暂不可用，数据待更新",
                "family_required": "家庭授权不完整",
                "not_found": "家庭中未匹配到净水机",
                "ambiguous": "匹配到多台净水机",
            }
            return cls._device_item(
                item_id="purifier",
                kind="purifier",
                icon="purifier",
                name="史密斯净水机",
                room="厨房",
                view="purifier",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail=msg_map.get(state, "数据待更新"),
                abnormal=True,
            )
        if purifier.get("online") is not True:
            return cls._device_item(
                item_id="purifier",
                kind="purifier",
                icon="purifier",
                name="史密斯净水机",
                room="厨房",
                view="purifier",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="净水机云端离线",
                abnormal=True,
            )
        metrics = purifier.get("metrics") or []
        metric_map = {str(m.get("key") or ""): m.get("value") for m in metrics if isinstance(m, dict)}
        hot_t = metric_map.get("hot_water_temperature")
        tds = metric_map.get("clean_tds")
        ctl = purifier.get("control") if isinstance(purifier.get("control"), dict) else {}
        heating = ctl.get("heating")
        keep_warm = ctl.get("keep_warm") if isinstance(ctl.get("keep_warm"), dict) else {}
        setpoint = keep_warm.get("value")
        if isinstance(hot_t, (int, float)):
            temp_txt = f"水温 {hot_t:g}℃"
        elif setpoint is not None:
            temp_txt = f"保温 {setpoint}℃"
        else:
            temp_txt = ""
        tds_txt = f"TDS {tds:g}" if isinstance(tds, (int, float)) else ""
        heat_txt = "允许加热" if heating is True else ("加热关闭" if heating is False else "在线")
        run_state = "active" if heating is True else "standby"
        label = "滤芯提醒" if filter_warn else ("允许加热" if heating is True else "在线")
        return cls._device_item(
            item_id="purifier",
            kind="purifier",
            icon="purifier",
            name="史密斯净水机",
            room="厨房",
            view="purifier",
            connection_state="online",
            run_state=run_state,
            status_label=label,
            detail=cls._join_parts(heat_txt, temp_txt, tds_txt),
            abnormal=filter_warn,
        )

    @classmethod
    def _item_from_water_heater(cls, wh: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(wh, dict):
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到热水器状态",
                abnormal=True,
            )
        if wh.get("auth_expired"):
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="华为智慧生活授权已过期",
                abnormal=True,
            )
        is_online = bool(wh.get("online") or wh.get("reachable"))
        if not is_online:
            if wh.get("cloud_authorized") is False:
                return cls._device_item(
                    item_id="water-heater",
                    kind="water-heater",
                    icon="heater",
                    name="燃气热水器",
                    room="厨卫",
                    view="water-heater",
                    connection_state="unknown",
                    run_state="unknown",
                    status_label="待授权",
                    detail="等待华为智慧生活账号授权",
                    passive=True,
                )
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail=str(wh.get("status_text") or "热水器离线"),
                abnormal=True,
            )
        fault_code = wh.get("fault_code")
        if fault_code or wh.get("gas_safe") is False or wh.get("machine_safe") is False:
            reason = f"故障码 {fault_code}" if fault_code else "安全检测异常"
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="online",
                run_state="fault",
                status_label="故障",
                detail=reason,
                abnormal=True,
            )
        cur_t = wh.get("current_temperature")
        tgt_t = wh.get("target_temperature")
        cur_txt = f"水温 {cur_t:g}℃" if isinstance(cur_t, (int, float)) else ""
        tgt_txt = f"设定 {tgt_t:g}℃" if isinstance(tgt_t, (int, float)) else ""
        if wh.get("burning"):
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="online",
                run_state="active",
                status_label="加热中",
                detail=cls._join_parts("燃烧加热", cur_txt or tgt_txt),
            )
        if wh.get("preheat") or wh.get("looping"):
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="online",
                run_state="active",
                status_label="零冷水",
                detail=cls._join_parts("零冷水开启", tgt_txt or cur_txt),
            )
        if wh.get("power") is False:
            return cls._device_item(
                item_id="water-heater",
                kind="water-heater",
                icon="heater",
                name="燃气热水器",
                room="厨卫",
                view="water-heater",
                connection_state="online",
                run_state="off",
                status_label="已关闭",
                detail="已关机",
            )
        return cls._device_item(
            item_id="water-heater",
            kind="water-heater",
            icon="heater",
            name="燃气热水器",
            room="厨卫",
            view="water-heater",
            connection_state="online",
            run_state="standby",
            status_label="待机",
            detail=cls._join_parts("待机", tgt_txt or cur_txt),
        )

    @classmethod
    def _item_from_hood(cls, hood: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(hood, dict):
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到油烟机状态",
                abnormal=True,
            )
        state = str(hood.get("state") or "")
        if hood.get("configured") is False or state == "unconfigured":
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="需完成 AI-LiNK 家庭授权",
                passive=True,
            )
        if state == "auth_expired":
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="AI-LiNK 授权已过期",
                abnormal=True,
            )
        if not hood.get("online"):
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="油烟机离线",
                abnormal=True,
            )
        faults = hood.get("faults") or []
        if isinstance(faults, list) and faults:
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="online",
                run_state="fault",
                status_label="故障",
                detail=f"异常：{faults[0]}",
                abnormal=True,
            )
        if hood.get("power"):
            spd = hood.get("wind_speed")
            if isinstance(spd, (int, float)) and spd > 0:
                lbl = f"{spd:g}档"
            else:
                lbl = str(hood.get("wind_label") or "")
            if lbl == "关闭":
                lbl = ""
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="online",
                run_state="active",
                status_label="排烟中",
                detail=cls._join_parts("排烟中", lbl, "照明" if hood.get("light") else ""),
            )
        if hood.get("light"):
            return cls._device_item(
                item_id="hood",
                kind="hood",
                icon="hood",
                name="史密斯油烟机",
                room="厨房",
                view="hood",
                connection_state="online",
                run_state="active",
                status_label="照明中",
                detail="油烟机照明已开启",
            )
        return cls._device_item(
            item_id="hood",
            kind="hood",
            icon="hood",
            name="史密斯油烟机",
            room="厨房",
            view="hood",
            connection_state="online",
            run_state="off",
            status_label="已关闭",
            detail="已关闭",
        )

    @classmethod
    def _item_from_oven(cls, oven: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(oven, dict):
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="unknown",
                run_state="unknown",
                status_label="状态未知",
                detail="暂未获取到蒸烤箱状态",
                abnormal=True,
            )
        state = str(oven.get("state") or "")
        if oven.get("configured") is False or state == "unconfigured":
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="需完成 AI-LiNK 家庭授权",
                passive=True,
            )
        if state == "auth_expired":
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="AI-LiNK 授权已过期",
                abnormal=True,
            )
        if not oven.get("online"):
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail="蒸烤箱离线",
                abnormal=True,
            )
        faults = oven.get("faults") or []
        if oven.get("hot_warning") or (isinstance(faults, list) and faults):
            msg = "高温提醒" if oven.get("hot_warning") else f"故障：{faults[0]}"
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="online",
                run_state="fault",
                status_label="高温提醒" if oven.get("hot_warning") else "故障",
                detail=msg,
                abnormal=True,
            )
        if oven.get("device_status") == 1:
            mode = str(oven.get("work_model_name") or "烹饪中")
            temp = oven.get("temperature")
            rem = oven.get("remaining_minutes")
            t_txt = f"{temp}℃" if temp else ""
            r_txt = f"剩 {rem}分" if rem else ""
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="online",
                run_state="active",
                status_label="烹饪中",
                detail=cls._join_parts(mode, t_txt, r_txt),
            )
        descale = bool(oven.get("descaling_needed"))
        door_open = bool(oven.get("door_open"))
        if descale:
            return cls._device_item(
                item_id="oven",
                kind="oven",
                icon="oven",
                name="史密斯蒸烤箱",
                room="厨房",
                view="oven",
                connection_state="online",
                run_state="standby",
                status_label="需除垢",
                detail="待机 · 建议执行除垢程序",
                abnormal=True,
            )
        return cls._device_item(
            item_id="oven",
            kind="oven",
            icon="oven",
            name="史密斯蒸烤箱",
            room="厨房",
            view="oven",
            connection_state="online",
            run_state="standby",
            status_label="炉门开启" if door_open else "待机",
            detail="炉门已打开" if door_open else str(oven.get("status_label") or "待机"),
        )

    @classmethod
    def _item_from_dreame(cls, dreame: dict[str, Any]) -> dict[str, Any]:
        name = str(dreame.get("device_name") or "追觅扫地机")
        if dreame.get("configured") is False:
            return cls._device_item(
                item_id="dreame",
                kind="dreame",
                icon="vacuum",
                name=name,
                room="全屋",
                view="dreame",
                connection_state="unknown",
                run_state="unknown",
                status_label="待授权",
                detail="尚未连接 Dreamehome 账号",
                passive=True,
            )
        if not dreame.get("online"):
            return cls._device_item(
                item_id="dreame",
                kind="dreame",
                icon="vacuum",
                name=name,
                room="全屋",
                view="dreame",
                connection_state="offline",
                run_state="unknown",
                status_label="离线",
                detail=str(dreame.get("error") or "扫地机离线"),
                abnormal=True,
            )
        bat = dreame.get("battery")
        bat_txt = f"电量 {bat}%" if isinstance(bat, (int, float)) else ""
        faults = dreame.get("faults") or []
        if dreame.get("error") or (isinstance(faults, list) and faults):
            err_txt = str(dreame.get("error") or faults[0])
            return cls._device_item(
                item_id="dreame",
                kind="dreame",
                icon="vacuum",
                name=name,
                room="全屋",
                view="dreame",
                connection_state="online",
                run_state="fault",
                status_label="故障",
                detail=cls._join_parts(err_txt, bat_txt),
                abnormal=True,
            )
        default_state = "充电中" if dreame.get("charging_status") == 1 else "待机"
        status_txt = str(dreame.get("status_text") or dreame.get("state_text") or default_state)
        is_working = any(word in status_txt for word in ("清扫", "扫拖", "拖地", "工作", "回充", "清洗"))
        prog = dreame.get("cleaning_progress")
        prog_txt = f"{status_txt} {prog}%" if is_working and isinstance(prog, (int, float)) and prog > 0 else status_txt
        return cls._device_item(
            item_id="dreame",
            kind="dreame",
            icon="vacuum",
            name=name,
            room="全屋",
            view="dreame",
            connection_state="online",
            run_state="active" if is_working else "standby",
            status_label="工作中" if is_working else "待机",
            detail=cls._join_parts(prog_txt, bat_txt),
        )

    @classmethod
    def _items_from_ezviz(cls, ezviz: dict[str, Any]) -> list[dict[str, Any]]:
        cameras = ezviz.get("cameras")
        if not isinstance(cameras, list):
            return []
        rows: list[dict[str, Any]] = []
        for idx, cam in enumerate(cameras):
            if not isinstance(cam, dict):
                continue
            cid = str(cam.get("id") or f"cam-{idx + 1}")
            cname = str(cam.get("name") or f"萤石摄像头 {idx + 1}")
            room = str(cam.get("room") or "安防")
            if cam.get("online") is False:
                rows.append(
                    cls._device_item(
                        item_id=f"ezviz:{cid}",
                        kind="ezviz",
                        icon="camera",
                        name=cname,
                        room=room,
                        view="ezviz",
                        target_id=cid,
                        connection_state="offline",
                        run_state="unknown",
                        status_label="离线",
                        detail="摄像头离线",
                        abnormal=True,
                    )
                )
                continue
            priv = cam.get("privacy_mask") is True
            armed = cam.get("defence") is True
            if priv:
                rows.append(
                    cls._device_item(
                        item_id=f"ezviz:{cid}",
                        kind="ezviz",
                        icon="camera",
                        name=cname,
                        room=room,
                        view="ezviz",
                        target_id=cid,
                        connection_state="online",
                        run_state="off",
                        status_label="隐私遮蔽",
                        detail="在线 · 镜头已物理遮蔽",
                    )
                )
            elif armed:
                rows.append(
                    cls._device_item(
                        item_id=f"ezviz:{cid}",
                        kind="ezviz",
                        icon="camera",
                        name=cname,
                        room=room,
                        view="ezviz",
                        target_id=cid,
                        connection_state="online",
                        run_state="active",
                        status_label="布防中",
                        detail="在线 · 活动检测布防中",
                    )
                )
            else:
                rows.append(
                    cls._device_item(
                        item_id=f"ezviz:{cid}",
                        kind="ezviz",
                        icon="camera",
                        name=cname,
                        room=room,
                        view="ezviz",
                        target_id=cid,
                        connection_state="online",
                        run_state="standby",
                        status_label="在线",
                        detail="画面在线 · 随时查看",
                    )
                )
        return rows

    @classmethod
    def _item_from_hotata_cached(cls, main_module: Any) -> dict[str, Any] | None:
        hotata = getattr(main_module, "hotata", None)
        if hotata is None or not isinstance(getattr(hotata, "_cached_at", None), (int, float)):
            return None
        cached_cloud = getattr(hotata, "_cached_cloud", None)
        if isinstance(cached_cloud, dict):
            props = cached_cloud.get("properties") if isinstance(cached_cloud.get("properties"), dict) else {}
            if not bool(cached_cloud.get("online")):
                return cls._device_item(
                    item_id="hotata",
                    kind="hotata",
                    icon="rack",
                    name="好太太晾衣机",
                    room="阳台",
                    view="hotata",
                    connection_state="offline",
                    run_state="unknown",
                    status_label="离线",
                    detail="缓存状态：离线",
                    abnormal=True,
                )
            try:
                motor_mode = int(float(props.get("MotorControlMode", 0)))
            except (TypeError, ValueError):
                motor_mode = 0
            light_on = props.get("LightSwitch") in (True, 1, "1", "true")
            disinf_on = props.get("DisinfectionSwitch") in (True, 1, "1", "true")
            motor_txt = {0: "已停止", 1: "上升中", 2: "下降中"}.get(motor_mode, "已停止")
            active = motor_mode in (1, 2) or light_on or disinf_on
            return cls._device_item(
                item_id="hotata",
                kind="hotata",
                icon="rack",
                name="好太太晾衣机",
                room="阳台",
                view="hotata",
                connection_state="online",
                run_state="active" if active else "standby",
                status_label="运行中" if active else "待机",
                detail=cls._join_parts(motor_txt, "照明" if light_on else "", "除菌中" if disinf_on else ""),
            )
        return cls._device_item(
            item_id="hotata",
            kind="hotata",
            icon="rack",
            name="好太太晾衣机",
            room="阳台",
            view="hotata",
            connection_state="unknown",
            run_state="unknown",
            status_label="按需连接",
            detail="阳台 · 按需连接（不后台轮询）",
            passive=True,
        )

    @staticmethod
    def _smart_lock_snapshot(main_module: Any) -> dict[str, Any] | None:
        svc = getattr(main_module, "smart_lock", None)
        if svc is None or not hasattr(svc, "status_snapshot"):
            return None
        try:
            snap = svc.status_snapshot()
            return snap if isinstance(snap, dict) else None
        except Exception as exc:
            logger.debug("smart_lock snapshot skipped: %s", type(exc).__name__)
            return None

    @classmethod
    def _items_from_smart_lock_cached(cls, main_module: Any) -> list[dict[str, Any]]:
        svc = getattr(main_module, "smart_lock", None)
        if svc is None or not hasattr(svc, "status_snapshot"):
            return []
        try:
            snap = svc.status_snapshot()
        except Exception as exc:
            logger.debug("smart_lock cached overview skipped: %s", type(exc).__name__)
            return []
        devices = snap.get("devices") if isinstance(snap, dict) else None
        if not isinstance(devices, list) or not devices:
            return []
        out: list[dict[str, Any]] = []
        for dev in devices:
            if not isinstance(dev, dict):
                continue
            conn = str(dev.get("connection_state") or "unknown")
            lock_st = str(dev.get("lock_state") or "unknown")
            online = conn in ("online", "sleeping")
            abnormal = conn == "offline" or bool(dev.get("low_battery"))
            if conn == "offline":
                status_label, run_state, rank = "离线", "unknown", 10
            elif dev.get("low_battery"):
                status_label, run_state, rank = "低电量", "standby", 20
            elif lock_st == "locked":
                status_label, run_state, rank = "已上锁", "standby", 40
            elif lock_st == "unlocked":
                status_label, run_state, rank = "最近开锁", "standby", 40
            elif conn == "sleeping":
                status_label, run_state, rank = "休眠待机", "standby", 45
            else:
                status_label, run_state, rank = "状态未知", "unknown", 50
            parts = []
            if dev.get("battery_pct") is not None:
                parts.append(f"电量 {dev['battery_pct']}%")
            if conn == "sleeping":
                parts.append("低功耗休眠")
            elif conn == "online":
                parts.append("云端在线")
            detail = cls._join_parts(*parts) or status_label
            out.append(cls._device_item(
                item_id=str(dev.get("device_id") or "lock"),
                kind="lock",
                icon="lock",
                name=str(dev.get("name") or "入户门智能门锁"),
                room="入户",
                view="lock",
                target_id=str(dev.get("device_id") or "lock"),
                connection_state="online" if online else ("offline" if conn == "offline" else "unknown"),
                run_state=run_state,
                abnormal=abnormal,
                status_label=status_label,
                detail=detail,
            ))
        return out

    @classmethod
    def _item_from_scale_cached(cls, main_module: Any) -> dict[str, Any] | None:
        scale = getattr(main_module, "xiaomi_scale", None)
        cached_fn = getattr(scale, "cached_status", None) if scale is not None else None
        if not callable(cached_fn):
            return None
        try:
            snap = cached_fn()
        except Exception as exc:
            logger.debug("scale cached status skipped: %s", type(exc).__name__)
            return None
        if not isinstance(snap, dict) or not isinstance(snap.get("history_count"), int):
            return None
        hist = int(snap.get("history_count") or 0)
        latest = snap.get("latest") if isinstance(snap.get("latest"), dict) else None
        weight = latest.get("weight_kg") if latest else None
        w_txt = f"最近 {weight:g}kg" if isinstance(weight, (int, float)) else ""
        h_txt = f"{hist}条记录" if hist > 0 else "蓝牙待同步"
        return cls._device_item(
            item_id="xiaomi-scale",
            kind="xiaomi-scale",
            icon="scale",
            name="小米电子秤",
            room="健康",
            view="xiaomi-scale",
            connection_state="unknown",
            run_state="unknown",
            status_label="蓝牙秤",
            detail=cls._join_parts(w_txt, h_txt),
            passive=True,
        )

    @classmethod
    def _build_device_items(
        cls,
        main_module: Any,
        ac_devices: list[dict[str, Any]],
        states: dict[str, Any],
        alerts: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        alert_ids = {str(a.get("id") or "") for a in alerts if isinstance(a, dict)}
        items: list[dict[str, Any]] = []
        for ac in ac_devices:
            if isinstance(ac, dict):
                items.append(cls._item_from_ac(ac, alert_ids))
        items.append(cls._item_from_tv(states.get("tv")))
        items.append(cls._item_from_aupu(states.get("aupu"), alert_ids))
        items.append(cls._item_from_opple(states.get("opple")))
        items.append(cls._item_from_plug(states.get("plug")))
        items.append(cls._item_from_purifier(states.get("purifier"), alert_ids))
        items.append(cls._item_from_water_heater(states.get("water-heater")))
        items.append(cls._item_from_hood(states.get("hood")))
        items.append(cls._item_from_oven(states.get("oven")))
        if isinstance(states.get("dreame"), dict):
            items.append(cls._item_from_dreame(states["dreame"]))
        if isinstance(states.get("ezviz"), dict):
            items.extend(cls._items_from_ezviz(states["ezviz"]))
        hotata_item = cls._item_from_hotata_cached(main_module)
        if hotata_item is not None:
            items.append(hotata_item)
        scale_item = cls._item_from_scale_cached(main_module)
        if scale_item is not None:
            items.append(scale_item)
        items.extend(cls._items_from_smart_lock_cached(main_module))
        indexed = list(enumerate(items))
        indexed.sort(key=lambda pair: (pair[1]["sort_rank"], pair[0]))
        return [item for _, item in indexed]

    async def _collect_overview_uncached(
        self,
        main_module: Any,
        *,
        now_mono: float | None = None,
        include_snapshots: bool = False,
        force_wh: bool = False,
    ) -> dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        cfg = self._load_raw_config()
        ac_devices = main_module.registry.cached()
        states = await self._gather_device_states(main_module, include_extra=include_snapshots, force_wh=force_wh)

        for key in ("tv", "aupu", "plug", "opple", "purifier", "water-heater", "hood", "oven"):
            self.observe_connectivity(key, states[key], now_mono=now)

        ac_online, ac_active, ac_alerts = self._evaluate_ac_states(ac_devices, cfg, now)
        app_active, app_alerts, purifier_filters = self._evaluate_appliance_states(main_module, states, cfg, now)
        active_devices = ac_active + app_active
        alerts = ac_alerts + app_alerts
        energy_svc = getattr(main_module, 'energy', None)
        if energy_svc is not None:
            try:
                alerts.extend(energy_svc.evaluate_alerts())
            except Exception as exc:
                logger.debug('energy alerts skipped: %s', type(exc).__name__)
        lock_svc = getattr(main_module, 'smart_lock', None)
        if lock_svc is not None:
            try:
                alerts.extend(lock_svc.evaluate_alerts())
            except Exception as exc:
                logger.debug('smart_lock alerts skipped: %s', type(exc).__name__)
        existing_ids = {str(a.get("id") or "") for a in alerts}
        for live_alert in self._prune_live_lock_alerts(now):
            if str(live_alert.get("id") or "") not in existing_ids:
                alerts.append(live_alert)

        previous = self._observed_alerts
        self._observed_alerts = {item["id"]: dict(item) for item in alerts}
        self._last_check_at = _now_iso()
        self._sync_alert_state(alerts, now_iso=self._last_check_at)
        for key, item in self._observed_alerts.items():
            if key not in previous or item["severity"] != previous[key]["severity"]:
                _publish("alert.created", key, item["severity"])
        for key, item in previous.items():
            if key not in self._observed_alerts:
                _publish("alert.resolved", key, item["severity"])

        device_items = self._build_device_items(main_module, ac_devices, states, alerts)
        result: dict[str, Any] = {
            "checked_at": self._last_check_at,
            "summary": {
                "ac_total": len(ac_devices),
                "ac_online": ac_online,
                "active_count": len(active_devices),
                "alert_count": len(alerts),
                "device_total": len(device_items),
                "online_count": sum(1 for d in device_items if d["connection_state"] == "online"),
                "offline_count": sum(1 for d in device_items if d["connection_state"] == "offline"),
                "unknown_count": sum(1 for d in device_items if d["connection_state"] == "unknown"),
                "fault_count": sum(1 for d in device_items if d["run_state"] == "fault"),
                "abnormal_count": sum(1 for d in device_items if d["abnormal"]),
            },
            "active_devices": active_devices,
            "devices": self._build_device_summaries(ac_devices, ac_online, states),
            "device_items": device_items,
            "purifier_filters": purifier_filters,
            "alerts": alerts,
        }
        if include_snapshots:
            result["snapshots"] = {
                "opple": states["opple"],
                "plug": states["plug"],
                "aupu": states["aupu"],
                "tv": states["tv"],
                "water_heater": states["water-heater"],
                "hood": states["hood"],
                "oven": states["oven"],
                "purifier": states["purifier"],
                "dreame": states["dreame"],
                "ezviz": states["ezviz"],
                "lock": self._smart_lock_snapshot(main_module),
            }
        return result

    async def collect_overview(
        self,
        main_module: Any,
        *,
        now_mono: float | None = None,
        include_snapshots: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        use_cache = (now_mono is None) and (not force)
        if use_cache:
            cached = self._overview_cache.get(include_snapshots)
            if cached and (time.monotonic() - cached[0]) < self.OVERVIEW_CACHE_TTL:
                return dict(cached[1])
            inflight = self._overview_inflight.get(include_snapshots)
            if inflight is not None and not inflight.done():
                return dict(await asyncio.shield(inflight))

        async def _run() -> dict[str, Any]:
            data = await self._collect_overview_uncached(
                main_module,
                now_mono=now_mono,
                include_snapshots=include_snapshots,
                force_wh=force,
            )
            if now_mono is None:
                self._overview_cache[include_snapshots] = (time.monotonic(), data)
            return data

        if not use_cache:
            return await _run()

        task = asyncio.create_task(_run())
        self._overview_inflight[include_snapshots] = task
        try:
            return dict(await asyncio.shield(task))
        finally:
            if self._overview_inflight.get(include_snapshots) is task:
                self._overview_inflight.pop(include_snapshots, None)

    async def evaluate_and_notify(self, main_module: Any, *, now_mono: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        overview = await self.collect_overview(main_module, now_mono=now)
        cfg = self._load_raw_config()
        current_map = {item["id"]: item for item in overview["alerts"]}
        previous_map = dict(self._active_alerts)
        self._active_alerts = current_map

        url = str(cfg.get("webhook_url") or "")
        secret = str(cfg.get("webhook_secret") or "")
        if not cfg.get("enabled", True) or not url:
            return overview

        cooldown_sec = int(cfg.get("cooldown_minutes", 60)) * 60
        to_notify: list[dict[str, Any]] = []
        for alert_id, item in current_map.items():
            last_sent = self._last_notified.get(alert_id)
            if last_sent is None or (now - last_sent) >= cooldown_sec:
                to_notify.append(item)

        recovered: list[dict[str, Any]] = []
        if cfg.get("notify_recovery", True):
            for alert_id, prev_item in previous_map.items():
                if alert_id not in current_map and alert_id in self._last_notified:
                    recovered.append(prev_item)
                    self._last_notified.pop(alert_id, None)

        if to_notify:
            lines = [f"- **{item['title']}**：{item['detail']}" for item in to_notify]
            level = "red" if any(i["severity"] == "error" for i in to_notify) else "orange"
            try:
                await asyncio.to_thread(_post_feishu_sync, url, f"智能家居告警（{len(to_notify)} 项）", lines, secret=secret, level=level)
                for item in to_notify:
                    self._last_notified[item["id"]] = now
                self._last_push_at = _now_iso()
                self._last_push_error = None
            except Exception as exc:
                self._last_push_error = str(exc)
                logger.warning("Feishu alert push failed: %s", exc)
            _publish("notification.created", "alert", "error" if self._last_push_error else "info")

        if recovered:
            lines = [f"- **{item['device']}**：{item['title']} 已恢复" for item in recovered]
            try:
                await asyncio.to_thread(_post_feishu_sync, url, f"智能家居恢复通知（{len(recovered)} 项）", lines, secret=secret, level="green")
                self._last_push_at = _now_iso()
                self._last_push_error = None
            except Exception as exc:
                self._last_push_error = str(exc)
                logger.warning("Feishu recovery push failed: %s", exc)
            _publish("notification.created", "recovery", "error" if self._last_push_error else "info")

        return overview

    async def run_monitor(self, main_module: Any, interval_seconds: int = 300) -> None:
        # Initial grace period after startup so discovery finishes first
        await asyncio.sleep(30)
        while True:
            try:
                await self.evaluate_and_notify(main_module)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Alert monitor cycle failed: %s", exc)
            await asyncio.sleep(interval_seconds)
