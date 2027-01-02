"""Smart Lock Service: 0600 Fernet vault, single-flight read-only sync, WS events, P4 media & doorbell calls."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import secrets
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.logging import get_logger
from app.domain.events import DomainEvent, event_bus
from app.smart_lock.client import (
    KiwiotReadOnlyClient,
    build_selfview_ctrl_payload,
    build_unlock_ctrl_payload,
)
from app.smart_lock.live_media import (
    AUDIO_SAMPLE_RATE,
    LivePeepholeManager,
    MAX_SESSION_SECONDS,
    parse_secret_bytes,
    validate_live_wss_url,
)
from app.smart_lock.media import (
    ALLOWED_RETENTION_DAYS,
    DEFAULT_RETENTION_DAYS,
    LockMediaManager,
    UI_RETENTION_DAYS,
    compute_upstream_hash,
    format_media_item,
)
from app.smart_lock.mjif import ALLOWED_ROTATIONS
from app.smart_lock.models import (
    ConnectionState,
    KiwiotTokenBundle,
    NormalizedLockEvent,
    SmartLockAuthError,
    SmartLockError,
    SmartLockNotFoundError,
    SmartLockRateLimitError,
    USER_TYPE_MAP,
    compute_control_mode,
    extract_battery_info,
    extract_safe_capabilities,
    infer_connection_state,
    iso_utc,
    mask_phone,
    normalize_vendor_event,
    parse_device_abilities,
    parse_device_info,
    parse_iso_dt,
    sanitize_vendor_payload,
    scrub_text,
    stable_device_id,
    utc_now,
)
from app.smart_lock.passcodes import (
    VALID_PASSCODE_TYPES,
    build_genpcd_payload,
    build_usrmng_payload,
    mask_passcode,
    parse_genpcd_response_data,
    supports_temp_passwords,
    validate_or_generate_pin,
)
from app.smart_lock.settings_codec import (
    LOCK_SETTING_BY_KEY,
    build_device_settings_view,
    build_setting_ctrl_payload,
    is_security_lowering_change,
)
from app.smart_lock.store import SmartLockStore
from app.smart_lock.unlock_security import (
    UnlockSecurityManager,
    extract_principal_identity,
    is_family_admin_principal,
)
from app.smart_lock.ws_client import KiwiotWebSocketClient

logger = get_logger("smart_lock.service")

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
_VISITOR_MEDIA_TYPES = frozenset({"active_monitor", "doorbell_ring", "human_wandering"})
_P4_REMOTE_UNLOCK_REASON = "远程开锁功能待 P5 启用及硬件授权验证"


def _write_atomic_0600(path: Path, raw_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw_bytes)
    except Exception:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    tmp.replace(path)


def _url_ext_lower(url: str) -> str:
    path = urlsplit(str(url or "").strip()).path.lower()
    if "." in path:
        return "." + path.rsplit(".", 1)[-1]
    return ""


def _extract_raw_media_descriptor(raw_event: dict[str, Any]) -> dict[str, str]:
    """Extract ephemeral upstream media hints in memory only (NEVER persisted or logged)."""
    data = raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {}
    image_obj = data.get("image") if isinstance(data.get("image"), dict) else {}
    top_image_obj = raw_event.get("image") if isinstance(raw_event.get("image"), dict) else {}
    media_obj = data.get("media") if isinstance(data.get("media"), dict) else {}

    image_uri = str(
        data.get("image_uri")
        or image_obj.get("uri")
        or raw_event.get("image_uri")
        or top_image_obj.get("uri")
        or ""
    ).strip()
    media_uri = str(media_obj.get("uri") or "").strip()
    media_secret = str(media_obj.get("secret") or "").strip()
    # Ignore live WSS/RTSP relay URIs in `data.media.uri` (e.g. REMOTE_UNLOCK WS live relay)
    if media_uri and not media_uri.lower().startswith(("http://", "https://")):
        media_uri = ""
        media_secret = ""
    stream_id = str(data.get("stream_id") or raw_event.get("stream_id") or "").strip()

    return {
        "image_uri": image_uri,
        "media_uri": media_uri,
        "media_secret": media_secret,
        "stream_id": stream_id,
    }


def _extract_raw_live_media(raw_event: dict[str, Any]) -> tuple[str, str, str]:
    """Extract ephemeral live WSS uri + secret from WS/REST event (memory-only, NEVER persisted/logged)."""
    data = raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {}
    media_obj = data.get("media") if isinstance(data.get("media"), dict) else {}
    uri = str(media_obj.get("uri") or "").strip()
    secret = str(media_obj.get("secret") or "").strip()
    stream_id = str(data.get("stream_id") or raw_event.get("stream_id") or "").strip()
    if uri.lower().startswith("wss://") and secret:
        return uri, secret, stream_id
    return "", "", stream_id


def _format_event_title(ev: NormalizedLockEvent) -> str:
    ntype = ev.normalized_type
    if ntype == "doorbell_ring":
        return "门铃呼叫"
    if ntype == "active_monitor":
        return "猫眼主动抓拍"
    if ntype == "human_wandering":
        return "门口有人徘徊"
    if ntype == "lock_unlocked":
        actor = ev.user_display_name or ev.auth_method
        return f"{actor} 开锁抓拍" if actor and actor != "UNKNOWN" else "开锁抓拍"
    if ntype.startswith("alarm_") or ntype == "door_ajar":
        return "门锁安全告警"
    return ev.vendor_event_name or "访客抓拍"


class _LockAuthVault:
    """Local 0600 Fernet-encrypted store for KiwiOT credentials & session tokens (never in Git)."""

    def __init__(self, data_dir: Path) -> None:
        self.auth_path = data_dir / "smart_lock_auth.json"
        self.key_path = data_dir / ".smart_lock.key"

    def _fernet(self) -> Fernet:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.key_path.exists():
            key = Fernet.generate_key()
            _write_atomic_0600(self.key_path, key)
        return Fernet(self.key_path.read_bytes().strip())

    def load(self) -> dict[str, Any] | None:
        if not self.auth_path.exists():
            return None
        try:
            plain = self._fernet().decrypt(self.auth_path.read_bytes())
            data = json.loads(plain.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, InvalidToken, ValueError) as exc:
            logger.warning("smart_lock auth vault unreadable: %s", type(exc).__name__)
            return None

    def save(self, data: dict[str, Any]) -> None:
        token = self._fernet().encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        _write_atomic_0600(self.auth_path, token)

    def clear(self) -> None:
        with contextlib.suppress(OSError):
            self.auth_path.unlink(missing_ok=True)


class _BoundedDedupCache:
    def __init__(self, max_entries: int = 2048) -> None:
        self.max_entries = max(64, max_entries)
        self._seen: OrderedDict[str, float] = OrderedDict()

    def seen_or_add(self, key: str) -> bool:
        if key in self._seen:
            self._seen.move_to_end(key)
            return True
        self._seen[key] = time.monotonic()
        while len(self._seen) > self.max_entries:
            self._seen.popitem(last=False)
        return False

    def clear(self) -> None:
        self._seen.clear()


class SmartLockService:
    """Orchestrates KiwiOT read-only auth, discovery sync, WS events, visitor media, calls & alerts."""

    MANUAL_SYNC_COOLDOWN_SEC = 60.0
    TOKEN_EXPIRY_BUFFER_SEC = 300.0
    STALE_EVENT_AGE_SEC = 120.0
    MAX_SYNC_MEDIA_DOWNLOADS = 5
    DOORBELL_CALL_TTL_SEC = 60.0
    LIVE_DOORBELL_MEDIA_TIMEOUT_SEC = 4.0
    LIVE_EVENT_MEDIA_TIMEOUT_SEC = 6.0
    MEDIA_RETRY_DELAYS: tuple[float, ...] = (2.0, 5.0)
    UNLOCK_CONFIRM_TIMEOUT_SEC = 12.0
    ACTIVE_SNAPSHOT_COOLDOWN_SEC = 30.0
    ACTIVE_SNAPSHOT_WAIT_SEC = 8.0
    LIVE_STREAM_CACHE_TTL_SEC = 90.0
    LIVE_STREAM_FRESH_SEC = 75.0
    LIVE_STREAM_WAIT_SEC = 10.0

    def __init__(
        self,
        *,
        store: SmartLockStore | None = None,
        client: KiwiotReadOnlyClient | None = None,
        data_dir: Path | None = None,
        bus: Any = None,
        media_manager: LockMediaManager | None = None,
    ) -> None:
        self._explicit_data_dir = data_dir
        self._store: SmartLockStore | None = store
        self._media_manager: LockMediaManager | None = media_manager
        self._unlock_security_instance: UnlockSecurityManager | None = None
        self._vault_instance: _LockAuthVault | None = _LockAuthVault(data_dir) if data_dir is not None else None
        self.client = client or KiwiotReadOnlyClient()
        self.bus = bus if bus is not None else event_bus
        self._dedup = _BoundedDedupCache(max_entries=2048)

        self._auth_lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()
        self._sync_inflight: asyncio.Task[dict[str, Any]] | None = None
        self._last_manual_sync_mono: float = 0.0
        self._last_sync_at: str | None = None
        self._last_sync_error: str = ""
        self._live_mutated_fields: set[tuple[str, str]] = set()
        self._latest_live_dt: dict[str, datetime] = {}
        self._latest_backfill_dt: dict[tuple[str, str], datetime] = {}
        self._startup_task: asyncio.Task[None] | None = None
        self._ability_refresh_task: asyncio.Task[None] | None = None
        self._confirm_tasks: dict[str, asyncio.Task[None]] = {}
        self._media_retry_tasks: dict[str, asyncio.Task[None]] = {}
        self._snapshot_cooldowns: dict[str, float] = {}
        self._snapshot_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        # Memory-only live WSS stream credentials cache (NEVER persisted to SQLite or logged!)
        self._live_streams: dict[str, dict[str, Any]] = {}
        self._live_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self.live_media = LivePeepholeManager()

        self.ws_client = KiwiotWebSocketClient(
            token_provider=self.ensure_access_token,
            on_event=self.handle_ws_event,
            on_health=self._on_ws_health,
            on_connection_change=self._on_ws_connection_change,
        )

    @property
    def data_dir(self) -> Path:
        return self._explicit_data_dir or settings.data_dir

    @property
    def store(self) -> SmartLockStore:
        if self._store is None:
            self._store = SmartLockStore(self.data_dir / "smart_lock.db")
        return self._store

    @property
    def media(self) -> LockMediaManager:
        if self._media_manager is None:
            self._media_manager = LockMediaManager(
                self.store,
                media_dir=self.store.db_path.parent / "lock_media",
            )
        return self._media_manager

    @property
    def unlock_security(self) -> UnlockSecurityManager:
        if self._unlock_security_instance is None:
            self._unlock_security_instance = UnlockSecurityManager(self.store)
        return self._unlock_security_instance

    @property
    def _vault(self) -> _LockAuthVault:
        if self._vault_instance is None:
            self._vault_instance = _LockAuthVault(self.data_dir)
        return self._vault_instance

    def _vault_secrets(self, saved: dict[str, Any] | None = None) -> tuple[str, ...]:
        data = saved if saved is not None else (self._vault.load() or {})
        out: list[str] = []
        for k in ("identifier", "credential", "access_token", "refresh_token", "client_id"):
            v = str(data.get(k) or "").strip()
            if len(v) >= 4:
                out.append(v)
        ident = str(data.get("identifier") or "")
        if ident.startswith("+86") and len(ident) == 14:
            out.append(ident[3:])
        return tuple(out)

    def is_authorized(self) -> bool:
        saved = self._vault.load()
        return bool(saved and saved.get("identifier") and (saved.get("access_token") or saved.get("credential")))

    def _on_ws_health(self, event: str, close_code: str, backoff_sec: float, detail: str) -> None:
        self.store.record_ws_health(event, close_code=close_code, backoff_sec=backoff_sec, detail=detail)

    def _on_ws_connection_change(self, connected: bool) -> None:
        self.store.set_all_ws_connected(connected)
        try:
            from app.realtime import emit

            emit("lock.ws", resource_id="lock", status="connected" if connected else "disconnected")
        except Exception as exc:
            logger.debug("realtime ws emit skipped: %s", type(exc).__name__)
        if connected:
            self._schedule_ability_refresh()

    def _schedule_ability_refresh(self) -> None:
        """Fire-and-forget bounded read-only WS RPC ability refresh upon WS connect."""
        for _did, waiters in list(self._snapshot_waiters.items()):
            for fut in waiters:
                if not fut.done():
                    fut.cancel()
        self._snapshot_waiters.clear()
        for _did, waiters in list(self._live_waiters.items()):
            for fut in waiters:
                if not fut.done():
                    fut.cancel()
        self._live_waiters.clear()
        if self._ability_refresh_task is not None and not self._ability_refresh_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _runner() -> None:
            try:
                await self.refresh_device_abilities()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("smart_lock ability refresh skipped: %s", type(exc).__name__)

        self._ability_refresh_task = loop.create_task(_runner(), name="smart-lock-ability-refresh")

    async def refresh_device_abilities(self, device_id: str | None = None) -> dict[str, Any]:
        """Query read-only WS RPCs (GetDevicesAbility + GetDeviceInfo) and persist battery/RSSI/LKSET."""
        if not self.ws_client.connected:
            return {"ok": False, "skipped": True, "reason": "ws_disconnected", "updated": 0}

        if device_id is not None:
            one = self.store.get_device(device_id, include_vendor_did=True)
            targets = [one] if one is not None else []
        else:
            targets = self.store.list_devices(include_vendor_did=True)

        targets = [d for d in targets if str(d.get("vendor_did") or "").strip()]
        if not targets:
            return {"ok": True, "updated": 0}

        vendor_dids = [str(d["vendor_did"]).strip() for d in targets]
        secrets_tuple = self._vault_secrets()
        raw_abilities = await self.ws_client.get_devices_ability(vendor_dids, timeout_s=6.0)

        updated_count = 0
        for dev in targets:
            did_plat = str(dev["device_id"])
            vdid = str(dev["vendor_did"]).strip()
            row_secrets = (*secrets_tuple, vdid)

            parsed_ab = parse_device_abilities(raw_abilities, vdid, extra_secrets=row_secrets) if raw_abilities else {}
            raw_info = await self.ws_client.get_device_info(vdid, timeout_s=6.0)
            parsed_info = parse_device_info(raw_info, extra_secrets=row_secrets) if raw_info else {}

            battery_pct = parsed_ab.get("battery_pct")
            low_battery = (battery_pct <= 20) if battery_pct is not None else None
            battery_peephole_pct = parsed_ab.get("battery_peephole_pct")
            wifi_rssi = parsed_ab.get("wifi_rssi")
            lkset_mask = parsed_ab.get("lkset_mask")
            ulkway_mask = parsed_ab.get("ulkway_mask")
            sanitized_ab = parsed_ab.get("sanitized_abilities") or {}
            firmware_version = str(parsed_info.get("firmware_version") or "")
            model = str(parsed_info.get("model") or "")
            sanitized_info = parsed_info.get("sanitized_info") or {}

            if not any(
                x is not None and x != "" and x != {}
                for x in (
                    battery_pct,
                    battery_peephole_pct,
                    wifi_rssi,
                    lkset_mask,
                    ulkway_mask,
                    sanitized_ab,
                    firmware_version,
                    model,
                    sanitized_info,
                )
            ):
                continue

            prev_low_battery = dev.get("low_battery") is True
            updated_dev = self.store.update_device_abilities(
                did_plat,
                battery_pct=battery_pct,
                low_battery=low_battery,
                battery_peephole_pct=battery_peephole_pct,
                wifi_rssi=wifi_rssi,
                firmware_version=firmware_version,
                model=model,
                lkset_mask=lkset_mask,
                ulkway_mask=ulkway_mask,
                abilities=sanitized_ab if sanitized_ab else None,
                device_info=sanitized_info if sanitized_info else None,
            )
            if updated_dev is not None:
                updated_count += 1
                if battery_pct is not None and battery_pct <= 20 and not prev_low_battery:
                    await self.bus.publish(
                        DomainEvent(
                            event_type="lock.battery_low",
                            device_id=did_plat,
                            payload={
                                "device_id": did_plat,
                                "device_name": updated_dev.get("name") or "智能门锁",
                                "normalized_type": "alarm_low_battery",
                                "battery_pct": battery_pct,
                                "battery_peephole_pct": battery_peephole_pct,
                                "is_backfill": False,
                            },
                            source="smart_lock_ws",
                            occurred_at=iso_utc(),
                        )
                    )

        return {"ok": True, "updated": updated_count}

    async def start(self) -> None:
        """Invalidate pre-restart calls, then start background sync + persistent WS listener."""
        invalidated = self.store.boot_invalidate_calls(iso_utc())
        if invalidated > 0:
            self.unlock_security.record_audit(
                actor_id="system",
                actor_name="system",
                action="boot_invalidate_calls",
                outcome="ok",
                detail={"invalidated_count": invalidated},
            )
        if not self.is_authorized():
            logger.debug("smart_lock not configured; skipping startup")
            return
        self.ws_client.start()
        if self._startup_task is None or self._startup_task.done():
            self._startup_task = asyncio.create_task(self._initial_sync_safe(), name="smart-lock-init-sync")

    async def _initial_sync_safe(self) -> None:
        try:
            await self.sync(source="startup", bypass_cooldown=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_sync_error = type(exc).__name__
            logger.warning("smart_lock startup sync deferred: %s", type(exc).__name__)

    async def stop(self) -> None:
        for _key, mtask in list(self._media_retry_tasks.items()):
            if not mtask.done():
                mtask.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await mtask
        self._media_retry_tasks.clear()
        for _cid, ctask in list(self._confirm_tasks.items()):
            if not ctask.done():
                ctask.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ctask
        self._confirm_tasks.clear()
        for _did, waiters in list(self._snapshot_waiters.items()):
            for fut in waiters:
                if not fut.done():
                    fut.cancel()
        self._snapshot_waiters.clear()
        for _did, waiters in list(self._live_waiters.items()):
            for fut in waiters:
                if not fut.done():
                    fut.cancel()
        self._live_waiters.clear()
        self._live_streams.clear()
        await self.live_media.close_all(reason="service_shutdown")
        if self._ability_refresh_task is not None and not self._ability_refresh_task.done():
            self._ability_refresh_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ability_refresh_task
        self._ability_refresh_task = None
        if self._startup_task is not None and not self._startup_task.done():
            self._startup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._startup_task
        self._startup_task = None
        if self._sync_inflight is not None and not self._sync_inflight.done():
            self._sync_inflight.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sync_inflight
        self._sync_inflight = None
        await self.ws_client.stop()

    async def ensure_access_token(self, force_refresh: bool = False) -> str | None:
        """Return a valid access token from the 0600 Fernet vault, re-authenticating if expired."""
        async with self._auth_lock:
            saved = self._vault.load()
            if not saved:
                return None
            token = str(saved.get("access_token") or "").strip()
            expires_at = float(saved.get("expires_at") or 0.0)
            if not force_refresh and token and time.time() < (expires_at - self.TOKEN_EXPIRY_BUFFER_SEC):
                return token

            identifier = str(saved.get("identifier") or "").strip()
            credential = str(saved.get("credential") or "").strip()
            client_id = str(saved.get("client_id") or "").strip() or None
            if not identifier or not credential:
                raise SmartLockAuthError("门锁会话已过期，请重新登录")

            bundle: KiwiotTokenBundle = await self.client.authenticate(
                identifier=identifier,
                credential=credential,
                client_id=client_id,
            )
            updated = {
                **saved,
                "client_id": bundle.client_id,
                "access_token": bundle.access_token,
                "refresh_token": bundle.refresh_token,
                "token_type": bundle.token_type,
                "expires_in": bundle.expires_in,
                "expires_at": bundle.expires_at,
                "updated_at": iso_utc(),
            }
            self._vault.save(updated)
            self.store.record_ws_health("auth_refreshed", detail="token_renewed")
            return bundle.access_token

    async def login(
        self,
        *,
        phone: str,
        password: str,
        client_id: str | None = None,
        start_ws: bool = True,
    ) -> dict[str, Any]:
        """Authenticate KiwiOT account, save encrypted in 0600 vault, run initial read-only sync & start WS."""
        clean_phone = phone.strip()
        if clean_phone.isdigit() and len(clean_phone) == 11:
            clean_phone = "+86" + clean_phone
        if not clean_phone or not password:
            raise SmartLockError("请输入完整的手机号与密码", code="INVALID_CREDENTIALS", status_code=400)

        bundle = await self.client.authenticate(
            identifier=clean_phone,
            credential=password,
            client_id=(client_id or "").strip() or None,
        )
        self._vault.save(
            {
                "identifier": clean_phone,
                "credential": password,
                "client_id": bundle.client_id,
                "access_token": bundle.access_token,
                "refresh_token": bundle.refresh_token,
                "token_type": bundle.token_type,
                "expires_in": bundle.expires_in,
                "expires_at": bundle.expires_at,
                "updated_at": iso_utc(),
            }
        )
        sync_res = await self.sync(source="login", bypass_cooldown=True)
        if start_ws:
            self.ws_client.start()
        return {
            "ok": True,
            "authorized": True,
            "masked_phone": mask_phone(clean_phone),
            "sync": sync_res,
            "ws": self.ws_client.health_snapshot(),
        }

    async def logout(self) -> dict[str, Any]:
        """Stop WebSocket listener and wipe local encrypted credentials (preserves local audit DB)."""
        await self.stop()
        self._vault.clear()
        self._dedup.clear()
        self._last_sync_error = ""
        return {"ok": True, "authorized": False}

    async def sync(self, *, source: str = "manual", bypass_cooldown: bool = False) -> dict[str, Any]:
        """Single-flight read-only REST discovery & backfill sync (60s manual cooldown)."""
        if not self.is_authorized():
            raise SmartLockAuthError("尚未绑定门锁账号，请先登录")

        if self._sync_inflight is not None and not self._sync_inflight.done():
            return await self._sync_inflight

        if source == "manual" and not bypass_cooldown:
            elapsed = time.monotonic() - self._last_manual_sync_mono
            if self._last_manual_sync_mono > 0 and elapsed < self.MANUAL_SYNC_COOLDOWN_SEC:
                wait_sec = int(round(self.MANUAL_SYNC_COOLDOWN_SEC - elapsed))
                raise SmartLockRateLimitError(f"同步过于频繁，请 {max(1, wait_sec)} 秒后再试")

        async with self._sync_lock:
            if self._sync_inflight is not None and not self._sync_inflight.done():
                task = self._sync_inflight
            else:
                task = asyncio.create_task(self._run_sync(source=source), name="smart-lock-sync")
                self._sync_inflight = task
        try:
            result = await task
            if source == "manual":
                self._last_manual_sync_mono = time.monotonic()
            return result
        finally:
            if self._sync_inflight is task:
                self._sync_inflight = None

    @staticmethod
    def _is_visitor_media_event(ev: NormalizedLockEvent) -> bool:
        return (
            ev.has_image
            or ev.has_media
            or ev.normalized_type in _VISITOR_MEDIA_TYPES
            or ev.normalized_type.startswith("alarm_")
            or ev.vendor_event_name in ("ACTIVE_MONITOR", "DOOR_BELL_RING", "HUMAN_WANDERING", "REMOTE_UNLOCK")
        )

    async def _ingest_event_media(
        self,
        *,
        device_id: str,
        vendor_did: str | None,
        event_id: str | None,
        ev: NormalizedLockEvent,
        raw_event: dict[str, Any],
        session: aiohttp.ClientSession | None = None,
        access_token: str = "",
        timeout_s: float = 10.0,
        secrets_tuple: tuple[str, ...] = (),
        ephemeral: bool = False,
    ) -> dict[str, Any] | None:
        """Download and locally cache visitor snapshot or .mjif keyframe (zero upstream URL leaks)."""
        desc = _extract_raw_media_descriptor(raw_event)
        image_uri = desc["image_uri"]
        media_uri = desc["media_uri"]
        media_secret = desc["media_secret"]
        stream_id = desc["stream_id"]

        captured_at = ev.event_created_at or ev.platform_received_at
        title = _format_event_title(ev)
        actor_name = str(ev.user_display_name or "").strip()[:64]

        async def _try_download_and_store(kind: str, url: str, secret: str = "") -> dict[str, Any]:
            upstream_hash = compute_upstream_hash(device_id, url)
            existing = self.store.get_media_by_upstream_hash(device_id, upstream_hash) if upstream_hash else None
            if existing is not None:
                if (event_id and not existing.get("event_id")) or (actor_name and not existing.get("actor_name")):
                    updated = self.store.update_media_event_link(
                        str(existing["media_id"]),
                        event_id=event_id,
                        actor_name=actor_name,
                        event_occurred_at=captured_at,
                    )
                    if updated is not None:
                        existing = updated
                return format_media_item(existing)

            raw_bytes, _ctype = await self.client.download_media_bytes(
                url,
                timeout_s=timeout_s,
                session=session,
            )
            if kind == "mjif":
                return await self.media.ingest_mjif(
                    device_id=device_id,
                    raw_mjif=raw_bytes,
                    secret=secret,
                    event_id=event_id,
                    event_type=ev.normalized_type,
                    captured_at=captured_at,
                    event_occurred_at=captured_at,
                    event_title=title,
                    actor_name=actor_name,
                    fetch_status="ready",
                    upstream_hash=upstream_hash,
                    ephemeral=ephemeral,
                )
            return await self.media.ingest_jpeg(
                device_id=device_id,
                raw_jpeg=raw_bytes,
                event_id=event_id,
                event_type=ev.normalized_type,
                captured_at=captured_at,
                event_occurred_at=captured_at,
                event_title=title,
                actor_name=actor_name,
                fetch_status="ready",
                upstream_hash=upstream_hash,
                ephemeral=ephemeral,
            )

        candidates: list[tuple[str, str, str]] = []
        if image_uri and _url_ext_lower(image_uri) != ".mjif":
            candidates.append(("image", image_uri, ""))
        elif image_uri and _url_ext_lower(image_uri) == ".mjif" and media_secret:
            candidates.append(("mjif", image_uri, media_secret))

        if media_uri and _url_ext_lower(media_uri) == ".mjif" and media_secret:
            candidates.append(("mjif", media_uri, media_secret))
        elif media_uri and _url_ext_lower(media_uri) in _IMAGE_EXTS:
            candidates.append(("image", media_uri, ""))

        last_exc: Exception | None = None
        for kind, url, secret in candidates:
            try:
                return await _try_download_and_store(kind, url, secret)
            except Exception as exc:
                last_exc = exc

        # Fallback: resolve stream metadata via GET /api/devices/{did}/streams/{stream_id}
        if stream_id and vendor_did:
            token = access_token
            if not token and self.is_authorized():
                with contextlib.suppress(SmartLockError, OSError):
                    token = (await self.ensure_access_token(force_refresh=False)) or ""
            if token:
                stream_info = await self.client.get_event_stream(
                    vendor_did,
                    stream_id,
                    access_token=token,
                    session=session,
                    secrets=secrets_tuple,
                )
                s_media = stream_info.get("media") if isinstance(stream_info.get("media"), dict) else {}
                s_img = stream_info.get("image") if isinstance(stream_info.get("image"), dict) else {}
                s_img_uri = str(stream_info.get("image_uri") or s_img.get("uri") or "").strip()
                s_med_uri = str(s_media.get("uri") or "").strip()
                s_med_secret = str(s_media.get("secret") or "").strip()

                if s_med_uri.lower().startswith("wss://") and s_med_secret:
                    self._cache_live_stream(
                        device_id,
                        uri=s_med_uri,
                        secret=s_med_secret,
                        stream_id=stream_id,
                    )

                stream_candidates: list[tuple[str, str, str]] = []
                if s_img_uri and s_img_uri.lower().startswith(("http://", "https://")) and _url_ext_lower(s_img_uri) != ".mjif":
                    stream_candidates.append(("image", s_img_uri, ""))
                if s_med_uri and s_med_uri.lower().startswith(("http://", "https://")):
                    if _url_ext_lower(s_med_uri) == ".mjif" and s_med_secret:
                        stream_candidates.append(("mjif", s_med_uri, s_med_secret))
                    elif _url_ext_lower(s_med_uri) in _IMAGE_EXTS:
                        stream_candidates.append(("image", s_med_uri, ""))

                for kind, url, secret in stream_candidates:
                    try:
                        return await _try_download_and_store(kind, url, secret)
                    except Exception as exc:
                        last_exc = exc

        if last_exc is not None:
            raise last_exc
        return None

    def _schedule_media_retry(
        self,
        *,
        retry_key: str,
        device_id: str,
        vendor_did: str | None,
        event_id: str | None,
        call_id: str | None,
        ev: NormalizedLockEvent,
        raw_event: dict[str, Any],
        extra_secrets: tuple[str, ...] = (),
        ephemeral: bool = False,
    ) -> None:
        """Bounded background retry (max 2 attempts) when visitor snapshot isn't immediately ready."""
        if retry_key in self._media_retry_tasks and not self._media_retry_tasks[retry_key].done():
            return

        async def _retry_worker() -> None:
            try:
                for attempt_idx, delay_s in enumerate(self.MEDIA_RETRY_DELAYS, start=1):
                    await asyncio.sleep(max(0.05, float(delay_s)))
                    if call_id is not None:
                        call_cur = self.store.get_doorbell_call(call_id)
                        if call_cur is None or call_cur.get("device_id") != device_id:
                            return
                        if call_cur.get("media_id"):
                            return
                    try:
                        item = await asyncio.wait_for(
                            self._ingest_event_media(
                                device_id=device_id,
                                vendor_did=vendor_did,
                                event_id=event_id,
                                ev=ev,
                                raw_event=raw_event,
                                timeout_s=self.LIVE_EVENT_MEDIA_TIMEOUT_SEC,
                                secrets_tuple=extra_secrets,
                                ephemeral=ephemeral,
                            ),
                            timeout=self.LIVE_EVENT_MEDIA_TIMEOUT_SEC + 1.0,
                        )
                        if item is not None:
                            if call_id is not None:
                                self.store.attach_media_to_call(
                                    call_id,
                                    item["media_id"],
                                    item.get("captured_at"),
                                )
                            try:
                                from app.realtime import emit

                                emit(
                                    "lock.media_ready",
                                    resource_id=device_id,
                                    media_id=item["media_id"],
                                    call_id=call_id or "",
                                    has_snapshot=True,
                                    status="ready",
                                )
                            except Exception as exc:
                                logger.debug("realtime media_ready emit skipped: %s", type(exc).__name__)
                            return
                    except Exception as exc:
                        code = getattr(exc, "code", type(exc).__name__)
                        logger.warning(
                            "visitor media retry %d/%d failed: device=%s code=%s",
                            attempt_idx,
                            len(self.MEDIA_RETRY_DELAYS),
                            device_id,
                            code,
                        )
                if call_id is not None:
                    self.store.set_call_media_fetch_status(call_id, "failed")
            except asyncio.CancelledError:
                raise
            finally:
                self._media_retry_tasks.pop(retry_key, None)

        self._media_retry_tasks[retry_key] = asyncio.create_task(
            _retry_worker(),
            name=f"smart-lock-media-retry-{retry_key[:16]}",
        )

    async def _run_sync(self, *, source: str) -> dict[str, Any]:
        started = time.monotonic()
        secrets_tuple = self._vault_secrets()
        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        device_count = 0
        user_count = 0
        backfill_inserted = 0
        media_fetched = 0
        retention_days = int(self.store.get_media_settings().get("retention_days", DEFAULT_RETENTION_DAYS))
        media_budget = 0 if retention_days == 0 else self.MAX_SYNC_MEDIA_DOWNLOADS

        sess = self.client._new_session()
        try:
            try:
                groups = await self.client.list_groups(sess, token, secrets=secrets_tuple)
            except SmartLockAuthError:
                token = await self.ensure_access_token(force_refresh=True)
                if not token:
                    raise
                groups = await self.client.list_groups(sess, token, secrets=secrets_tuple)

            # Best-effort cache of KiwiOT master uid in encrypted vault (used by P5 unlock framing)
            if hasattr(self.client, "get_user_profile"):
                try:
                    profile = await self.client.get_user_profile(sess, token, secrets=secrets_tuple)
                    uid_val = str((profile or {}).get("uid") or "").strip()
                    if uid_val:
                        saved = self._vault.load()
                        if saved is not None and saved.get("master_uid") != uid_val:
                            saved["master_uid"] = uid_val
                            self._vault.save(saved)
                except Exception as exc:
                    logger.debug("smart_lock profile uid lookup skipped: %s", type(exc).__name__)

            for group in groups:
                gid = str(group.get("gid") or "").strip()
                gname = str(group.get("name") or "").strip()
                if not gid:
                    continue
                devices = await self.client.list_group_devices(sess, token, gid, secrets=secrets_tuple)
                for dev in devices:
                    raw_did = str(dev.get("did") or "").strip()
                    if not raw_did:
                        continue
                    dev_type = str(dev.get("type") or "").upper()
                    if dev_type and dev_type != "LOCK":
                        continue

                    # P1 finding: /api/devices/{did} may return HTTP 404; treat gracefully!
                    detail = await self.client.get_device_detail(sess, token, raw_did, secrets=secrets_tuple)
                    merged = dict(dev)
                    if isinstance(detail, dict):
                        merged.update(detail)

                    device_id = stable_device_id(raw_did)
                    conn_state = infer_connection_state(merged)
                    battery_pct, low_battery = extract_battery_info(merged)
                    row_secrets = (*secrets_tuple, raw_did, gid)
                    caps = extract_safe_capabilities(merged, extra_secrets=row_secrets)

                    self.store.upsert_device(
                        device_id=device_id,
                        vendor_did=raw_did,
                        group_id=gid,
                        group_name=gname,
                        name=str(merged.get("name") or "智能门锁").strip(),
                        brand="xingyueshen_kiwiot",
                        model=str(merged.get("model") or merged.get("product_name") or "").strip(),
                        product_id=str(merged.get("product_id") or "").strip(),
                        product_key=str(merged.get("pk") or "").strip(),
                        verify_flag=merged.get("verify") if isinstance(merged.get("verify"), bool) else None,
                        firmware_version=str(merged.get("version") or merged.get("fw_version") or "").strip(),
                        connection_state=conn_state.value,
                        battery_pct=battery_pct,
                        low_battery=low_battery,
                        capabilities=caps,
                    )
                    device_count += 1

                    # Sync lock users (preserving local_nickname) + federal member groups
                    raw_users = await self.client.list_lock_users(sess, token, raw_did, secrets=row_secrets)
                    parsed_users: list[dict[str, Any]] = []
                    for u in raw_users:
                        utype = USER_TYPE_MAP.get(u.get("type"), str(u.get("type") or "UNKNOWN").strip().upper())
                        slot = u.get("number") if u.get("number") is not None else u.get("id")
                        if slot is None:
                            continue
                        parsed_users.append(
                            {
                                "auth_method": utype,
                                "user_slot_id": str(slot).strip(),
                                "vendor_alias": str(u.get("alias") or "").strip(),
                                "role": str(u.get("role") or "member").strip(),
                                "federal_user_id": str(u.get("federal_user_id") or "").strip(),
                            }
                        )
                    user_count += self.store.upsert_users(device_id, parsed_users)
                    if hasattr(self.client, "get_federal_users"):
                        try:
                            raw_feds = await self.client.get_federal_users(sess, token, raw_did, secrets=row_secrets)
                            if raw_feds:
                                self.store.upsert_federal_users(device_id, raw_feds)
                        except Exception as exc:
                            logger.debug("smart_lock federal_users sync skipped: %s", type(exc).__name__)

                    # Sync historical events (STRICTLY is_backfill=True -> NEVER triggers automation!)
                    raw_events = await self.client.list_device_events(
                        sess, token, raw_did, page=1, per_page=15, secrets=row_secrets
                    )
                    ordered = sorted(
                        raw_events,
                        key=lambda e: parse_iso_dt(e.get("created_at")) or datetime.min.replace(tzinfo=utc_now().tzinfo),
                        reverse=True,
                    )
                    for ev_raw in ordered:
                        res = await self.ingest_event(
                            device_id=device_id,
                            raw_event=ev_raw,
                            is_backfill=True,
                            extra_secrets=row_secrets,
                        )
                        if res.get("inserted"):
                            backfill_inserted += 1

                        # Bounded visitor media download for newest uncached snapshots
                        ev_obj = res.get("event")
                        if (
                            media_budget > 0
                            and isinstance(ev_obj, NormalizedLockEvent)
                            and self._is_visitor_media_event(ev_obj)
                        ):
                            row_id = res.get("row_id")
                            event_id_str = str(row_id) if row_id is not None else None
                            desc = _extract_raw_media_descriptor(ev_raw)
                            candidate_url = desc["image_uri"] or desc["media_uri"]
                            existing_media = None
                            if candidate_url:
                                h = compute_upstream_hash(device_id, candidate_url)
                                existing_media = self.store.get_media_by_upstream_hash(device_id, h) if h else None
                            if existing_media is not None:
                                if event_id_str and not existing_media.get("event_id"):
                                    self.store.update_media_event_link(
                                        str(existing_media["media_id"]),
                                        event_id=event_id_str,
                                        actor_name=str(ev_obj.user_display_name or "").strip()[:64],
                                        event_occurred_at=ev_obj.event_created_at or ev_obj.platform_received_at,
                                    )
                            elif candidate_url or desc["stream_id"]:
                                try:
                                    media_item = await self._ingest_event_media(
                                        device_id=device_id,
                                        vendor_did=raw_did,
                                        event_id=event_id_str,
                                        ev=ev_obj,
                                        raw_event=ev_raw,
                                        session=sess,
                                        access_token=token,
                                        timeout_s=8.0,
                                        secrets_tuple=row_secrets,
                                    )
                                    if media_item is not None:
                                        media_budget -= 1
                                        media_fetched += 1
                                except Exception as exc:
                                    code = getattr(exc, "code", type(exc).__name__)
                                    logger.warning(
                                        "sync media ingest failed: device=%s event_type=%s code=%s",
                                        device_id,
                                        ev_obj.normalized_type,
                                        code,
                                    )

            if source == "manual" and self.ws_client.connected:
                try:
                    await self.refresh_device_abilities()
                except Exception as exc:
                    logger.debug("manual sync ability refresh skipped: %s", type(exc).__name__)

            self._last_sync_at = iso_utc()
            self._last_sync_error = ""
            duration_ms = round((time.monotonic() - started) * 1000.0, 1)
            return {
                "ok": True,
                "source": source,
                "device_count": device_count,
                "user_count": user_count,
                "backfill_inserted": backfill_inserted,
                "media_fetched": media_fetched,
                "duration_ms": duration_ms,
                "synced_at": self._last_sync_at,
            }
        except Exception as exc:
            self._last_sync_error = scrub_text(type(exc).__name__, secrets_tuple)
            raise
        finally:
            await sess.close()

    async def handle_ws_event(
        self,
        vendor_did: str,
        payload: dict[str, Any],
        received_at: datetime,
        ws_connected_at: datetime,
    ) -> dict[str, Any]:
        """Entrypoint called by KiwiotWebSocketClient on live Iot.Device/EventNotify frames."""
        dev = self.store.get_device_by_vendor_did(vendor_did)
        if dev is None:
            device_id = stable_device_id(vendor_did)
            self.store.upsert_device(
                device_id=device_id,
                vendor_did=vendor_did,
                group_id="",
                group_name="",
                name="智能门锁",
                connection_state=ConnectionState.ONLINE.value,
            )
        else:
            device_id = dev["device_id"]

        secrets_tuple = (*self._vault_secrets(), vendor_did)
        return await self.ingest_event(
            device_id=device_id,
            raw_event=payload,
            is_backfill=False,
            received_at=received_at,
            ws_connected_at=ws_connected_at,
            extra_secrets=secrets_tuple,
        )

    async def ingest_event(
        self,
        *,
        device_id: str,
        raw_event: dict[str, Any],
        is_backfill: bool,
        received_at: datetime | None = None,
        ws_connected_at: datetime | None = None,
        extra_secrets: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Normalize, deduplicate, guard out-of-order & backfill, persist, and publish live events."""
        data = raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {}
        lock_user = data.get("lock_user") if isinstance(data.get("lock_user"), dict) else {}
        raw_slot = lock_user.get("id")
        slot_str = "" if raw_slot in (None, "", "unknown", "UNKNOWN") else str(raw_slot).strip()

        ev = normalize_vendor_event(
            device_id=device_id,
            raw_event=raw_event,
            is_backfill=is_backfill,
            received_at=received_at,
            ws_connected_at=ws_connected_at,
            stale_age_sec=self.STALE_EVENT_AGE_SEC,
            extra_secrets=extra_secrets,
        )
        # Resolve friendly display name (local_nickname > vendor_alias > event alias)
        ev.user_display_name = self.store.resolve_user_display_name(
            device_id,
            ev.auth_method,
            slot_str,
            fallback_alias=ev.user_display_name,
        )

        # In-memory dedup fast path (still returns existing row_id for media backfill linkage)
        cache_key = f"{device_id}|{ev.dedup_key}"
        if self._dedup.seen_or_add(cache_key):
            existing_id = self.store.find_event_id(ev)
            return {"inserted": False, "row_id": existing_id, "duplicate": True, "is_backfill": ev.is_backfill, "event": ev}

        # Out-of-order detection (live events only)
        created_dt = parse_iso_dt(ev.event_created_at)
        if not ev.is_backfill and created_dt is not None:
            prev_live = self._latest_live_dt.get(device_id)
            if prev_live is not None and created_dt < prev_live:
                ev.is_out_of_order = True
            else:
                self._latest_live_dt[device_id] = created_dt

        inserted, row_id = self.store.insert_event(ev)
        if not inserted:
            return {"inserted": False, "row_id": row_id, "duplicate": True, "is_backfill": ev.is_backfill, "event": ev}

        # Apply state transition safely
        dev_row = self.store.get_device(device_id, include_vendor_did=True)
        if dev_row is not None and not ev.is_out_of_order:
            update_kwargs: dict[str, Any] = {}
            for field_name, new_val in ev.state_delta.items():
                field_key = (device_id, field_name)
                if ev.is_backfill:
                    if field_key in self._live_mutated_fields:
                        continue
                    prev_bf = self._latest_backfill_dt.get(field_key)
                    if dev_row.get(field_name) in (None, "", "unknown") or (
                        created_dt is not None and (prev_bf is None or created_dt >= prev_bf)
                    ):
                        update_kwargs[field_name] = new_val
                        if field_name == "lock_state":
                            update_kwargs["lock_state_source"] = "event_inferred"
                        if created_dt is not None:
                            self._latest_backfill_dt[field_key] = created_dt
                else:
                    update_kwargs[field_name] = new_val
                    if field_name == "lock_state":
                        update_kwargs["lock_state_source"] = "event_inferred"
                    self._live_mutated_fields.add(field_key)

            # Update latest event metadata if newer than stored
            cur_last_dt = parse_iso_dt(dev_row.get("last_event_at"))
            if not ev.is_backfill or cur_last_dt is None or (created_dt is not None and created_dt >= cur_last_dt):
                update_kwargs["last_event_at"] = ev.event_created_at or ev.platform_received_at
                update_kwargs["last_event_type"] = ev.normalized_type
                update_kwargs["last_auth_method"] = ev.auth_method
                update_kwargs["last_direction"] = ev.direction

            if not ev.is_backfill:
                if dev_row.get("connection_state") == ConnectionState.UNKNOWN.value:
                    update_kwargs["connection_state"] = ConnectionState.ONLINE.value
                update_kwargs["last_live_event_at"] = ev.event_created_at or ev.platform_received_at
                if ev.normalized_type == "alarm_low_battery":
                    update_kwargs["low_battery"] = True

            if update_kwargs:
                updated_dev = self.store.update_device_state(device_id, **update_kwargs)
                if updated_dev is not None:
                    dev_row = {**updated_dev, "vendor_did": dev_row.get("vendor_did", "")}

        # HARD AUTOMATION SAFETY GATE:
        # Backfill and out-of-order events NEVER publish live EventBus/realtime triggers or create live calls!
        published = False
        call_info: dict[str, Any] | None = None
        media_item: dict[str, Any] | None = None
        if not ev.is_backfill and not ev.is_out_of_order:
            event_id_str = str(row_id) if row_id is not None else None
            vendor_did = str((dev_row or {}).get("vendor_did") or "").strip() or None
            is_doorbell = ev.normalized_type == "doorbell_ring"

            # Capture memory-only live WSS stream metadata if present on live WS event
            live_uri, live_secret, live_sid = _extract_raw_live_media(raw_event)
            if live_uri and live_secret:
                self._cache_live_stream(
                    device_id,
                    uri=live_uri,
                    secret=live_secret,
                    stream_id=live_sid,
                )
            elif (
                live_sid
                and vendor_did
                and self._live_waiters.get(device_id)
                and ev.normalized_type in ("active_monitor", "doorbell_ring")
            ):
                await self._fetch_and_cache_live_stream_from_id(
                    device_id=device_id,
                    vendor_did=vendor_did,
                    stream_id=live_sid,
                    extra_secrets=extra_secrets,
                )

            if is_doorbell:
                call_info, media_item = await self._handle_live_doorbell(
                    device_id=device_id,
                    vendor_did=vendor_did,
                    device_name=(dev_row or {}).get("name") or "智能门锁",
                    event_id=event_id_str,
                    ev=ev,
                    raw_event=raw_event,
                    extra_secrets=extra_secrets,
                )
            else:
                # Confirm an in-flight accepted remote unlock ONLY on genuine UNLOCKED event
                # (NEVER confuse CRITICAL REMOTE_UNLOCK doorbell prompt with physical actuation!)
                if ev.normalized_type == "lock_unlocked" and not (
                    ev.vendor_event_name == "REMOTE_UNLOCK" and ev.vendor_level == "CRITICAL"
                ):
                    self._confirm_accepted_call_from_event(device_id, ev)

                if self._is_visitor_media_event(ev):
                    retention_days = int(self.store.get_media_settings().get("retention_days", DEFAULT_RETENTION_DAYS))
                    desc = _extract_raw_media_descriptor(raw_event)
                    has_waiters = bool(self._snapshot_waiters.get(device_id))
                    if (retention_days > 0 or has_waiters) and (desc["image_uri"] or desc["media_uri"] or desc["stream_id"]):
                        try:
                            media_item = await asyncio.wait_for(
                                self._ingest_event_media(
                                    device_id=device_id,
                                    vendor_did=vendor_did,
                                    event_id=event_id_str,
                                    ev=ev,
                                    raw_event=raw_event,
                                    timeout_s=self.LIVE_EVENT_MEDIA_TIMEOUT_SEC,
                                    secrets_tuple=extra_secrets,
                                    ephemeral=(retention_days == 0),
                                ),
                                timeout=self.LIVE_EVENT_MEDIA_TIMEOUT_SEC + 1.0,
                            )
                        except Exception as exc:
                            code = getattr(exc, "code", type(exc).__name__)
                            logger.warning(
                                "live event media ingest failed (scheduling bounded retry): device=%s code=%s",
                                device_id,
                                code,
                            )
                            self._schedule_media_retry(
                                retry_key=f"ev:{event_id_str or ev.dedup_key}",
                                device_id=device_id,
                                vendor_did=vendor_did,
                                event_id=event_id_str,
                                call_id=None,
                                ev=ev,
                                raw_event=raw_event,
                                extra_secrets=extra_secrets,
                            )

                if ev.normalized_type == "active_monitor" and media_item is not None:
                    self._resolve_snapshot_waiters(device_id, media_item)

            await self._publish_live_event(ev, dev_row, media_item=media_item, call_info=call_info)
            published = True

        return {
            "inserted": True,
            "row_id": row_id,
            "duplicate": False,
            "is_backfill": ev.is_backfill,
            "is_out_of_order": ev.is_out_of_order,
            "published": published,
            "call": call_info,
            "media": media_item,
            "event": ev,
        }

    async def _handle_live_doorbell(
        self,
        *,
        device_id: str,
        vendor_did: str | None,
        device_name: str,
        event_id: str | None,
        ev: NormalizedLockEvent,
        raw_event: dict[str, Any],
        extra_secrets: tuple[str, ...] = (),
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Create a bounded doorbell call session with single-use nonce & live WS epoch, fetch snapshot, emit call."""
        now_dt = utc_now()
        policy = self.store.get_unlock_policy()
        ttl_sec = max(30, min(90, int(policy.get("call_ttl_seconds") or self.DOORBELL_CALL_TTL_SEC)))
        triggered_iso = iso_utc(now_dt)
        expires_iso = iso_utc(now_dt + timedelta(seconds=ttl_sec))
        call_id = secrets.token_hex(12)
        unlock_nonce = secrets.token_urlsafe(32)
        ws_epoch = self.ws_client.ws_epoch_id or ""

        self.store.expire_stale_calls(triggered_iso)
        call_row = self.store.create_doorbell_call(
            call_id=call_id,
            device_id=device_id,
            device_name=device_name,
            event_id=event_id,
            state="ringing",
            triggered_at=triggered_iso,
            expires_at=expires_iso,
            media_id=None,
            snapshot_captured_at=None,
            ws_epoch_id=ws_epoch,
            unlock_nonce=unlock_nonce,
        )
        self.unlock_security.record_audit(
            actor_id="system",
            actor_name="doorbell",
            action="doorbell_ring",
            device_id=device_id,
            call_id=call_id,
            outcome="ok",
            detail={"ttl_seconds": ttl_sec, "ws_bound": bool(ws_epoch)},
        )

        media_item: dict[str, Any] | None = None
        retention_days = int(self.store.get_media_settings().get("retention_days", DEFAULT_RETENTION_DAYS))
        ephemeral = retention_days == 0
        desc = _extract_raw_media_descriptor(raw_event)
        has_media_hint = bool(desc["image_uri"] or desc["media_uri"] or desc["stream_id"])
        if has_media_hint:
            try:
                media_item = await asyncio.wait_for(
                    self._ingest_event_media(
                        device_id=device_id,
                        vendor_did=vendor_did,
                        event_id=event_id,
                        ev=ev,
                        raw_event=raw_event,
                        timeout_s=self.LIVE_DOORBELL_MEDIA_TIMEOUT_SEC,
                        secrets_tuple=extra_secrets,
                        ephemeral=ephemeral,
                    ),
                    timeout=self.LIVE_DOORBELL_MEDIA_TIMEOUT_SEC + 0.5,
                )
            except Exception as exc:
                code = getattr(exc, "code", type(exc).__name__)
                logger.warning(
                    "live doorbell media fetch failed (scheduling bounded retry): device=%s call=%s code=%s",
                    device_id,
                    call_id[:8],
                    code,
                )
                updated_pending = self.store.set_call_media_fetch_status(call_id, "pending")
                if updated_pending is not None:
                    call_row = updated_pending
                self._schedule_media_retry(
                    retry_key=f"call:{call_id}",
                    device_id=device_id,
                    vendor_did=vendor_did,
                    event_id=event_id,
                    call_id=call_id,
                    ev=ev,
                    raw_event=raw_event,
                    extra_secrets=extra_secrets,
                    ephemeral=ephemeral,
                )

        if media_item is not None:
            updated = self.store.attach_media_to_call(
                call_id,
                media_item["media_id"],
                media_item.get("captured_at"),
            )
            if updated is not None:
                call_row = updated

        media_id = call_row.get("media_id")
        try:
            from app.realtime import emit

            emit(
                "lock.doorbell_ring",
                resource_id=device_id,
                call_id=call_id,
                expires_at=expires_iso,
                has_snapshot=bool(media_id),
                media_id=media_id or "",
                status="ringing",
            )
        except Exception as exc:
            logger.debug("realtime doorbell emit skipped: %s", type(exc).__name__)

        return self._format_call(call_row, now_dt=now_dt), media_item

    async def _publish_live_event(
        self,
        ev: NormalizedLockEvent,
        dev_row: dict[str, Any] | None,
        *,
        media_item: dict[str, Any] | None = None,
        call_info: dict[str, Any] | None = None,
    ) -> None:
        domain_payload: dict[str, Any] = {
            "device_id": ev.device_id,
            "device_name": (dev_row or {}).get("name") or "智能门锁",
            "normalized_type": ev.normalized_type,
            "vendor_event_name": ev.vendor_event_name,
            "auth_method": ev.auth_method,
            "direction": ev.direction,
            "user_slot_id": ev.user_slot_id,
            "user_display_name": ev.user_display_name,
            "has_image": ev.has_image,
            "has_media": ev.has_media,
            "media_id": media_item["media_id"] if media_item else None,
            "snapshot_url": media_item["url"] if media_item else None,
            "call_id": call_info["call_id"] if call_info else None,
            "stream_id": ev.stream_id,
            "is_backfill": False,
            "latency_ms": ev.latency_ms,
            "event_created_at": ev.event_created_at,
            "connection_state": (dev_row or {}).get("connection_state", ConnectionState.UNKNOWN.value),
            "lock_state": (dev_row or {}).get("lock_state", "unknown"),
            "lock_state_source": (dev_row or {}).get("lock_state_source", "event_inferred"),
            "door_state": (dev_row or {}).get("door_state", "unknown"),
        }
        await self.bus.publish(
            DomainEvent(
                event_type=ev.domain_event_type,
                device_id=ev.device_id,
                payload=domain_payload,
                source="smart_lock_ws",
                occurred_at=ev.event_created_at or ev.platform_received_at,
            )
        )
        try:
            from app.realtime import emit, observe

            emit("lock.event", resource_id=ev.device_id, status=ev.normalized_type)
            if dev_row is not None:
                online = dev_row["connection_state"] in (ConnectionState.ONLINE.value, ConnectionState.SLEEPING.value)
                observe(
                    ev.device_id,
                    {
                        "online": online,
                        "status_label": ev.normalized_type,
                        "battery": dev_row.get("battery_pct"),
                    },
                )
        except Exception as exc:
            logger.debug("smart_lock realtime emit skipped: %s", type(exc).__name__)

    def _enrich_events_with_media(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not events:
            return events
        event_ids = [str(ev["id"]) for ev in events if ev.get("id") is not None]
        media_map = self.store.get_media_map_by_event_ids(event_ids)
        enriched: list[dict[str, Any]] = []
        for ev in events:
            media_row = media_map.get(str(ev.get("id") or ""))
            mid = str(media_row["media_id"]) if media_row else None
            mrot = (int(media_row.get("rotation") or 0) % 360) if media_row else 0
            snap_u = (f"/api/lock/media/{mid}?r={mrot}" if mrot else f"/api/lock/media/{mid}") if mid else None
            thumb_u = (f"/api/lock/media/{mid}?thumb=1&r={mrot}" if mrot else f"/api/lock/media/{mid}?thumb=1") if mid else None
            enriched.append(
                {
                    **ev,
                    "media_id": mid,
                    "snapshot_url": snap_u,
                    "thumb_url": thumb_u,
                    "fetch_status": str(media_row.get("fetch_status") or "ready") if media_row else "none",
                }
            )
        return enriched

    def list_devices(self) -> list[dict[str, Any]]:
        return self.store.list_devices(include_vendor_did=False)

    def get_device_detail(self, device_id: str) -> dict[str, Any]:
        dev = self.store.get_device(device_id, include_vendor_did=False)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        users = self.store.list_users(device_id)
        recent = self._enrich_events_with_media(
            self.store.list_events(device_id, limit=10, offset=0, include_backfill=True)
        )
        return {
            **dev,
            "user_count": len(users),
            "users": users,
            "recent_events": recent,
        }

    def list_events(
        self,
        device_id: str | None = None,
        *,
        limit: int = 50,
        offset: int = 0,
        event_type: str | None = None,
        include_backfill: bool = True,
    ) -> list[dict[str, Any]]:
        if device_id is not None:
            return self.list_device_events(
                device_id,
                limit=limit,
                offset=offset,
                event_type=event_type,
                include_backfill=include_backfill,
            )
        rows = self.store.list_events(
            None,
            limit=limit,
            offset=offset,
            event_type=event_type,
            include_backfill=include_backfill,
        )
        return self._enrich_events_with_media(rows)

    def list_device_events(
        self,
        device_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        event_type: str | None = None,
        include_backfill: bool = True,
    ) -> list[dict[str, Any]]:
        if self.store.get_device(device_id) is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        rows = self.store.list_events(
            device_id,
            limit=limit,
            offset=offset,
            event_type=event_type,
            include_backfill=include_backfill,
        )
        return self._enrich_events_with_media(rows)

    def list_device_users(self, device_id: str) -> list[dict[str, Any]]:
        if self.store.get_device(device_id) is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        return self.store.list_users(device_id)

    def update_user_local_nickname(
        self,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        local_nickname: str,
    ) -> dict[str, Any]:
        if self.store.get_device(device_id) is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        updated = self.store.set_user_local_nickname(device_id, auth_method, user_slot_id, local_nickname)
        if updated is None:
            raise SmartLockNotFoundError(f"未找到门锁用户槽位: {auth_method}/{user_slot_id}")
        return updated

    # --- LOCK-P4 / V2: Visitor Media & Settings Public API ---

    def list_visitor_media(
        self,
        device_id: str | None = None,
        event_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> dict[str, Any]:
        rows, total = self.store.list_media(
            device_id=device_id,
            event_type=event_type,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
        media_cfg = self.store.get_media_settings()
        return {
            "items": [format_media_item(r) for r in rows],
            "total": total,
            "retention_days": media_cfg["retention_days"],
            "rotation": media_cfg["rotation"],
        }

    def get_media_file(self, media_id: str, *, thumb: bool = False) -> tuple[bytes, str] | None:
        return self.media.read_media_bytes(media_id, thumb=thumb)

    def delete_media(self, media_id: str) -> bool:
        return self.media.delete_media(media_id)

    def get_media_settings(self) -> dict[str, Any]:
        cfg = self.store.get_media_settings()
        return {
            **cfg,
            "allowed_retention_days": list(UI_RETENTION_DAYS),
            "allowed_rotations": sorted(ALLOWED_ROTATIONS),
        }

    async def update_media_settings(
        self,
        rotation: int | None = None,
        retention_days: int | None = None,
    ) -> dict[str, Any]:
        if rotation is not None:
            if isinstance(rotation, bool) or int(rotation) not in ALLOWED_ROTATIONS:
                raise ValueError("rotation 必须为 0、90、180 或 270")
            rotation = int(rotation)
        if retention_days is not None:
            if isinstance(retention_days, bool) or int(retention_days) not in ALLOWED_RETENTION_DAYS:
                raise ValueError("retention_days 必须为 0、7、15 或 30")
            retention_days = int(retention_days)

        updated = self.store.update_media_settings(rotation=rotation, retention_days=retention_days)
        purged = self.media.enforce_retention(
            retention_days=updated["retention_days"],
            purge_all_on_zero=(updated["retention_days"] == 0),
        )
        rotated = 0
        if rotation is not None and updated["retention_days"] != 0:
            rotated = await self.media.reorient_all_cached_media(updated["rotation"])
        return {
            **updated,
            "allowed_retention_days": list(UI_RETENTION_DAYS),
            "allowed_rotations": sorted(ALLOWED_ROTATIONS),
            "purged_count": purged,
            "rotated_count": rotated,
        }

    # --- LOCK-P4 / P5: Doorbell Call & Remote Unlock Public API ---

    def _format_call(
        self,
        row: dict[str, Any],
        *,
        now_dt: datetime | None = None,
        principal_id: str | None = None,
        principal: dict[str, Any] | None = None,
        eligibility: tuple[bool, str, str] | None = None,
    ) -> dict[str, Any]:
        ref_dt = now_dt or utc_now()
        exp_dt = parse_iso_dt(row.get("expires_at"))
        remaining = max(0, int((exp_dt - ref_dt).total_seconds())) if exp_dt is not None else 0
        mid = row.get("media_id")
        policy = self.store.get_unlock_policy()
        allowed, code, reason = (
            eligibility
            if eligibility is not None
            else self.unlock_security.evaluate_unlock_eligibility(
                principal_id,
                row,
                principal=principal,
                now_dt=ref_dt,
            )
        )
        stepup_methods = self.unlock_security.available_stepup_methods(principal_id)
        return {
            "call_id": row["call_id"],
            "device_id": row["device_id"],
            "device_name": row["device_name"],
            "event_id": row.get("event_id"),
            "state": row["state"],
            "triggered_at": row["triggered_at"],
            "expires_at": row["expires_at"],
            "remaining_seconds": remaining if row["state"] in ("ringing", "confirming") else 0,
            "resolved_at": row.get("resolved_at"),
            "resolution": row.get("resolution"),
            "handled_by": row.get("handled_by"),
            "unlock_attempt_by": row.get("unlock_attempt_by"),
            "unlock_failure_code": row.get("unlock_failure_code"),
            "accepted_at": row.get("accepted_at"),
            "confirmed_at": row.get("confirmed_at"),
            "media_id": mid,
            "snapshot_url": (
                (lambda r: f"/api/lock/media/{mid}?r={r}" if r else f"/api/lock/media/{mid}")(
                    int((self.store.get_media(mid) or {}).get("rotation") or 0) % 360
                )
            ) if mid else None,
            "thumb_url": (
                (lambda r: f"/api/lock/media/{mid}?thumb=1&r={r}" if r else f"/api/lock/media/{mid}?thumb=1")(
                    int((self.store.get_media(mid) or {}).get("rotation") or 0) % 360
                )
            ) if mid else None,
            "snapshot_captured_at": row.get("snapshot_captured_at"),
            "snapshot_fetch_status": row.get("media_fetch_status") or ("ready" if mid else ""),
            "remote_unlock_allowed": bool(allowed),
            "remote_unlock_code": code,
            "remote_unlock_reason": reason,
            # SECURITY: unlock_nonce is ONLY exposed when the principal passes all policy gates!
            "unlock_nonce": row.get("unlock_nonce") if allowed else None,
            "requires_vendor_pin": bool(policy["require_vendor_pin"]),
            "stepup_methods": stepup_methods,
        }

    def _emit_call_resolved(self, call_row: dict[str, Any], *, resolution: str, handled_by: str = "") -> None:
        try:
            from app.realtime import emit

            emit(
                "lock.call_resolved",
                resource_id=call_row["device_id"],
                call_id=call_row["call_id"],
                resolution=resolution,
                handled_by=handled_by,
                status=resolution,
            )
        except Exception as exc:
            logger.debug("realtime call_resolved emit skipped: %s", type(exc).__name__)

    def _confirm_accepted_call_from_event(self, device_id: str, ev: NormalizedLockEvent) -> None:
        accepted = self.store.get_accepted_call_for_device(device_id)
        if accepted is None:
            return
        call_id = accepted["call_id"]
        now_iso = iso_utc()
        updated, changed = self.store.mark_call_confirmed(call_id, now_iso=now_iso)
        if not changed or updated is None:
            return
        watcher = self._confirm_tasks.pop(call_id, None)
        if watcher is not None and not watcher.done():
            watcher.cancel()
        actor_name = str(updated.get("unlock_attempt_by") or updated.get("handled_by") or "")
        self.unlock_security.record_audit(
            actor_id="system",
            actor_name=actor_name or "lock_event",
            action="unlock_confirmed",
            device_id=device_id,
            call_id=call_id,
            outcome="confirmed",
            detail={"vendor_event": ev.vendor_event_name, "auth_method": ev.auth_method},
        )
        self._emit_call_resolved(updated, resolution="unlocked_confirmed", handled_by=actor_name)

    def _start_unlock_confirmation_watcher(self, call_id: str, *, timeout_s: float | None = None) -> None:
        wait_sec = float(timeout_s if timeout_s is not None else self.UNLOCK_CONFIRM_TIMEOUT_SEC)

        async def _watch() -> None:
            try:
                await asyncio.sleep(max(0.5, wait_sec))
                updated, changed = self.store.mark_call_unconfirmed(
                    call_id,
                    failure_code="CONFIRMATION_TIMEOUT",
                    now_iso=iso_utc(),
                )
                if changed and updated is not None:
                    actor_name = str(updated.get("unlock_attempt_by") or updated.get("handled_by") or "")
                    self.unlock_security.record_audit(
                        actor_id="system",
                        actor_name=actor_name or "system",
                        action="unlock_unconfirmed",
                        device_id=updated.get("device_id"),
                        call_id=call_id,
                        outcome="unconfirmed",
                        failure_code="CONFIRMATION_TIMEOUT",
                    )
                    self._emit_call_resolved(updated, resolution="unconfirmed", handled_by=actor_name)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("unlock confirmation watcher error: %s", type(exc).__name__)
            finally:
                self._confirm_tasks.pop(call_id, None)

        old = self._confirm_tasks.pop(call_id, None)
        if old is not None and not old.done():
            old.cancel()
        self._confirm_tasks[call_id] = asyncio.create_task(_watch(), name=f"smart-lock-confirm-{call_id[:8]}")

    def get_active_call(
        self,
        principal_id: str | None = None,
        *,
        principal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        expired_calls = self.store.expire_stale_calls(now_iso)
        for expired in expired_calls:
            self._emit_call_resolved(expired, resolution="expired", handled_by="")

        pid = principal_id or (str(principal.get("id") or "") if isinstance(principal, dict) else None) or None
        policy = self.store.get_unlock_policy()
        stepup_methods = self.unlock_security.available_stepup_methods(pid)
        active = self.store.get_active_call(now_iso)
        allowed, code, reason = self.unlock_security.evaluate_unlock_eligibility(
            pid,
            active,
            principal=principal,
            now_dt=now_dt,
        )
        if active is None:
            return {
                "active": False,
                "call": None,
                "remote_unlock_allowed": False,
                "remote_unlock_code": code,
                "remote_unlock_reason": reason,
                "requires_vendor_pin": bool(policy["require_vendor_pin"]),
                "stepup_methods": stepup_methods,
            }
        formatted = self._format_call(
            active,
            now_dt=now_dt,
            principal_id=pid,
            principal=principal,
            eligibility=(allowed, code, reason),
        )
        return {
            "active": True,
            "call": formatted,
            "remote_unlock_allowed": bool(allowed),
            "remote_unlock_code": code,
            "remote_unlock_reason": reason,
            "requires_vendor_pin": bool(policy["require_vendor_pin"]),
            "stepup_methods": stepup_methods,
        }

    def dismiss_call(self, call_id: str, actor_name: str = "") -> dict[str, Any]:
        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        expired_calls = self.store.expire_stale_calls(now_iso)
        for expired in expired_calls:
            self._emit_call_resolved(expired, resolution="expired", handled_by="")

        call_row, changed = self.store.dismiss_call(call_id, actor_name=actor_name, now_iso=now_iso)
        if call_row is None:
            raise SmartLockNotFoundError(f"未找到门铃呼叫记录: {call_id}")
        if changed:
            self._emit_call_resolved(call_row, resolution="dismissed", handled_by=str(actor_name or "").strip())
        return {
            "ok": True,
            "changed": changed,
            "call": self._format_call(call_row, now_dt=now_dt),
        }

    # --- LOCK-P5: Policy, Grants, WebAuthn, Step-Up, Remote Unlock Execution & Audit ---

    def get_policy(
        self,
        principal_id: str | None = None,
        *,
        principal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = principal_id or (str(principal.get("id") or "") if isinstance(principal, dict) else None) or None
        policy = self.store.get_unlock_policy()
        grant = self.store.get_unlock_grant(pid) if pid else None
        is_admin = is_family_admin_principal(principal, pid)
        return {
            "ok": True,
            "policy": policy,
            "principal_granted": bool(is_admin or (grant and grant["granted"])),
            "is_family_admin": is_admin,
            "stepup_methods": self.unlock_security.available_stepup_methods(pid),
        }

    def update_policy(
        self,
        principal: dict[str, Any],
        *,
        remote_unlock_enabled: bool | None = None,
        hardware_verified: bool | None = None,
        call_ttl_seconds: int | None = None,
        cooldown_seconds: int | None = None,
        require_vendor_pin: bool | None = None,
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        if call_ttl_seconds is not None and not (30 <= int(call_ttl_seconds) <= 90):
            raise ValueError("call_ttl_seconds 必须在 30 到 90 秒之间")
        if cooldown_seconds is not None and not (0 <= int(cooldown_seconds) <= 300):
            raise ValueError("cooldown_seconds 必须在 0 到 300 秒之间")

        before = self.store.get_unlock_policy()
        updated = self.store.update_unlock_policy(
            remote_unlock_enabled=remote_unlock_enabled,
            hardware_verified=hardware_verified,
            call_ttl_seconds=call_ttl_seconds,
            cooldown_seconds=cooldown_seconds,
            require_vendor_pin=require_vendor_pin,
            updated_by=actor_name or pid,
        )
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="policy_updated",
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={
                "before_enabled": before["remote_unlock_enabled"],
                "after_enabled": updated["remote_unlock_enabled"],
                "before_hw": before["hardware_verified"],
                "after_hw": updated["hardware_verified"],
                "call_ttl_seconds": updated["call_ttl_seconds"],
                "cooldown_seconds": updated["cooldown_seconds"],
                "require_vendor_pin": updated["require_vendor_pin"],
            },
        )
        return {"ok": True, "policy": updated}

    def list_grants(self) -> list[dict[str, Any]]:
        return self.store.list_unlock_grants()

    def set_grant(
        self,
        principal: dict[str, Any],
        *,
        target_principal_id: str,
        granted: bool,
        note: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        clean_target = str(target_principal_id or "").strip()
        if not clean_target:
            raise ValueError("target_principal_id 不能为空")
        row = self.store.set_unlock_grant(
            principal_id=clean_target,
            granted=bool(granted),
            granted_by=actor_name or pid,
            note=note,
        )
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="grant_updated",
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"target_principal_id": clean_target, "granted": bool(granted)},
        )
        return {"ok": True, "grant": row}

    def list_webauthn_credentials(self, principal_id: str) -> list[dict[str, Any]]:
        return self.unlock_security.list_webauthn_credentials(principal_id)

    def begin_webauthn_register(
        self,
        principal: dict[str, Any],
        *,
        rp_id: str,
        origin: str,
        label: str = "",
    ) -> dict[str, Any]:
        return self.unlock_security.begin_webauthn_register(
            principal,
            rp_id=rp_id,
            origin=origin,
            label=label,
        )

    def complete_webauthn_register(
        self,
        principal: dict[str, Any],
        *,
        challenge_id: str,
        client_data_json: str,
        attestation_object: str,
        label: str = "",
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        return self.unlock_security.complete_webauthn_register(
            principal,
            challenge_id=challenge_id,
            client_data_json=client_data_json,
            attestation_object=attestation_object,
            label=label,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )

    def delete_webauthn_credential(
        self,
        principal: dict[str, Any],
        credential_id: str,
        *,
        surface: str = "",
        client_ip: str = "",
    ) -> bool:
        return self.unlock_security.delete_webauthn_credential(
            principal,
            credential_id,
            surface=surface,
            client_ip=client_ip,
        )

    def begin_stepup(
        self,
        principal: dict[str, Any],
        *,
        call_id: str,
        method: str,
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        return self.unlock_security.begin_stepup(
            principal,
            call_id=call_id,
            method=method,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )

    def verify_stepup(
        self,
        principal: dict[str, Any],
        *,
        call_id: str,
        method: str,
        challenge_id: str = "",
        password: str | None = None,
        credential: dict[str, Any] | None = None,
        origin: str = "",
        rp_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        return self.unlock_security.verify_stepup(
            principal,
            call_id=call_id,
            method=method,
            challenge_id=challenge_id,
            password=password,
            credential=credential,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )

    def list_audit_log(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action: str | None = None,
        call_id: str | None = None,
        device_id: str | None = None,
        verify_chain: bool = False,
    ) -> dict[str, Any]:
        items, total = self.store.list_audit_log(
            limit=limit,
            offset=offset,
            action=action,
            call_id=call_id,
            device_id=device_id,
        )
        out: dict[str, Any] = {
            "ok": True,
            "items": items,
            "total": total,
            "limit": max(1, min(200, int(limit))),
            "offset": max(0, int(offset)),
        }
        if verify_chain:
            valid, checked = self.store.verify_audit_chain()
            out["chain_valid"] = valid
            out["chain_checked"] = checked
        return out

    async def _resolve_master_uid(self, saved_vault: dict[str, Any] | None, access_token: str) -> str:
        uid = str((saved_vault or {}).get("master_uid") or "").strip()
        if uid:
            return uid
        if not access_token or not hasattr(self.client, "get_user_profile"):
            return ""
        sess = self.client._new_session()
        try:
            profile = await self.client.get_user_profile(sess, access_token, secrets=self._vault_secrets(saved_vault))
            uid = str((profile or {}).get("uid") or "").strip()
            if uid and saved_vault is not None:
                saved_vault["master_uid"] = uid
                self._vault.save(saved_vault)
            return uid
        finally:
            await sess.close()

    async def execute_remote_unlock(
        self,
        *,
        call_id: str,
        principal: dict[str, Any],
        stepup_token: str = "",
        unlock_nonce: str,
        vendor_pin: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """Execute a strictly-authorized, single-use, zero-retry remote unlock for an active doorbell call."""
        pid, actor_name, _ = extract_principal_identity(principal)
        if not pid:
            raise SmartLockAuthError("缺少有效登录身份")

        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        self.unlock_security._assert_not_locked_out(pid, now_dt)

        expired_calls = self.store.expire_stale_calls(now_iso)
        for expired in expired_calls:
            self._emit_call_resolved(expired, resolution="expired", handled_by="")

        call = self.store.get_doorbell_call(call_id)
        if call is None:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                call_id=call_id,
                outcome="denied",
                failure_code="CALL_NOT_FOUND",
                surface=surface,
                client_ip=client_ip,
            )
            raise SmartLockNotFoundError("门铃呼叫会话不存在", code="CALL_NOT_FOUND")

        device_id = call["device_id"]
        # 1) Home-first policy + role-aware permission + call state + cooldown
        allowed, code, reason = self.unlock_security.evaluate_unlock_eligibility(
            pid,
            call,
            principal=principal,
            now_dt=now_dt,
        )
        if not allowed:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                device_id=device_id,
                call_id=call_id,
                outcome="denied",
                failure_code=code.upper(),
                surface=surface,
                client_ip=client_ip,
            )
            status = 403 if code in ("policy_disabled", "grant_required") else (
                429 if code == "cooldown_active" else 409
            )
            raise SmartLockError(reason, code=code.upper(), status_code=status)

        policy = self.store.get_unlock_policy()
        clean_pin = str(vendor_pin or "").strip()
        clean_stepup = str(stepup_token or "").strip()
        if policy["require_vendor_pin"]:
            if not clean_pin:
                self.unlock_security.record_audit(
                    actor_id=pid,
                    actor_name=actor_name,
                    action="unlock_denied",
                    device_id=device_id,
                    call_id=call_id,
                    outcome="denied",
                    failure_code="VENDOR_PIN_REQUIRED",
                    surface=surface,
                    client_ip=client_ip,
                )
                raise SmartLockError("请输入门锁远程开锁密码", code="VENDOR_PIN_REQUIRED", status_code=400)
            if not clean_stepup and not re.fullmatch(r"\d{4,10}", clean_pin):
                self.unlock_security.record_audit(
                    actor_id=pid,
                    actor_name=actor_name,
                    action="unlock_denied",
                    device_id=device_id,
                    call_id=call_id,
                    outcome="denied",
                    failure_code="INVALID_VENDOR_PIN",
                    surface=surface,
                    client_ip=client_ip,
                )
                raise SmartLockError("门锁远程开锁密码需为 4-10 位数字", code="INVALID_VENDOR_PIN", status_code=400)

        # 2) Verify WS live & exact ws_epoch_id match (ZERO post-reconnect replay)
        call_ws_epoch = str(call.get("ws_epoch_id") or "")
        live_ws_epoch = self.ws_client.ws_epoch_id
        if not self.ws_client.connected or not live_ws_epoch:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                device_id=device_id,
                call_id=call_id,
                outcome="denied",
                failure_code="WS_NOT_CONNECTED",
                surface=surface,
                client_ip=client_ip,
            )
            raise SmartLockError("门锁实时通道未连接，无法执行远程开锁", code="WS_NOT_CONNECTED", status_code=503)
        if call_ws_epoch and live_ws_epoch != call_ws_epoch:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                device_id=device_id,
                call_id=call_id,
                outcome="denied",
                failure_code="WS_EPOCH_CHANGED",
                surface=surface,
                client_ip=client_ip,
            )
            raise SmartLockError(
                "门锁实时通道已发生重连，原门铃会话已失效，禁止重放开锁",
                code="WS_EPOCH_CHANGED",
                status_code=409,
            )

        # 3) Single-step auth:
        #    - When require_vendor_pin=True and valid 4-10 digit vendor_pin is supplied without stepup_token,
        #      KiwiOT /mfa/tokens cryptographically verifies the vendor PIN directly (zero double auth!).
        #    - Otherwise (or whenever stepup_token is supplied), atomically validate & consume stepup_token.
        if clean_stepup:
            tok_ok, tok_code, stepup_method = self.unlock_security.consume_stepup_token(
                clean_stepup,
                pid,
                call_id,
                now_iso=now_iso,
            )
            if not tok_ok:
                self.unlock_security.record_audit(
                    actor_id=pid,
                    actor_name=actor_name,
                    action="unlock_denied",
                    device_id=device_id,
                    call_id=call_id,
                    outcome="denied",
                    failure_code=tok_code.upper(),
                    surface=surface,
                    client_ip=client_ip,
                )
                raise SmartLockAuthError("二次验证令牌无效、已使用或已过期，请重新验证", code=tok_code.upper())
        elif policy["require_vendor_pin"] and re.fullmatch(r"\d{4,10}", clean_pin):
            stepup_method = "vendor_pin"
        else:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                device_id=device_id,
                call_id=call_id,
                outcome="denied",
                failure_code="STEPUP_TOKEN_MISSING",
                surface=surface,
                client_ip=client_ip,
            )
            raise SmartLockAuthError("请先完成身份验证后再远程开锁", code="STEPUP_TOKEN_MISSING")

        # 4) Atomically claim call via BEGIN IMMEDIATE SQLite CAS & burn single-use unlock_nonce
        claimed, claim_code, claimed_row = self.store.claim_call_for_unlock(
            call_id=call_id,
            expected_nonce=unlock_nonce,
            actor_id=pid,
            actor_name=actor_name,
            now_iso=now_iso,
        )
        if not claimed or claimed_row is None:
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_denied",
                device_id=device_id,
                call_id=call_id,
                outcome="denied",
                failure_code=claim_code.upper(),
                surface=surface,
                client_ip=client_ip,
            )
            msg = {
                "handled_by_other": "该门铃呼叫已由其他家庭成员处理",
                "expired": "门铃呼叫窗口已超时，请等待访客重新按门铃",
                "nonce_invalid": "开锁一次性凭证无效或已被消费",
            }.get(claim_code, "门铃呼叫状态已变更，无法执行远程开锁")
            raise SmartLockError(msg, code=claim_code.upper(), status_code=409)

        # Notify sibling family clients immediately that call has been claimed
        try:
            from app.realtime import emit

            emit(
                "lock.call_updated",
                resource_id=device_id,
                call_id=call_id,
                handled_by=actor_name,
                status="unlocking",
            )
        except Exception as exc:
            logger.debug("realtime call_updated emit skipped: %s", type(exc).__name__)

        # 5) Resolve vendor metadata + execute single-attempt MFA & WS Ctrl (ZERO retries!)
        try:
            dev_row = self.store.get_device(device_id, include_vendor_did=True)
            if dev_row is None or not dev_row.get("vendor_did"):
                raise SmartLockNotFoundError("未找到门锁云端设备标识", code="DEVICE_NOT_FOUND")
            vendor_did = str(dev_row["vendor_did"])
            product_key = str(dev_row.get("product_key") or "")

            saved_vault = self._vault.load()
            access_token = (await self.ensure_access_token(force_refresh=False)) or ""
            client_id = str((saved_vault or {}).get("client_id") or "")
            master_uid = await self._resolve_master_uid(saved_vault, access_token)

            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_dispatch",
                device_id=device_id,
                call_id=call_id,
                outcome="attempting",
                surface=surface,
                client_ip=client_ip,
                detail={"stepup_method": stepup_method},
            )

            secure_token = ""
            if policy["require_vendor_pin"] or clean_pin:
                try:
                    secure_token = await self.client.request_mfa_token(
                        uid=master_uid,
                        credential=clean_pin,
                        access_token=access_token,
                        client_id=client_id,
                    )
                except SmartLockAuthError as mfa_exc:
                    self.unlock_security._record_stepup_failure(
                        pid,
                        actor_name,
                        device_id,
                        call_id,
                        mfa_exc.code,
                        surface,
                        client_ip,
                        iso_utc(),
                    )
                    raise
                self.store.clear_stepup_lockout(pid)

            raw_payload = build_unlock_ctrl_payload(product_key, master_uid, secure_token)
            payload_b64 = base64.urlsafe_b64encode(raw_payload).decode("ascii")

            ws_resp = await self.ws_client.send_ctrl_once(
                device_id=vendor_did,
                payload_data_b64=payload_b64,
                expected_ws_epoch_id=live_ws_epoch,
                secure_token=secure_token,
                verify=True,
                timeout_s=8.0,
            )
        except SmartLockError as exc:
            failed_row = self.store.mark_call_failed(call_id, exc.code, iso_utc())
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_failed",
                device_id=device_id,
                call_id=call_id,
                outcome="failed",
                failure_code=exc.code,
                surface=surface,
                client_ip=client_ip,
            )
            if failed_row is not None:
                self._emit_call_resolved(failed_row, resolution="failed", handled_by=actor_name)
            raise
        except Exception as exc:
            err_code = type(exc).__name__
            failed_row = self.store.mark_call_failed(call_id, err_code, iso_utc())
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_failed",
                device_id=device_id,
                call_id=call_id,
                outcome="failed",
                failure_code=err_code,
                surface=surface,
                client_ip=client_ip,
            )
            if failed_row is not None:
                self._emit_call_resolved(failed_row, resolution="failed", handled_by=actor_name)
            raise SmartLockError(f"远程开锁执行异常: {err_code}", code=err_code, status_code=502) from exc

        if not ws_resp.get("ok"):
            err_code = str(ws_resp.get("error_code") or "VENDOR_ERROR")
            failed_row = self.store.mark_call_failed(call_id, err_code, iso_utc())
            self.unlock_security.record_audit(
                actor_id=pid,
                actor_name=actor_name,
                action="unlock_failed",
                device_id=device_id,
                call_id=call_id,
                outcome="failed",
                failure_code=err_code,
                surface=surface,
                client_ip=client_ip,
            )
            if failed_row is not None:
                self._emit_call_resolved(failed_row, resolution="failed", handled_by=actor_name)
            msg = (
                "门锁云端拒绝了开锁请求（门铃呼叫窗口可能已结束，请让访客重新按门铃）"
                if err_code == "DEVICE_ERROR_PARAMS"
                else f"门锁云端返回错误: {err_code}"
            )
            raise SmartLockError(msg, code=err_code, status_code=409 if err_code == "DEVICE_ERROR_PARAMS" else 502)

        # CtrlResponse accepted -> transition to 'accepted' (HONEST: NOT yet physically confirmed!)
        accepted_row = self.store.mark_call_accepted(call_id, iso_utc()) or claimed_row
        self.unlock_security.record_audit(
            actor_id=pid,
            actor_name=actor_name,
            action="unlock_accepted",
            device_id=device_id,
            call_id=call_id,
            outcome="accepted",
            surface=surface,
            client_ip=client_ip,
            detail={"vendor_msg_id": str(ws_resp.get("message_id") or "")},
        )
        self._start_unlock_confirmation_watcher(call_id)
        return {
            "ok": True,
            "state": "accepted",
            "confirmed": False,
            "call": self._format_call(accepted_row, principal_id=pid, principal=principal),
        }

    def ws_health_report(self, *, limit: int = 50) -> dict[str, Any]:
        return {
            "ok": True,
            "status": self.ws_client.health_snapshot(),
            "history": self.store.list_ws_health(limit=limit),
        }

    # --- LOCK-V2-P4: Device Settings (Ability-Gated Read & Audited Write) ---

    def get_device_settings(self, device_id: str) -> dict[str, Any]:
        dev = self.store.get_device(device_id, include_vendor_did=False)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        items = build_device_settings_view(dev)
        return {
            "ok": True,
            "device_id": device_id,
            "device_name": dev["name"],
            "lkset_mask": dev.get("lkset_mask"),
            "ws_connected": self.ws_client.connected,
            "items": items,
        }

    async def update_device_setting(
        self,
        *,
        device_id: str,
        setting_key: str,
        value: Any,
        principal: dict[str, Any],
        confirm_security_downgrade: bool = False,
        account_password: str = "",
        stepup_token: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        clean_key = str(setting_key or "").strip()
        if clean_key not in LOCK_SETTING_BY_KEY:
            raise SmartLockError(f"未知的门锁设置项: {clean_key}", code="UNKNOWN_SETTING", status_code=400)

        view_items = {item["key"]: item for item in build_device_settings_view(dev)}
        item_meta = view_items.get(clean_key) or {}
        if not item_meta.get("supported"):
            raise SmartLockError(
                str(item_meta.get("unsupported_reason") or "当前门锁不支持该设置项"),
                code="SETTING_UNSUPPORTED",
                status_code=400,
            )

        downgrade = is_security_lowering_change(clean_key, value)
        if downgrade and not confirm_security_downgrade:
            raise SmartLockError(
                "关闭安全防护配置属于降级操作，请确认后再提交",
                code="CONFIRM_SECURITY_DOWNGRADE_REQUIRED",
                status_code=400,
            )
        _ = (account_password, stepup_token)

        if not self.ws_client.connected or not self.ws_client.ws_epoch_id:
            raise SmartLockError("门锁实时通道未连接，无法下发设置", code="WS_NOT_CONNECTED", status_code=503)

        raw_bytes, opcode, stored_val = build_setting_ctrl_payload(
            str(dev.get("product_key") or ""),
            clean_key,
            value,
        )
        payload_b64 = base64.b64encode(raw_bytes).decode("ascii")
        ws_resp = await self.ws_client.send_ctrl_once(
            device_id=str(dev["vendor_did"]),
            payload_data_b64=payload_b64,
            expected_ws_epoch_id=self.ws_client.ws_epoch_id,
            verify=False,
            timeout_s=8.0,
        )
        if not ws_resp.get("ok"):
            err_code = str(ws_resp.get("error_code") or "VENDOR_SETTING_REJECTED")
            self.unlock_security.record_audit(
                actor_id=pid or "unknown",
                actor_name=actor_name or pid or "unknown",
                action="setting_update_failed",
                device_id=device_id,
                outcome="failed",
                failure_code=err_code,
                surface=surface,
                client_ip=client_ip,
                detail={"setting_key": clean_key},
            )
            raise SmartLockError(f"门锁云端拒绝该设置: {err_code}", code=err_code, status_code=502)

        abilities = dict(dev.get("abilities") or {})
        abilities[str(opcode)] = stored_val
        self.store.update_device_abilities(device_id, abilities=abilities)
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="setting_updated",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"setting_key": clean_key, "security_downgrade": downgrade},
        )
        return {
            "ok": True,
            "device_id": device_id,
            "setting_key": clean_key,
            "security_downgrade": downgrade,
            "items": build_device_settings_view(self.store.get_device(device_id) or dev),
        }

    # --- LOCK-V2-P5: Temporary Passwords (Zero Plaintext PIN Persistence) ---

    def list_temp_passwords(self, device_id: str) -> dict[str, Any]:
        dev = self.store.get_device(device_id, include_vendor_did=False)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        supported, reason = supports_temp_passwords(dev)
        items = self.store.list_temp_passwords(device_id)
        return {
            "ok": True,
            "device_id": device_id,
            "supported": supported,
            "unsupported_reason": reason,
            "items": items,
        }

    async def create_temp_password(
        self,
        *,
        device_id: str,
        principal: dict[str, Any],
        passcode_type: str,
        label: str = "",
        pin: str | None = None,
        valid_from: str | None = None,
        valid_until: str | None = None,
        weekdays_mask: int = 127,
        start_hour: int = 0,
        end_hour: int = 23,
        vendor_pin: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        supported, reason = supports_temp_passwords(dev)
        if not supported:
            raise SmartLockError(reason or "当前门锁不支持临时密码", code="TEMP_PASSWORD_UNSUPPORTED", status_code=400)

        ptype = str(passcode_type or "").strip().lower()
        if ptype not in VALID_PASSCODE_TYPES:
            raise SmartLockError("临时密码类型仅支持 one_time / timed / periodic", code="INVALID_PASSCODE_TYPE", status_code=400)

        now_dt = utc_now()
        from_dt = parse_iso_dt(valid_from) if valid_from else now_dt
        if from_dt is None:
            raise SmartLockError("valid_from 时间格式无效", code="INVALID_TIME_RANGE", status_code=400)
        if valid_until:
            until_dt = parse_iso_dt(valid_until)
            if until_dt is None or until_dt <= from_dt:
                raise SmartLockError("valid_until 必须晚于生效时间", code="INVALID_TIME_RANGE", status_code=400)
        else:
            default_hours = 6 if ptype == "one_time" else 24
            until_dt = from_dt + timedelta(hours=default_hours)

        existing = self.store.list_temp_passwords(device_id)
        used_slots = {str(x.get("slot_id") or "") for x in existing if x.get("status") in ("active", "pending_sync")}
        slot_num = 1
        while str(slot_num) in used_slots and slot_num < 30:
            slot_num += 1
        slot_str = str(slot_num)

        pk = str(dev.get("product_key") or "")
        frame_bytes = build_genpcd_payload(
            pk,
            passcode_type=ptype,
            slot_id=slot_num,
            valid_from_ts=int(from_dt.timestamp()),
            valid_until_ts=int(until_dt.timestamp()),
            weekdays_mask=weekdays_mask,
            start_hour=start_hour,
            end_hour=end_hour,
        )

        if not self.ws_client.connected or not self.ws_client.ws_epoch_id:
            raise SmartLockError(
                "门锁实时通道未连接，暂时无法下发临时密码，请稍后重试或在优智云家 App 中生成",
                code="WS_NOT_CONNECTED",
                status_code=503,
            )

        clean_vpin = str(vendor_pin or "").strip()
        needs_verify = bool(dev.get("verify_flag"))
        secure_token = ""
        if clean_vpin or needs_verify:
            if not clean_vpin:
                raise SmartLockError(
                    "该门锁已开启安全校验，请输入原厂 6 位门锁安全密码后再下发临时密码",
                    code="VENDOR_PIN_REQUIRED",
                    status_code=400,
                )
            saved_vault = self._vault.load()
            access_token = str((saved_vault or {}).get("access_token") or "").strip()
            client_id = str((saved_vault or {}).get("client_id") or "").strip()
            if not access_token:
                raise SmartLockAuthError("门锁云端登录已失效，请重新授权")
            master_uid = await self._resolve_master_uid(saved_vault, access_token)
            if not master_uid:
                raise SmartLockError("无法获取优智云家账号 UID，请先手动同步门锁", code="MISSING_UID", status_code=400)
            secure_token = await self.client.request_mfa_token(
                uid=master_uid,
                credential=clean_vpin,
                access_token=access_token,
                client_id=client_id,
            )

        payload_b64 = base64.urlsafe_b64encode(frame_bytes).decode("ascii")
        try:
            ws_resp = await self.ws_client.send_ctrl_once(
                device_id=str(dev["vendor_did"]),
                payload_data_b64=payload_b64,
                expected_ws_epoch_id=self.ws_client.ws_epoch_id,
                secure_token=secure_token,
                verify=bool(secure_token),
                timeout_s=15.0,
            )
        except SmartLockError as exc:
            logger.warning("temp password ws dispatch failed: code=%s", exc.code)
            self.unlock_security.record_audit(
                actor_id=pid or "unknown",
                actor_name=actor_name or pid or "unknown",
                action="temp_password_created",
                device_id=device_id,
                outcome="failed",
                failure_code=exc.code,
                surface=surface,
                client_ip=client_ip,
                detail={"passcode_type": ptype, "slot_id": slot_str},
            )
            raise SmartLockError(
                f"临时密码下发失败（{exc.code}），请确认门锁已唤醒或改在「优智云家 App」中生成",
                code=exc.code,
                status_code=exc.status_code,
            ) from exc

        if not ws_resp.get("ok"):
            err_code = str(ws_resp.get("error_code") or "VENDOR_CTRL_REJECTED").strip()
            logger.warning("temp password ws rejected by vendor: code=%s", err_code)
            self.unlock_security.record_audit(
                actor_id=pid or "unknown",
                actor_name=actor_name or pid or "unknown",
                action="temp_password_created",
                device_id=device_id,
                outcome="failed",
                failure_code=err_code,
                surface=surface,
                client_ip=client_ip,
                detail={"passcode_type": ptype, "slot_id": slot_str},
            )
            raise SmartLockError(
                f"门锁云端未接受本次临时密码下发（{err_code}）：该型号休眠门锁需在原厂「优智云家 App」中生成或唤醒门锁后下发",
                code=err_code,
                status_code=502,
            )
        resp_payload = ws_resp.get("payload") if isinstance(ws_resp.get("payload"), dict) else {}
        cloud_pin = parse_genpcd_response_data(resp_payload.get("data"))
        if cloud_pin:
            raw_pin = cloud_pin
        else:
            logger.warning(
                "temp password CtrlResponse missing GENPCD passcode payload: keys=%s",
                sorted(resp_payload.keys()),
            )
            raise SmartLockError(
                "云端已响应但未返回离线临时密码数据，请在「优智云家 App」中生成临时密码",
                code="MISSING_CLOUD_PASSCODE",
                status_code=502,
            )
        masked = mask_passcode(raw_pin)
        status = "active"

        passcode_id = secrets.token_hex(10)
        record = self.store.create_temp_password(
            passcode_id=passcode_id,
            device_id=device_id,
            passcode_type=ptype,
            label=str(label or "").strip()[:64] or f"{ptype}_{slot_str}",
            masked_pin=masked,
            slot_id=slot_str,
            valid_from=iso_utc(from_dt),
            valid_until=iso_utc(until_dt),
            status=status,
            created_by=actor_name or pid or "admin",
        )
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="temp_password_created",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={
                "passcode_id": passcode_id,
                "passcode_type": ptype,
                "masked_pin": masked,
                "slot_id": slot_str,
                "status": status,
            },
        )
        return {
            "ok": True,
            "item": record,
            # Shown ONCE to creator over no-store HTTP response; NEVER persisted in SQLite or logs!
            "one_time_pin_preview": raw_pin,
        }

    async def revoke_temp_password(
        self,
        *,
        device_id: str,
        passcode_id: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        existing = self.store.get_temp_password(device_id, passcode_id)
        if existing is None:
            raise SmartLockNotFoundError(f"未找到临时密码记录: {passcode_id}")

        cloud_revoked = False
        if self.ws_client.connected and self.ws_client.ws_epoch_id and existing.get("slot_id"):
            slot_num = 0
            with contextlib.suppress(ValueError, TypeError):
                slot_num = int(str(existing["slot_id"]))
            if slot_num > 0:
                frame_bytes = build_usrmng_payload(
                    str(dev.get("product_key") or ""),
                    action=2,
                    user_type=9,
                    slot_id=slot_num,
                )
                try:
                    ws_resp = await self.ws_client.send_ctrl_once(
                        device_id=str(dev["vendor_did"]),
                        payload_data_b64=base64.b64encode(frame_bytes).decode("ascii"),
                        expected_ws_epoch_id=self.ws_client.ws_epoch_id,
                        verify=False,
                        timeout_s=8.0,
                    )
                    cloud_revoked = bool(ws_resp.get("ok"))
                except SmartLockError as exc:
                    logger.warning("temp password revoke ws warning: code=%s", exc.code)

        revoked = self.store.revoke_temp_password(device_id, passcode_id)
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="temp_password_revoked",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={
                "passcode_id": passcode_id,
                "masked_pin": existing.get("masked_pin", "****"),
                "cloud_revoked": cloud_revoked,
            },
        )
        return {"ok": True, "cloud_revoked": cloud_revoked, "item": revoked}

    # --- LOCK-V2-P6: Active Peephole Snapshot (Rate-Limited 1-Shot CMD_SELFVIEW) ---

    def _resolve_snapshot_waiters(self, device_id: str, media_item: dict[str, Any]) -> None:
        waiters = self._snapshot_waiters.pop(device_id, [])
        for fut in waiters:
            if not fut.done():
                fut.set_result(media_item)

    async def trigger_active_snapshot(
        self,
        *,
        device_id: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        abilities = dev.get("abilities") if isinstance(dev.get("abilities"), dict) else {}
        caps = dev.get("capabilities") if isinstance(dev.get("capabilities"), dict) else {}
        cmr_raw = abilities.get("4364")
        has_camera = bool(
            (isinstance(cmr_raw, int) and not isinstance(cmr_raw, bool) and (cmr_raw & 1))
            or caps.get("support_video")
            or caps.get("support_cat_eye")
        )
        if not has_camera:
            raise SmartLockError("当前门锁未上报猫眼摄像头能力，不支持主动抓拍", code="SNAPSHOT_UNSUPPORTED", status_code=400)

        now_mono = time.monotonic()
        last_mono = self._snapshot_cooldowns.get(device_id, 0.0)
        if last_mono > 0 and (now_mono - last_mono) < self.ACTIVE_SNAPSHOT_COOLDOWN_SEC:
            wait_sec = max(1, int(round(self.ACTIVE_SNAPSHOT_COOLDOWN_SEC - (now_mono - last_mono))))
            raise SmartLockRateLimitError(
                f"主动抓拍冷却中，为保护门锁电池请 {wait_sec} 秒后再试",
                code="SNAPSHOT_COOLDOWN",
            )

        if not self.ws_client.connected or not self.ws_client.ws_epoch_id:
            raise SmartLockError("门锁实时通道未连接，无法触发主动抓拍", code="WS_NOT_CONNECTED", status_code=503)

        saved = self._vault.load() or {}
        uid = str(saved.get("master_uid") or "").strip()
        if not uid:
            token = await self.ensure_access_token(force_refresh=False)
            if token:
                sess = self.client._new_session()
                try:
                    profile = await self.client.get_user_profile(sess, token, secrets=self._vault_secrets(saved))
                    uid = str((profile or {}).get("uid") or "").strip()
                    if uid and saved:
                        saved["master_uid"] = uid
                        self._vault.save(saved)
                finally:
                    await sess.close()
        if not uid:
            raise SmartLockError("无法获取门锁主账号 UID，请先同步账号", code="MISSING_MASTER_UID", status_code=502)

        payload_b64 = base64.b64encode(build_selfview_ctrl_payload(uid)).decode("ascii")
        self._snapshot_cooldowns[device_id] = now_mono

        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._snapshot_waiters.setdefault(device_id, []).append(waiter)
        try:
            ws_resp = await self.ws_client.send_ctrl_once(
                device_id=str(dev["vendor_did"]),
                payload_data_b64=payload_b64,
                expected_ws_epoch_id=self.ws_client.ws_epoch_id,
                verify=False,
                timeout_s=6.0,
            )
            if not ws_resp.get("ok"):
                err_code = str(ws_resp.get("error_code") or "VENDOR_SNAPSHOT_REJECTED")
                self.unlock_security.record_audit(
                    actor_id=pid or "unknown",
                    actor_name=actor_name or pid or "unknown",
                    action="active_snapshot_failed",
                    device_id=device_id,
                    outcome="failed",
                    failure_code=err_code,
                    surface=surface,
                    client_ip=client_ip,
                )
                return {
                    "ok": False,
                    "status": "pending",
                    "code": err_code,
                    "message": f"门锁当前可能处于休眠状态（{err_code}），唤醒后将自动上报画面",
                }

            try:
                media_item = await asyncio.wait_for(waiter, timeout=self.ACTIVE_SNAPSHOT_WAIT_SEC)
            except asyncio.TimeoutError:
                self.unlock_security.record_audit(
                    actor_id=pid or "unknown",
                    actor_name=actor_name or pid or "unknown",
                    action="active_snapshot_timeout",
                    device_id=device_id,
                    outcome="timeout",
                    surface=surface,
                    client_ip=client_ip,
                )
                return {
                    "ok": True,
                    "status": "timeout",
                    "message": "已下发主动抓拍指令，但门锁在 8 秒内尚未回传画面，请稍后刷新抓拍相册",
                }

            self.unlock_security.record_audit(
                actor_id=pid or "unknown",
                actor_name=actor_name or pid or "unknown",
                action="active_snapshot_ready",
                device_id=device_id,
                outcome="ok",
                surface=surface,
                client_ip=client_ip,
                detail={"media_id": media_item.get("media_id", "")},
            )
            return {
                "ok": True,
                "status": "ready",
                "media_id": media_item.get("media_id"),
                "url": media_item.get("url"),
                "thumb_url": media_item.get("thumb_url"),
                "captured_at": media_item.get("captured_at"),
                "message": "主动抓拍成功",
            }
        finally:
            lst = self._snapshot_waiters.get(device_id)
            if lst and waiter in lst:
                lst.remove(waiter)
            if lst is not None and not lst:
                self._snapshot_waiters.pop(device_id, None)

    # --- Live Peephole Video + Audio + Two-Way Intercom (Memory-Only Stream Credentials) ---

    def _cache_live_stream(
        self,
        device_id: str,
        *,
        uri: str,
        secret: str,
        stream_id: str = "",
        ttl_s: float = LIVE_STREAM_CACHE_TTL_SEC,
    ) -> dict[str, Any] | None:
        """Store ephemeral live WSS stream credentials in RAM only (NEVER persisted or logged)."""
        try:
            clean_uri = validate_live_wss_url(uri)
            parse_secret_bytes(secret)
        except SmartLockError:
            return None
        now_mono = time.monotonic()
        entry = {
            "uri": clean_uri,
            "secret": secret.strip(),
            "stream_id": str(stream_id or "").strip(),
            "cached_at_mono": now_mono,
            "expires_at_mono": now_mono + max(10.0, float(ttl_s)),
        }
        self._live_streams[device_id] = entry
        waiters = self._live_waiters.pop(device_id, [])
        for fut in waiters:
            if not fut.done():
                fut.set_result(entry)
        return entry

    def _get_fresh_live_stream(self, device_id: str) -> dict[str, Any] | None:
        entry = self._live_streams.get(device_id)
        if not entry:
            return None
        now_mono = time.monotonic()
        if now_mono >= float(entry.get("expires_at_mono") or 0.0):
            self._live_streams.pop(device_id, None)
            return None
        if (now_mono - float(entry.get("cached_at_mono") or 0.0)) >= self.LIVE_STREAM_FRESH_SEC:
            return None
        return entry

    async def _fetch_and_cache_live_stream_from_id(
        self,
        *,
        device_id: str,
        vendor_did: str,
        stream_id: str,
        extra_secrets: tuple[str, ...] = (),
    ) -> dict[str, Any] | None:
        if not stream_id or not vendor_did or not self.is_authorized():
            return None
        token = ""
        with contextlib.suppress(SmartLockError, OSError):
            token = (await self.ensure_access_token(force_refresh=False)) or ""
        if not token:
            return None
        stream_info = await self.client.get_event_stream(
            vendor_did,
            stream_id,
            access_token=token,
            secrets=extra_secrets,
        )
        s_media = stream_info.get("media") if isinstance(stream_info.get("media"), dict) else {}
        s_uri = str(s_media.get("uri") or "").strip()
        s_secret = str(s_media.get("secret") or "").strip()
        if s_uri.lower().startswith("wss://") and s_secret:
            return self._cache_live_stream(device_id, uri=s_uri, secret=s_secret, stream_id=stream_id)
        return None

    async def start_live_session(
        self,
        device_id: str,
        *,
        principal: dict[str, Any],
        stream_id: str = "",
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """Start an on-demand live peephole video+audio+intercom relay session (max 1 globally, 90s cap)."""
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        abilities = dev.get("abilities") if isinstance(dev.get("abilities"), dict) else {}
        caps = dev.get("capabilities") if isinstance(dev.get("capabilities"), dict) else {}
        cmr_raw = abilities.get("4364")
        has_camera = bool(
            (isinstance(cmr_raw, int) and not isinstance(cmr_raw, bool) and (cmr_raw & 1))
            or caps.get("support_video")
            or caps.get("support_cat_eye")
        )
        if not has_camera:
            raise SmartLockError("当前门锁未上报猫眼摄像头能力，不支持实时视频", code="LIVE_VIDEO_UNSUPPORTED", status_code=400)

        vendor_did = str(dev.get("vendor_did") or "").strip()
        live_entry = self._get_fresh_live_stream(device_id)

        clean_stream_id = str(stream_id or "").strip()
        if live_entry is None and clean_stream_id and vendor_did:
            live_entry = await self._fetch_and_cache_live_stream_from_id(
                device_id=device_id,
                vendor_did=vendor_did,
                stream_id=clean_stream_id,
                extra_secrets=(*self._vault_secrets(), vendor_did),
            )

        if live_entry is None:
            if not self.ws_client.connected or not self.ws_client.ws_epoch_id:
                raise SmartLockError("门锁实时通道未连接，无法建立猫眼实时画面", code="WS_NOT_CONNECTED", status_code=503)

            saved = self._vault.load() or {}
            uid = str(saved.get("master_uid") or "").strip()
            if not uid:
                token = await self.ensure_access_token(force_refresh=False)
                if token:
                    sess = self.client._new_session()
                    try:
                        profile = await self.client.get_user_profile(sess, token, secrets=self._vault_secrets(saved))
                        uid = str((profile or {}).get("uid") or "").strip()
                        if uid and saved:
                            saved["master_uid"] = uid
                            self._vault.save(saved)
                    finally:
                        await sess.close()
            if not uid:
                raise SmartLockError("无法获取门锁主账号 UID，请先同步账号", code="MISSING_MASTER_UID", status_code=502)

            payload_b64 = base64.b64encode(build_selfview_ctrl_payload(uid)).decode("ascii")
            loop = asyncio.get_running_loop()
            waiter: asyncio.Future[dict[str, Any]] = loop.create_future()
            self._live_waiters.setdefault(device_id, []).append(waiter)
            try:
                ws_resp = await self.ws_client.send_ctrl_once(
                    device_id=vendor_did,
                    payload_data_b64=payload_b64,
                    expected_ws_epoch_id=self.ws_client.ws_epoch_id,
                    verify=False,
                    timeout_s=6.0,
                )
                if not ws_resp.get("ok"):
                    err_code = str(ws_resp.get("error_code") or "VENDOR_LIVE_REJECTED")
                    self.unlock_security.record_audit(
                        actor_id=pid or "unknown",
                        actor_name=actor_name or pid or "unknown",
                        action="live_session_failed",
                        device_id=device_id,
                        outcome="failed",
                        failure_code=err_code,
                        surface=surface,
                        client_ip=client_ip,
                    )
                    raise SmartLockError(
                        f"门锁当前可能处于休眠状态（{err_code}），无法唤醒猫眼实时画面",
                        code=err_code,
                        status_code=502,
                    )

                try:
                    live_entry = await asyncio.wait_for(waiter, timeout=self.LIVE_STREAM_WAIT_SEC)
                except asyncio.TimeoutError as exc:
                    self.unlock_security.record_audit(
                        actor_id=pid or "unknown",
                        actor_name=actor_name or pid or "unknown",
                        action="live_session_timeout",
                        device_id=device_id,
                        outcome="timeout",
                        surface=surface,
                        client_ip=client_ip,
                    )
                    raise SmartLockError(
                        "已唤醒门锁猫眼，但 10 秒内未收到实时视频流，请稍后重试",
                        code="LIVE_STREAM_TIMEOUT",
                        status_code=504,
                    ) from exc
            finally:
                lst = self._live_waiters.get(device_id)
                if lst and waiter in lst:
                    lst.remove(waiter)
                if lst is not None and not lst:
                    self._live_waiters.pop(device_id, None)

        media_cfg = self.store.get_media_settings()
        session = await self.live_media.create_session(
            device_id=device_id,
            principal_id=pid or "unknown",
            wss_url=str(live_entry["uri"]),
            secret_hex=str(live_entry["secret"]),
            rotation=int(media_cfg.get("rotation") or 0),
            max_duration_s=MAX_SESSION_SECONDS,
        )
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="live_session_started",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"session_id": session.session_id[:8], "max_duration_s": session.max_duration_s},
        )
        return {
            "ok": True,
            "session_id": session.session_id,
            "device_id": device_id,
            "ws_url": f"/api/lock/devices/{device_id}/live/ws?session_id={session.session_id}",
            "max_duration_s": session.max_duration_s,
            "rotation": session.rotation,
            "sample_rate": AUDIO_SAMPLE_RATE,
            "supports_intercom": True,
        }

    async def stop_live_session(self, device_id: str, session_id: str = "") -> dict[str, Any]:
        if self.store.get_device(device_id) is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        stopped = await self.live_media.stop_session(
            session_id=session_id,
            device_id=device_id,
            reason="client_stop",
        )
        return {
            "ok": True,
            "stopped": stopped,
            "device_id": device_id,
            "session_id": str(session_id or "").strip(),
        }

    # --- LOCK-V2-P7: Ringtones, Federal Users Grouping & Opt-In Cloud Alias Sync ---

    async def get_device_ringtones(self, device_id: str) -> dict[str, Any]:
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")
        items: list[dict[str, Any]] = []
        if self.is_authorized() and dev.get("vendor_did"):
            token = await self.ensure_access_token(force_refresh=False)
            if token:
                sess = self.client._new_session()
                try:
                    raw_items = await self.client.get_device_ringtones(
                        sess,
                        token,
                        str(dev["vendor_did"]),
                        secrets=self._vault_secrets(),
                    )
                    items = [
                        sanitize_vendor_payload(it, extra_secrets=self._vault_secrets())
                        for it in raw_items
                        if isinstance(it, dict)
                    ]
                except Exception as exc:
                    logger.debug("smart_lock ringtones fetch skipped: %s", type(exc).__name__)
                finally:
                    await sess.close()
        return {"ok": True, "device_id": device_id, "count": len(items), "items": items}

    async def get_device_members(self, device_id: str) -> dict[str, Any]:
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        users = self.store.list_users(device_id)
        feds = self.store.list_federal_users(device_id)
        fed_map: dict[str, dict[str, Any]] = {
            f["federal_user_id"]: {
                "federal_user_id": f["federal_user_id"],
                "alias": f["alias"],
                "updated_at": f["updated_at"],
                "credentials": [],
            }
            for f in feds
        }
        ungrouped: list[dict[str, Any]] = []
        for u in users:
            fid = str(u.get("federal_user_id") or "").strip()
            if fid:
                if fid not in fed_map:
                    fed_map[fid] = {
                        "federal_user_id": fid,
                        "alias": u.get("display_name") or fid,
                        "updated_at": u.get("updated_at"),
                        "credentials": [],
                    }
                fed_map[fid]["credentials"].append(u)
            else:
                ungrouped.append(u)

        group_memberships: list[dict[str, Any]] = []
        gid = str(dev.get("group_id") or "").strip()
        if gid and self.is_authorized():
            token = await self.ensure_access_token(force_refresh=False)
            if token:
                sess = self.client._new_session()
                try:
                    raw_mem = await self.client.get_group_memberships(
                        sess,
                        token,
                        gid,
                        secrets=self._vault_secrets(),
                    )
                    group_memberships = [
                        sanitize_vendor_payload(m, extra_secrets=self._vault_secrets())
                        for m in raw_mem
                        if isinstance(m, dict)
                    ]
                except Exception as exc:
                    logger.debug("smart_lock group memberships fetch skipped: %s", type(exc).__name__)
                finally:
                    await sess.close()

        return {
            "ok": True,
            "device_id": device_id,
            "federal_users": list(fed_map.values()),
            "ungrouped_users": ungrouped,
            "group_memberships": group_memberships,
            "total_credentials": len(users),
        }

    async def sync_user_alias_to_cloud(
        self,
        *,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        principal: dict[str, Any],
        alias: str | None = None,
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        norm_method = str(auth_method or "").strip().upper()
        norm_slot = str(user_slot_id or "").strip()
        users = self.store.list_users(device_id)
        match = next(
            (u for u in users if u["auth_method"] == norm_method and u["user_slot_id"] == norm_slot),
            None,
        )
        if match is None:
            raise SmartLockNotFoundError(f"未找到门锁用户槽位: {norm_method}/{norm_slot}")

        target_alias = str(alias if alias is not None else (match.get("local_nickname") or match.get("vendor_alias") or "")).strip()
        if not target_alias or len(target_alias) > 16:
            raise SmartLockError("同步到云端的别名长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        await self.client.update_lock_user_alias(
            did=str(dev["vendor_did"]),
            auth_method=norm_method,
            user_slot_id=norm_slot,
            alias=target_alias,
            access_token=token,
            secrets=self._vault_secrets(),
        )
        updated = self.store.update_user_vendor_alias(device_id, norm_method, norm_slot, target_alias)
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="user_alias_synced_to_cloud",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"auth_method": norm_method, "user_slot_id": norm_slot},
        )
        return {"ok": True, "synced_alias": target_alias, "user": updated or match}

    async def create_family_member(
        self,
        *,
        device_id: str,
        alias: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        clean_alias = str(alias or "").strip()
        if not clean_alias or len(clean_alias) > 16:
            raise SmartLockError("家庭成员名称长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        created = await self.client.create_federal_user(
            did=str(dev["vendor_did"]),
            alias=clean_alias,
            access_token=token,
            secrets=self._vault_secrets(),
        )
        fid = str(created.get("id") or "").strip()
        if fid:
            self.store.upsert_federal_users(device_id, [{"id": fid, "alias": created.get("alias") or clean_alias}])
        elif isinstance(created.get("list"), list):
            self.store.upsert_federal_users(device_id, created["list"])

        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="family_member_created",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"federal_user_id": fid, "alias": clean_alias},
        )
        members = await self.get_device_members(device_id)
        return {"ok": True, "federal_user_id": fid, "alias": clean_alias, "members": members}

    async def rename_family_member(
        self,
        *,
        device_id: str,
        federal_user_id: str,
        alias: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        clean_fid = str(federal_user_id or "").strip()
        clean_alias = str(alias or "").strip()
        if not clean_fid:
            raise SmartLockError("缺少家庭成员编号", code="INVALID_MEMBER_ID", status_code=400)
        if not clean_alias or len(clean_alias) > 16:
            raise SmartLockError("家庭成员名称长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        await self.client.update_federal_user_alias(
            did=str(dev["vendor_did"]),
            federal_user_id=clean_fid,
            alias=clean_alias,
            access_token=token,
            secrets=self._vault_secrets(),
        )
        updated = self.store.update_federal_user_alias(device_id, clean_fid, clean_alias)
        if updated is None:
            self.store.upsert_federal_users(device_id, [{"id": clean_fid, "alias": clean_alias}])

        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="family_member_renamed",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"federal_user_id": clean_fid, "alias": clean_alias},
        )
        members = await self.get_device_members(device_id)
        return {"ok": True, "federal_user_id": clean_fid, "alias": clean_alias, "members": members}

    async def delete_family_member(
        self,
        *,
        device_id: str,
        federal_user_id: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        clean_fid = str(federal_user_id or "").strip()
        if not clean_fid:
            raise SmartLockError("缺少家庭成员编号", code="INVALID_MEMBER_ID", status_code=400)

        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        await self.client.delete_federal_user(
            did=str(dev["vendor_did"]),
            federal_user_id=clean_fid,
            access_token=token,
            secrets=self._vault_secrets(),
        )
        self.store.delete_federal_user(device_id, clean_fid)

        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="family_member_deleted",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={"federal_user_id": clean_fid},
        )
        members = await self.get_device_members(device_id)
        return {"ok": True, "deleted": True, "federal_user_id": clean_fid, "members": members}

    async def link_user_to_family_member(
        self,
        *,
        device_id: str,
        auth_method: str,
        user_slot_id: str,
        federal_user_id: str,
        principal: dict[str, Any],
        surface: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        pid, actor_name, _ = extract_principal_identity(principal)
        dev = self.store.get_device(device_id, include_vendor_did=True)
        if dev is None:
            raise SmartLockNotFoundError(f"未找到门锁设备: {device_id}")

        norm_method = str(auth_method or "").strip().upper()
        norm_slot = str(user_slot_id or "").strip()
        clean_fid = str(federal_user_id or "").strip()
        users = self.store.list_users(device_id)
        match = next(
            (u for u in users if u["auth_method"] == norm_method and u["user_slot_id"] == norm_slot),
            None,
        )
        if match is None:
            raise SmartLockNotFoundError(f"未找到门锁用户槽位: {norm_method}/{norm_slot}")

        token = await self.ensure_access_token(force_refresh=False)
        if not token:
            raise SmartLockAuthError("尚未绑定门锁账号")

        await self.client.link_lock_user_federal(
            did=str(dev["vendor_did"]),
            auth_method=norm_method,
            user_slot_id=norm_slot,
            federal_user_id=clean_fid,
            access_token=token,
            secrets=self._vault_secrets(),
        )
        updated = self.store.update_user_federal_id(device_id, norm_method, norm_slot, clean_fid)
        self.unlock_security.record_audit(
            actor_id=pid or "unknown",
            actor_name=actor_name or pid or "unknown",
            action="user_member_linked" if clean_fid else "user_member_unlinked",
            device_id=device_id,
            outcome="ok",
            surface=surface,
            client_ip=client_ip,
            detail={
                "auth_method": norm_method,
                "user_slot_id": norm_slot,
                "federal_user_id": clean_fid,
            },
        )
        members = await self.get_device_members(device_id)
        return {"ok": True, "user": updated or match, "members": members}

    def evaluate_alerts(self) -> list[dict[str, Any]]:
        """Read-only alert evaluation (low battery, explicit offline, live security alarms, recent doorbell)."""
        alerts: list[dict[str, Any]] = []
        devices = self.list_devices()
        dev_by_id = {d["device_id"]: d for d in devices}

        for dev in devices:
            did = dev["device_id"]
            label = dev["name"] or "智能门锁"
            batt = dev.get("battery_pct")
            low_batt = dev.get("low_battery")

            # Low battery alert (honest: only when battery_pct or low_battery is reported)
            if low_batt is True or (batt is not None and batt <= 20):
                sev = "error" if (batt is not None and batt <= 10) else "warning"
                pct_text = f"（{batt}%）" if batt is not None else ""
                alerts.append(
                    {
                        "id": f"lock_battery_low:{did}",
                        "severity": sev,
                        "device": label,
                        "title": f"{label} 电量偏低{pct_text}",
                        "detail": "请及时更换或充电，避免门锁电量耗尽。",
                    }
                )

            # Offline alert ONLY when explicitly offline (NEVER on sleeping!)
            if dev.get("connection_state") == ConnectionState.OFFLINE.value:
                alerts.append(
                    {
                        "id": f"lock_offline:{did}",
                        "severity": "warning",
                        "device": label,
                        "title": f"{label} 离线",
                        "detail": "门锁当前上报为离线状态，请检查门锁 Wi-Fi 与电量。",
                    }
                )

        # Recent live security alarms (15m) & doorbell rings (3m)
        seen_ids: set[str] = set()
        now_dt = utc_now()
        for ev in self.store.recent_live_events(within_minutes=15, limit=50):
            did = ev["device_id"]
            label = (dev_by_id.get(did) or {}).get("name") or "智能门锁"
            ntype = ev["normalized_type"]

            if ntype.startswith("alarm_") or ntype in ("door_ajar", "human_wandering"):
                aid = f"lock_alarm:{did}:{ntype}"
                if aid in seen_ids:
                    continue
                seen_ids.add(aid)
                sev = "error" if ntype in ("alarm_tamper_alarm", "alarm_lock_tamper", "alarm_pry_alarm", "alarm_hijack_alarm", "alarm_duress_unlock") else "warning"
                alerts.append(
                    {
                        "id": aid,
                        "event_id": str(ev["id"]),
                        "severity": sev,
                        "device": label,
                        "title": f"{label} 安全告警（{ntype}）",
                        "detail": f"事件时间：{ev.get('event_created_at') or ev.get('platform_received_at')}",
                    }
                )
            elif ntype == "doorbell_ring":
                recv_dt = parse_iso_dt(ev.get("platform_received_at"))
                if recv_dt is not None and (now_dt - recv_dt).total_seconds() <= 180.0:
                    aid = f"lock_doorbell:{did}"
                    if aid in seen_ids:
                        continue
                    seen_ids.add(aid)
                    alerts.append(
                        {
                            "id": aid,
                            "event_id": str(ev["id"]),
                            "severity": "info",
                            "device": label,
                            "title": f"{label} 有人按门铃",
                            "detail": f"呼叫时间：{ev.get('event_created_at') or ev.get('platform_received_at')}",
                        }
                    )

        return alerts

    def status_snapshot(
        self,
        principal_id: str | None = None,
        *,
        principal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        saved = self._vault.load()
        devices = self.list_devices()
        policy = self.store.get_unlock_policy()
        control_mode, read_only = compute_control_mode(policy)
        pid = principal_id or (str(principal.get("id") or "") if isinstance(principal, dict) else None) or None
        return {
            "ok": True,
            "read_only": read_only,
            "control_mode": control_mode,
            "executor_read_only": True,
            "authorized": self.is_authorized(),
            "masked_phone": mask_phone(saved.get("identifier")) if saved else "",
            "device_count": len(devices),
            "devices": devices,
            "ws": self.ws_client.health_snapshot(),
            "last_sync_at": self._last_sync_at,
            "last_sync_error": self._last_sync_error,
            "alerts": self.evaluate_alerts(),
            "active_call": self.get_active_call(principal_id=pid, principal=principal),
            "unlock_policy": policy,
            "media_settings": self.get_media_settings(),
        }

    def get_overview(
        self,
        principal_id: str | None = None,
        *,
        principal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.status_snapshot(principal_id=principal_id, principal=principal)
