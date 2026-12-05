"""上游请求转发：请求体原样透传、鉴权头替换和必要请求头保留。

WP8 会在此基础上增加候选构建、超时、重试、故障转移与被动健康；
这里只处理 WP7 的单端点透传。
"""

import json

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

    credential_ciphertext = endpoint.credential_ciphertext or channel.credential_ciphertext
    credential = decrypt_secret(credential_ciphertext)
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


async def forward_request(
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
) -> Response:
    url = build_upstream_url(endpoint.base_url, request_path)
    headers = build_upstream_headers(incoming_headers, endpoint, channel)
    body = prepare_request_body(raw_body, protocol, payload, stream)
    client = httpx.AsyncClient(timeout=60.0, transport=TRANSPORT)

    if stream:
        request = client.build_request(method, url, headers=headers, content=body)
        try:
            upstream = await client.send(request, stream=True)
        except Exception:
            await client.aclose()
            raise

        async def iterator():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        return StreamingResponse(
            iterator(),
            status_code=upstream.status_code,
            headers=_safe_response_headers(upstream.headers),
        )

    try:
        response = await client.request(method, url, headers=headers, content=body)
    finally:
        await client.aclose()

    return Response(
        content=response.content,
        status_code=response.status_code,
        headers=_safe_response_headers(response.headers),
    )
