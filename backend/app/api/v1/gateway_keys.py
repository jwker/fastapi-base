"""网关管理 API：虚拟密钥。"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.models.user import User
from app.schemas.common import Page
from app.schemas.gateway import (
    EffectiveKeyStatus,
    VirtualKeyCreate,
    VirtualKeyCreateResult,
    VirtualKeyOut,
    VirtualKeyUpdate,
)
from app.services.gateway import key as key_service

router = APIRouter(prefix="/gateway", tags=["网关-虚拟密钥"])

DbDep = Annotated[AsyncSession, Depends(get_db)]


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _effective_status(key, now: datetime) -> EffectiveKeyStatus:
    if key.revoked_at is not None:
        return "revoked"
    if key.expires_at is not None and _as_utc(key.expires_at) <= now:
        return "expired"
    if key.status != 1:
        return "disabled"
    return "enabled"


def _key_out(key, owner: User, now: datetime | None = None) -> VirtualKeyOut:
    current = now or datetime.now(UTC)
    return VirtualKeyOut(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        key_last4=key.key_last4,
        owner_user_id=owner.id,
        owner_username=owner.username,
        owner_nickname=owner.nickname or owner.username,
        owner_enabled=owner.status == 1,
        protocol_scope=list(key.protocol_scope or []),
        model_scope=list(key.model_scope or []),
        rpm_limit=key.rpm_limit,
        status=key.status,
        effective_status=_effective_status(key, current),
        expires_at=key.expires_at,
        last_used_at=key.last_used_at,
        created_by=key.created_by,
        created_at=key.created_at,
        updated_at=key.updated_at,
        revoked_at=key.revoked_at,
    )


@router.get("/keys")
async def list_keys(
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("key:read"))],
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str | None = Query(None),
):
    total, rows = await key_service.list_keys(db, page, page_size, keyword)
    now = datetime.now(UTC)
    items = [_key_out(key, owner, now) for key, owner in rows]
    return success(Page[VirtualKeyOut](total=total, items=items))


@router.get("/keys/{key_id}")
async def get_key(
    key_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("key:read"))],
):
    key, owner = await key_service.get_key_with_owner(db, key_id)
    return success(_key_out(key, owner))


@router.post("/keys", status_code=201)
async def create_key(
    data: VirtualKeyCreate,
    db: DbDep,
    user: Annotated[User, Depends(require_permission("key:create"))],
):
    key, owner, full_key = await key_service.create_key(db, data, created_by=user.id)
    result = VirtualKeyCreateResult(**_key_out(key, owner).model_dump(), full_key=full_key)
    return success(result, "创建成功")


@router.put("/keys/{key_id}")
async def update_key(
    key_id: int,
    data: VirtualKeyUpdate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("key:update"))],
):
    key, owner = await key_service.update_key(db, key_id, data)
    return success(_key_out(key, owner), "更新成功")


@router.post("/keys/{key_id}/revoke")
async def revoke_key(
    key_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("key:delete"))],
):
    key, owner = await key_service.revoke_key(db, key_id)
    return success(_key_out(key, owner), "吊销成功")
