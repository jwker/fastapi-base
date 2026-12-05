"""WP7 数据面测试：入口、协议、错误结构、鉴权、校验、透传与 /v1/models。"""

import json
import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.gateway_crypto import encrypt_secret
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
    GatewayRequestLog,
    GatewayVirtualKey,
)
from app.services.gateway.virtual_key import generate_virtual_key


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


@pytest.fixture(autouse=True)
def upstream_transport(upstream_mock, monkeypatch):
    from app.services.gateway import proxy

    monkeypatch.setattr(proxy, "TRANSPORT", upstream_mock.transport)
    return upstream_mock


async def _setup(
    db,
    admin_user,
    *,
    protocol: str = "openai",
    model_name: str = "gpt-4o",
    endpoint_enabled: bool = True,
    key_rpm: int | None = 60,
    key_scope: list[str] | None = None,
    key_protocols: list[str] | None = None,
    endpoint_credential: str | None = None,
    extra_headers: dict | None = None,
):
    suffix = uuid.uuid4().hex[:8]
    generated = generate_virtual_key()
    channel = GatewayChannel(
        name=f"渠道-{protocol}-{suffix}",
        provider="OpenAI" if protocol == "openai" else "Anthropic",
        credential_ciphertext=encrypt_secret("sk-channel-secret"),
    )
    model = GatewayModel(
        name=model_name,
        context_window=128000,
        modality=["text"],
        capabilities=["stream", "tools", "thinking"],
    )
    db.add_all([channel, model])
    await db.flush()

    endpoint = GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol=protocol,
        base_url="https://upstream.test/v1" if protocol == "openai" else "https://upstream.test",
        auth_type="bearer" if protocol == "openai" else "x-api-key",
        credential_ciphertext=(
            encrypt_secret(endpoint_credential) if endpoint_credential else None
        ),
        credential_hint="••••test" if endpoint_credential else None,
        extra_headers_ciphertext=(
            encrypt_secret(json.dumps(extra_headers)) if extra_headers else None
        ),
        capabilities=[
            "stream",
            "tools",
            "thinking",
            "prompt_cache",
            "structured_output",
            "multimodal",
        ],
        enabled=endpoint_enabled,
    )
    db.add(endpoint)
    await db.flush()

    binding = GatewayModelBinding(
        model_id=model.id,
        endpoint_id=endpoint.id,
        upstream_model_id=f"upstream-{model_name}",
        input_price=1,
        output_price=2,
        weight=100,
        priority=100,
        status=1,
    )
    key = GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name=f"数据面密钥-{suffix}",
        key_prefix=generated.key_prefix,
        key_hash=generated.key_hash,
        key_last4=generated.key_last4,
        protocol_scope=key_protocols or ["openai", "anthropic"],
        model_scope=key_scope or ["*"],
        rpm_limit=key_rpm,
        status=1,
    )
    db.add_all([binding, key])
    await db.commit()
    await db.refresh(channel)
    await db.refresh(endpoint)
    await db.refresh(model)
    await db.refresh(key)
    return {
        "plaintext": generated.plaintext,
        "channel": channel,
        "endpoint": endpoint,
        "model": model,
        "key": key,
    }


def _auth(plaintext: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {plaintext}"}


def _openai_body(model_name: str = "gpt-4o", **overrides) -> dict:
    return {
        "model": model_name,
        "messages": [{"role": "user", "content": "hello"}],
        **overrides,
    }


def _anthropic_body(model_name: str = "claude-3", **overrides) -> dict:
    return {
        "model": model_name,
        "max_tokens": 128,
        "messages": [{"role": "user", "content": "hello"}],
        **overrides,
    }


async def _post_json(client, path: str, body: dict, headers: dict):
    return await client.post(
        path,
        headers={**headers, "Content-Type": "application/json"},
        content=json.dumps(body).encode("utf-8"),
    )


async def _log_count() -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(GatewayRequestLog))).scalar_one()


# ---------- 入口、路径与方法 ----------


@pytest.mark.asyncio
async def test_unknown_path_uses_openai_error_structure(client):
    resp = await client.post("/v1/foo", json={})
    assert resp.status_code == 404
    body = resp.json()
    assert body["error"]["code"] == "path_not_found"
    assert body["error"]["type"] == "invalid_request_error"
    assert "/v1/chat/completions" in body["error"]["message"]
    assert resp.headers["X-Request-ID"]
    assert await _log_count() == 1


@pytest.mark.asyncio
async def test_unknown_messages_path_uses_anthropic_error_structure(client):
    resp = await client.post("/v1/messages/foo", json={})
    assert resp.status_code == 404
    body = resp.json()
    assert body["type"] == "error"
    assert body["error"]["type"] == "not_found_error"
    assert resp.headers["X-Request-ID"]


@pytest.mark.asyncio
async def test_unknown_path_with_anthropic_version_uses_anthropic_structure(client):
    resp = await client.post("/v1/foo", headers={"anthropic-version": "2023-06-01"}, json={})
    assert resp.status_code == 404
    assert resp.json()["error"]["type"] == "not_found_error"


@pytest.mark.asyncio
async def test_method_not_allowed_returns_405_with_allow(client):
    resp = await client.get("/v1/chat/completions")
    assert resp.status_code == 405
    assert resp.headers["Allow"] == "POST"
    body = resp.json()
    assert body["error"]["code"] == "method_not_allowed"
    assert "仅支持 POST" in body["error"]["message"]

    anthropic = await client.get("/v1/messages")
    assert anthropic.status_code == 405
    assert anthropic.json()["error"]["type"] == "invalid_request_error"

    models = await client.post("/v1/models")
    assert models.status_code == 405
    assert models.headers["Allow"] == "GET"


# ---------- 鉴权与校验 ----------


@pytest.mark.asyncio
async def test_missing_api_key_returns_401_in_entry_structure(client, admin_user, db):
    await _setup(db, admin_user)
    openai = await client.post("/v1/chat/completions", json=_openai_body())
    assert openai.status_code == 401
    assert openai.json()["error"]["code"] == "invalid_api_key"

    anthropic = await client.post(
        "/v1/messages",
        headers={"anthropic-version": "2023-06-01"},
        json=_anthropic_body("claude-3"),
    )
    assert anthropic.status_code == 401
    assert anthropic.json()["type"] == "error"


@pytest.mark.asyncio
async def test_protocol_scope_and_model_scope_enforced(client, admin_user, db):
    setup = await _setup(
        db, admin_user, protocol="anthropic", model_name="claude-3", key_protocols=["anthropic"]
    )
    resp = await _post_json(
        client, "/v1/chat/completions", _openai_body(), _auth(setup["plaintext"])
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "protocol_not_allowed"

    scoped = await _setup(db, admin_user, model_name="gpt-4o", key_scope=["claude-*"])
    resp = await _post_json(
        client, "/v1/chat/completions", _openai_body("gpt-4o"), _auth(scoped["plaintext"])
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "model_not_allowed"


@pytest.mark.asyncio
async def test_openai_validation(client, admin_user, db):
    setup = await _setup(db, admin_user)
    missing_model = await _post_json(
        client,
        "/v1/chat/completions",
        {"messages": [{"role": "user", "content": "x"}]},
        _auth(setup["plaintext"]),
    )
    assert missing_model.status_code == 400
    assert missing_model.json()["error"]["code"] == "invalid_request_error"

    bad_json = await client.post(
        "/v1/chat/completions",
        headers={**_auth(setup["plaintext"]), "Content-Type": "application/json"},
        content=b"{not-json",
    )
    assert bad_json.status_code == 400


@pytest.mark.asyncio
async def test_anthropic_validation(client, admin_user, db):
    setup = await _setup(db, admin_user, protocol="anthropic", model_name="claude-3")
    missing_version = await _post_json(
        client, "/v1/messages", _anthropic_body("claude-3"), _auth(setup["plaintext"])
    )
    assert missing_version.status_code == 400
    assert missing_version.json()["error"]["type"] == "invalid_request_error"

    missing_max_tokens = await _post_json(
        client,
        "/v1/messages",
        {
            "model": "claude-3",
            "messages": [{"role": "user", "content": "x"}],
        },
        {**_auth(setup["plaintext"]), "anthropic-version": "2023-06-01"},
    )
    assert missing_max_tokens.status_code == 400


@pytest.mark.asyncio
async def test_model_not_found_and_protocol_mismatch(client, admin_user, db):
    setup = await _setup(db, admin_user, model_name="gpt-4o")
    missing = await _post_json(
        client, "/v1/chat/completions", _openai_body("missing-model"), _auth(setup["plaintext"])
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "model_not_found"

    anthropic_setup = await _setup(db, admin_user, protocol="anthropic", model_name="claude-3")
    mismatch = await _post_json(
        client,
        "/v1/chat/completions",
        _openai_body("claude-3"),
        _auth(anthropic_setup["plaintext"]),
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "protocol_mismatch"


# ---------- 透传 ----------


@pytest.mark.asyncio
async def test_openai_passthrough_rewrites_auth_and_removes_hop_headers(
    client, admin_user, db, upstream_mock
):
    setup = await _setup(db, admin_user)
    upstream_mock.set_response(httpx.Response(200, json={"id": "chatcmpl-1", "choices": []}))
    body = _openai_body()
    raw = json.dumps(body).encode("utf-8")

    resp = await client.post(
        "/v1/chat/completions",
        headers={
            **_auth(setup["plaintext"]),
            "Content-Type": "application/json",
            "Proxy-Authorization": "should-be-removed",
            "X-Custom": "kept",
        },
        content=raw,
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == "chatcmpl-1"
    assert resp.headers["X-Request-ID"]

    sent = upstream_mock.requests[0]
    assert str(sent.url) == "https://upstream.test/v1/chat/completions"
    assert sent.headers["authorization"] == "Bearer sk-channel-secret"
    assert sent.headers["x-custom"] == "kept"
    assert "proxy-authorization" not in sent.headers
    assert "x-api-key" not in sent.headers
    assert sent.content == raw


@pytest.mark.asyncio
async def test_anthropic_passthrough_keeps_version_and_uses_endpoint_credential(
    client, admin_user, db, upstream_mock
):
    setup = await _setup(
        db,
        admin_user,
        protocol="anthropic",
        model_name="claude-3",
        endpoint_credential="sk-endpoint-secret",
    )
    upstream_mock.set_response(httpx.Response(200, json={"id": "msg_1", "content": []}))

    resp = await _post_json(
        client,
        "/v1/messages",
        _anthropic_body("claude-3"),
        {**_auth(setup["plaintext"]), "anthropic-version": "2023-06-01"},
    )
    assert resp.status_code == 200
    sent = upstream_mock.requests[0]
    assert str(sent.url) == "https://upstream.test/v1/messages"
    assert sent.headers["x-api-key"] == "sk-endpoint-secret"
    assert sent.headers["anthropic-version"] == "2023-06-01"


@pytest.mark.asyncio
async def test_openai_stream_injects_include_usage_and_passes_sse(
    client, admin_user, db, upstream_mock
):
    setup = await _setup(db, admin_user)
    upstream_mock.set_response(
        httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b'data: {"choices":[{"delta":{}}]}\n\ndata: [DONE]\n\n',
        )
    )
    body = _openai_body(stream=True)

    resp = await _post_json(client, "/v1/chat/completions", body, _auth(setup["plaintext"]))
    assert resp.status_code == 200
    assert "data: [DONE]" in resp.text
    assert resp.headers["content-type"].startswith("text/event-stream")

    sent_body = json.loads(upstream_mock.requests[0].content)
    assert sent_body["stream_options"]["include_usage"] is True


@pytest.mark.asyncio
async def test_upstream_error_is_passed_through(client, admin_user, db, upstream_mock):
    setup = await _setup(db, admin_user)
    upstream_body = {"error": {"message": "upstream exploded", "type": "server_error"}}
    upstream_mock.set_response(httpx.Response(503, json=upstream_body))

    resp = await _post_json(
        client, "/v1/chat/completions", _openai_body(), _auth(setup["plaintext"])
    )
    assert resp.status_code == 503
    assert resp.json() == upstream_body
    assert resp.headers["X-Request-ID"]

    async with AsyncSessionLocal() as session:
        log = (await session.execute(select(GatewayRequestLog))).scalars().one()
    assert log.error_code == "upstream_status"
    assert log.error_message == "upstream exploded"


# ---------- /v1/models ----------


@pytest.mark.asyncio
async def test_models_list_shape_and_scope(client, admin_user, db):
    setup = await _setup(db, admin_user, model_name="gpt-4o", key_scope=["gpt-*"])
    await _setup(db, admin_user, protocol="anthropic", model_name="claude-3")
    await _setup(db, admin_user, model_name="other-model")

    resp = await client.get("/v1/models", headers=_auth(setup["plaintext"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["object"] == "list"
    ids = [item["id"] for item in body["data"]]
    assert ids == ["gpt-4o"]
    item = body["data"][0]
    assert item["object"] == "model"
    assert item["owned_by"] == "lime-gateway"
    assert isinstance(item["created"], int)
    assert await _log_count() == 0


# ---------- count_tokens ----------


@pytest.mark.asyncio
async def test_count_tokens_passthrough_and_zero_cost_log(client, admin_user, db, upstream_mock):
    setup = await _setup(db, admin_user, protocol="anthropic", model_name="claude-3")
    upstream_mock.set_response(httpx.Response(200, json={"input_tokens": 42}))

    resp = await _post_json(
        client,
        "/v1/messages/count_tokens",
        {"model": "claude-3", "messages": [{"role": "user", "content": "x"}]},
        {**_auth(setup["plaintext"]), "anthropic-version": "2023-06-01"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"input_tokens": 42}
    assert str(upstream_mock.requests[0].url) == "https://upstream.test/v1/messages/count_tokens"

    async with AsyncSessionLocal() as session:
        logs = (await session.execute(select(GatewayRequestLog))).scalars().all()
    assert len(logs) == 1
    assert logs[0].request_path == "/v1/messages/count_tokens"
    assert logs[0].cost_usd == 0
    assert logs[0].input_tokens == 0


# ---------- 限流 ----------


@pytest.mark.asyncio
async def test_rpm_limit_returns_429_with_retry_after(client, admin_user, db):
    setup = await _setup(db, admin_user, key_rpm=1)
    first = await client.get("/v1/models", headers=_auth(setup["plaintext"]))
    assert first.status_code == 200

    second = await client.get("/v1/models", headers=_auth(setup["plaintext"]))
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(second.headers["Retry-After"]) >= 1


# ---------- 无 /v1 兼容别名 ----------


@pytest.mark.asyncio
async def test_openai_alias_paths(client, admin_user, db, upstream_mock):
    setup = await _setup(db, admin_user, model_name="alias-openai")
    upstream_mock.set_response(httpx.Response(200, json={"id": "alias-ok"}))

    resp = await _post_json(
        client,
        "/chat/completions",
        _openai_body("alias-openai"),
        _auth(setup["plaintext"]),
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == "alias-ok"

    models = await client.get("/models", headers=_auth(setup["plaintext"]))
    assert models.status_code == 200
    assert [item["id"] for item in models.json()["data"]] == ["alias-openai"]

    async with AsyncSessionLocal() as session:
        log = (await session.execute(select(GatewayRequestLog))).scalars().one()
    assert log.request_path == "/chat/completions"


@pytest.mark.asyncio
async def test_anthropic_alias_paths(client, admin_user, db, upstream_mock):
    setup = await _setup(db, admin_user, protocol="anthropic", model_name="alias-claude")
    upstream_mock.set_response(httpx.Response(200, json={"id": "msg_alias"}))
    headers = {**_auth(setup["plaintext"]), "anthropic-version": "2023-06-01"}

    message = await _post_json(client, "/messages", _anthropic_body("alias-claude"), headers)
    assert message.status_code == 200
    assert message.json()["id"] == "msg_alias"

    upstream_mock.set_response(httpx.Response(200, json={"input_tokens": 7}))
    count = await _post_json(
        client,
        "/messages/count_tokens",
        {"model": "alias-claude", "messages": [{"role": "user", "content": "hi"}]},
        headers,
    )
    assert count.status_code == 200
    assert count.json() == {"input_tokens": 7}

    async with AsyncSessionLocal() as session:
        logs = (await session.execute(select(GatewayRequestLog))).scalars().all()
    paths = {log.request_path for log in logs}
    assert paths == {"/messages", "/messages/count_tokens"}


@pytest.mark.asyncio
async def test_alias_method_and_path_errors(client):
    chat = await client.get("/chat/completions")
    assert chat.status_code == 405
    assert chat.headers["Allow"] == "POST"
    assert chat.json()["error"]["code"] == "method_not_allowed"

    messages = await client.get("/messages")
    assert messages.status_code == 405
    assert messages.json()["error"]["type"] == "invalid_request_error"

    unknown_anthropic = await client.post("/messages/unknown", json={})
    assert unknown_anthropic.status_code == 404
    assert unknown_anthropic.json()["error"]["type"] == "not_found_error"

    unknown_openai = await client.post("/models/unknown", json={})
    assert unknown_openai.status_code == 404
    assert unknown_openai.json()["error"]["code"] == "path_not_found"
