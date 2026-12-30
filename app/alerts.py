"""Whole-home status overview and Feishu webhook alert monitor."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from app.core.logging import get_logger

logger = get_logger("alerts")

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


def _post_feishu_sync(webhook_url: str, title: str, lines: list[str], *, secret: str = "", level: str = "orange") -> None:
    template_map = {"red": "red", "orange": "orange", "green": "green", "blue": "blue"}
    template = template_map.get(level, "orange")
    body: dict[str, Any] = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": "\n".join(lines),
                }
            ],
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
        self._last_push_at: str | None = None
        self._last_push_error: str | None = None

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

    def public_config(self) -> dict[str, Any]:
        cfg = self._load_raw_config()
        url = str(cfg.get("webhook_url") or "")
        secret = str(cfg.get("webhook_secret") or "")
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
            "last_check_at": self._last_check_at,
            "last_push_at": self._last_push_at,
            "last_push_error": self._last_push_error,
        }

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

    async def _safe_call(self, coro: Any, timeout: float = 4.0) -> dict[str, Any] | None:
        try:
            result = await asyncio.wait_for(coro, timeout=timeout)
            return result if isinstance(result, dict) else None
        except Exception:
            return None

    async def collect_overview(self, main_module: Any, *, now_mono: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        cfg = self._load_raw_config()

        ac_devices = main_module.registry.cached()
        wh_coro = main_module.water_heater.status() if hasattr(main_module, "water_heater") else None
        hood_coro = main_module.range_hood.status() if hasattr(main_module, "range_hood") else None
        oven_coro = main_module.steam_oven.status() if hasattr(main_module, "steam_oven") else None
        tv_state, aupu_state, plug_state, opple_state, purifier_state, wh_state, hood_state, oven_state = await asyncio.gather(
            self._safe_call(main_module.sony_tv.status()),
            self._safe_call(main_module.aupu.status()),
            self._safe_call(main_module.plug.status()),
            self._safe_call(main_module.opple_light.status()),
            self._safe_call(main_module.purifier.status()),
            self._safe_call(wh_coro) if wh_coro is not None else asyncio.sleep(0, result=None),
            self._safe_call(hood_coro) if hood_coro is not None else asyncio.sleep(0, result=None),
            self._safe_call(oven_coro) if oven_coro is not None else asyncio.sleep(0, result=None),
        )

        for key, state in (
            ("tv", tv_state), ("aupu", aupu_state), ("plug", plug_state), ("opple", opple_state),
            ("purifier", purifier_state), ("water-heater", wh_state), ("hood", hood_state), ("oven", oven_state),
        ):
            self.observe_connectivity(key, state, now_mono=now)

        alerts: list[dict[str, Any]] = []
        active_devices: list[dict[str, str]] = []
        ac_online = 0

        ac_max_seconds = float(cfg["ac_max_hours"]) * 3600.0
        for ac in ac_devices:
            dev_id = str(ac.get("id") or "")
            room = str(ac.get("room") or "空调")
            online = bool(ac.get("online", True))
            power = bool(ac.get("power"))
            if online:
                ac_online += 1
                self._ac_offline_strikes[dev_id] = 0
                if power:
                    started = self._ac_on_since.setdefault(dev_id, now)
                    temp = ac.get("target_temperature")
                    mode = ac.get("mode") or ""
                    active_devices.append({
                        "device": f"{room}空调",
                        "state": f"{mode} {temp}℃" if temp is not None else "运行中",
                    })
                    elapsed = now - started
                    if elapsed >= ac_max_seconds:
                        hours = elapsed / 3600.0
                        alerts.append({
                            "id": f"ac_long_on:{dev_id}",
                            "severity": "warning",
                            "device": f"{room}空调",
                            "title": f"{room}空调已连续开机 {hours:.1f} 小时",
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

        if tv_state and tv_state.get("online") and tv_state.get("power"):
            active_devices.append({"device": "客厅电视", "state": "开机"})

        if aupu_state and aupu_state.get("configured") and aupu_state.get("online"):
            mode = aupu_state.get("mode")
            if mode and mode != 0:
                started = self._aupu_active_since or now
                self._aupu_active_since = started
                active_devices.append({"device": "奥普浴霸", "state": f"模式 {mode} 运行中"})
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
        else:
            self._aupu_active_since = None

        if opple_state and opple_state.get("online") and opple_state.get("power"):
            active_devices.append({"device": "欧普照明", "state": "开启"})

        if wh_state and wh_state.get("online") and (wh_state.get("preheat") or wh_state.get("burning")):
            active_devices.append({"device": "燃气热水器", "state": "零冷水预热" if wh_state.get("preheat") else "燃烧加热"})

        if hood_state and hood_state.get("online") and (hood_state.get("power") or hood_state.get("light")):
            active_devices.append({"device": "史密斯油烟机", "state": str(hood_state.get("wind_label") or "运行中")})

        if oven_state and oven_state.get("online"):
            if oven_state.get("device_status") == 1:
                active_devices.append({"device": "史密斯蒸烤箱", "state": f"{oven_state.get('work_model_name') or '烹饪中'} {oven_state.get('temperature') or ''}℃"})
            if oven_state.get("descaling_needed"):
                alerts.append({
                    "id": "oven_descaling",
                    "severity": "warning",
                    "device": "史密斯蒸烤箱",
                    "title": "史密斯蒸烤箱提示需要除垢",
                    "detail": "请按提示添加除垢剂并执行除垢程序，保持蒸汽效率。",
                })

        if plug_state and plug_state.get("configured") and plug_state.get("online") and plug_state.get("on"):
            active_devices.append({"device": "米家插座", "state": "通电"})

        safety = getattr(main_module.purifier, "safety", None)
        if safety is not None:
            alerts.extend(safety.alerts())
        purifier_filters: list[dict[str, Any]] = []
        if purifier_state and purifier_state.get("configured"):
            min_pct = int(cfg["purifier_filter_min_pct"])
            for metric in purifier_state.get("metrics") or []:
                key = str(metric.get("key") or "")
                if "filter" in key or "ro" in key:
                    val = metric.get("value")
                    label = str(metric.get("label") or key)
                    if isinstance(val, (int, float)):
                        purifier_filters.append({"key": key, "label": label, "value": val, "unit": metric.get("unit", "%")})
                        if val <= min_pct:
                            alerts.append({
                                "id": f"purifier_filter:{key}",
                                "severity": "warning",
                                "device": "史密斯净水机",
                                "title": f"净水机{label}仅剩 {val:g}%",
                                "detail": f"低于提醒阈值 {min_pct}%，建议准备更换滤芯。",
                            })

        previous = self._observed_alerts
        self._observed_alerts = {item["id"]: dict(item) for item in alerts}
        self._last_check_at = _now_iso()
        for key, item in self._observed_alerts.items():
            if key not in previous or item["severity"] != previous[key]["severity"]:
                _publish("alert.created", key, item["severity"])
        for key, item in previous.items():
            if key not in self._observed_alerts:
                _publish("alert.resolved", key, item["severity"])
        return {
            "checked_at": self._last_check_at,
            "summary": {
                "ac_total": len(ac_devices),
                "ac_online": ac_online,
                "active_count": len(active_devices),
                "alert_count": len(alerts),
            },
            "active_devices": active_devices,
            "devices": [
                {"name": "格力空调", "online": ac_online > 0, "detail": f"{ac_online}/{len(ac_devices)} 在线"},
                {"name": "客厅电视", "online": bool(tv_state and tv_state.get("online")), "detail": "开机" if (tv_state and tv_state.get("power")) else ("待机" if (tv_state and tv_state.get("online")) else "离线")},
                {"name": "奥普浴霸", "online": bool(aupu_state and aupu_state.get("online")), "detail": "运行中" if (aupu_state and aupu_state.get("mode")) else ("待机" if (aupu_state and aupu_state.get("online")) else "未连接")},
                {"name": "欧普照明", "online": bool(opple_state and opple_state.get("online")), "detail": "开启" if (opple_state and opple_state.get("power")) else ("关闭" if (opple_state and opple_state.get("online")) else "离线")},
                {"name": "米家插座", "online": bool(plug_state and plug_state.get("online")), "detail": "通电" if (plug_state and plug_state.get("on")) else ("断电" if (plug_state and plug_state.get("online")) else "离线")},
                {"name": "史密斯净水机", "online": bool(purifier_state and purifier_state.get("online")), "detail": "在线" if (purifier_state and purifier_state.get("online")) else (purifier_state.get("state") if purifier_state else "未知")},
                {"name": "燃气热水器", "online": bool(wh_state and wh_state.get("online")), "detail": "零冷水" if (wh_state and wh_state.get("preheat")) else ("在线" if (wh_state and wh_state.get("online")) else "未连接")},
                {"name": "史密斯油烟机", "online": bool(hood_state and hood_state.get("online")), "detail": str(hood_state.get("wind_label") or "待机") if (hood_state and hood_state.get("online")) else "离线"},
                {"name": "史密斯蒸烤箱", "online": bool(oven_state and oven_state.get("online")), "detail": str(oven_state.get("status_label") or "待机") if (oven_state and oven_state.get("online")) else "离线"},
            ],
            "purifier_filters": purifier_filters,
            "alerts": alerts,
        }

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
