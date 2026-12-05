"""数据面 FastAPI 子应用：/v1 入口、协议识别、鉴权和最小透传。"""

import asyncio
import json
import time
from datetime import UTC
from decimal import Decimal

from fastapi import FastAPI, Request
from loguru import logger
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import metrics
from app.core.database import AsyncSessionLocal
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)
from app.services.gateway import (
    errors,
    health,
    metering,
    proxy,
    rate_limit,
    request_log,
    routing,
    validation,
)
from app.services.gateway import (
    settings as settings_service,
)
from app.services.gateway.metering import TokenUsage
from app.services.gateway.virtual_key import (
    VirtualKeyAuthError,
    authenticate_virtual_key,
    model_scope_matches,
)

data_plane_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _known_path_protocol(path: str) -> str:
    if (
        path == "/v1/messages"
        or path.startswith("/v1/messages/")
        or path == "/messages"
        or path.startswith("/messages/")
    ):
        return "anthropic"
    return "openai"


async def _authenticate(request: Request, db, protocol: str):
    return await authenticate_virtual_key(
        db,
        authorization=request.headers.get("authorization"),
        x_api_key=request.headers.get("x-api-key"),
        protocol=protocol,
        model_name=None,
    )


async def _safe_log(db, **kwargs) -> None:
    try:
        await request_log.write_request_log(db, **kwargs)
    except Exception:
        logger.exception("数据面请求日志写入失败")


def _upstream_error_fields(protocol: str, result) -> tuple[str | None, str | None]:
    """从上游错误体提取错误码和摘要，写入请求日志。"""
    if result.status_code < 400:
        return None, None
    if not result.content:
        return "upstream_status", None
    try:
        payload = json.loads(result.content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        text = result.content.decode("utf-8", errors="replace")
        return "upstream_status", text[:500]
    if not isinstance(payload, dict):
        return "upstream_status", None
    error = payload.get("error")
    if not isinstance(error, dict):
        return "upstream_status", None
    code = error.get("code")
    if not code and protocol == "anthropic":
        code = error.get("type")
    message = error.get("message")
    return str(code)[:50] if code else "upstream_status", (str(message)[:500] if message else None)


def _usage_from_result(protocol: str, result, request_path: str) -> TokenUsage:
    if request_path.endswith("/count_tokens"):
        return TokenUsage()
    if result.content is None:
        return TokenUsage(usage_missing=True)
    if protocol == "openai":
        return metering.extract_openai_response_usage(result.content)
    return metering.extract_anthropic_response_usage(result.content)


async def _record_outcome(
    *,
    request: Request,
    protocol: str,
    status_code: int,
    started: float,
    model_name: str,
    caller,
    endpoint_row,
    stream: bool,
    route_decision: dict,
    retry_count: int,
    usage: TokenUsage,
    cost_usd,
    price_missing: bool,
    first_token_ms: int | None,
    upstream_status: int | None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    latency_ms = int((time.perf_counter() - started) * 1000)
    metrics.record_request(
        protocol=protocol,
        model=model_name,
        status_code=status_code,
        error_code=error_code,
        duration_seconds=latency_ms / 1000,
        first_token_seconds=(first_token_ms / 1000 if first_token_ms is not None else None),
        usage=usage,
        cost_usd=cost_usd,
        upstream_status=upstream_status,
    )
    await _safe_log(
        None,
        request=request,
        protocol=protocol,
        status_code=status_code,
        latency_ms=latency_ms,
        model_name=model_name,
        caller=caller,
        endpoint_row=endpoint_row,
        upstream_status_code=upstream_status,
        error_code=error_code,
        error_message=error_message,
        stream=stream,
        route_decision=route_decision,
        retry_count=retry_count,
        first_token_ms=first_token_ms,
        usage=usage,
        cost_usd=cost_usd,
        price_missing=price_missing,
    )


async def _gateway_error(
    *,
    request: Request,
    protocol: str,
    status_code: int,
    error_code: str,
    message: str,
    started: float,
    model_name: str = "",
    caller=None,
    stream: bool = False,
    headers: dict[str, str] | None = None,
    route_decision: dict | None = None,
    endpoint_row=None,
):
    await _record_outcome(
        request=request,
        protocol=protocol,
        status_code=status_code,
        started=started,
        model_name=model_name,
        caller=caller,
        endpoint_row=endpoint_row,
        stream=stream,
        route_decision=route_decision,
        retry_count=0,
        usage=TokenUsage(),
        cost_usd=Decimal("0"),
        price_missing=False,
        first_token_ms=None,
        upstream_status=None,
        error_code=error_code,
        error_message=message,
    )
    return errors.render_error(protocol, status_code, error_code, message, headers)


def _decision_reason(candidates) -> str:
    if len(candidates) == 1:
        return "唯一候选"
    if len({candidate.binding.priority for candidate in candidates}) == 1:
        return "加权"
    return "优先级"


async def _execute_attempts(
    db,
    request: Request,
    *,
    protocol: str,
    payload: dict,
    stream: bool,
    raw_body: bytes,
    candidates,
    values: dict,
    started: float,
    upstream_path: str,
) -> dict:
    retry_count = int(values.get("retry_count", 2))
    max_attempts = 1 + retry_count
    retry_codes = {int(code) for code in values.get("retry_status_codes") or []}
    backoff_ms = int(values.get("backoff_ms", 500))
    overall_total = float(values.get("total_timeout", 60))

    attempts: list[dict] = []
    last_result = None
    last_result_row = None
    last_error = None
    last_row = None
    index = 0
    attempt_no = 0
    non_429_failures = 0
    extra_429_retry = False

    def remaining() -> float:
        return overall_total - (time.perf_counter() - started)

    while index < len(candidates) and attempt_no < max_attempts:
        if remaining() <= 0:
            last_error = last_error or "timeout"
            break

        candidate = candidates[index]
        row = (candidate.binding, candidate.endpoint, candidate.channel)
        connect_timeout, first_token_timeout, attempt_total = proxy.resolve_timeouts(
            candidate.endpoint, candidate.channel, values
        )
        budget = min(attempt_total, remaining())
        if budget <= 0:
            last_error = "timeout"
            break

        attempt_no += 1
        attempt_start = time.perf_counter()
        last_row = row
        try:
            async with asyncio.timeout(budget):
                result = await proxy.send_request(
                    method=request.method,
                    request_path=upstream_path,
                    raw_body=raw_body,
                    protocol=protocol,
                    payload=payload,
                    stream=stream,
                    endpoint=candidate.endpoint,
                    channel=candidate.channel,
                    incoming_headers=dict(request.headers),
                    connect_timeout=connect_timeout,
                    first_token_timeout=first_token_timeout,
                )
        except (proxy.UpstreamTimeoutError, TimeoutError):
            latency_ms = int((time.perf_counter() - attempt_start) * 1000)
            attempts.append(
                {
                    "endpoint_id": candidate.endpoint.id,
                    "status": None,
                    "error": "timeout",
                    "latency_ms": latency_ms,
                    "result": "超时，切换候选",
                }
            )
            await health.record_failure(db, candidate.endpoint)
            last_error = "timeout"
            index += 1
            delay = proxy.compute_backoff_seconds(non_429_failures, backoff_ms)
            non_429_failures += 1
            if delay >= remaining():
                break
            await asyncio.sleep(delay)
            continue
        except proxy.UpstreamConnectionError:
            logger.warning("上游连接失败 endpoint_id={}", candidate.endpoint.id)
            latency_ms = int((time.perf_counter() - attempt_start) * 1000)
            attempts.append(
                {
                    "endpoint_id": candidate.endpoint.id,
                    "status": None,
                    "error": "connection_error",
                    "latency_ms": latency_ms,
                    "result": "连接失败，切换候选",
                }
            )
            await health.record_failure(db, candidate.endpoint)
            last_error = "connection"
            index += 1
            delay = proxy.compute_backoff_seconds(non_429_failures, backoff_ms)
            non_429_failures += 1
            if delay >= remaining():
                break
            await asyncio.sleep(delay)
            continue

        latency_ms = int((time.perf_counter() - attempt_start) * 1000)
        status = result.status_code
        retryable = status == 429 or status in retry_codes

        if not retryable:
            attempts.append(
                {
                    "endpoint_id": candidate.endpoint.id,
                    "status": status,
                    "error": None if status < 400 else "upstream_status",
                    "latency_ms": latency_ms,
                    "result": "成功" if status < 400 else "上游错误",
                }
            )
            await health.record_success(db, candidate.endpoint)
            if last_result is not None:
                await last_result.aclose()
            return {
                "result": result,
                "last_result": None,
                "final_row": row,
                "attempts": attempts,
                "last_error": None,
                "retry_count": max(0, attempt_no - 1),
            }

        attempts.append(
            {
                "endpoint_id": candidate.endpoint.id,
                "status": status,
                "error": "rate_limit_exceeded" if status == 429 else "upstream_status",
                "latency_ms": latency_ms,
                "result": "429，立即切换候选" if status == 429 else "失败，切换候选",
            }
        )
        await health.record_failure(db, candidate.endpoint)
        if last_result is not None:
            await last_result.aclose()
        last_result = result
        last_result_row = row
        last_error = f"status:{status}"

        if status == 429:
            retry_after = proxy.parse_retry_after(result.headers)
            has_next = index + 1 < len(candidates) and attempt_no < max_attempts
            if has_next:
                index += 1
                continue
            if (
                not extra_429_retry
                and retry_after > 0
                and retry_after < remaining()
                and attempt_no < max_attempts
            ):
                extra_429_retry = True
                await asyncio.sleep(retry_after)
                continue
            break

        delay = proxy.compute_backoff_seconds(non_429_failures, backoff_ms)
        non_429_failures += 1
        if delay >= remaining():
            break
        await asyncio.sleep(delay)
        index += 1

    return {
        "result": None,
        "last_result": last_result,
        "final_row": last_result_row or last_row,
        "attempts": attempts,
        "last_error": last_error,
        "retry_count": max(0, attempt_no - 1),
    }


async def _handle_proxy(
    request: Request,
    protocol: str,
    *,
    require_max_tokens: bool,
) -> object:
    started = time.perf_counter()
    raw_body = await request.body()

    async with AsyncSessionLocal() as db:
        try:
            caller = await _authenticate(request, db, protocol)
        except VirtualKeyAuthError as exc:
            return await _gateway_error(
                request=request,
                protocol=protocol,
                status_code=exc.http_status,
                error_code=exc.error_code,
                message=exc.message,
                started=started,
            )

        try:
            await rate_limit.enforce_rpm(caller.virtual_key_id, caller.rpm_limit)
        except rate_limit.RateLimitExceeded as exc:
            metrics.record_rate_limit_hit(protocol)
            return await _gateway_error(
                request=request,
                protocol=protocol,
                status_code=429,
                error_code="rate_limit_exceeded",
                message="请求超过 RPM 限额，请稍后重试",
                started=started,
                caller=caller,
                headers={"Retry-After": str(exc.retry_after)},
            )

        try:
            payload = validation.parse_json_object(raw_body)
            if protocol == "openai":
                model_name = validation.validate_openai(payload)
            else:
                model_name = validation.validate_anthropic(
                    payload,
                    anthropic_version=request.headers.get("anthropic-version"),
                    require_max_tokens=require_max_tokens,
                )
        except validation.DataPlaneValidationError as exc:
            return await _gateway_error(
                request=request,
                protocol=protocol,
                status_code=400,
                error_code="invalid_request_error",
                message=str(exc),
                started=started,
                caller=caller,
            )

        if not model_scope_matches(model_name, caller.model_scope):
            return await _gateway_error(
                request=request,
                protocol=protocol,
                status_code=403,
                error_code="model_not_allowed",
                message=f"模型 {model_name} 不在密钥范围内",
                started=started,
                model_name=model_name,
                caller=caller,
            )

        try:
            model = await routing.resolve_model(db, model_name)
            required = routing.required_capabilities(protocol, payload)
            candidates = await routing.build_candidates(db, model, protocol, required)
        except routing.RoutingError as exc:
            return await _gateway_error(
                request=request,
                protocol=protocol,
                status_code=exc.http_status,
                error_code=exc.error_code,
                message=exc.message,
                started=started,
                model_name=model_name,
                caller=caller,
            )

        values = await settings_service.get_values(db)
        stream = bool(payload.get("stream"))
        upstream_path = (
            request.url.path if request.url.path.startswith("/v1/") else f"/v1{request.url.path}"
        )
        outcome = await _execute_attempts(
            db,
            request,
            protocol=protocol,
            payload=payload,
            stream=stream,
            raw_body=raw_body,
            candidates=candidates,
            values=values,
            started=started,
            upstream_path=upstream_path,
        )

        decision = {
            "candidates": [candidate.endpoint.id for candidate in candidates],
            "attempts": outcome["attempts"],
            "reason": _decision_reason(candidates),
        }
        endpoint_row = outcome["final_row"] or (
            candidates[0].binding,
            candidates[0].endpoint,
            candidates[0].channel,
        )

        async def finalize(result, *, error_code=None, error_message=None) -> None:
            upstream_code, upstream_message = _upstream_error_fields(protocol, result)
            effective_code = error_code or upstream_code
            effective_message = error_message or upstream_message
            if stream and result.body_iterator is not None:
                accumulator = metering.SSEUsageAccumulator(protocol)
                original_iterator = result.body_iterator

                async def metered_iterator():
                    try:
                        async for chunk in original_iterator:
                            accumulator.feed(chunk)
                            yield chunk
                    finally:
                        usage = accumulator.result()
                        cost_usd, price_missing = metering.calculate_cost(usage, endpoint_row[0])
                        await _record_outcome(
                            request=request,
                            protocol=protocol,
                            status_code=result.status_code,
                            started=started,
                            model_name=model_name,
                            caller=caller,
                            endpoint_row=endpoint_row,
                            stream=stream,
                            route_decision=decision,
                            retry_count=outcome["retry_count"],
                            usage=usage,
                            cost_usd=cost_usd,
                            price_missing=price_missing,
                            first_token_ms=result.first_token_ms,
                            upstream_status=result.status_code,
                            error_code=effective_code,
                            error_message=effective_message,
                        )

                result.body_iterator = metered_iterator()
                return

            usage = _usage_from_result(protocol, result, request.url.path)
            cost_usd, price_missing = metering.calculate_cost(usage, endpoint_row[0])
            await _record_outcome(
                request=request,
                protocol=protocol,
                status_code=result.status_code,
                started=started,
                model_name=model_name,
                caller=caller,
                endpoint_row=endpoint_row,
                stream=stream,
                route_decision=decision,
                retry_count=outcome["retry_count"],
                usage=usage,
                cost_usd=cost_usd,
                price_missing=price_missing,
                first_token_ms=result.first_token_ms,
                upstream_status=result.status_code,
                error_code=effective_code,
                error_message=effective_message,
            )

        if outcome["result"] is not None:
            await finalize(outcome["result"])
            return outcome["result"].to_response()

        if outcome["last_result"] is not None:
            await finalize(outcome["last_result"])
            return outcome["last_result"].to_response()

        if outcome["last_error"] == "timeout":
            status_code, error_code, message = (
                504,
                "upstream_timeout",
                "上游超时且没有可用候选",
            )
        else:
            status_code, error_code, message = (
                503,
                "upstream_unavailable",
                "同协议候选端点全部不可用，请稍后重试",
            )
        await _record_outcome(
            request=request,
            protocol=protocol,
            status_code=status_code,
            started=started,
            model_name=model_name,
            caller=caller,
            endpoint_row=endpoint_row,
            stream=stream,
            route_decision=decision,
            retry_count=outcome["retry_count"],
            usage=TokenUsage(),
            cost_usd=Decimal("0"),
            price_missing=False,
            first_token_ms=None,
            upstream_status=None,
            error_code=error_code,
            error_message=message,
        )
        return errors.render_error(protocol, status_code, error_code, message)


@data_plane_app.post("/chat/completions")
async def chat_completions(request: Request):
    return await _handle_proxy(request, "openai", require_max_tokens=False)


@data_plane_app.post("/messages")
async def anthropic_messages(request: Request):
    return await _handle_proxy(request, "anthropic", require_max_tokens=True)


@data_plane_app.post("/messages/count_tokens")
async def anthropic_count_tokens(request: Request):
    return await _handle_proxy(request, "anthropic", require_max_tokens=False)


@data_plane_app.get("/models")
async def list_models(request: Request):
    started = time.perf_counter()
    async with AsyncSessionLocal() as db:
        try:
            caller = await _authenticate(request, db, "openai")
        except VirtualKeyAuthError as exc:
            return errors.render_error("openai", exc.http_status, exc.error_code, exc.message)

        try:
            await rate_limit.enforce_rpm(caller.virtual_key_id, caller.rpm_limit)
        except rate_limit.RateLimitExceeded as exc:
            metrics.record_rate_limit_hit("openai")
            return errors.render_error(
                "openai",
                429,
                "rate_limit_exceeded",
                "请求超过 RPM 限额，请稍后重试",
                {"Retry-After": str(exc.retry_after)},
            )

        rows = (
            await db.execute(
                select(GatewayModel)
                .join(GatewayModelBinding, GatewayModelBinding.model_id == GatewayModel.id)
                .join(
                    GatewayChannelEndpoint,
                    GatewayChannelEndpoint.id == GatewayModelBinding.endpoint_id,
                )
                .join(
                    GatewayChannel,
                    GatewayChannel.id == GatewayChannelEndpoint.channel_id,
                )
                .where(
                    GatewayModel.status == 1,
                    GatewayModelBinding.status == 1,
                    GatewayChannelEndpoint.enabled.is_(True),
                    GatewayChannelEndpoint.protocol == "openai",
                    GatewayChannel.status == 1,
                )
                .distinct()
                .order_by(GatewayModel.id.asc())
            )
        ).scalars()

    data = []
    for model in rows:
        if not model_scope_matches(model.name, caller.model_scope):
            continue
        created_at = model.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        data.append(
            {
                "id": model.name,
                "object": "model",
                "created": int(created_at.timestamp()),
                "owned_by": "lime-gateway",
            }
        )
    metrics.record_request(
        protocol="openai",
        model="-",
        status_code=200,
        error_code=None,
        duration_seconds=time.perf_counter() - started,
        first_token_seconds=None,
        usage=TokenUsage(),
        cost_usd=Decimal("0"),
        upstream_status=None,
    )
    return {"object": "list", "data": data}


async def handle_http_exception(request: Request, exc: StarletteHTTPException):
    path = request.url.path
    if exc.status_code == 404:
        protocol = errors.infer_protocol(path, request.headers.get("anthropic-version"))
        message = errors.path_not_found_message(path)
        await request_log.write_error_log(
            request,
            protocol=protocol,
            status_code=404,
            error_code="path_not_found",
            message=message,
        )
        return errors.render_error(protocol, 404, "path_not_found", message)

    if exc.status_code == 405:
        protocol = _known_path_protocol(path)
        headers = dict(exc.headers or {})
        allowed = [
            method.strip()
            for method in headers.get("Allow", headers.get("allow", "")).split(",")
            if method.strip()
        ]
        message = errors.method_not_allowed_message(request.method, allowed or ["POST"])
        await request_log.write_error_log(
            request,
            protocol=protocol,
            status_code=405,
            error_code="method_not_allowed",
            message=message,
        )
        response_headers = {"Allow": ", ".join(allowed)} if allowed else None
        return errors.render_error(protocol, 405, "method_not_allowed", message, response_headers)

    protocol = errors.infer_protocol(path, request.headers.get("anthropic-version"))
    return errors.render_error(
        protocol,
        exc.status_code,
        "internal_error" if exc.status_code >= 500 else "invalid_request_error",
        str(exc.detail),
    )


@data_plane_app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return await handle_http_exception(request, exc)


async def handle_unhandled_exception(request: Request, exc: Exception):
    logger.error("数据面未处理异常：{}", exc)
    protocol = errors.infer_protocol(request.url.path, request.headers.get("anthropic-version"))
    return errors.render_error(protocol, 500, "internal_error", "网关内部错误")


@data_plane_app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return await handle_unhandled_exception(request, exc)
