"""数据面请求日志：有界异步队列写入，队列未启动时同步兜底。

生产环境由 lifespan 启动队列，写入不阻塞响应；路径/方法错误和正常请求都走同一入口。
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from loguru import logger
from starlette.requests import Request

from app.core.background import gateway_background
from app.core.database import AsyncSessionLocal
from app.core.metrics import record_log_queue_drop, record_request
from app.models.gateway import GatewayRequestLog
from app.services.gateway.metering import TokenUsage


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else ""


def _build_record(
    request: Request,
    *,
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
    usage: TokenUsage | None = None,
    cost_usd: Decimal | None = None,
    price_missing: bool = False,
) -> dict[str, Any]:
    usage = usage or TokenUsage()
    binding = endpoint_row[0] if endpoint_row else None
    endpoint = endpoint_row[1] if endpoint_row else None
    channel = endpoint_row[2] if endpoint_row else None
    return {
        "request_id": getattr(request.state, "request_id", uuid.uuid4().hex),
        "request_path": request.url.path,
        "created_at": datetime.now(UTC),
        "user_id": caller.user_id if caller else None,
        "virtual_key_id": caller.virtual_key_id if caller else None,
        "protocol": protocol,
        "model_name": model_name,
        "channel_id": channel.id if channel else None,
        "endpoint_id": endpoint.id if endpoint else None,
        "upstream_model_id": upstream_model_id or (binding.upstream_model_id if binding else None),
        "stream": stream,
        "status_code": status_code,
        "upstream_status_code": upstream_status_code,
        "error_code": error_code,
        "error_message": error_message[:500] if error_message else None,
        "latency_ms": latency_ms,
        "first_token_ms": first_token_ms,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
        "total_tokens": usage.total_tokens,
        "usage_missing": usage.usage_missing,
        "price_missing": price_missing,
        "cost_usd": cost_usd or Decimal("0"),
        "cache_hit": False,
        "retry_count": retry_count,
        "route_decision": route_decision,
        "client_ip": _client_ip(request),
        "user_agent": request.headers.get("user-agent", "")[:255],
    }


async def _insert_record(record: dict[str, Any]) -> None:
    async with AsyncSessionLocal() as db:
        db.add(GatewayRequestLog(**record))
        await db.commit()


async def _handle_record(record: dict[str, Any]) -> None:
    await _insert_record(record)


async def enqueue_request_log(record: dict[str, Any]) -> None:
    queue = gateway_background.log_queue
    if queue.running:
        if not queue.put_nowait(record):
            record_log_queue_drop()
        return
    try:
        await _insert_record(record)
    except Exception:
        logger.exception("数据面请求日志写入失败")


async def write_request_log(db, **kwargs) -> None:
    """兼容调用方签名；db 不直接使用，统一走队列或同步兜底。"""
    del db
    record = _build_record(**kwargs)
    await enqueue_request_log(record)


async def write_error_log(
    request: Request,
    *,
    protocol: str,
    status_code: int,
    error_code: str,
    message: str,
) -> None:
    record_request(
        protocol=protocol,
        model="-",
        status_code=status_code,
        error_code=error_code,
        duration_seconds=0.0,
        first_token_seconds=None,
        usage=TokenUsage(),
        cost_usd=Decimal("0"),
        upstream_status=None,
    )
    record = _build_record(
        request,
        protocol=protocol,
        status_code=status_code,
        latency_ms=0,
        error_code=error_code,
        error_message=message,
    )
    await enqueue_request_log(record)


gateway_background.register_log_handler(_handle_record)
