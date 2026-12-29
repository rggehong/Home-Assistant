"""Unified authentication, session signing, and same-origin CSRF guard.

Extracted from ``app/main.py`` during Phase P3. Supports both new
``SMARTHOME_*`` environment variables and legacy ``GREE_*`` fallbacks so
existing deployments and tests continue to work without modification.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import urlsplit

from fastapi import Cookie, Header, HTTPException, Request
from pydantic import BaseModel, Field


SESSION_COOKIE = "gree_home_session"
SESSION_MAX_AGE = 30 * 24 * 60 * 60
LOGIN_WINDOW = 15 * 60
LOGIN_MAX_FAILURES = 8
login_failures: dict[str, list[float]] = {}


class LoginRequest(BaseModel):
    username: str = Field(default="", max_length=48)
    password: str = Field(min_length=1, max_length=256)


def _env_with_fallback(primary: str, legacy: str, default: str = "") -> str:
    value = os.getenv(primary)
    if value is not None and value != "":
        return value
    legacy_value = os.getenv(legacy)
    if legacy_value is not None and legacy_value != "":
        return legacy_value
    return default


def _api_token() -> str:
    value = _env_with_fallback("SMARTHOME_API_TOKEN", "GREE_API_TOKEN")
    if not value:
        raise HTTPException(status_code=503, detail="GREE_API_TOKEN is not configured")
    return value


def _login_password() -> str:
    return _env_with_fallback("SMARTHOME_WEB_PASSWORD", "GREE_WEB_PASSWORD") or _api_token()


def _session_secret() -> str:
    return _env_with_fallback("SMARTHOME_SESSION_SECRET", "GREE_SESSION_SECRET") or _api_token()


def _session_value(expires_at: int) -> str:
    payload = f"v1:{expires_at}"
    signature = hmac.new(
        _session_secret().encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}:{signature}"


def _valid_session(value: str | None) -> bool:
    if not value:
        return False
    try:
        version, expires_text, supplied_signature = value.split(":", 2)
        expires_at = int(expires_text)
    except (TypeError, ValueError):
        return False
    if version != "v1" or expires_text != str(expires_at) or not int(time.time()) < expires_at <= 4102444800:
        return False
    expected_signature = _session_value(expires_at).rsplit(":", 1)[1]
    return _same_secret(supplied_signature, expected_signature)


def _is_trusted_proxy(request: Request) -> bool:
    direct = request.client.host if request.client else ""
    raw_proxies = _env_with_fallback("SMARTHOME_TRUSTED_PROXIES", "GREE_TRUSTED_PROXIES")
    extra = {x.strip() for x in raw_proxies.split(",") if x.strip()}
    return direct in {"127.0.0.1", "::1"} | extra


def _secure_cookie(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    if _is_trusted_proxy(request):
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
        return forwarded_proto == "https"
    return False


def _origin_tuple(raw: str) -> tuple[str, str, int] | None:
    parts = urlsplit(raw.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    try:
        port = parts.port if parts.port is not None else (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return (scheme, parts.hostname.lower(), port)


def _same_secret(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _has_valid_api_token_header(request: Request) -> bool:
    try:
        expected = _api_token()
    except HTTPException:
        return False
    supplied = request.headers.get("x-api-token")
    auth = request.headers.get("authorization")
    if auth and auth.lower().startswith("bearer "):
        supplied = auth[7:]
    return bool(supplied and _same_secret(supplied, expected))


def _client_address(request: Request) -> str:
    direct = request.client.host if request.client else "unknown"
    if direct in {"127.0.0.1", "::1"}:
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if forwarded:
            return forwarded
    return direct


def require_same_origin(request: Request) -> None:
    """Strict (scheme, host, port) origin & Sec-Fetch-Site CSRF guard.

    - Non-browser clients authenticated via explicit API token header bypass origin checks.
    - Cookie-authenticated browser writes must pass both Sec-Fetch-Site and exact Origin match.
    - Only trusts X-Forwarded-Proto when the direct peer is a trusted loopback/configured proxy.
    """
    if _has_valid_api_token_header(request):
        return
    site = request.headers.get("sec-fetch-site")
    if site is not None and site.strip().lower() not in {"same-origin", "none"}:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    origin = request.headers.get("origin")
    if origin is None:
        return
    parsed_origin = _origin_tuple(origin)
    if parsed_origin is None:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")
    scheme = "https" if _secure_cookie(request) else "http"
    trusted: set[tuple[str, str, int]] = set()
    req_origin = _origin_tuple(f"{scheme}://{request.url.netloc}")
    if req_origin:
        trusted.add(req_origin)
    public_url = _env_with_fallback("SMARTHOME_PUBLIC_URL", "GREE_PUBLIC_URL").strip()
    if public_url:
        pub = _origin_tuple(public_url)
        if pub and pub[0] == "https":
            trusted.add(pub)
    trusted_origins_raw = _env_with_fallback("SMARTHOME_TRUSTED_ORIGINS", "GREE_TRUSTED_ORIGINS")
    for extra in trusted_origins_raw.split(","):
        if extra.strip():
            ex = _origin_tuple(extra)
            if ex:
                trusted.add(ex)
    if parsed_origin not in trusted:
        raise HTTPException(status_code=403, detail="此操作只接受本站请求")


def require_token(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None),
    gree_home_session: str | None = Cookie(default=None),
) -> None:
    from app import admin_identity
    from app.admin_policy import authorize

    expected = _api_token()
    supplied = x_api_token
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    if supplied and _same_secret(supplied, expected):
        principal = admin_identity.load_principal("legacy")
    else:
        principal = admin_identity.session(gree_home_session)
    if not principal:
        raise HTTPException(status_code=401, detail="authentication required")
    request.state.principal = principal
    authorize(request, principal)
