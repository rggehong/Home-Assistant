"""Web/H5 page serving, health check, and session auth routes."""
from __future__ import annotations
from pathlib import Path

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, APIRouter, Cookie, HTTPException, Request, Response
from fastapi.responses import FileResponse

from app import admin_identity
from app.adapters.platform import platform_health
from app.core import auth
from app.core.container import container
from app.core.logging import get_logger

logger = get_logger("routers.web_auth")

router = APIRouter()
_PROCESS_STARTED_AT = time.monotonic()
_CPU_STARTED_AT = time.process_time()


@router.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(
        container.static_dir / "favicon.ico",
        media_type="image/x-icon",
        headers={"Cache-Control": "public, max-age=604800"},
    )


@router.get("/", include_in_schema=False)
async def dashboard() -> FileResponse:
    return FileResponse(
        container.static_dir / "h5.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.get("/h5", include_in_schema=False)
async def h5_dashboard() -> FileResponse:
    return FileResponse(
        container.static_dir / "h5.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.get("/admin/{page:path}", include_in_schema=False)
@router.get("/admin", include_in_schema=False)
async def admin_dashboard() -> FileResponse:
    # The shell is public like /h5. Every business request requires authentication.
    return FileResponse(
        container.static_dir / "admin" / "index.html",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/desktop", include_in_schema=False)
async def desktop_dashboard() -> FileResponse:
    return FileResponse(
        container.static_dir / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.get("/health")
async def health() -> dict[str, Any]:
    adapters = [item["adapter_id"] for item in container.adapter_registry.list_adapters()]
    ac_total = len(container.registry.devices)
    ac_online = sum(
        device.recently_online and key not in container.registry._offline
        for key, device in container.registry.devices.items()
    )
    return {
        "ok": True,
        "version": container.app_version,
        "uptime_seconds": int(max(0.0, time.monotonic() - _PROCESS_STARTED_AT)),
        "device_count_scope": "ac_registry",
        "platform": platform_health(container, ac_total, ac_online),
        "device_count": ac_total,
        "online_count": ac_online,
        "adapter_count": len(adapters),
        "adapters": adapters,
    }


@router.get("/api/system/diagnostics", dependencies=[Depends(auth.require_token)])
async def system_diagnostics() -> dict[str, Any]:
    """Authenticated SRE observability snapshot (non-blocking, read-only)."""
    import asyncio as _asyncio
    import os as _os
    import threading as _threading

    pid = _os.getpid()
    fd_count = None
    try:
        fd_count = len(_os.listdir(f"/proc/{pid}/fd"))
    except Exception as fallback_error:
        logger.debug("file descriptor count: %s", type(fallback_error).__name__)
    rss_mb = None
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                rss_mb = round(int(line.split()[1]) / 1024.0, 2)
                break
    except Exception as fallback_error:
        logger.debug("resident memory size: %s", type(fallback_error).__name__)

    adapters = container.adapter_registry.list_adapters()
    ac_cached = container.registry.cached()
    ac_online = sum(1 for d in ac_cached if d.get("online"))
    ac_offline = len(ac_cached) - ac_online

    # Timer & automation runtime summaries (read-only, non-blocking)
    timer_summary: dict[str, Any] = {}
    try:
        timer_summary = await asyncio.to_thread(container.timer_center.summary)
    except Exception as fallback_error:
        logger.debug("timer summary: %s", type(fallback_error).__name__)
    auto_count = auto_enabled = None
    try:
        auto_count, auto_enabled = await asyncio.to_thread(container.automation_engine.store.rule_counts)
    except Exception as fallback_error:
        logger.debug("automation counts: %s", type(fallback_error).__name__)

    # Non-blocking process average, per logical core; not a host utilization sample.
    elapsed = max(0.0, time.monotonic() - _PROCESS_STARTED_AT)
    cpu_seconds = max(0.0, time.process_time() - _CPU_STARTED_AT)

    # SQLite DB presence & size
    data_dir = Path(_os.getenv("SMARTHOME_DATA_DIR") or _os.getenv("GREE_DATA_DIR") or str(Path(__file__).resolve().parents[2] / "data"))
    dbs: list[dict[str, Any]] = []
    if data_dir.exists():
        for db in sorted(data_dir.glob("*.db")):
            dbs.append({"name": db.name, "size_kb": round(db.stat().st_size / 1024.0, 1)})

    return {
        "ok": True,
        "version": container.app_version,
        "uptime_seconds": int(elapsed),
        "runtime": {
            "pid": pid,
            "fd_count": fd_count,
            "rss_mb": rss_mb,
            "cpu_mean_pct": round(100 * cpu_seconds / elapsed, 2) if elapsed >= 1 else None,
            "thread_count": _threading.active_count(),
            "asyncio_task_count": len(_asyncio.all_tasks()),
        },
        "adapters": {
            "count": len(adapters),
            "items": adapters,
        },
        "platform": platform_health(container, len(ac_cached), ac_online),
        "ac_registry": {
            "discovered": len(ac_cached),
            "online": ac_online,
            "offline": ac_offline,
        },
        "schedulers": {
            "timers_v2": timer_summary,
            "automation_rules": auto_count,
            "automation_enabled": auto_enabled,
            "legacy_schedules": len(container.schedules.items),
        },
        "databases": dbs,
    }


@router.get("/api/system/connectivity", dependencies=[Depends(auth.require_token)])
async def cached_connectivity(response: Response) -> dict[str, bool]:
    """Same freshness policy as platform_health; no device or vendor requests."""
    response.headers["Cache-Control"] = "no-store"
    samples = dict(container.alert_monitor.cached_connectivity())
    for ac in container.registry.cached():
        if ac.get("id") and isinstance(ac.get("online"), bool):
            samples[f"ac:{ac['id']}"] = ac["online"]
    from app.admin_policy import allowed
    scope = allowed()
    return samples if scope is None else {k:v for k,v in samples.items() if k in scope}


@router.post("/api/auth/login")
async def login(payload: auth.LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    auth.require_same_origin(request)
    username = payload.username.strip()
    request.state.login_name = username or "legacy"
    address = auth._client_address(request)
    now = time.monotonic()
    attempts = [
        attempted_at
        for attempted_at in auth.login_failures.get(address, [])
        if now - attempted_at < auth.LOGIN_WINDOW
    ]
    if len(attempts) >= auth.LOGIN_MAX_FAILURES:
        raise HTTPException(
            status_code=429,
            detail="尝试次数过多，请稍后再试",
            headers={"Retry-After": str(auth.LOGIN_WINDOW)},
        )

    # Reserve the rate-limit slot before yielding to the password verifier.
    attempts.append(now)
    auth.login_failures[address] = attempts
    result = await asyncio.to_thread(admin_identity.login, username, payload.password, auth.SESSION_MAX_AGE)
    if not result:
        await asyncio.sleep(0.35)
        raise HTTPException(status_code=401, detail="账号或家庭访问密码错误")

    auth.login_failures.pop(address, None)
    principal, cookie, expires_at = result
    request.state.principal = principal
    response.set_cookie(
        key=auth.SESSION_COOKIE,
        value=cookie,
        max_age=max(0, expires_at - int(time.time())),
        path="/",
        secure=auth._secure_cookie(request),
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "authenticated": True,
        "expires_at": datetime.fromtimestamp(expires_at, timezone.utc).isoformat(),
    }


@router.get("/api/auth/status")
async def auth_status(
    gree_home_session: str | None = Cookie(default=None),
) -> dict[str, bool]:
    return {"authenticated": bool(await asyncio.to_thread(admin_identity.session, gree_home_session))}


@router.post("/api/auth/logout", dependencies=[Depends(auth.require_same_origin)])
async def logout(request: Request, response: Response) -> dict[str, bool]:
    request.state.principal = await asyncio.to_thread(
        admin_identity.session, request.cookies.get(auth.SESSION_COOKIE), logout=True)
    response.delete_cookie(
        key=auth.SESSION_COOKIE,
        path="/",
        secure=auth._secure_cookie(request),
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": False}
