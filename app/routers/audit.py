"""Authenticated, read-only audit console and explicit client export declarations."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import admin_audit
from app.core import auth

router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_token)])


class Selector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str = Field("", max_length=128)
    source: str = Field("", max_length=128)
    device_id: str = Field("", max_length=128)
    action: str = Field("", max_length=200)
    result: str = Field("", max_length=32)
    category: str = Field("", max_length=32)
    task: str = Field("", max_length=128)
    start: int | None = Field(None, ge=0, le=253402300799)
    end: int | None = Field(None, ge=0, le=253402300799)

    @model_validator(mode="after")
    def interval(self):
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("结束时间须晚于起始时间")
        return self


class Page(Selector):
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0, le=10000000)


@router.get("/audit")
def query(response: Response, fields: Annotated[Page, Query()]):
    response.headers["Cache-Control"] = "private, no-store"
    return admin_audit.query(**fields.model_dump())


@router.get("/audit.csv")
def export(fields: Annotated[Selector, Query()]):
    try:
        data = admin_audit.export(**fields.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(data, media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="audit.csv"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.get("/audit/{event_id}")
def detail(event_id: str, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    item = admin_audit.detail(event_id)
    if not item:
        raise HTTPException(404, "未找到审计记录")
    return item


class ClientExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["devices", "history", "audit", "energy", "operations", "rules", "schedules", "performance", "realtime"]


@router.post("/export", dependencies=[Depends(auth.require_same_origin)])
def client_export(request: Request, payload: ClientExport):
    if not admin_audit.client_export(payload.kind):
        raise HTTPException(503, "审计登记不可用，请稍后再试")
    return {"ok": True}
