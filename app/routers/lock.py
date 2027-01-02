"""Smart Lock Center API routes (LOCK-P2 read-only, LOCK-P4 media/call, LOCK-P5 authorized remote unlock)."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket
from pydantic import BaseModel, Field

from app import admin_identity, admin_policy
from app.core import auth
from app.core.container import container
from app.core.logging import get_logger
from app.smart_lock import SmartLockError, SmartLockService, smart_lock_service
from app.smart_lock.unlock_security import is_family_admin_principal

logger = get_logger("smart_lock.router")
router = APIRouter(prefix="/api/lock", tags=["lock"])


def _svc() -> SmartLockService:
    svc = getattr(container, "smart_lock", None)
    return svc if svc is not None else smart_lock_service


def _handle(exc: Exception) -> None:
    if isinstance(exc, SmartLockError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.warning("smart_lock API unexpected error: %s", type(exc).__name__)
    raise HTTPException(status_code=500, detail=f"智能门锁服务异常: {type(exc).__name__}") from exc


def require_interactive_lock_session(request: Request) -> dict[str, Any]:
    """Strict interactive browser session guard for high-risk lock endpoints (LOCK-P5 / V2-P2).

    - Explicitly rejects X-Api-Token / Authorization: Bearer static tokens.
    - Requires a real HttpOnly browser session cookie and a valid non-empty principal id
      (including single-password admin ``legacy`` sessions authenticated via browser cookie).
    - Enforces strict same-origin / Sec-Fetch-Site CSRF verification even on GET/POST/PUT/DELETE.
    """
    if request.headers.get("x-api-token") or request.headers.get("authorization"):
        raise HTTPException(
            status_code=403,
            detail="门锁高危操作禁止使用静态 API Token，请使用浏览器登录会话",
        )
    cookie_val = request.cookies.get(auth.SESSION_COOKIE)
    principal = getattr(request.state, "principal", None)
    if not cookie_val or not isinstance(principal, dict) or not str(principal.get("id") or "").strip():
        raise HTTPException(
            status_code=403,
            detail="门锁高危操作需要有效的交互式登录会话",
        )
    auth.require_same_origin(request)
    if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        site = request.headers.get("sec-fetch-site")
        if site is not None and site.strip().lower() not in {"same-origin", "none"}:
            raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    return principal


def _principal_from_request(request: Request) -> dict[str, Any]:
    principal = getattr(request.state, "principal", None)
    return principal if isinstance(principal, dict) else {}


def _request_meta(request: Request) -> tuple[str, str]:
    surface = (request.headers.get("x-control-surface") or "").strip()[:32]
    client_ip = auth._client_address(request)
    return surface, client_ip


def _origin_and_rp_id(request: Request) -> tuple[str, str]:
    origin_hdr = (request.headers.get("origin") or "").strip()
    if origin_hdr:
        parts = urlsplit(origin_hdr)
        if parts.scheme in {"http", "https"} and parts.hostname:
            port_part = f":{parts.port}" if parts.port is not None else ""
            return f"{parts.scheme.lower()}://{parts.hostname.lower()}{port_part}", parts.hostname.lower()
    scheme = "https" if auth._secure_cookie(request) else "http"
    host = request.url.hostname or "localhost"
    netloc = request.url.netloc or host
    return f"{scheme}://{netloc.lower()}", host.lower()


class LockLoginRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=20)
    password: str = Field(..., min_length=1, max_length=128)
    client_id: str | None = Field(default=None, max_length=128)


class LockUserNicknameUpdateRequest(BaseModel):
    local_nickname: str = Field(..., max_length=40)


class LockSettingUpdateRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)
    value: Any
    confirm_security_downgrade: bool = False
    account_password: str = Field(default="", max_length=256)
    stepup_token: str = Field(default="", max_length=256)


class LockTempPasswordCreateRequest(BaseModel):
    passcode_type: str = Field(..., pattern=r"^(one_time|timed|periodic)$")
    label: str = Field(default="", max_length=64)
    pin: str | None = Field(default=None, min_length=6, max_length=10)
    valid_from: str | None = Field(default=None, max_length=64)
    valid_until: str | None = Field(default=None, max_length=64)
    weekdays_mask: int = Field(default=127, ge=1, le=127)
    start_hour: int = Field(default=0, ge=0, le=23)
    end_hour: int = Field(default=23, ge=0, le=23)
    vendor_pin: str = Field(default="", max_length=16)


class LockMemberWriteRequest(BaseModel):
    alias: str = Field(..., min_length=1, max_length=16)


class LockUserMemberLinkRequest(BaseModel):
    federal_user_id: str = Field(default="", max_length=64)


class LockAliasSyncRequest(BaseModel):
    alias: str | None = Field(default=None, max_length=16)


class LockLiveStartRequest(BaseModel):
    stream_id: str = Field(default="", max_length=128)


class LockLiveStopRequest(BaseModel):
    session_id: str = Field(default="", max_length=64)


def _is_same_origin_ws(websocket: WebSocket) -> bool:
    """Validate Origin header on WebSocket upgrades against host & trusted origins (CSWSH defense)."""
    site = websocket.headers.get("sec-fetch-site")
    if site is not None and site.strip().lower() not in {"same-origin", "none"}:
        return False
    origin = websocket.headers.get("origin")
    if not origin:
        return False
    parsed = auth._origin_tuple(origin)
    if parsed is None:
        return False
    forwarded_proto = websocket.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    scheme = "https" if (websocket.url.scheme == "wss" or forwarded_proto == "https") else "http"
    trusted: set[tuple[str, str, int]] = set()
    host_netloc = websocket.headers.get("host") or websocket.url.netloc
    if host_netloc:
        req_origin = auth._origin_tuple(f"{scheme}://{host_netloc}")
        if req_origin:
            trusted.add(req_origin)
    public_url = auth._env_with_fallback("SMARTHOME_PUBLIC_URL", "GREE_PUBLIC_URL").strip()
    if public_url:
        pub = auth._origin_tuple(public_url)
        if pub and pub[0] == "https":
            trusted.add(pub)
    extra_raw = auth._env_with_fallback("SMARTHOME_TRUSTED_ORIGINS", "GREE_TRUSTED_ORIGINS")
    for extra in extra_raw.split(","):
        if extra.strip():
            ex = auth._origin_tuple(extra)
            if ex:
                trusted.add(ex)
    return parsed in trusted


class LockMediaSettingsUpdateRequest(BaseModel):
    rotation: int | None = Field(default=None)
    retention_days: int | None = Field(default=None)


class LockPolicyUpdateRequest(BaseModel):
    remote_unlock_enabled: bool | None = Field(default=None)
    hardware_verified: bool | None = Field(default=None)
    call_ttl_seconds: int | None = Field(default=None, ge=30, le=90)
    cooldown_seconds: int | None = Field(default=None, ge=0, le=300)
    require_vendor_pin: bool | None = Field(default=None)


class LockGrantUpdateRequest(BaseModel):
    granted: bool
    note: str = Field(default="", max_length=120)


class LockWebAuthnRegisterBeginRequest(BaseModel):
    label: str = Field(default="", max_length=64)


class LockWebAuthnRegisterCompleteRequest(BaseModel):
    challenge_id: str = Field(..., min_length=8, max_length=128)
    label: str = Field(default="", max_length=64)
    id: str | None = Field(default=None, max_length=512)
    rawId: str | None = Field(default=None, max_length=512)
    client_data_json: str | None = Field(default=None, max_length=8192)
    attestation_object: str | None = Field(default=None, max_length=32768)
    response: dict[str, Any] | None = Field(default=None)


class LockStepupBeginRequest(BaseModel):
    method: str = Field(default="password", max_length=32)


class LockStepupVerifyRequest(BaseModel):
    method: str = Field(..., max_length=32)
    challenge_id: str = Field(default="", max_length=128)
    password: str | None = Field(default=None, max_length=128)
    credential: dict[str, Any] | None = Field(default=None)


class LockRemoteUnlockRequest(BaseModel):
    stepup_token: str = Field(default="", max_length=256)
    unlock_nonce: str = Field(..., min_length=16, max_length=256)
    vendor_pin: str = Field(default="", max_length=16)


@router.get("/status", dependencies=[Depends(auth.require_token)])
async def lock_status(request: Request) -> dict[str, Any]:
    try:
        principal = _principal_from_request(request)
        pid = str(principal.get("id") or "") or None
        return _svc().status_snapshot(principal_id=pid, principal=principal)
    except Exception as exc:
        _handle(exc)


@router.get("/devices", dependencies=[Depends(auth.require_token)])
async def lock_devices() -> dict[str, Any]:
    try:
        items = _svc().list_devices()
        return {"ok": True, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}", dependencies=[Depends(auth.require_token)])
async def lock_device_detail(device_id: str) -> dict[str, Any]:
    try:
        detail = _svc().get_device_detail(device_id)
        return {"ok": True, "device": detail}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}/events", dependencies=[Depends(auth.require_token)])
async def lock_device_events(
    device_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=5000),
    event_type: str | None = Query(default=None, max_length=64),
    include_backfill: bool = Query(default=True),
) -> dict[str, Any]:
    try:
        items = _svc().list_device_events(
            device_id,
            limit=limit,
            offset=offset,
            event_type=event_type,
            include_backfill=include_backfill,
        )
        return {"ok": True, "device_id": device_id, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}/users", dependencies=[Depends(auth.require_token)])
async def lock_device_users(device_id: str) -> dict[str, Any]:
    try:
        items = _svc().list_device_users(device_id)
        return {"ok": True, "device_id": device_id, "count": len(items), "items": items}
    except Exception as exc:
        _handle(exc)


@router.get("/health/ws", dependencies=[Depends(auth.require_token)])
async def lock_ws_health(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    try:
        return _svc().ws_health_report(limit=limit)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/login", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_auth_login(body: LockLoginRequest) -> dict[str, Any]:
    try:
        return await _svc().login(phone=body.phone, password=body.password, client_id=body.client_id)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/logout", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_auth_logout() -> dict[str, Any]:
    try:
        return await _svc().logout()
    except Exception as exc:
        _handle(exc)


@router.post("/sync", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_sync() -> dict[str, Any]:
    try:
        return await _svc().sync(source="manual", bypass_cooldown=False)
    except Exception as exc:
        _handle(exc)


@router.put(
    "/devices/{device_id}/users/{auth_method}/{user_slot_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_update_user_local_nickname(
    device_id: str,
    auth_method: str,
    user_slot_id: str,
    body: LockUserNicknameUpdateRequest,
) -> dict[str, Any]:
    """Update local-only friendly member nickname in SQLite (zero vendor cloud writes)."""
    try:
        user = _svc().update_user_local_nickname(
            device_id=device_id,
            auth_method=auth_method,
            user_slot_id=user_slot_id,
            local_nickname=body.local_nickname,
        )
        return {"ok": True, "user": user}
    except Exception as exc:
        _handle(exc)


@router.get("/media", dependencies=[Depends(auth.require_token)])
async def lock_media_list(
    device_id: str | None = Query(default=None, max_length=128),
    event_type: str | None = Query(default=None, max_length=64),
    date_from: str | None = Query(default=None, max_length=16),
    date_to: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=5000),
) -> dict[str, Any]:
    try:
        data = _svc().list_visitor_media(
            device_id=device_id,
            event_type=event_type,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
        return {"ok": True, **data}
    except Exception as exc:
        _handle(exc)


@router.get("/media/settings", dependencies=[Depends(auth.require_token)])
async def lock_media_settings_get() -> dict[str, Any]:
    try:
        return {"ok": True, **_svc().get_media_settings()}
    except Exception as exc:
        _handle(exc)


@router.put("/media/settings", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_media_settings_update(body: LockMediaSettingsUpdateRequest) -> dict[str, Any]:
    try:
        updated = await _svc().update_media_settings(
            rotation=body.rotation,
            retention_days=body.retention_days,
        )
        return {"ok": True, **updated}
    except Exception as exc:
        _handle(exc)


@router.get("/media/{media_id}", dependencies=[Depends(auth.require_token)])
async def lock_media_get(
    media_id: str,
    thumb: bool = Query(default=False),
) -> Response:
    try:
        result = _svc().get_media_file(media_id, thumb=thumb)
        if result is None:
            raise HTTPException(status_code=404, detail="抓拍图片不存在或已过期")
        raw, mime = result
        return Response(
            content=raw,
            media_type=mime,
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        _handle(exc)


@router.delete("/media/{media_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_media_delete(media_id: str) -> dict[str, Any]:
    try:
        deleted = _svc().delete_media(media_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="抓拍图片不存在或已删除")
        return {"ok": True, "media_id": media_id}
    except HTTPException:
        raise
    except Exception as exc:
        _handle(exc)


@router.get("/calls/active", dependencies=[Depends(auth.require_token)])
async def lock_calls_active(request: Request) -> dict[str, Any]:
    try:
        principal = _principal_from_request(request)
        pid = str(principal.get("id") or "") or None
        return {"ok": True, **_svc().get_active_call(principal_id=pid, principal=principal)}
    except Exception as exc:
        _handle(exc)


@router.post("/calls/{call_id}/dismiss", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def lock_call_dismiss(call_id: str, request: Request) -> dict[str, Any]:
    try:
        principal = _principal_from_request(request)
        actor_name = str(
            principal.get("display_name")
            or principal.get("username")
            or principal.get("name")
            or ""
        ).strip()
        return _svc().dismiss_call(call_id, actor_name=actor_name)
    except Exception as exc:
        _handle(exc)


@router.get("/policy", dependencies=[Depends(auth.require_token)])
async def lock_policy_get(request: Request) -> dict[str, Any]:
    try:
        principal = _principal_from_request(request)
        pid = str(principal.get("id") or "") or None
        data = _svc().get_policy(principal_id=pid, principal=principal)
        creds = _svc().list_webauthn_credentials(pid) if pid else []
        data["user_granted"] = bool(data.get("principal_granted"))
        data["user_webauthn_count"] = len(creds)
        return data
    except Exception as exc:
        _handle(exc)


@router.put(
    "/policy",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_policy_update(body: LockPolicyUpdateRequest, request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return _svc().update_policy(
            principal,
            remote_unlock_enabled=body.remote_unlock_enabled,
            hardware_verified=body.hardware_verified,
            call_ttl_seconds=body.call_ttl_seconds,
            cooldown_seconds=body.cooldown_seconds,
            require_vendor_pin=body.require_vendor_pin,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.get(
    "/grants",
    dependencies=[Depends(auth.require_token)],
)
async def lock_grants_list(request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        raw_grants = {row["principal_id"]: row for row in _svc().list_grants()}
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        try:
            users = admin_identity.directory(principal).get("users", [])
        except Exception as exc:
            logger.debug("lock grants user directory lookup skipped: %s", type(exc).__name__)
            users = []
        for u in users:
            uid = str(u.get("id") or "")
            if not uid:
                continue
            seen.add(uid)
            g = raw_grants.get(uid) or {}
            auto = is_family_admin_principal(u, uid)
            merged.append(
                {
                    "principal_id": uid,
                    "username": str(u.get("username") or uid),
                    "display_name": str(u.get("display_name") or u.get("name") or u.get("username") or uid),
                    "role": str(u.get("role") or ""),
                    "active": bool(u.get("enabled", u.get("active", True))),
                    "granted": bool(g.get("granted", False)) or auto,
                    "auto_granted": auto,
                    "granted_by": str(g.get("granted_by") or ""),
                    "granted_at": g.get("granted_at"),
                    "note": str(g.get("note") or ""),
                }
            )
        if (str(principal.get("id") or "").strip() == "legacy" or not users) and "legacy" not in seen:
            seen.add("legacy")
            g = raw_grants.get("legacy") or {}
            merged.insert(
                0,
                {
                    "principal_id": "legacy",
                    "username": "admin",
                    "display_name": "家庭管理员（单密码会话）",
                    "role": "super",
                    "active": True,
                    "granted": True,
                    "auto_granted": True,
                    "granted_by": str(g.get("granted_by") or ""),
                    "granted_at": g.get("granted_at"),
                    "note": str(g.get("note") or ""),
                },
            )
        for uid, g in raw_grants.items():
            if uid in seen:
                continue
            auto = is_family_admin_principal(None, uid)
            merged.append(
                {
                    "principal_id": uid,
                    "username": uid,
                    "display_name": uid,
                    "role": "",
                    "active": True,
                    "granted": bool(g.get("granted", False)) or auto,
                    "auto_granted": auto,
                    "granted_by": str(g.get("granted_by") or ""),
                    "granted_at": g.get("granted_at"),
                    "note": str(g.get("note") or ""),
                }
            )
        return {"ok": True, "items": merged}
    except Exception as exc:
        _handle(exc)


@router.put(
    "/grants/{principal_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_grant_set(principal_id: str, body: LockGrantUpdateRequest, request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return _svc().set_grant(
            principal,
            target_principal_id=principal_id,
            granted=body.granted,
            note=body.note,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.get(
    "/webauthn/credentials",
    dependencies=[Depends(auth.require_token)],
)
async def lock_webauthn_credentials_list(request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        pid = str(principal.get("id") or "")
        origin, rp_id = _origin_and_rp_id(request)
        items = _svc().list_webauthn_credentials(pid)
        return {
            "ok": True,
            "items": items,
            "rp_id": rp_id,
            "supported_origin": origin,
        }
    except Exception as exc:
        _handle(exc)


@router.post(
    "/webauthn/register/begin",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_webauthn_register_begin(body: LockWebAuthnRegisterBeginRequest, request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        origin, rp_id = _origin_and_rp_id(request)
        data = _svc().begin_webauthn_register(principal, rp_id=rp_id, origin=origin, label=body.label)
        return {"ok": True, **data}
    except Exception as exc:
        _handle(exc)


@router.post(
    "/webauthn/register/complete",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_webauthn_register_complete(
    body: LockWebAuthnRegisterCompleteRequest, request: Request
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        origin, rp_id = _origin_and_rp_id(request)
        surface, client_ip = _request_meta(request)
        resp = body.response if isinstance(body.response, dict) else {}
        client_data_json = body.client_data_json or str(resp.get("clientDataJSON") or "")
        attestation_object = body.attestation_object or str(resp.get("attestationObject") or "")
        if not client_data_json or not attestation_object:
            raise ValueError("缺少 WebAuthn 注册凭证数据")
        return _svc().complete_webauthn_register(
            principal,
            challenge_id=body.challenge_id,
            client_data_json=client_data_json,
            attestation_object=attestation_object,
            label=body.label,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.delete(
    "/webauthn/credentials/{credential_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_webauthn_credential_delete(credential_id: str, request: Request) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        deleted = _svc().delete_webauthn_credential(
            principal,
            credential_id,
            surface=surface,
            client_ip=client_ip,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="通行密钥不存在")
        return {"ok": True, "credential_id": credential_id}
    except HTTPException:
        raise
    except Exception as exc:
        _handle(exc)


@router.post(
    "/calls/{call_id}/stepup/begin",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_call_stepup_begin(
    call_id: str, body: LockStepupBeginRequest, request: Request
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        origin, rp_id = _origin_and_rp_id(request)
        surface, client_ip = _request_meta(request)
        data = _svc().begin_stepup(
            principal,
            call_id=call_id,
            method=body.method,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )
        return {"ok": True, **data}
    except Exception as exc:
        _handle(exc)


@router.post(
    "/calls/{call_id}/stepup/verify",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_call_stepup_verify(
    call_id: str, body: LockStepupVerifyRequest, request: Request
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        origin, rp_id = _origin_and_rp_id(request)
        surface, client_ip = _request_meta(request)
        data = _svc().verify_stepup(
            principal,
            call_id=call_id,
            method=body.method,
            challenge_id=body.challenge_id,
            password=body.password,
            credential=body.credential,
            origin=origin,
            rp_id=rp_id,
            surface=surface,
            client_ip=client_ip,
        )
        return {"ok": True, **data}
    except Exception as exc:
        _handle(exc)


@router.post(
    "/calls/{call_id}/unlock",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_call_remote_unlock(
    call_id: str, body: LockRemoteUnlockRequest, request: Request
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().execute_remote_unlock(
            call_id=call_id,
            principal=principal,
            stepup_token=body.stepup_token,
            unlock_nonce=body.unlock_nonce,
            vendor_pin=body.vendor_pin,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.get("/audit", dependencies=[Depends(auth.require_token)])
async def lock_audit_list(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=5000),
    action: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, max_length=32),
    call_id: str | None = Query(default=None, max_length=128),
    device_id: str | None = Query(default=None, max_length=128),
) -> dict[str, Any]:
    try:
        data = _svc().list_audit_log(
            limit=limit,
            offset=offset,
            action=action or None,
            call_id=call_id or None,
            device_id=device_id or None,
            verify_chain=True,
        )
        if outcome:
            clean_outcome = outcome.strip().lower()
            items = data.get("items") or []
            if clean_outcome in {"ok", "success"}:
                items = [i for i in items if str(i.get("outcome") or "").lower() in {"ok", "success", "accepted", "confirmed"}]
            elif clean_outcome in {"denied", "failed", "error"}:
                items = [i for i in items if str(i.get("outcome") or "").lower() not in {"ok", "success", "accepted", "confirmed"}]
            else:
                items = [i for i in items if str(i.get("outcome") or "").lower() == clean_outcome]
            data["items"] = items
        return data
    except Exception as exc:
        _handle(exc)


# --- LOCK-V2-P4: Device Settings (Ability-Gated) ---


@router.get("/devices/{device_id}/settings", dependencies=[Depends(auth.require_token)])
async def lock_device_settings_get(device_id: str) -> dict[str, Any]:
    try:
        return _svc().get_device_settings(device_id)
    except Exception as exc:
        _handle(exc)


@router.put(
    "/devices/{device_id}/settings",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_settings_put(
    device_id: str,
    body: LockSettingUpdateRequest,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().update_device_setting(
            device_id=device_id,
            setting_key=body.key,
            value=body.value,
            principal=principal,
            confirm_security_downgrade=body.confirm_security_downgrade,
            account_password=body.account_password,
            stepup_token=body.stepup_token,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.get("/devices/{device_id}/ringtones", dependencies=[Depends(auth.require_token)])
async def lock_device_ringtones(device_id: str) -> dict[str, Any]:
    try:
        return await _svc().get_device_ringtones(device_id)
    except Exception as exc:
        _handle(exc)


# --- LOCK-V2-P5: Temporary Passwords ---


@router.get("/devices/{device_id}/temp-passwords", dependencies=[Depends(auth.require_token)])
async def lock_temp_passwords_list(device_id: str) -> dict[str, Any]:
    try:
        return _svc().list_temp_passwords(device_id)
    except Exception as exc:
        _handle(exc)


@router.post(
    "/devices/{device_id}/temp-passwords",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_temp_passwords_create(
    device_id: str,
    body: LockTempPasswordCreateRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        res = await _svc().create_temp_password(
            device_id=device_id,
            principal=principal,
            passcode_type=body.passcode_type,
            label=body.label,
            pin=body.pin,
            valid_from=body.valid_from,
            valid_until=body.valid_until,
            weekdays_mask=body.weekdays_mask,
            start_hour=body.start_hour,
            end_hour=body.end_hour,
            vendor_pin=body.vendor_pin,
            surface=surface,
            client_ip=client_ip,
        )
        response.headers["Cache-Control"] = "no-store"
        return res
    except Exception as exc:
        _handle(exc)


@router.delete(
    "/devices/{device_id}/temp-passwords/{passcode_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_temp_passwords_revoke(
    device_id: str,
    passcode_id: str,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().revoke_temp_password(
            device_id=device_id,
            passcode_id=passcode_id,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


# --- LOCK-V2-P6: Active Peephole Snapshot & Live Peephole Video/Intercom ---


@router.post(
    "/devices/{device_id}/live/start",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_live_start(
    device_id: str,
    request: Request,
    body: LockLiveStartRequest | None = None,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().start_live_session(
            device_id,
            principal=principal,
            stream_id=body.stream_id if body is not None else "",
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.post(
    "/devices/{device_id}/live/stop",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_live_stop(
    device_id: str,
    body: LockLiveStopRequest | None = None,
) -> dict[str, Any]:
    try:
        return await _svc().stop_live_session(
            device_id,
            session_id=body.session_id if body is not None else "",
        )
    except Exception as exc:
        _handle(exc)


@router.websocket("/devices/{device_id}/live/ws")
async def lock_device_live_ws(
    websocket: WebSocket,
    device_id: str,
    session_id: str = Query(..., min_length=16, max_length=64),
) -> None:
    if not _is_same_origin_ws(websocket):
        await websocket.close(code=1008)
        return
    cookie_val = websocket.cookies.get(auth.SESSION_COOKIE)
    actor = admin_identity.session(cookie_val)
    if not actor or not admin_policy.has(actor, "lock.view"):
        await websocket.close(code=1008)
        return
    scope = admin_identity.visible_devices(actor)
    if scope is not None and "lock" not in scope:
        await websocket.close(code=1008)
        return
    actor_id = str(actor.get("id") or "").strip()
    sess = _svc().live_media.get_session(session_id)
    if sess is None or sess.device_id != device_id or sess.principal_id != actor_id:
        await websocket.close(code=1008)
        return
    await _svc().live_media.attach_browser_ws(
        session_id,
        websocket,
        expected_device_id=device_id,
        expected_principal_id=actor_id,
    )


@router.post(
    "/devices/{device_id}/snapshot",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_snapshot_trigger(
    device_id: str,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().trigger_active_snapshot(
            device_id=device_id,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


# --- LOCK-V2-P7: Family Members Grouping & Opt-In Cloud Alias Sync ---


@router.get("/devices/{device_id}/members", dependencies=[Depends(auth.require_token)])
async def lock_device_members(device_id: str) -> dict[str, Any]:
    try:
        return await _svc().get_device_members(device_id)
    except Exception as exc:
        _handle(exc)


@router.post(
    "/devices/{device_id}/members",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_member_create(
    device_id: str,
    body: LockMemberWriteRequest,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().create_family_member(
            device_id=device_id,
            alias=body.alias,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.put(
    "/devices/{device_id}/members/{federal_user_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_member_rename(
    device_id: str,
    federal_user_id: str,
    body: LockMemberWriteRequest,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().rename_family_member(
            device_id=device_id,
            federal_user_id=federal_user_id,
            alias=body.alias,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.delete(
    "/devices/{device_id}/members/{federal_user_id}",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_device_member_delete(
    device_id: str,
    federal_user_id: str,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().delete_family_member(
            device_id=device_id,
            federal_user_id=federal_user_id,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.put(
    "/devices/{device_id}/users/{auth_method}/{user_slot_id}/member",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_user_member_link(
    device_id: str,
    auth_method: str,
    user_slot_id: str,
    body: LockUserMemberLinkRequest,
    request: Request,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().link_user_to_family_member(
            device_id=device_id,
            auth_method=auth_method,
            user_slot_id=user_slot_id,
            federal_user_id=body.federal_user_id,
            principal=principal,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)


@router.post(
    "/devices/{device_id}/users/{auth_method}/{user_slot_id}/sync-alias",
    dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)],
)
async def lock_user_alias_sync(
    device_id: str,
    auth_method: str,
    user_slot_id: str,
    request: Request,
    body: LockAliasSyncRequest | None = None,
) -> dict[str, Any]:
    principal = require_interactive_lock_session(request)
    try:
        surface, client_ip = _request_meta(request)
        return await _svc().sync_user_alias_to_cloud(
            device_id=device_id,
            auth_method=auth_method,
            user_slot_id=user_slot_id,
            principal=principal,
            alias=body.alias if body is not None else None,
            surface=surface,
            client_ip=client_ip,
        )
    except Exception as exc:
        _handle(exc)
