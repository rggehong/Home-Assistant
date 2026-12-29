"""Admin history and device analytics. Every selector is narrowed at the server."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import admin_db, analytics
from app.core import auth

router = APIRouter(prefix="/api/admin/analytics", dependencies=[Depends(auth.require_token)])
Grain = Literal["raw", "hour", "day", "week", "month"]


def scope(request: Request) -> set[str] | None:
    """The current single-admin session has full access. PC-13 supplies member scopes."""
    return None


class Selector(BaseModel):
    device_ids: str = Field("", max_length=4096)
    room_id: str = Field("", max_length=160)


class Period(Selector):
    start: int | None = None
    end: int | None = None


class Latest(Selector):
    capability: str = Field("", max_length=128)


class Export(Period):
    grain: Grain = "raw"
    capability: str = Field("", max_length=128)


class History(Export):
    limit: int = Field(2000, ge=1, le=10000)
    offset: int = Field(0, ge=0, le=10000000)


@router.get("/catalog")
def catalog(request: Request):
    return analytics.catalog(scope(request))


@router.get("/latest")
def latest(request: Request, fields: Annotated[Latest, Query()]):
    return analytics.latest(scope(request), **fields.model_dump())


@router.get("/history")
def history(request: Request, fields: Annotated[History, Query()]):
    return analytics.history(scope(request), **fields.model_dump())


@router.get("/history.csv")
def export(request: Request, fields: Annotated[Export, Query()]):
    csv = analytics.export(scope(request), **fields.model_dump())
    return Response(csv, media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="history.csv"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.get("/energy")
def energy(request: Request, fields: Annotated[Period, Query()]):
    return analytics.energy(scope(request), **fields.model_dump())


@router.get("/performance")
def performance(request: Request, fields: Annotated[Period, Query()]):
    return analytics.performance(scope(request), **fields.model_dump())


class Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    price: float | None = Field(ge=0, le=100)
    raw_days: int = Field(ge=1, le=3650)
    hour_days: int = Field(ge=1, le=3650)
    day_days: int = Field(ge=1, le=3650)
    excluded: list[str] = Field(max_length=500)

    @model_validator(mode="after")
    def ordered(self):
        if not self.raw_days <= self.hour_days <= self.day_days:
            raise ValueError("原始保留天数不得超过小时聚合，小时聚合不得超过日聚合")
        return self


def _admin(request: Request):
    if scope(request) is not None:
        raise HTTPException(403, "仅管理员可访问分析配置")


@router.get("/config")
def config(request: Request):
    _admin(request)
    with admin_db.connection() as db:
        return analytics.config(db)


@router.put("/config", dependencies=[Depends(auth.require_same_origin)])
def save_config(request: Request, payload: Config):
    _admin(request)
    return analytics.save_config(payload.model_dump())
