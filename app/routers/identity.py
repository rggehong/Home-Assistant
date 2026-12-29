"""Authenticated administrative account management."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app import admin_identity as identity
from app.core import auth

router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_token)])
WRITE = [Depends(auth.require_same_origin)]
Role = Literal["super", "manager", "member", "guest", "viewer"]
Username = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-zA-Z0-9_.-]{3,48}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Resource = Annotated[str, StringConstraints(min_length=1, max_length=160)]
Resources = Annotated[list[Resource], Field(max_length=500)]
Expiry = Annotated[int, Field(gt=0, le=4102444800)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Password(Input):
    password: SecretStr


class Create(Password):
    username: Username
    name: Name
    role: Role
    enabled: bool = True
    devices: Resources = Field(default_factory=list)
    rooms: Resources = Field(default_factory=list)
    scenes: Resources = Field(default_factory=list)
    expires_at: Expiry | None = None


class Edit(Input):
    username: Username | None = None
    name: Name | None = None
    role: Role | None = None
    enabled: bool | None = None
    devices: Resources | None = None
    rooms: Resources | None = None
    scenes: Resources | None = None
    expires_at: Expiry | None = None


class Grants(Input):
    permissions: Resources


@router.get("/me")
def me(request: Request):
    actor = request.state.principal
    visible = request.state.allowed_devices
    return {**actor, "visible_devices": None if visible is None else sorted(visible)}


@router.get("/users")
def users(request: Request):
    return identity.directory(request.state.principal)


@router.post("/users", dependencies=WRITE)
def create(request: Request, payload: Create):
    fields = payload.model_dump(exclude={"password"})
    fields["password"] = payload.password.get_secret_value()
    return identity.save_user(request.state.principal, fields)


@router.patch("/users/{user_id}", dependencies=WRITE)
def edit(request: Request, user_id: str, payload: Edit):
    fields = payload.model_dump(exclude_unset=True)
    if not fields or any(v is None and k != "expires_at" for k, v in fields.items()):
        raise HTTPException(422, "请提交有效的用户信息")
    return identity.save_user(request.state.principal, fields, user_id)


@router.post("/users/{user_id}/password", dependencies=WRITE)
def reset(request: Request, user_id: str, payload: Password):
    return identity.reset_password(request.state.principal, user_id, payload.password.get_secret_value())


@router.delete("/sessions/{session_id}", dependencies=WRITE)
def revoke(request: Request, session_id: str):
    return identity.revoke(request.state.principal, session_id)


@router.put("/roles/{role_id}", dependencies=WRITE)
def permissions(request: Request, role_id: str, payload: Grants):
    return identity.save_role(request.state.principal, role_id, payload.permissions)
