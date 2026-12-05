"""数据面请求日志写入。

WP7 先提供同步写入，覆盖路径错误、方法错误和 count_tokens 零成本日志；
WP9 会统一改成有界异步队列，并补齐 Token、成本与指标。
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from loguru import logger
from starlette.requests import Request

from app.core.database import AsyncSessionLocal
from app.models.gateway import GatewayRequestLog


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else ""


async def write_request_log(
    db,
    *,
    request: Request,
    protocol: str,
    status_code: int,
    latency_ms: int,
    model_name: str = "",
    caller=None,
    endpoint_row=None,
    upstream_status_code: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    stream: bool = False,
    route_decision: dict[str, Any] | None = None,
    upstream_model_id: str | None = None,
    retry_count: int = 0,
    first_token_ms: int | None = None,
) -> None:
    binding = endpoint_row[0] if endpoint_row else None
    endpoint = endpoint_row[1] if endpoint_row else None
    channel = endpoint_row[2] if endpoint_row else None
    log = GatewayRequestLog(
        request_id=getattr(request.state, "request_id", uuid.uuid4().hex),
        request_path=request.url.path,
        created_at=datetime.now(UTC),
        user_id=caller.user_id if caller else None,
        virtual_key_id=caller.virtual_key_id if caller else None,
        protocol=protocol,
        model_name=model_name,
        channel_id=channel.id if channel else None,
        endpoint_id=endpoint.id if endpoint else None,
        upstream_model_id=upstream_model_id or (binding.upstream_model_id if binding else None),
        stream=stream,
        status_code=status_code,
        upstream_status_code=upstream_status_code,
        error_code=error_code,
        error_message=error_message[:500] if error_message else None,
        latency_ms=latency_ms,
        first_token_ms=first_token_ms,
        retry_count=retry_count,
        route_decision=route_decision,
        client_ip=_client_ip(request),
        user_agent=request.headers.get("user-agent", "")[:255],
    )
    db.add(log)
    await db.commit()


async def write_error_log(
    request: Request,
    *,
    protocol: str,
    status_code: int,
    error_code: str,
    message: str,
) -> None:
    try:
        async with AsyncSessionLocal() as db:
            await write_request_log(
                db,
                request=request,
                protocol=protocol,
                status_code=status_code,
                latency_ms=0,
                error_code=error_code,
                error_message=message,
            )
    except Exception:
        logger.exception("数据面错误日志写入失败")
