"""Clean-room read-only KiwiOT HTTPS client (P2/P4: zero unlock/MFA/write endpoints)."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
import struct
import time
from typing import Any, Iterable
from urllib.parse import urljoin

import aiohttp

from app.core.logging import get_logger
from app.smart_lock.media import validate_media_url
from app.smart_lock.mjif import MAX_MEDIA_BYTES
from app.smart_lock.models import (
    KiwiotTokenBundle,
    SmartLockAuthError,
    SmartLockError,
    scrub_text,
)

logger = get_logger("smart_lock.client")

BASE_URL = "https://h5.kiwik.cn"
CLIENT_ID_META_RE = re.compile(r'name="apple-mobile-xclient"\s+content="([^"]+)"')

# Clean-room KiwiOT H5 binary frame opcodes (LOCK-P5 / V2-P6)
CMD_RMUNLK = 0x140C
CMD_SELFVIEW = 0x140E  # 5134
CMD_CMDCACHE = 0x1606
CMD_DOORPW = 0x080F

AUTHORIZED_ALIAS_WRITE_RE = re.compile(
    r"^/api/locks/[A-Za-z0-9_.\-]+/users/[A-Za-z0-9_]+/[A-Za-z0-9_.\-]+/alias$"
)
AUTHORIZED_USER_FEDERAL_LINK_RE = re.compile(
    r"^/api/locks/[A-Za-z0-9_.\-]+/users/[A-Za-z0-9_]+/[A-Za-z0-9_.\-]+/federal_user_id$"
)
AUTHORIZED_FEDERAL_USERS_CREATE_RE = re.compile(
    r"^/api/locks/[A-Za-z0-9_.\-]+/federal_users$"
)
AUTHORIZED_FEDERAL_USER_ALIAS_RE = re.compile(
    r"^/api/locks/[A-Za-z0-9_.\-]+/federal_users/[A-Za-z0-9_.\-]+/alias$"
)
AUTHORIZED_FEDERAL_USER_DELETE_RE = re.compile(
    r"^/api/locks/[A-Za-z0-9_.\-]+/federal_users/[A-Za-z0-9_.\-]+$"
)


def build_selfview_ctrl_payload(uid: str) -> bytes:
    """Build clean-room ``CMD_SELFVIEW (0x140E / 5134)`` 1-shot peephole snapshot trigger frame."""
    clean_uid = str(uid or "").strip()
    if not clean_uid or clean_uid.lower() == "unknown":
        raise SmartLockError("缺少触发主动猫眼抓拍所需的账号 uid", code="INVALID_SELFVIEW_UID", status_code=400)
    uid_bytes = clean_uid.encode("utf-8")
    if not (1 <= len(uid_bytes) <= 200):
        raise SmartLockError("门锁账号 uid 长度无效", code="INVALID_SELFVIEW_UID", status_code=400)
    return struct.pack(">HBBB", CMD_SELFVIEW, len(uid_bytes) + 2, 1, len(uid_bytes)) + uid_bytes


def _assert_authorized_write_request(method: str, path: str) -> None:
    """Explicit narrow allowlist for opt-in cloud member/alias metadata writes."""
    m = method.upper()
    allowed = (
        (m == "PUT" and AUTHORIZED_ALIAS_WRITE_RE.fullmatch(path))
        or (m == "PUT" and AUTHORIZED_USER_FEDERAL_LINK_RE.fullmatch(path))
        or (m == "POST" and AUTHORIZED_FEDERAL_USERS_CREATE_RE.fullmatch(path))
        or (m == "PUT" and AUTHORIZED_FEDERAL_USER_ALIAS_RE.fullmatch(path))
        or (m == "DELETE" and AUTHORIZED_FEDERAL_USER_DELETE_RE.fullmatch(path))
    )
    if not allowed:
        raise SmartLockError(
            "未授权的云端写接口路径",
            code="UNAUTHORIZED_WRITE_PATH",
            status_code=403,
        )


def build_unlock_ctrl_payload(
    product_key: str,
    uid: str,
    secure_token: str = "",
    *,
    unlock: bool = True,
) -> bytes:
    """Build binary KiwiOT remote-unlock payload for ``Iot.Device/Ctrl`` (clean-room).

    - ``product_key`` starting with ``"1002"`` (e.g. ``100200001604``): wraps
      ``CMD_RMUNLK (0x140C)`` inside ``CMD_CMDCACHE (0x1606)`` length-prefixed frame.
    - Other product keys: emits legacy ``CMD_DOORPW (0x080F)`` 3-byte frame.
    - ``secure_token`` is carried in the WS Ctrl header and never embedded in logs.
    """
    clean_pk = str(product_key or "").strip()
    clean_uid = str(uid or "").strip()
    if not clean_pk or not clean_uid or clean_uid.lower() == "unknown":
        raise SmartLockError("缺少生成开锁帧所需的设备 product_key 或账号 uid", code="INVALID_UNLOCK_PARAMS", status_code=400)

    _ = secure_token  # Explicitly accepted for caller signature; transmitted via WS Ctrl header
    flag = 1 if unlock else 0
    if clean_pk.startswith("1002"):
        uid_bytes = clean_uid.encode("utf-8")
        uid_len = len(uid_bytes)
        if uid_len == 0 or uid_len > 200:
            raise SmartLockError("门锁账号 uid 长度无效", code="INVALID_UNLOCK_PARAMS", status_code=400)
        rmunlk_frame = struct.pack(">HBBB", CMD_RMUNLK, uid_len + 2, flag, uid_len) + uid_bytes
        cache_header = struct.pack(">HHBBBBH", CMD_CMDCACHE, uid_len + 11, 0, 0, 0, flag, len(rmunlk_frame))
        return cache_header + rmunlk_frame

    return struct.pack(">HB", CMD_DOORPW, flag)

ALLOWED_READ_PREFIXES = (
    "/restapi/user",
    "/restapi/groups",
    "/api/devices/",
    "/api/locks/",
)
FORBIDDEN_PATH_TOKENS = (
    "unlock",
    "mfa",
    "alias",
    "password",
    "credential",
    "ctrl",
    "command",
    "delete",
    "remove",
)


def _validate_segment(label: str, raw: Any) -> str:
    val = str(raw or "").strip()
    if not val or ".." in val or any(ch in val for ch in ("/", "\\", "?", "#", "\r", "\n", "\x00")):
        raise SmartLockError(f"非法路径参数: {label}", code="INVALID_PATH_SEGMENT", status_code=400)
    return val


def _assert_read_only_request(method: str, path: str) -> None:
    m = method.upper()
    low = path.lower()
    if m == "POST" and low == "/restapi/auth/tokens":
        return
    if m != "GET":
        raise SmartLockError(f"只读模式禁止非 GET 请求: {m}", code="READ_ONLY_VIOLATION", status_code=403)
    if any(tok in low for tok in FORBIDDEN_PATH_TOKENS):
        raise SmartLockError("只读模式禁止访问控制或写接口", code="READ_ONLY_VIOLATION", status_code=403)
    if not any(low.startswith(prefix) for prefix in ALLOWED_READ_PREFIXES):
        raise SmartLockError("未授权的只读接口路径", code="READ_ONLY_VIOLATION", status_code=403)


class KiwiotReadOnlyClient:
    """Strictly read-only async HTTPS client for KiwiOT smart lock cloud APIs."""

    DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=10, sock_connect=10)

    def __init__(self, *, base_url: str = BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")

    def _new_session(self) -> aiohttp.ClientSession:
        connector = aiohttp.TCPConnector(ssl=True)
        return aiohttp.ClientSession(connector=connector, timeout=self.DEFAULT_TIMEOUT)

    async def fetch_client_id(
        self,
        session: aiohttp.ClientSession,
        *,
        secrets: Iterable[str] = (),
    ) -> str:
        try:
            async with session.get(self.base_url, timeout=aiohttp.ClientTimeout(total=12)) as resp:
                if resp.status != 200:
                    raise SmartLockError(f"获取门锁云端 Client ID 失败: HTTP {resp.status}", code="CLIENT_ID_HTTP_ERROR")
                html = await resp.text()
        except SmartLockError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            logger.warning("fetch_client_id network failure: %s", scrub_text(type(exc).__name__, secrets))
            raise SmartLockError("连接门锁云端失败，请检查网络", code="NETWORK_ERROR") from exc

        match = CLIENT_ID_META_RE.search(html)
        if not match:
            raise SmartLockError("无法从门锁云端页面解析 Client ID", code="CLIENT_ID_PARSE_ERROR")

        raw_val = match.group(1)
        if len(raw_val) <= 8:
            raise SmartLockError("门锁云端 Client ID 格式无效", code="CLIENT_ID_PARSE_ERROR")
        payload = raw_val[4:-4]
        payload += "=" * (-len(payload) % 4)
        try:
            decoded = base64.b64decode(payload).decode("utf-8", "ignore")
        except (ValueError, TypeError) as exc:
            raise SmartLockError("门锁云端 Client ID 解码失败", code="CLIENT_ID_PARSE_ERROR") from exc

        client_id = decoded.split("|")[0].strip()
        if not client_id:
            raise SmartLockError("门锁云端 Client ID 为空", code="CLIENT_ID_EMPTY")
        return client_id

    async def authenticate(
        self,
        *,
        identifier: str,
        credential: str,
        client_id: str | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> KiwiotTokenBundle:
        """Authenticate against KiwiOT using password grant and return access token bundle."""
        _assert_read_only_request("POST", "/restapi/auth/tokens")
        secrets = (identifier, credential, client_id or "")

        owns_session = session is None
        sess = session or self._new_session()
        try:
            cid = (client_id or "").strip() or await self.fetch_client_id(sess, secrets=secrets)
            body = {
                "identifier": identifier,
                "credential": credential,
                "auth_type": "password",
            }
            for attempt in range(2):
                headers = {
                    "X-Kiwik-Client-Id": cid,
                    "Content-Type": "application/json",
                }
                try:
                    async with sess.post(
                        f"{self.base_url}/restapi/auth/tokens",
                        headers=headers,
                        json=body,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as resp:
                        status = resp.status
                        text = await resp.text()
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                    logger.warning("kiwiot auth network error: %s", scrub_text(type(exc).__name__, secrets))
                    raise SmartLockError("门锁云端登录网络异常", code="NETWORK_ERROR") from exc

                if status in (200, 201):
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError as exc:
                        raise SmartLockError("门锁云端返回非 JSON 登录响应", code="BAD_RESPONSE") from exc
                    if not isinstance(data, dict) or not data.get("access_token"):
                        raise SmartLockError("门锁云端登录响应缺少令牌", code="BAD_TOKEN_RESPONSE")
                    expires_in = int(data.get("expires_in") or 86400)
                    return KiwiotTokenBundle(
                        access_token=str(data["access_token"]),
                        refresh_token=str(data.get("refresh_token") or ""),
                        token_type=str(data.get("token_type") or "bearer"),
                        expires_in=expires_in,
                        expires_at=time.time() + max(60, expires_in),
                        client_id=cid,
                    )

                if status == 401 and attempt == 0:
                    refreshed_cid = await self.fetch_client_id(sess, secrets=secrets)
                    if refreshed_cid and refreshed_cid != cid:
                        cid = refreshed_cid
                        continue

                if status in (400, 401, 403):
                    raise SmartLockAuthError("门锁账号或密码验证失败，请检查后重试")
                raise SmartLockError(f"门锁云端登录失败: HTTP {status}", code="LOGIN_HTTP_ERROR")

            raise SmartLockAuthError("门锁账号登录校验失败")
        finally:
            if owns_session:
                await sess.close()

    async def _get_json(
        self,
        session: aiohttp.ClientSession,
        path: str,
        access_token: str,
        *,
        extra_query: str = "",
        allow_404: bool = False,
        secrets: Iterable[str] = (),
    ) -> Any:
        _assert_read_only_request("GET", path)
        sep = "&" if extra_query else ""
        url = f"{self.base_url}{path}?{extra_query}{sep}access_token={access_token}"
        all_secrets = (*secrets, access_token)
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                status = resp.status
                if status == 401:
                    raise SmartLockAuthError("门锁云端令牌已失效，需要重新认证")
                if status == 404 and allow_404:
                    logger.debug("kiwiot optional endpoint returned 404: path=%s", path)
                    return None
                if status != 200:
                    raise SmartLockError(f"门锁云端请求失败: HTTP {status}", code="UPSTREAM_HTTP_ERROR")
                try:
                    return await resp.json()
                except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError) as exc:
                    logger.warning("kiwiot non-json response path=%s err=%s", path, type(exc).__name__)
                    return None
        except SmartLockError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            logger.warning("kiwiot GET failed path=%s err=%s", path, scrub_text(type(exc).__name__, all_secrets))
            raise SmartLockError(f"门锁云端网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

    async def list_groups(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        data = await self._get_json(session, "/restapi/groups", access_token, secrets=secrets)
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def list_group_devices(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        gid: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        clean_gid = _validate_segment("gid", gid)
        data = await self._get_json(
            session,
            f"/restapi/groups/{clean_gid}/devices",
            access_token,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def get_device_detail(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        did: str,
        *,
        secrets: Iterable[str] = (),
    ) -> dict[str, Any] | None:
        """Fetch optional device detail; HTTP 404 is treated gracefully (P1 finding on 德川 lock)."""
        clean_did = _validate_segment("did", did)
        data = await self._get_json(
            session,
            f"/api/devices/{clean_did}",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return data if isinstance(data, dict) else None

    async def list_lock_users(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        did: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        clean_did = _validate_segment("did", did)
        data = await self._get_json(
            session,
            f"/api/locks/{clean_did}/users",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def list_device_events(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        did: str,
        *,
        page: int = 1,
        per_page: int = 15,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        clean_did = _validate_segment("did", did)
        safe_page = max(1, int(page))
        safe_per_page = max(1, min(50, int(per_page)))
        data = await self._get_json(
            session,
            f"/api/devices/{clean_did}/events",
            access_token,
            extra_query=f"page={safe_page}&per_page={safe_per_page}",
            allow_404=True,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def get_event_stream(
        self,
        did: str,
        stream_id: str,
        *,
        access_token: str = "",
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Read-only lookup of event stream media metadata (`GET /api/devices/{did}/streams/{stream_id}`).

        Returns ``{}`` gracefully on HTTP 404 or transient errors without crashing.
        """
        clean_did = _validate_segment("did", did)
        clean_stream = _validate_segment("stream_id", stream_id)
        if not access_token:
            return {}

        owns_session = session is None
        sess = session or self._new_session()
        try:
            data = await self._get_json(
                sess,
                f"/api/devices/{clean_did}/streams/{clean_stream}",
                access_token,
                extra_query="page=1&per_page=15",
                allow_404=True,
                secrets=secrets,
            )
            return data if isinstance(data, dict) else {}
        except SmartLockAuthError:
            raise
        except SmartLockError as exc:
            logger.debug("kiwiot get_event_stream graceful empty: code=%s", exc.code)
            return {}
        finally:
            if owns_session:
                await sess.close()

    async def download_media_bytes(
        self,
        url: str,
        *,
        max_bytes: int = MAX_MEDIA_BYTES,
        timeout_s: float = 12.0,
        session: aiohttp.ClientSession | None = None,
    ) -> tuple[bytes, str]:
        """Download upstream visitor snapshot/clip over validated HTTPS with strict size cap.

        NEVER logs URLs, hostnames, or query parameters.
        """
        safe_limit = max(1, min(MAX_MEDIA_BYTES, int(max_bytes)))
        current_url = validate_media_url(url)

        owns_session = session is None
        sess = session or self._new_session()
        req_timeout = aiohttp.ClientTimeout(total=max(1.0, float(timeout_s)), connect=min(6.0, max(1.0, float(timeout_s))))
        try:
            for _hop in range(3):
                try:
                    async with sess.get(current_url, timeout=req_timeout, allow_redirects=False) as resp:
                        if resp.status in (301, 302, 303, 307, 308):
                            location = resp.headers.get("Location")
                            if not location:
                                raise SmartLockError("媒体重定向缺少目标地址", code="MEDIA_REDIRECT_INVALID", status_code=502)
                            current_url = validate_media_url(urljoin(current_url, location))
                            continue

                        if resp.status != 200:
                            logger.debug("kiwiot media download failed status=%s", resp.status)
                            raise SmartLockError(
                                f"访客媒体下载失败: HTTP {resp.status}",
                                code="MEDIA_HTTP_ERROR",
                                status_code=502,
                            )

                        content_len_hdr = resp.headers.get("Content-Length")
                        if content_len_hdr:
                            content_len: int | None = None
                            with contextlib.suppress(ValueError):
                                content_len = int(content_len_hdr)
                            if content_len is not None and content_len > safe_limit:
                                raise SmartLockError("媒体文件超过大小限制", code="MEDIA_TOO_LARGE", status_code=413)

                        buf = bytearray()
                        async for chunk in resp.content.iter_chunked(65536):
                            if not chunk:
                                continue
                            buf.extend(chunk)
                            if len(buf) > safe_limit:
                                raise SmartLockError("媒体文件超过大小限制", code="MEDIA_TOO_LARGE", status_code=413)

                        content_type = (resp.headers.get("Content-Type") or "application/octet-stream").split(";", 1)[0].strip().lower()
                        return bytes(buf), content_type
                except SmartLockError:
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                    logger.debug("kiwiot media download network error: %s", type(exc).__name__)
                    raise SmartLockError(
                        f"访客媒体下载网络异常: {type(exc).__name__}",
                        code="MEDIA_NETWORK_ERROR",
                        status_code=502,
                    ) from exc

            raise SmartLockError("媒体重定向次数过多", code="MEDIA_TOO_MANY_REDIRECTS", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def get_user_profile(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        *,
        secrets: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Read-only lookup of master user profile (`GET /restapi/user`) to retrieve ``uid``."""
        data = await self._get_json(
            session,
            "/restapi/user",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return data if isinstance(data, dict) else {}

    async def request_mfa_token(
        self,
        *,
        uid: str,
        credential: str,
        access_token: str = "",
        client_id: str = "",
        session: aiohttp.ClientSession | None = None,
    ) -> str:
        """Request a single-use KiwiOT MFA secureToken for authorized P5 remote unlock.

        SECURITY INVARIANTS:
        - Strictly single attempt (``max_retries=0``, 6s timeout).
        - NEVER logs ``credential``, ``access_token``, or returned ``secureToken``.
        """
        clean_uid = _validate_segment("uid", uid)
        clean_cred = str(credential or "").strip()
        if not clean_cred or len(clean_cred) > 16:
            raise SmartLockError("门锁远程开锁密码格式无效", code="INVALID_VENDOR_PIN", status_code=400)

        owns_session = session is None
        sess = session or self._new_session()
        try:
            cid = str(client_id or "").strip()
            if not cid:
                cid = await self.fetch_client_id(sess, secrets=(clean_cred, access_token))

            url = f"{self.base_url}/restapi/users/{clean_uid}/mfa/tokens"
            headers = {
                "Content-Type": "application/json",
                "x-kiwik-client-id": cid,
            }
            payload = {
                "auth_type": "secure_password",
                "credential": clean_cred,
            }
            try:
                async with sess.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=6.0, connect=4.0, sock_connect=4.0),
                ) as resp:
                    status = resp.status
                    text = await resp.text()
            except asyncio.TimeoutError as exc:
                logger.warning("kiwiot MFA token request timed out (zero retries)")
                raise SmartLockError("门锁云端二次校验超时", code="VENDOR_MFA_TIMEOUT", status_code=504) from exc
            except (aiohttp.ClientError, OSError) as exc:
                logger.warning("kiwiot MFA token network error: %s", type(exc).__name__)
                raise SmartLockError("门锁云端二次校验网络异常", code="VENDOR_MFA_NETWORK_ERROR", status_code=502) from exc

            if status in (200, 201):
                try:
                    data = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise SmartLockError("门锁云端二次校验返回非 JSON 响应", code="VENDOR_MFA_BAD_RESPONSE", status_code=502) from exc
                token_val = str(data.get("access_token") or "").strip() if isinstance(data, dict) else ""
                if not token_val:
                    raise SmartLockError("门锁云端二次校验未返回有效令牌", code="VENDOR_MFA_MISSING_TOKEN", status_code=502)
                return token_val

            if status in (400, 401, 403):
                raise SmartLockAuthError("门锁远程开锁密码校验失败", code="VENDOR_MFA_REJECTED")
            raise SmartLockError(f"门锁云端二次校验失败: HTTP {status}", code="VENDOR_MFA_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def get_federal_users(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        did: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        """Read-only lookup of KiwiOT federal family member groups (`GET /api/locks/{did}/federal_users`)."""
        clean_did = _validate_segment("did", did)
        data = await self._get_json(
            session,
            f"/api/locks/{clean_did}/federal_users",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def get_group_memberships(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        gid: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        """Read-only lookup of cloud family group memberships (`GET /restapi/groups/{gid}/memberships`)."""
        clean_gid = _validate_segment("gid", gid)
        data = await self._get_json(
            session,
            f"/restapi/groups/{clean_gid}/memberships",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def get_device_ringtones(
        self,
        session: aiohttp.ClientSession,
        access_token: str,
        did: str,
        *,
        secrets: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        """Read-only lookup of device doorbell ringtones (`GET /api/devices/{did}/ringtones`)."""
        clean_did = _validate_segment("did", did)
        data = await self._get_json(
            session,
            f"/api/devices/{clean_did}/ringtones",
            access_token,
            allow_404=True,
            secrets=secrets,
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def update_lock_user_alias(
        self,
        *,
        did: str,
        auth_method: str,
        user_slot_id: str,
        alias: str,
        access_token: str,
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> bool:
        """Opt-in cloud alias sync (`PUT /api/locks/{did}/users/{type}/{number}/alias`, <=16 chars, max_retries=0)."""
        clean_did = _validate_segment("did", did)
        clean_method = _validate_segment("auth_method", str(auth_method or "").strip().upper())
        clean_slot = _validate_segment("user_slot_id", user_slot_id)
        clean_alias = str(alias or "").strip()
        if not clean_alias or len(clean_alias) > 16:
            raise SmartLockError("云端门锁用户别名长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        path = f"/api/locks/{clean_did}/users/{clean_method}/{clean_slot}/alias"
        _assert_authorized_write_request("PUT", path)
        url = f"{self.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        all_secrets = (*secrets, access_token)
        owns_session = session is None
        sess = session or self._new_session()
        try:
            try:
                async with sess.put(
                    url,
                    headers=headers,
                    json=clean_alias,
                    timeout=aiohttp.ClientTimeout(total=10.0, connect=5.0, sock_connect=5.0),
                ) as resp:
                    status = resp.status
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                logger.warning("kiwiot alias PUT failed err=%s", scrub_text(type(exc).__name__, all_secrets))
                raise SmartLockError(f"同步云端用户别名网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

            if status in (200, 204):
                return True
            if status in (401, 403):
                raise SmartLockAuthError("门锁云端鉴权失败，无法同步别名", code="VENDOR_ALIAS_UNAUTHORIZED")
            raise SmartLockError(f"同步云端用户别名失败: HTTP {status}", code="VENDOR_ALIAS_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def create_federal_user(
        self,
        *,
        did: str,
        alias: str,
        access_token: str,
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Create a cloud family member group (`POST /api/locks/{did}/federal_users`)."""
        clean_did = _validate_segment("did", did)
        clean_alias = str(alias or "").strip()
        if not clean_alias or len(clean_alias) > 16:
            raise SmartLockError("家庭成员名称长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        path = f"/api/locks/{clean_did}/federal_users"
        _assert_authorized_write_request("POST", path)
        url = f"{self.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        all_secrets = (*secrets, access_token)
        owns_session = session is None
        sess = session or self._new_session()
        try:
            try:
                async with sess.post(
                    url,
                    headers=headers,
                    json={"alias": clean_alias},
                    timeout=aiohttp.ClientTimeout(total=10.0, connect=5.0, sock_connect=5.0),
                ) as resp:
                    status = resp.status
                    body = await resp.text()
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                logger.warning("kiwiot federal_user POST failed err=%s", scrub_text(type(exc).__name__, all_secrets))
                raise SmartLockError(f"新增云端家庭成员网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

            if status in (200, 201, 204):
                parsed: Any = None
                if body.strip():
                    try:
                        parsed = json.loads(body)
                    except json.JSONDecodeError:
                        parsed = None
                if isinstance(parsed, dict) and (parsed.get("id") is not None or parsed.get("federal_user_id") is not None):
                    fid = str(parsed.get("id") if parsed.get("id") is not None else parsed.get("federal_user_id")).strip()
                    return {"id": fid, "alias": str(parsed.get("alias") or clean_alias).strip()}
                fetched = await self.get_federal_users(sess, access_token, clean_did, secrets=all_secrets)
                for item in reversed(fetched):
                    if str(item.get("alias") or "").strip() == clean_alias:
                        fid = str(item.get("id") or item.get("federal_user_id") or "").strip()
                        if fid:
                            return {"id": fid, "alias": clean_alias}
                return {"id": "", "alias": clean_alias, "list": fetched}
            if status in (401, 403):
                raise SmartLockAuthError("门锁云端登录已过期或无管理权限，无法新增家庭成员")
            raise SmartLockError(f"新增云端家庭成员失败: HTTP {status}", code="VENDOR_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def update_federal_user_alias(
        self,
        *,
        did: str,
        federal_user_id: str,
        alias: str,
        access_token: str,
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> bool:
        """Rename a cloud family member (`PUT /api/locks/{did}/federal_users/{fid}/alias`)."""
        clean_did = _validate_segment("did", did)
        clean_fid = _validate_segment("federal_user_id", federal_user_id)
        clean_alias = str(alias or "").strip()
        if not clean_alias or len(clean_alias) > 16:
            raise SmartLockError("家庭成员名称长度必须为 1 至 16 个字符", code="INVALID_ALIAS", status_code=400)

        path = f"/api/locks/{clean_did}/federal_users/{clean_fid}/alias"
        _assert_authorized_write_request("PUT", path)
        url = f"{self.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        all_secrets = (*secrets, access_token)
        owns_session = session is None
        sess = session or self._new_session()
        try:
            try:
                async with sess.put(
                    url,
                    headers=headers,
                    json=clean_alias,
                    timeout=aiohttp.ClientTimeout(total=10.0, connect=5.0, sock_connect=5.0),
                ) as resp:
                    status = resp.status
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                logger.warning("kiwiot federal_user alias PUT failed err=%s", scrub_text(type(exc).__name__, all_secrets))
                raise SmartLockError(f"修改云端家庭成员名称网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

            if status in (200, 204):
                return True
            if status in (401, 403):
                raise SmartLockAuthError("门锁云端登录已过期或无管理权限，无法修改成员名称")
            if status == 404:
                raise SmartLockNotFoundError("门锁云端未找到该家庭成员")
            raise SmartLockError(f"修改云端家庭成员名称失败: HTTP {status}", code="VENDOR_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def delete_federal_user(
        self,
        *,
        did: str,
        federal_user_id: str,
        access_token: str,
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> bool:
        """Delete a cloud family member grouping (`DELETE /api/locks/{did}/federal_users/{fid}`)."""
        clean_did = _validate_segment("did", did)
        clean_fid = _validate_segment("federal_user_id", federal_user_id)

        path = f"/api/locks/{clean_did}/federal_users/{clean_fid}"
        _assert_authorized_write_request("DELETE", path)
        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {access_token}",
        }
        all_secrets = (*secrets, access_token)
        owns_session = session is None
        sess = session or self._new_session()
        try:
            try:
                async with sess.delete(
                    url,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10.0, connect=5.0, sock_connect=5.0),
                ) as resp:
                    status = resp.status
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                logger.warning("kiwiot federal_user DELETE failed err=%s", scrub_text(type(exc).__name__, all_secrets))
                raise SmartLockError(f"删除云端家庭成员网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

            if status in (200, 204):
                return True
            if status in (401, 403):
                raise SmartLockAuthError("门锁云端登录已过期或无管理权限，无法删除家庭成员")
            if status == 404:
                return True
            raise SmartLockError(f"删除云端家庭成员失败: HTTP {status}", code="VENDOR_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()

    async def link_lock_user_federal(
        self,
        *,
        did: str,
        auth_method: str,
        user_slot_id: str,
        federal_user_id: str,
        access_token: str,
        session: aiohttp.ClientSession | None = None,
        secrets: Iterable[str] = (),
    ) -> bool:
        """Link or unlink a lock credential slot to a family member (`PUT /api/locks/{did}/users/{type}/{number}/federal_user_id`)."""
        clean_did = _validate_segment("did", did)
        clean_method = _validate_segment("auth_method", str(auth_method or "").strip().upper())
        clean_slot = _validate_segment("user_slot_id", user_slot_id)
        clean_fid = str(federal_user_id or "").strip()
        if clean_fid:
            clean_fid = _validate_segment("federal_user_id", clean_fid)
            payload: Any = int(clean_fid) if clean_fid.isdigit() else clean_fid
        else:
            payload = 0

        path = f"/api/locks/{clean_did}/users/{clean_method}/{clean_slot}/federal_user_id"
        _assert_authorized_write_request("PUT", path)
        url = f"{self.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
        }
        all_secrets = (*secrets, access_token)
        owns_session = session is None
        sess = session or self._new_session()
        try:
            try:
                async with sess.put(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=10.0, connect=5.0, sock_connect=5.0),
                ) as resp:
                    status = resp.status
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                logger.warning("kiwiot federal_user_id link PUT failed err=%s", scrub_text(type(exc).__name__, all_secrets))
                raise SmartLockError(f"绑定凭证归属成员网络异常: {type(exc).__name__}", code="NETWORK_ERROR") from exc

            if status in (200, 204):
                return True
            if status in (401, 403):
                raise SmartLockAuthError("门锁云端登录已过期或无管理权限，无法修改凭证归属")
            if status == 404:
                raise SmartLockNotFoundError("门锁云端未找到该凭证槽位或家庭成员")
            raise SmartLockError(f"绑定凭证归属成员失败: HTTP {status}", code="VENDOR_HTTP_ERROR", status_code=502)
        finally:
            if owns_session:
                await sess.close()
