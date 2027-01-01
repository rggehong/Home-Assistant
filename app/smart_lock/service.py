"""Smart Lock Service: 0600 Fernet vault, single-flight read-only sync, WS events, P4 media & doorbell calls."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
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
from app.smart_lock.client import KiwiotReadOnlyClient
from app.smart_lock.media import (
    ALLOWED_RETENTION_DAYS,
    LockMediaManager,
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
    extract_battery_info,
    extract_safe_capabilities,
    infer_connection_state,
    iso_utc,
    mask_phone,
    normalize_vendor_event,
    parse_iso_dt,
    scrub_text,
    stable_device_id,
    utc_now,
)
from app.smart_lock.store import SmartLockStore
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
    media_obj = data.get("media") if isinstance(data.get("media"), dict) else {}

    image_uri = str(data.get("image_uri") or image_obj.get("uri") or "").strip()
    media_uri = str(media_obj.get("uri") or "").strip()
    media_secret = str(media_obj.get("secret") or "").strip()
    stream_id = str(data.get("stream_id") or "").strip()

    return {
        "image_uri": image_uri,
        "media_uri": media_uri,
        "media_secret": media_secret,
        "stream_id": stream_id,
    }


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

    async def start(self) -> None:
        """Start background sync + persistent WS listener if credentials exist in Fernet vault."""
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
    ) -> dict[str, Any] | None:
        """Download and locally cache visitor snapshot or .mjif keyframe (zero upstream URL leaks)."""
        desc = _extract_raw_media_descriptor(raw_event)
        image_uri = desc["image_uri"]
        media_uri = desc["media_uri"]
        media_secret = desc["media_secret"]
        stream_id = desc["stream_id"]

        # Resolve stream metadata only when no direct media URI is present on the event itself
        if not image_uri and not media_uri and stream_id and vendor_did:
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
                if not image_uri:
                    image_uri = str(stream_info.get("image_uri") or s_img.get("uri") or "").strip()
                if not media_uri:
                    media_uri = str(s_media.get("uri") or "").strip()
                if not media_secret:
                    media_secret = str(s_media.get("secret") or "").strip()

        target_kind = ""
        target_url = ""
        if image_uri and _url_ext_lower(image_uri) != ".mjif":
            target_kind = "image"
            target_url = image_uri
        elif media_uri and _url_ext_lower(media_uri) == ".mjif" and media_secret:
            target_kind = "mjif"
            target_url = media_uri
        elif media_uri and _url_ext_lower(media_uri) in _IMAGE_EXTS:
            target_kind = "image"
            target_url = media_uri
        elif image_uri and _url_ext_lower(image_uri) == ".mjif" and media_secret:
            target_kind = "mjif"
            target_url = image_uri
        else:
            return None

        upstream_hash = compute_upstream_hash(device_id, target_url)
        existing = self.store.get_media_by_upstream_hash(device_id, upstream_hash) if upstream_hash else None
        if existing is not None:
            return format_media_item(existing)

        raw_bytes, _ctype = await self.client.download_media_bytes(
            target_url,
            timeout_s=timeout_s,
            session=session,
        )
        captured_at = ev.event_created_at or ev.platform_received_at
        title = _format_event_title(ev)

        if target_kind == "mjif":
            return await self.media.ingest_mjif(
                device_id=device_id,
                raw_mjif=raw_bytes,
                secret=media_secret,
                event_id=event_id,
                event_type=ev.normalized_type,
                captured_at=captured_at,
                event_title=title,
                upstream_hash=upstream_hash,
            )
        return await self.media.ingest_jpeg(
            device_id=device_id,
            raw_jpeg=raw_bytes,
            event_id=event_id,
            event_type=ev.normalized_type,
            captured_at=captured_at,
            event_title=title,
            upstream_hash=upstream_hash,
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
        media_budget = self.MAX_SYNC_MEDIA_DOWNLOADS

        sess = self.client._new_session()
        try:
            try:
                groups = await self.client.list_groups(sess, token, secrets=secrets_tuple)
            except SmartLockAuthError:
                token = await self.ensure_access_token(force_refresh=True)
                if not token:
                    raise
                groups = await self.client.list_groups(sess, token, secrets=secrets_tuple)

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

                    # Sync lock users (preserving local_nickname)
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
                            }
                        )
                    user_count += self.store.upsert_users(device_id, parsed_users)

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
                            already_cached = False
                            if candidate_url:
                                h = compute_upstream_hash(device_id, candidate_url)
                                already_cached = bool(h and self.store.get_media_by_upstream_hash(device_id, h))
                            if not already_cached and (candidate_url or desc["stream_id"]):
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
                                    logger.debug("sync media ingest skipped: %s", type(exc).__name__)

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

        # In-memory dedup fast path
        cache_key = f"{device_id}|{ev.dedup_key}"
        if self._dedup.seen_or_add(cache_key):
            return {"inserted": False, "duplicate": True, "is_backfill": ev.is_backfill, "event": ev}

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
            return {"inserted": False, "duplicate": True, "is_backfill": ev.is_backfill, "event": ev}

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
            elif self._is_visitor_media_event(ev):
                desc = _extract_raw_media_descriptor(raw_event)
                if desc["image_uri"] or desc["media_uri"] or desc["stream_id"]:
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
                            ),
                            timeout=self.LIVE_EVENT_MEDIA_TIMEOUT_SEC + 1.0,
                        )
                    except Exception as exc:
                        logger.debug("live event media ingest skipped: %s", type(exc).__name__)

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
        """Create a 60s doorbell call session, fetch snapshot with short timeout, and emit realtime call."""
        now_dt = utc_now()
        triggered_iso = iso_utc(now_dt)
        expires_iso = iso_utc(now_dt + timedelta(seconds=self.DOORBELL_CALL_TTL_SEC))
        call_id = secrets.token_hex(12)
        ws_epoch = str(getattr(self.ws_client, "connect_count", 0))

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
        )

        media_item: dict[str, Any] | None = None
        desc = _extract_raw_media_descriptor(raw_event)
        if desc["image_uri"] or desc["media_uri"] or desc["stream_id"]:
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
                    ),
                    timeout=self.LIVE_DOORBELL_MEDIA_TIMEOUT_SEC + 0.5,
                )
            except Exception as exc:
                logger.debug("live doorbell media fetch skipped: %s", type(exc).__name__)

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
            enriched.append(
                {
                    **ev,
                    "media_id": mid,
                    "snapshot_url": f"/api/lock/media/{mid}" if mid else None,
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

    # --- LOCK-P4: Visitor Media & Settings Public API ---

    def list_visitor_media(
        self,
        device_id: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> dict[str, Any]:
        rows, total = self.store.list_media(device_id=device_id, limit=limit, offset=offset)
        media_cfg = self.store.get_media_settings()
        return {
            "items": [format_media_item(r) for r in rows],
            "total": total,
            "retention_days": media_cfg["retention_days"],
            "rotation": media_cfg["rotation"],
        }

    def get_media_file(self, media_id: str) -> tuple[bytes, str] | None:
        return self.media.read_media_bytes(media_id)

    def delete_media(self, media_id: str) -> bool:
        return self.media.delete_media(media_id)

    def get_media_settings(self) -> dict[str, Any]:
        return self.store.get_media_settings()

    def update_media_settings(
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
                raise ValueError("retention_days 必须为 7、14 或 30")
            retention_days = int(retention_days)

        updated = self.store.update_media_settings(rotation=rotation, retention_days=retention_days)
        purged = self.media.enforce_retention(retention_days=updated["retention_days"])
        return {
            **updated,
            "purged_count": purged,
        }

    # --- LOCK-P4: Doorbell Call Public API ---

    @staticmethod
    def _format_call(row: dict[str, Any], *, now_dt: datetime | None = None) -> dict[str, Any]:
        ref_dt = now_dt or utc_now()
        exp_dt = parse_iso_dt(row.get("expires_at"))
        remaining = max(0, int((exp_dt - ref_dt).total_seconds())) if exp_dt is not None else 0
        mid = row.get("media_id")
        return {
            "call_id": row["call_id"],
            "device_id": row["device_id"],
            "device_name": row["device_name"],
            "event_id": row.get("event_id"),
            "state": row["state"],
            "triggered_at": row["triggered_at"],
            "expires_at": row["expires_at"],
            "remaining_seconds": remaining if row["state"] == "ringing" else 0,
            "resolved_at": row.get("resolved_at"),
            "resolution": row.get("resolution"),
            "handled_by": row.get("handled_by"),
            "media_id": mid,
            "snapshot_url": f"/api/lock/media/{mid}" if mid else None,
            "snapshot_captured_at": row.get("snapshot_captured_at"),
            "remote_unlock_allowed": False,
            "remote_unlock_reason": _P4_REMOTE_UNLOCK_REASON,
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

    def get_active_call(self) -> dict[str, Any]:
        now_dt = utc_now()
        now_iso = iso_utc(now_dt)
        expired_calls = self.store.expire_stale_calls(now_iso)
        for expired in expired_calls:
            self._emit_call_resolved(expired, resolution="expired", handled_by="")

        active = self.store.get_active_call(now_iso)
        if active is None:
            return {
                "active": False,
                "call": None,
                "remote_unlock_allowed": False,
                "remote_unlock_reason": _P4_REMOTE_UNLOCK_REASON,
            }
        return {
            "active": True,
            "call": self._format_call(active, now_dt=now_dt),
            "remote_unlock_allowed": False,
            "remote_unlock_reason": _P4_REMOTE_UNLOCK_REASON,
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

    def ws_health_report(self, *, limit: int = 50) -> dict[str, Any]:
        return {
            "ok": True,
            "status": self.ws_client.health_snapshot(),
            "history": self.store.list_ws_health(limit=limit),
        }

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

    def status_snapshot(self) -> dict[str, Any]:
        saved = self._vault.load()
        devices = self.list_devices()
        return {
            "ok": True,
            "read_only": True,
            "authorized": self.is_authorized(),
            "masked_phone": mask_phone(saved.get("identifier")) if saved else "",
            "device_count": len(devices),
            "devices": devices,
            "ws": self.ws_client.health_snapshot(),
            "last_sync_at": self._last_sync_at,
            "last_sync_error": self._last_sync_error,
            "alerts": self.evaluate_alerts(),
            "active_call": self.get_active_call(),
            "media_settings": self.get_media_settings(),
        }

    def get_overview(self) -> dict[str, Any]:
        return self.status_snapshot()
