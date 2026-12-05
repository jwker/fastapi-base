"""网关管理 API：渠道与协议端点。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.schemas.common import Page
from app.schemas.gateway import (
    ChannelCreate,
    ChannelDetail,
    ChannelListItem,
    ChannelOut,
    ChannelUpdate,
    EndpointCreate,
    EndpointOut,
    EndpointUpdate,
)
from app.services.gateway import channel as channel_service

router = APIRouter(prefix="/gateway", tags=["网关-渠道与端点"])

DbDep = Annotated[AsyncSession, Depends(get_db)]


def _channel_out(channel) -> ChannelOut:
    return ChannelOut(
        id=channel.id,
        name=channel.name,
        provider=channel.provider,
        region=channel.region,
        proxy_url=channel.proxy_url,
        credential_hint=channel.credential_hint,
        default_weight=channel.default_weight,
        default_priority=channel.default_priority,
        account_rpm_limit=channel.account_rpm_limit,
        account_tpm_limit=channel.account_tpm_limit,
        account_concurrency_limit=channel.account_concurrency_limit,
        timeout_seconds=channel.timeout_seconds,
        status=channel.status,
        remark=channel.remark,
        created_at=channel.created_at,
        updated_at=channel.updated_at,
    )


def _endpoint_out(endpoint) -> EndpointOut:
    return EndpointOut(
        id=endpoint.id,
        channel_id=endpoint.channel_id,
        protocol=endpoint.protocol,
        base_url=endpoint.base_url,
        path_template=endpoint.path_template,
        auth_type=endpoint.auth_type,
        credential_hint=endpoint.credential_hint,
        has_credential=bool(endpoint.credential_ciphertext),
        extra_headers=channel_service.masked_extra_headers(endpoint),
        has_extra_headers=bool(endpoint.extra_headers_ciphertext),
        capabilities=list(endpoint.capabilities or []),
        health_status=endpoint.health_status,
        enabled=endpoint.enabled,
        timeout_seconds=endpoint.timeout_seconds,
        last_checked_at=endpoint.last_checked_at,
        last_error_at=endpoint.last_error_at,
        last_error_message=endpoint.last_error_message,
        created_at=endpoint.created_at,
        updated_at=endpoint.updated_at,
    )


@router.get("/channels")
async def list_channels(
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:read"))],
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str | None = Query(None),
):
    total, rows, counts, protocols = await channel_service.list_channels(
        db, page, page_size, keyword
    )
    items = [
        ChannelListItem(
            **_channel_out(channel).model_dump(),
            endpoint_count=counts.get(channel.id, 0),
            protocols=protocols.get(channel.id, []),
        )
        for channel in rows
    ]
    return success(Page[ChannelListItem](total=total, items=items))


@router.get("/channels/{channel_id}")
async def get_channel(
    channel_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:read"))],
):
    channel = await channel_service.get_channel(db, channel_id)
    endpoints = await channel_service.list_endpoints(db, channel_id)
    return success(
        ChannelDetail(
            **_channel_out(channel).model_dump(),
            endpoints=[_endpoint_out(endpoint) for endpoint in endpoints],
        )
    )


@router.post("/channels", status_code=201)
async def create_channel(
    data: ChannelCreate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:create"))],
):
    channel = await channel_service.create_channel(db, data)
    return success(_channel_out(channel), "创建成功")


@router.put("/channels/{channel_id}")
async def update_channel(
    channel_id: int,
    data: ChannelUpdate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:update"))],
):
    channel = await channel_service.update_channel(db, channel_id, data)
    return success(_channel_out(channel), "更新成功")


@router.delete("/channels/{channel_id}")
async def delete_channel(
    channel_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:delete"))],
):
    await channel_service.delete_channel(db, channel_id)
    return success(None, "删除成功")


@router.get("/channels/{channel_id}/endpoints")
async def list_endpoints(
    channel_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:read"))],
):
    endpoints = await channel_service.list_endpoints(db, channel_id)
    return success([_endpoint_out(endpoint) for endpoint in endpoints])


@router.post("/channels/{channel_id}/endpoints", status_code=201)
async def create_endpoint(
    channel_id: int,
    data: EndpointCreate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:create"))],
):
    endpoint = await channel_service.create_endpoint(db, channel_id, data)
    return success(_endpoint_out(endpoint), "创建成功")


@router.put("/endpoints/{endpoint_id}")
async def update_endpoint(
    endpoint_id: int,
    data: EndpointUpdate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:update"))],
):
    endpoint = await channel_service.update_endpoint(db, endpoint_id, data)
    return success(_endpoint_out(endpoint), "更新成功")


@router.delete("/endpoints/{endpoint_id}")
async def delete_endpoint(
    endpoint_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("channel:delete"))],
):
    await channel_service.delete_endpoint(db, endpoint_id)
    return success(None, "删除成功")
