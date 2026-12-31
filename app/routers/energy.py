"""Home Energy Center API routes (State Grid read-only data + controlled admin auth/sync)."""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.core import auth
from app.core.container import container
from app.core.logging import get_logger
from app.energy import EnergyError

logger = get_logger("energy.router")
router = APIRouter(prefix="/api/energy", tags=["energy"])


def _handle(exc: Exception) -> None:
    if isinstance(exc, EnergyError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.exception("Energy API unexpected error")
    raise HTTPException(status_code=500, detail=f"能源服务异常: {type(exc).__name__}") from exc


class EnergyAuthStartRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=20)
    mode: str = Field(default="sms", pattern=r"^(sms|password)$")
    password: str = Field(default="", max_length=128)


class EnergyAuthVerifyRequest(BaseModel):
    auth_id: str = Field(..., min_length=6, max_length=64)
    sms_code: str = Field(..., min_length=4, max_length=12)


class EnergyAccountUpdateRequest(BaseModel):
    nickname: str | None = Field(default=None, max_length=40)
    ladder_config: dict[str, Any] | None = None
    bind_local_plug: bool | None = None


class EnergyAlertConfigRequest(BaseModel):
    low_balance_yuan: float | None = Field(default=None, ge=0, le=5000)
    daily_anomaly_ratio: float | None = Field(default=None, ge=1.1, le=10.0)
    daily_anomaly_min_kwh: float | None = Field(default=None, ge=1.0, le=500.0)
    monthly_budget_kwh: float | None = Field(default=None, ge=10.0, le=20000.0)
    ladder_warn_pct: float | None = Field(default=None, ge=50.0, le=100.0)


class EnergyCsvImportRequest(BaseModel):
    account_id: str = Field(..., min_length=1, max_length=128)
    csv_text: str = Field(..., min_length=5, max_length=500000)


@router.get("/summary", dependencies=[Depends(auth.require_token)])
async def energy_summary(account_id: str | None = None) -> dict[str, Any]:
    return container.energy.build_summary(account_id=account_id)


@router.get("/daily", dependencies=[Depends(auth.require_token)])
async def energy_daily(
    account_id: str,
    days: int = Query(default=30, ge=1, le=366),
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    items = container.energy.store.query_daily(account_id, days=days, start_date=start_date, end_date=end_date)
    return {"ok": True, "account_id": account_id, "items": items}


@router.get("/bills", dependencies=[Depends(auth.require_token)])
async def energy_bills(account_id: str, year: int | None = None) -> dict[str, Any]:
    formal = container.energy.store.query_monthly_bills(account_id, year=year)
    from_daily = container.energy.store.query_monthly_from_daily(account_id, year=year)
    return {"ok": True, "account_id": account_id, "formal_bills": formal, "daily_monthly": from_daily}


@router.get("/sync/logs", dependencies=[Depends(auth.require_token)])
async def energy_sync_logs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"ok": True, "items": container.energy.store.list_sync_runs(limit=limit)}


@router.get("/export.csv", dependencies=[Depends(auth.require_token)])
async def energy_export_csv(account_id: str, days: int = Query(default=90, ge=1, le=366)) -> Response:
    items = container.energy.store.query_daily(account_id, days=days)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["usage_date", "total_kwh", "peak_kwh", "flat_kwh", "valley_kwh", "sharp_kwh", "source", "synced_at"])
    for r in items:
        writer.writerow([
            r.get("usage_date", ""),
            r.get("total_kwh", ""),
            r.get("peak_kwh", ""),
            r.get("flat_kwh", ""),
            r.get("valley_kwh", ""),
            r.get("sharp_kwh", ""),
            r.get("source", ""),
            r.get("synced_at", ""),
        ])
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="energy_daily.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/sync", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_sync_now(force: bool = False) -> dict[str, Any]:
    try:
        return await container.energy.sync_now(trigger_source="manual", force=force)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/start", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_auth_start(payload: EnergyAuthStartRequest) -> dict[str, Any]:
    try:
        return await container.energy.auth_start(phone=payload.phone, mode=payload.mode, password=payload.password)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/verify", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_auth_verify(payload: EnergyAuthVerifyRequest) -> dict[str, Any]:
    try:
        return await container.energy.auth_verify(auth_id=payload.auth_id, sms_code=payload.sms_code)
    except Exception as exc:
        _handle(exc)


@router.post("/auth/logout", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_auth_logout() -> dict[str, Any]:
    return container.energy.logout()


@router.put("/accounts/{account_id}", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_update_account(account_id: str, payload: EnergyAccountUpdateRequest) -> dict[str, Any]:
    updated = container.energy.store.update_account_meta(
        account_id, nickname=payload.nickname, ladder_config=payload.ladder_config
    )
    if not updated:
        raise HTTPException(status_code=404, detail="未找到对应电表户号")
    if payload.bind_local_plug is True:
        container.energy.store.set_plug_account_id(account_id)
    elif payload.bind_local_plug is False:
        container.energy.store.set_plug_account_id("")
    return {
        "ok": True,
        "account": updated,
        "plug_account_id": container.energy.store.get_plug_account_id(),
    }


@router.put("/alerts/config", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_update_alert_config(payload: EnergyAlertConfigRequest) -> dict[str, Any]:
    cfg = container.energy.store.save_alert_config(payload.model_dump(exclude_none=True))
    return {"ok": True, "config": cfg}


@router.post("/import", dependencies=[Depends(auth.require_token), Depends(auth.require_same_origin)])
async def energy_import_csv(payload: EnergyCsvImportRequest) -> dict[str, Any]:
    try:
        return container.energy.import_bills_csv(payload.account_id, payload.csv_text)
    except Exception as exc:
        _handle(exc)
