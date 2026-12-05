"""网关管理 API：用量与成本。"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.schemas.gateway import (
    UsageByChannel,
    UsageByKey,
    UsageByModel,
    UsageByUser,
    UsageSummary,
)
from app.services.gateway import usage as usage_service

router = APIRouter(prefix="/gateway", tags=["网关-用量与成本"])

DbDep = Annotated[AsyncSession, Depends(get_db)]
Permission = Annotated[CurrentUser, Depends(require_permission("usage:read"))]
OptionalDate = Annotated[date | None, Query()]
OptionalInt = Annotated[int | None, Query()]


@router.get("/usage/summary")
async def usage_summary(
    db: DbDep,
    _: Permission,
    start_date: OptionalDate = None,
    end_date: OptionalDate = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    model_id: OptionalInt = None,
    channel_id: OptionalInt = None,
):
    data = await usage_service.summary(
        db,
        start_date=start_date,
        end_date=end_date,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        model_id=model_id,
        channel_id=channel_id,
    )
    return success(UsageSummary(**data))


@router.get("/usage/by-user")
async def usage_by_user(
    db: DbDep,
    _: Permission,
    start_date: OptionalDate = None,
    end_date: OptionalDate = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    model_id: OptionalInt = None,
    channel_id: OptionalInt = None,
):
    rows = await usage_service.by_user(
        db,
        start_date=start_date,
        end_date=end_date,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        model_id=model_id,
        channel_id=channel_id,
    )
    return success([UsageByUser(**row) for row in rows])


@router.get("/usage/by-model")
async def usage_by_model(
    db: DbDep,
    _: Permission,
    start_date: OptionalDate = None,
    end_date: OptionalDate = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    model_id: OptionalInt = None,
    channel_id: OptionalInt = None,
):
    rows = await usage_service.by_model(
        db,
        start_date=start_date,
        end_date=end_date,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        model_id=model_id,
        channel_id=channel_id,
    )
    return success([UsageByModel(**row) for row in rows])


@router.get("/usage/by-channel")
async def usage_by_channel(
    db: DbDep,
    _: Permission,
    start_date: OptionalDate = None,
    end_date: OptionalDate = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    model_id: OptionalInt = None,
    channel_id: OptionalInt = None,
):
    rows = await usage_service.by_channel(
        db,
        start_date=start_date,
        end_date=end_date,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        model_id=model_id,
        channel_id=channel_id,
    )
    return success([UsageByChannel(**row) for row in rows])


@router.get("/usage/by-key")
async def usage_by_key(
    db: DbDep,
    _: Permission,
    start_date: OptionalDate = None,
    end_date: OptionalDate = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    model_id: OptionalInt = None,
    channel_id: OptionalInt = None,
):
    rows = await usage_service.by_key(
        db,
        start_date=start_date,
        end_date=end_date,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        model_id=model_id,
        channel_id=channel_id,
    )
    return success([UsageByKey(**row) for row in rows])
