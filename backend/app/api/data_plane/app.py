"""数据面 FastAPI 子应用：/v1 入口、协议识别、鉴权和最小透传。"""

import time
from datetime import UTC

import httpx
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
from app.services.gateway import errors, proxy, rate_limit, request_log, routing, validation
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
            endpoint_row = await routing.select_endpoint(db, model, protocol)
        except routing.RoutingError as exc:
            return errors.render_error(protocol, exc.http_status, exc.error_code, exc.message)

        binding, endpoint, channel = endpoint_row
        stream = bool(payload.get("stream"))
        try:
            response = await proxy.forward_request(
                method=request.method,
                request_path=request.url.path,
                raw_body=raw_body,
                protocol=protocol,
                payload=payload,
                stream=stream,
                endpoint=endpoint,
                channel=channel,
                incoming_headers=dict(request.headers),
            )
        except httpx.TimeoutException:
            latency_ms = int((time.perf_counter() - started) * 1000)
            await _safe_log(
                db,
                request=request,
                protocol=protocol,
                status_code=504,
                latency_ms=latency_ms,
                model_name=model_name,
                caller=caller,
                endpoint_row=endpoint_row,
                error_code="upstream_timeout",
                error_message="上游超时且没有可用候选",
                stream=stream,
            )
            return errors.render_error(protocol, 504, "upstream_timeout", "上游超时")
        except httpx.HTTPError:
            latency_ms = int((time.perf_counter() - started) * 1000)
            await _safe_log(
                db,
                request=request,
                protocol=protocol,
                status_code=503,
                latency_ms=latency_ms,
                model_name=model_name,
                caller=caller,
                endpoint_row=endpoint_row,
                error_code="upstream_unavailable",
                error_message="上游连接失败",
                stream=stream,
            )
            return errors.render_error(
                protocol, 503, "upstream_unavailable", "同协议候选端点全部不可用，请稍后重试"
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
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
            route_decision={
                "candidates": [endpoint.id],
                "attempts": [
                    {
                        "endpoint_id": endpoint.id,
                        "status": response.status_code,
                        "error": None,
                        "latency_ms": latency_ms,
                        "result": "成功" if response.status_code < 400 else "上游错误",
                    }
                ],
                "reason": "唯一候选",
            },
        )
        return response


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
