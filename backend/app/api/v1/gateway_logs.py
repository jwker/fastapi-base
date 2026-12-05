"""网关管理 API：请求日志。"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.schemas.common import Page
from app.schemas.gateway import Protocol, RequestLogOut
from app.services.gateway import log as log_service

router = APIRouter(prefix="/gateway", tags=["网关-请求日志"])

DbDep = Annotated[AsyncSession, Depends(get_db)]
OptionalDateTime = Annotated[datetime | None, Query()]
OptionalProtocol = Annotated[Protocol | None, Query()]
OptionalInt = Annotated[int | None, Query()]
OptionalStr = Annotated[str | None, Query()]
PageParam = Annotated[int, Query(ge=1)]
PageSizeParam = Annotated[int, Query(ge=1, le=100)]


def _log_out(row) -> RequestLogOut:
    log, user, key, channel, endpoint = row
    endpoint_label = None
    if channel is not None and endpoint is not None:
        endpoint_label = f"{channel.name} · {endpoint.id}"
    return RequestLogOut(
        id=log.id,
        request_id=log.request_id,
        created_at=log.created_at,
        request_path=log.request_path,
        protocol=log.protocol,
        model_name=log.model_name,
        user_id=log.user_id,
        username=user.username if user else None,
        virtual_key_id=log.virtual_key_id,
        key_prefix=key.key_prefix if key else None,
        key_last4=key.key_last4 if key else None,
        channel_id=log.channel_id,
        channel_name=channel.name if channel else None,
        endpoint_id=log.endpoint_id,
        endpoint_label=endpoint_label,
        upstream_model_id=log.upstream_model_id,
        stream=log.stream,
        status_code=log.status_code,
        upstream_status_code=log.upstream_status_code,
        error_code=log.error_code,
        error_message=log.error_message,
        latency_ms=log.latency_ms,
        first_token_ms=log.first_token_ms,
        input_tokens=log.input_tokens,
        output_tokens=log.output_tokens,
        cache_read_tokens=log.cache_read_tokens,
        cache_write_tokens=log.cache_write_tokens,
        reasoning_tokens=log.reasoning_tokens,
        total_tokens=log.total_tokens,
        usage_missing=log.usage_missing,
        price_missing=log.price_missing,
        cost_usd=log.cost_usd,
        cache_hit=log.cache_hit,
        retry_count=log.retry_count,
        route_decision=log.route_decision,
        client_ip=log.client_ip,
        user_agent=log.user_agent,
    )


@router.get("/logs")
async def list_logs(
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("log:read"))],
    start: OptionalDateTime = None,
    end: OptionalDateTime = None,
    protocol: OptionalProtocol = None,
    status_code: OptionalInt = None,
    model_name: OptionalStr = None,
    user_id: OptionalInt = None,
    virtual_key_id: OptionalInt = None,
    request_id: OptionalStr = None,
    endpoint_id: OptionalInt = None,
    page: PageParam = 1,
    page_size: PageSizeParam = 10,
):
    total, rows = await log_service.list_logs(
        db,
        start=start,
        end=end,
        protocol=protocol,
        status_code=status_code,
        model_name=model_name,
        user_id=user_id,
        virtual_key_id=virtual_key_id,
        request_id=request_id,
        endpoint_id=endpoint_id,
        page=page,
        page_size=page_size,
    )
    return success(Page[RequestLogOut](total=total, items=[_log_out(row) for row in rows]))


@router.get("/logs/{request_id}")
async def get_log(
    request_id: str,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("log:read"))],
):
    row = await log_service.get_log_by_request_id(db, request_id)
    return success(_log_out(row))
