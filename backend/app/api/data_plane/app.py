"""数据面 FastAPI 子应用：/v1 入口、协议识别、鉴权和最小透传。"""

import asyncio
import time
from datetime import UTC

from fastapi import FastAPI, Request
from loguru import logger
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException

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
    proxy,
    rate_limit,
    request_log,
    routing,
    validation,
)
from app.services.gateway import (
    settings as settings_service,
)
from app.services.gateway.virtual_key import (
    VirtualKeyAuthError,
    authenticate_virtual_key,
    model_scope_matches,
)

data_plane_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _known_path_protocol(path: str) -> str:
    if path == "/v1/messages" or path.startswith("/v1/messages/"):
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
                    request_path=request.url.path,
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
            return errors.render_error(protocol, exc.http_status, exc.error_code, exc.message)

        try:
            await rate_limit.enforce_rpm(caller.virtual_key_id, caller.rpm_limit)
        except rate_limit.RateLimitExceeded as exc:
            return errors.render_error(
                protocol,
                429,
                "rate_limit_exceeded",
                "请求超过 RPM 限额，请稍后重试",
                {"Retry-After": str(exc.retry_after)},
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
            return errors.render_error(protocol, 400, "invalid_request_error", str(exc))

        if not model_scope_matches(model_name, caller.model_scope):
            return errors.render_error(
                protocol, 403, "model_not_allowed", f"模型 {model_name} 不在密钥范围内"
            )

        try:
            model = await routing.resolve_model(db, model_name)
            required = routing.required_capabilities(protocol, payload)
            candidates = await routing.build_candidates(db, model, protocol, required)
        except routing.RoutingError as exc:
            return errors.render_error(protocol, exc.http_status, exc.error_code, exc.message)

        values = await settings_service.get_values(db)
        stream = bool(payload.get("stream"))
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
        )

        decision = {
            "candidates": [candidate.endpoint.id for candidate in candidates],
            "attempts": outcome["attempts"],
            "reason": _decision_reason(candidates),
        }
        latency_ms = int((time.perf_counter() - started) * 1000)
        endpoint_row = outcome["final_row"] or (
            candidates[0].binding,
            candidates[0].endpoint,
            candidates[0].channel,
        )

        if outcome["result"] is not None:
            response = outcome["result"].to_response()
            await _safe_log(
                db,
                request=request,
                protocol=protocol,
                status_code=response.status_code,
                latency_ms=latency_ms,
                model_name=model_name,
                caller=caller,
                endpoint_row=endpoint_row,
                upstream_status_code=response.status_code,
                stream=stream,
                route_decision=decision,
                retry_count=outcome["retry_count"],
                first_token_ms=outcome["result"].first_token_ms,
            )
            return response

        if outcome["last_result"] is not None:
            response = outcome["last_result"].to_response()
            await _safe_log(
                db,
                request=request,
                protocol=protocol,
                status_code=response.status_code,
                latency_ms=latency_ms,
                model_name=model_name,
                caller=caller,
                endpoint_row=endpoint_row,
                upstream_status_code=response.status_code,
                stream=stream,
                route_decision=decision,
                retry_count=outcome["retry_count"],
                first_token_ms=outcome["last_result"].first_token_ms,
            )
            return response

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
        await _safe_log(
            db,
            request=request,
            protocol=protocol,
            status_code=status_code,
            latency_ms=latency_ms,
            model_name=model_name,
            caller=caller,
            endpoint_row=endpoint_row,
            error_code=error_code,
            error_message=message,
            stream=stream,
            route_decision=decision,
            retry_count=outcome["retry_count"],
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
    async with AsyncSessionLocal() as db:
        try:
            caller = await _authenticate(request, db, "openai")
        except VirtualKeyAuthError as exc:
            return errors.render_error("openai", exc.http_status, exc.error_code, exc.message)

        try:
            await rate_limit.enforce_rpm(caller.virtual_key_id, caller.rpm_limit)
        except rate_limit.RateLimitExceeded as exc:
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
    return {"object": "list", "data": data}


@data_plane_app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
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


@data_plane_app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error("数据面未处理异常：{}", exc)
    protocol = errors.infer_protocol(request.url.path, request.headers.get("anthropic-version"))
    return errors.render_error(protocol, 500, "internal_error", "网关内部错误")
