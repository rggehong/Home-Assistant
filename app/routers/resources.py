"""PC resource API: metadata only, no vendor control or credential writes."""
from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import admin_db, admin_resources as resources
from app.core import auth

router = APIRouter(prefix="/api/admin/resources", dependencies=[Depends(auth.require_token)])
WRITE = [Depends(auth.require_same_origin)]
Name = Annotated[str, Field(min_length=1, max_length=64)]
Id = Annotated[str, Field(min_length=1, max_length=160)]
Notes = Annotated[str, Field(max_length=300)]
Icon = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,32}$")]
Order = Annotated[int, Field(ge=0, le=999999)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    def changes(self):
        fields = self.model_dump(exclude_unset=True)
        if not fields or any(v is None and k != "room_id" for k, v in fields.items()):
            raise HTTPException(422, "请提交有效字段")
        return fields


class DeviceEdit(Payload):
    name: Name | None = None
    room_id: Id | None = None
    category_id: Id | None = None
    notes: Notes | None = None
    enabled: bool | None = None
    hidden: bool | None = None
    favorite: bool | None = None
    sort_order: Order | None = None


class Register(DeviceEdit):
    device_id: Id


class Remove(Payload):
    confirm: bool


class Category(Payload):
    name: Name
    icon: Icon = "device"
    sort_order: Order = 0


class CategoryEdit(Payload):
    name: Name | None = None
    icon: Icon | None = None
    sort_order: Order | None = None


class Room(Category):
    icon: Icon = "home"
    notes: Notes = ""
    enabled: bool = True


class RoomEdit(CategoryEdit):
    notes: Notes | None = None
    enabled: bool | None = None


class Move(Payload):
    device_ids: list[Id] = Field(min_length=1, max_length=500)
    room_id: Id | None


class RemoveRoom(Payload):
    target_id: Id | None


class Alias(Payload):
    alias: str = Field(max_length=64)


def _write(action, *args, **kwargs):
    try:
        with admin_db.connection(write=True) as db:
            return {"ok": True, "id": action(db, *args, **kwargs)}
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "资源重名或关联已变更") from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "管理库暂不可用") from exc


@router.get("")
def overview():
    from app.admin_policy import allowed, has, principal
    data = resources.overview()
    scope = allowed()
    if scope is not None or principal() and not has(principal(), "resource.manage"):
        fields = {"device_id","name","room","room_id","category_id","brand","hidden","removed",
                  "enabled","sort_order","favorite","device_type","connection","available"}
        devices = [{k:v for k,v in d.items() if k in fields}
                   for d in data["devices"] if scope is None or d["device_id"] in scope]
        return {"devices": devices, "brands": [],
                "rooms": [{"id":r["id"], "name":r["name"]} for r in data["rooms"]
                          if any(d["room_id"] == r["id"] for d in devices)],
                "categories": [c for c in data["categories"] if any(d["category_id"] == c["id"] for d in devices)]}
    return data


@router.post("/devices", dependencies=WRITE)
def register(payload: Register):
    fields = payload.changes()
    return _write(resources.update_device, fields.pop("device_id"), fields, register=True)


@router.patch("/devices/{device_id}", dependencies=WRITE)
def edit_device(device_id: str, payload: DeviceEdit):
    return _write(resources.update_device, device_id, payload.changes())


@router.get("/devices/{device_id}/impact")
def impact(device_id: str):
    with admin_db.connection() as db:
        resources.require(resources.catalog(db)[0], device_id)
    return resources.impact(device_id)


@router.delete("/devices/{device_id}", dependencies=WRITE)
def remove_device(device_id: str, payload: Remove):
    if not payload.confirm:
        raise HTTPException(422, "请确认解除平台关联")
    return _write(resources.update_device, device_id, {}, remove=True)


@router.post("/rooms", dependencies=WRITE)
def create_room(payload: Room):
    return _write(resources.save_group, "admin_rooms", None, payload.model_dump())


@router.post("/rooms/move", dependencies=WRITE)
def move(payload: Move):
    return _write(resources.move, payload.room_id, device_ids=payload.device_ids)


@router.patch("/rooms/{room_id}", dependencies=WRITE)
def edit_room(room_id: str, payload: RoomEdit):
    return _write(resources.save_group, "admin_rooms", room_id, payload.changes())


@router.delete("/rooms/{room_id}", dependencies=WRITE)
def remove_room(room_id: str, payload: RemoveRoom):
    return _write(resources.move, payload.target_id, remove_room=room_id)


@router.post("/categories", dependencies=WRITE)
def create_category(payload: Category):
    return _write(resources.save_group, "admin_categories", None, payload.model_dump())


@router.patch("/categories/{category_id}", dependencies=WRITE)
def edit_category(category_id: str, payload: CategoryEdit):
    return _write(resources.save_group, "admin_categories", category_id, payload.changes())


@router.patch("/brands/{brand_id}", dependencies=WRITE)
def edit_alias(brand_id: str, payload: Alias):
    def update(db):
        devices, _, _ = resources.catalog(db)
        if brand_id != "gree" and not any(resources.BRANDS.get(k.split(":")[0], ("",))[0] == brand_id for k in devices):
            raise HTTPException(404, "品牌不存在")
        db.execute("INSERT INTO admin_brand_aliases VALUES(?,?) ON CONFLICT(brand_id) "
                   "DO UPDATE SET alias=excluded.alias", (brand_id, payload.alias))
        return brand_id
    return _write(update)
