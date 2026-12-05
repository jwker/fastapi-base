"""WP9 数据面计量集成测试：非流式/流式 usage 写入请求日志。"""

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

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
from app.services.gateway import proxy
from app.services.gateway.virtual_key import generate_virtual_key


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


@pytest.fixture(autouse=True)
def upstream_transport(upstream_mock, monkeypatch):
    monkeypatch.setattr(proxy, "TRANSPORT", upstream_mock.transport)
    return upstream_mock


async def _setup(db, admin_user, *, protocol: str, model_name: str):
    suffix = uuid.uuid4().hex[:8]
    generated = generate_virtual_key()
    channel = GatewayChannel(
        name=f"计量渠道-{suffix}",
        provider="OpenAI" if protocol == "openai" else "Anthropic",
        credential_ciphertext=encrypt_secret("sk-channel-secret"),
    )
    model = GatewayModel(
        name=model_name,
        context_window=1000,
        modality=["text"],
        capabilities=["stream"],
    )
    db.add_all([channel, model])
    await db.flush()
    endpoint = GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol=protocol,
        base_url="https://upstream.test/v1" if protocol == "openai" else "https://upstream.test",
        auth_type="bearer" if protocol == "openai" else "x-api-key",
        capabilities=["stream"],
    )
    db.add(endpoint)
    await db.flush()
    binding = GatewayModelBinding(
        model_id=model.id,
        endpoint_id=endpoint.id,
        upstream_model_id="upstream",
        input_price=Decimal("1"),
        output_price=Decimal("2"),
        cache_read_price=Decimal("0.5"),
        cache_write_price=Decimal("0.25"),
        reasoning_price=Decimal("3"),
        weight=100,
        priority=100,
    )
    key = GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name=f"计量密钥-{suffix}",
        key_prefix=generated.key_prefix,
        key_hash=generated.key_hash,
        key_last4=generated.key_last4,
        protocol_scope=["openai", "anthropic"],
        model_scope=["*"],
        rpm_limit=600,
    )
    db.add_all([binding, key])
    await db.commit()
    return generated.plaintext, model


def _openai_body(model_name: str, **overrides):
    return {
        "model": model_name,
        "messages": [{"role": "user", "content": "hi"}],
        **overrides,
    }


def _anthropic_body(model_name: str, **overrides):
    return {
        "model": model_name,
        "max_tokens": 64,
        "messages": [{"role": "user", "content": "hi"}],
        **overrides,
    }


async def _post(client, path, body, plaintext, **headers):
    return await client.post(
        path,
        headers={
            "Authorization": f"Bearer {plaintext}",
            "Content-Type": "application/json",
            **headers,
        },
        content=json.dumps(body).encode(),
    )


async def _logs():
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(GatewayRequestLog))).scalars().all()


@pytest.mark.asyncio
async def test_openai_non_stream_usage_and_cost(client, admin_user, db, upstream_mock):
    plaintext, model = await _setup(db, admin_user, protocol="openai", model_name="meter-openai")
    upstream_mock.set_response(
        httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "prompt_tokens_details": {"cached_tokens": 20},
                    "completion_tokens_details": {"reasoning_tokens": 10},
                },
            },
        )
    )

    resp = await _post(client, "/v1/chat/completions", _openai_body(model.name), plaintext)
    assert resp.status_code == 200

    logs = await _logs()
    log = logs[0]
    assert log.input_tokens == 80
    assert log.output_tokens == 40
    assert log.cache_read_tokens == 20
    assert log.cache_write_tokens == 0
    assert log.reasoning_tokens == 10
    assert log.total_tokens == 150
    assert log.cost_usd == Decimal("0.000200")
    assert log.usage_missing is False
    assert log.price_missing is False


@pytest.mark.asyncio
async def test_openai_stream_usage_from_final_chunk(client, admin_user, db, upstream_mock):
    plaintext, model = await _setup(db, admin_user, protocol="openai", model_name="meter-stream")
    upstream_mock.set_response(
        httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
                b'data: {"choices":[],"usage":{"prompt_tokens":100,"completion_tokens":50,'
                b'"prompt_tokens_details":{"cached_tokens":20},'
                b'"completion_tokens_details":{"reasoning_tokens":10}}}\n\n'
                b"data: [DONE]\n\n"
            ),
        )
    )

    resp = await _post(
        client, "/v1/chat/completions", _openai_body(model.name, stream=True), plaintext
    )
    assert resp.status_code == 200
    assert "data: [DONE]" in resp.text

    logs = await _logs()
    log = logs[0]
    assert log.stream is True
    assert log.input_tokens == 80
    assert log.output_tokens == 40
    assert log.reasoning_tokens == 10
    assert log.cost_usd == Decimal("0.000200")


@pytest.mark.asyncio
async def test_anthropic_non_stream_usage_and_cost(client, admin_user, db, upstream_mock):
    plaintext, model = await _setup(db, admin_user, protocol="anthropic", model_name="meter-claude")
    upstream_mock.set_response(
        httpx.Response(
            200,
            json={
                "id": "msg_1",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 40,
                    "cache_read_input_tokens": 20,
                    "cache_creation_input_tokens": 10,
                },
            },
        )
    )

    resp = await _post(
        client,
        "/v1/messages",
        _anthropic_body(model.name),
        plaintext,
        **{"anthropic-version": "2023-06-01"},
    )
    assert resp.status_code == 200

    logs = await _logs()
    log = logs[0]
    assert log.input_tokens == 100
    assert log.output_tokens == 40
    assert log.cache_read_tokens == 20
    assert log.cache_write_tokens == 10
    assert log.total_tokens == 170
    assert log.cost_usd == Decimal("0.000193")


@pytest.mark.asyncio
async def test_anthropic_stream_usage_from_events(client, admin_user, db, upstream_mock):
    plaintext, model = await _setup(
        db, admin_user, protocol="anthropic", model_name="meter-cstream"
    )
    upstream_mock.set_response(
        httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                b'data: {"type":"message_start","message":{"usage":'
                b'{"input_tokens":100,"cache_read_input_tokens":20,'
                b'"cache_creation_input_tokens":10}}}\n\n'
                b'data: {"type":"message_delta","usage":{"output_tokens":40}}\n\n'
            ),
        )
    )

    resp = await _post(
        client,
        "/v1/messages",
        _anthropic_body(model.name, stream=True),
        plaintext,
        **{"anthropic-version": "2023-06-01"},
    )
    assert resp.status_code == 200

    logs = await _logs()
    log = logs[0]
    assert log.input_tokens == 100
    assert log.output_tokens == 40
    assert log.cache_read_tokens == 20
    assert log.cache_write_tokens == 10
    assert log.cost_usd == Decimal("0.000193")


@pytest.mark.asyncio
async def test_missing_usage_marks_flag_and_zero_cost(client, admin_user, db, upstream_mock):
    plaintext, model = await _setup(db, admin_user, protocol="openai", model_name="meter-missing")
    upstream_mock.set_response(httpx.Response(200, json={"id": "chatcmpl-no-usage"}))

    resp = await _post(client, "/v1/chat/completions", _openai_body(model.name), plaintext)
    assert resp.status_code == 200

    logs = await _logs()
    log = logs[0]
    assert log.usage_missing is True
    assert log.total_tokens == 0
    assert log.cost_usd == 0
