"""上游请求转发：请求体透传、鉴权替换、超时与首 Token 计时。

候选选择、重试和故障转移在数据面入口完成；这里只负责单次上游调用。
"""

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass

import httpx
from fastapi.responses import Response, StreamingResponse
from loguru import logger

from app.core.gateway_crypto import GatewayCryptoError, decrypt_secret
from app.models.gateway import GatewayChannel, GatewayChannelEndpoint

# 测试通过 monkeypatch 注入 MockTransport
TRANSPORT: httpx.AsyncBaseTransport | None = None

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
SKIP_REQUEST_HEADERS = HOP_BY_HOP | {
    "host",
    "content-length",
    "authorization",
    "x-api-key",
}


class UpstreamTimeoutError(Exception):
    pass


class UpstreamConnectionError(Exception):
    pass


@dataclass
class UpstreamResult:
    status_code: int
    headers: httpx.Headers
    first_token_ms: int | None
    latency_ms: int
    content: bytes | None = None
    body_iterator: AsyncIterator[bytes] | None = None
    _close: Callable[[], Awaitable[None]] | None = None

    async def aclose(self) -> None:
        if self._close is not None:
            close, self._close = self._close, None
            await close()

    def to_response(self) -> Response:
        headers = _safe_response_headers(self.headers)
        if self.body_iterator is not None:
            return StreamingResponse(
                self.body_iterator,
                status_code=self.status_code,
                headers=headers,
            )
        return Response(
            content=self.content or b"",
            status_code=self.status_code,
            headers=headers,
        )


def build_upstream_url(base_url: str, request_path: str) -> str:
    base = base_url.rstrip("/")
    path = request_path
    if base.endswith("/v1") and path.startswith("/v1/"):
        path = path[len("/v1") :]
    return base + path


def _decrypt_json_headers(ciphertext: str | None) -> dict[str, str]:
    if not ciphertext:
        return {}
    try:
        headers = json.loads(decrypt_secret(ciphertext))
    except (GatewayCryptoError, ValueError):
        logger.warning("附加请求头解密失败")
        return {}
    if not isinstance(headers, dict):
        return {}
    return {str(key): str(value) for key, value in headers.items()}


def build_upstream_headers(
    incoming: dict[str, str],
    endpoint: GatewayChannelEndpoint,
    channel: GatewayChannel,
) -> dict[str, str]:
    headers = {
        key.lower(): value
        for key, value in incoming.items()
        if key.lower() not in SKIP_REQUEST_HEADERS
    }
    headers.update(_decrypt_json_headers(endpoint.extra_headers_ciphertext))

    credential = decrypt_secret(endpoint.credential_ciphertext or channel.credential_ciphertext)
    if endpoint.auth_type == "bearer":
        headers["authorization"] = f"Bearer {credential}"
    elif endpoint.auth_type == "x-api-key":
        headers["x-api-key"] = credential
    elif endpoint.auth_type == "api-key":
        headers["api-key"] = credential
    return headers


def prepare_request_body(
    raw_body: bytes,
    protocol: str,
    payload: dict,
    stream: bool,
) -> bytes:
    """OpenAI 流式请求补 stream_options.include_usage；其余场景原样返回。"""
    if protocol != "openai" or not stream:
        return raw_body
    stream_options = payload.get("stream_options")
    if not isinstance(stream_options, dict):
        stream_options = {}
    if stream_options.get("include_usage"):
        return raw_body
    stream_options["include_usage"] = True
    payload["stream_options"] = stream_options
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _safe_response_headers(headers: httpx.Headers) -> dict[str, str]:
    return {
        key: value
        for key, value in headers.items()
        if key.lower() not in HOP_BY_HOP
        and key.lower() not in {"content-length", "content-encoding"}
    }


def resolve_timeouts(endpoint, channel, values: dict) -> tuple[float, float, float]:
    total = endpoint.timeout_seconds or channel.timeout_seconds or values.get("total_timeout", 60)
    return (
        float(values.get("connect_timeout", 10)),
        float(values.get("first_token_timeout", 30)),
        float(total),
    )


def compute_backoff_seconds(attempt_index: int, base_ms: int, rng=None) -> float:
    rng = rng or random
    base = max(0, base_ms) / 1000 * (2**attempt_index)
    return base * rng.uniform(0.8, 1.2)


def parse_retry_after(headers: Mapping[str, str]) -> int:
    value = None
    for key, item in headers.items():
        if key.lower() == "retry-after":
            value = item
            break
    if value is None:
        return 0
    try:
        return max(0, int(str(value).strip()))
    except (TypeError, ValueError):
        return 0


async def send_request(
    *,
    method: str,
    request_path: str,
    raw_body: bytes,
    protocol: str,
    payload: dict,
    stream: bool,
    endpoint: GatewayChannelEndpoint,
    channel: GatewayChannel,
    incoming_headers: dict[str, str],
    connect_timeout: float,
    first_token_timeout: float,
) -> UpstreamResult:
    url = build_upstream_url(endpoint.base_url, request_path)
    headers = build_upstream_headers(incoming_headers, endpoint, channel)
    body = prepare_request_body(raw_body, protocol, payload, stream)
    client_kwargs: dict = {
        "timeout": httpx.Timeout(
            connect=connect_timeout,
            read=None,
            write=connect_timeout,
            pool=connect_timeout,
        )
    }
    if TRANSPORT is not None:
        client_kwargs["transport"] = TRANSPORT
    elif channel.proxy_url:
        client_kwargs["proxy"] = channel.proxy_url
    client = httpx.AsyncClient(**client_kwargs)
    started = time.perf_counter()

    try:
        request = client.build_request(method, url, headers=headers, content=body)
        upstream = await client.send(request, stream=True)
    except httpx.TimeoutException:
        await client.aclose()
        raise UpstreamTimeoutError from None
    except httpx.HTTPError:
        await client.aclose()
        raise UpstreamConnectionError from None

    iterator = upstream.aiter_bytes()
    try:
        first_chunk = await asyncio.wait_for(anext(iterator), timeout=first_token_timeout)
        first_token_ms = int((time.perf_counter() - started) * 1000)
    except StopAsyncIteration:
        first_chunk = b""
        first_token_ms = None
    except TimeoutError:
        await upstream.aclose()
        await client.aclose()
        raise UpstreamTimeoutError from None
    except httpx.TimeoutException:
        await upstream.aclose()
        await client.aclose()
        raise UpstreamTimeoutError from None
    except httpx.HTTPError:
        await upstream.aclose()
        await client.aclose()
        raise UpstreamConnectionError from None

    if stream:

        async def iterator_with_first():
            try:
                if first_chunk:
                    yield first_chunk
                async for chunk in iterator:
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        return UpstreamResult(
            status_code=upstream.status_code,
            headers=upstream.headers,
            first_token_ms=first_token_ms,
            latency_ms=int((time.perf_counter() - started) * 1000),
            body_iterator=iterator_with_first(),
            _close=_close_upstream(upstream, client),
        )

    chunks = [first_chunk] if first_chunk else []
    try:
        async for chunk in iterator:
            chunks.append(chunk)
    except httpx.TimeoutException:
        await upstream.aclose()
        await client.aclose()
        raise UpstreamTimeoutError from None
    except httpx.HTTPError:
        await upstream.aclose()
        await client.aclose()
        raise UpstreamConnectionError from None

    await upstream.aclose()
    await client.aclose()
    return UpstreamResult(
        status_code=upstream.status_code,
        headers=upstream.headers,
        first_token_ms=first_token_ms,
        latency_ms=int((time.perf_counter() - started) * 1000),
        content=b"".join(chunks),
    )


def _close_upstream(upstream: httpx.Response, client: httpx.AsyncClient):
    async def close():
        await upstream.aclose()
        await client.aclose()

    return close
