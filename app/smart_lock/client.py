"""Clean-room read-only KiwiOT HTTPS client (P2: zero unlock/MFA/write endpoints)."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from typing import Any, Iterable

import aiohttp

from app.core.logging import get_logger
from app.smart_lock.models import (
    KiwiotTokenBundle,
    SmartLockAuthError,
    SmartLockError,
    scrub_text,
)

logger = get_logger("smart_lock.client")

BASE_URL = "https://h5.kiwik.cn"
CLIENT_ID_META_RE = re.compile(r'name="apple-mobile-xclient"\s+content="([^"]+)"')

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
