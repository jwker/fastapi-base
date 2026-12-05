"""WP8 路由与重试测试：能力过滤、权重、被动健康、超时、故障转移和决策日志。"""

import json
import random
import uuid
from types import SimpleNamespace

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
from app.services.gateway import health, proxy, routing
from app.services.gateway import settings as settings_service
from app.services.gateway.virtual_key import generate_virtual_key

BASE = "/api/v1/gateway"


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


@pytest.fixture(autouse=True)
def upstream_transport(upstream_mock, monkeypatch):
    monkeypatch.setattr(proxy, "TRANSPORT", upstream_mock.transport)
    return upstream_mock


async def _configure(db, **overrides):
    values = {
        "retry_count": 2,
        "backoff_ms": 0,
        "total_timeout": 5,
        "first_token_timeout": 2,
        "connect_timeout": 1,
        "retry_status_codes": [429, 500, 502, 503, 504, 529],
    }
    values.update(overrides)
    await settings_service.update_settings(db, values)


async def _setup_multi(db, admin_user, endpoint_specs: list[dict]):
    suffix = uuid.uuid4().hex[:8]
    generated = generate_virtual_key()
    channel = GatewayChannel(
        name=f"重试渠道-{suffix}",
        provider="OpenAI",
        credential_ciphertext=encrypt_secret("sk-channel-secret"),
    )
    model = GatewayModel(
        name=f"retry-model-{suffix}",
        context_window=128000,
        modality=["text"],
        capabilities=["stream", "tools", "thinking"],
    )
    key = GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name=f"重试密钥-{suffix}",
        key_prefix=generated.key_prefix,
        key_hash=generated.key_hash,
        key_last4=generated.key_last4,
        protocol_scope=["openai", "anthropic"],
        model_scope=["*"],
        rpm_limit=600,
        status=1,
    )
    db.add_all([channel, model, key])
    await db.flush()

    endpoints = []
    for index, spec in enumerate(endpoint_specs):
        endpoint = GatewayChannelEndpoint(
            channel_id=channel.id,
            protocol=spec.get("protocol", "openai"),
            base_url=spec["base_url"],
            auth_type="bearer",
            capabilities=spec.get("capabilities", ["stream", "tools", "thinking"]),
            enabled=spec.get("enabled", True),
        )
        db.add(endpoint)
        await db.flush()
        db.add(
            GatewayModelBinding(
                model_id=model.id,
                endpoint_id=endpoint.id,
                upstream_model_id=f"upstream-{index}",
                input_price=1,
                output_price=2,
                weight=spec.get("weight", 100),
                priority=spec.get("priority", 100),
                status=spec.get("binding_status", 1),
            )
        )
        endpoints.append(endpoint)

    await db.commit()
    for endpoint in endpoints:
        await db.refresh(endpoint)
    await db.refresh(model)
    return {
        "plaintext": generated.plaintext,
        "channel": channel,
        "model": model,
        "endpoints": endpoints,
    }


def _openai_body(model_name: str, **overrides):
    return {
        "model": model_name,
        "messages": [{"role": "user", "content": "hello"}],
        **overrides,
    }


async def _post(client, path, body, plaintext):
    return await client.post(
        path,
        headers={
            "Authorization": f"Bearer {plaintext}",
            "Content-Type": "application/json",
        },
        content=json.dumps(body).encode(),
    )


# ---------- 能力判定 ----------


@pytest.mark.parametrize(
    ("protocol", "payload", "expected"),
    [
        ("openai", {"stream": True}, {"stream"}),
        ("openai", {"tools": [{"type": "function"}]}, {"tools"}),
        ("openai", {"tool_choice": "auto"}, {"tools"}),
        ("openai", {"reasoning_effort": "high"}, {"thinking"}),
        ("openai", {"response_format": {"type": "json_object"}}, {"structured_output"}),
        (
            "openai",
            {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]},
            {"multimodal"},
        ),
        ("anthropic", {"stream": True}, {"stream"}),
        ("anthropic", {"tools": [{"name": "x"}]}, {"tools"}),
        ("anthropic", {"thinking": {"type": "enabled"}}, {"thinking"}),
        (
            "anthropic",
            {"messages": [{"role": "user", "content": [{"cache_control": {"type": "ephemeral"}}]}]},
            {"prompt_cache"},
        ),
        (
            "anthropic",
            {"messages": [{"role": "user", "content": [{"type": "image"}]}]},
            {"multimodal"},
        ),
    ],
)
def test_required_capabilities(protocol, payload, expected):
    assert routing.required_capabilities(protocol, payload) == expected


def test_order_candidates_respects_priority_and_weights():
    def candidate(priority, weight):
        return SimpleNamespace(
            binding=SimpleNamespace(priority=priority, weight=weight),
            endpoint=SimpleNamespace(id=priority),
        )

    ordered = routing.order_candidates(
        [candidate(200, 100), candidate(100, 1), candidate(100, 100)]
    )
    assert [item.binding.priority for item in ordered] == [100, 100, 200]

    picks = {"heavy": 0, "light": 0}
    heavy = candidate(100, 100)
    light = candidate(100, 1)
    heavy.endpoint.id = "heavy"
    light.endpoint.id = "light"
    rng = random.Random(0)
    for _ in range(200):
        first = routing.order_candidates([light, heavy], rng=rng)[0]
        picks[first.endpoint.id] += 1
    assert picks["heavy"] > picks["light"] * 10


# ---------- 被动健康 ----------


@pytest.mark.asyncio
async def test_passive_health_threshold_and_recovery(db):
    suffix = uuid.uuid4().hex[:8]
    channel = GatewayChannel(
        name=f"健康渠道-{suffix}", provider="OpenAI", credential_ciphertext="x"
    )
    db.add(channel)
    await db.flush()
    endpoint = GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol="openai",
        base_url="https://health.test/v1",
        auth_type="bearer",
        capabilities=["stream"],
    )
    db.add(endpoint)
    await db.commit()
    await db.refresh(endpoint)

    for _ in range(4):
        await health.record_failure(db, endpoint)
    assert await health.is_unavailable(endpoint.id) is False

    await health.record_failure(db, endpoint)
    assert await health.is_unavailable(endpoint.id) is True
    await db.refresh(endpoint)
    assert endpoint.health_status == "unavailable"

    await health.record_success(db, endpoint)
    assert await health.is_unavailable(endpoint.id) is False
    await db.refresh(endpoint)
    assert endpoint.health_status == "healthy"


# ---------- 超时与退避 ----------


def test_resolve_timeouts_prefers_endpoint_then_channel():
    endpoint = SimpleNamespace(timeout_seconds=45)
    channel = SimpleNamespace(timeout_seconds=30)
    values = {"connect_timeout": 10, "first_token_timeout": 20, "total_timeout": 60}
    assert proxy.resolve_timeouts(endpoint, channel, values) == (10, 20, 45)

    endpoint.timeout_seconds = None
    assert proxy.resolve_timeouts(endpoint, channel, values)[2] == 30

    channel.timeout_seconds = None
    assert proxy.resolve_timeouts(endpoint, channel, values)[2] == 60


def test_backoff_has_jitter_and_grows():
    rng = random.Random(0)
    first = proxy.compute_backoff_seconds(0, 500, rng)
    second = proxy.compute_backoff_seconds(1, 500, rng)
    assert 0.4 <= first <= 0.6
    assert 0.8 <= second <= 1.2


def test_parse_retry_after():
    assert proxy.parse_retry_after({"retry-after": "3"}) == 3
    assert proxy.parse_retry_after({}) == 0
    assert proxy.parse_retry_after({"retry-after": "not-a-number"}) == 0


# ---------- 故障转移 ----------


@pytest.mark.asyncio
async def test_failover_on_503(client, admin_user, db, upstream_mock):
    setup = await _setup_multi(
        db,
        admin_user,
        [
            {"base_url": "https://upstream1.test/v1", "priority": 100},
            {"base_url": "https://upstream2.test/v1", "priority": 200},
        ],
    )
    await _configure(db)

    def handler(request):
        if "upstream1" in str(request.url):
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(200, json={"id": "ok"})

    upstream_mock.set_handler(handler)
    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == "ok"
    assert [str(request.url).split("/")[2] for request in upstream_mock.requests] == [
        "upstream1.test",
        "upstream2.test",
    ]

    async with AsyncSessionLocal() as session:
        log = (await session.execute(select(GatewayRequestLog))).scalars().one()
    assert log.retry_count == 1
    assert len(log.route_decision["attempts"]) == 2


@pytest.mark.asyncio
async def test_429_switches_candidate_immediately(client, admin_user, db, upstream_mock):
    setup = await _setup_multi(
        db,
        admin_user,
        [
            {"base_url": "https://upstream1.test/v1", "priority": 100},
            {"base_url": "https://upstream2.test/v1", "priority": 200},
        ],
    )
    await _configure(db, backoff_ms=5000)

    def handler(request):
        if "upstream1" in str(request.url):
            return httpx.Response(429, headers={"Retry-After": "30"}, json={"error": "rpm"})
        return httpx.Response(200, json={"id": "ok"})

    upstream_mock.set_handler(handler)
    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 200
    assert len(upstream_mock.requests) == 2


@pytest.mark.asyncio
async def test_non_retryable_status_does_not_failover(client, admin_user, db, upstream_mock):
    setup = await _setup_multi(
        db,
        admin_user,
        [
            {"base_url": "https://upstream1.test/v1", "priority": 100},
            {"base_url": "https://upstream2.test/v1", "priority": 200},
        ],
    )
    await _configure(db)
    upstream_mock.set_response(httpx.Response(400, json={"error": "bad request"}))

    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 400
    assert len(upstream_mock.requests) == 1


@pytest.mark.asyncio
async def test_retry_exhaustion_returns_last_upstream_response(
    client, admin_user, db, upstream_mock
):
    setup = await _setup_multi(
        db,
        admin_user,
        [
            {"base_url": "https://upstream1.test/v1", "priority": 100},
            {"base_url": "https://upstream2.test/v1", "priority": 200},
        ],
    )
    await _configure(db)

    def handler(request):
        host = str(request.url).split("/")[2]
        return httpx.Response(500, json={"error": host})

    upstream_mock.set_handler(handler)
    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 500
    assert resp.json()["error"] == "upstream2.test"
    assert len(upstream_mock.requests) == 2


@pytest.mark.asyncio
async def test_connection_errors_return_503(client, admin_user, db, upstream_mock):
    setup = await _setup_multi(
        db, admin_user, [{"base_url": "https://upstream1.test/v1", "priority": 100}]
    )
    await _configure(db, retry_count=0)

    def handler(request):
        raise httpx.ConnectError("connection refused")

    upstream_mock.set_handler(handler)
    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "upstream_unavailable"


@pytest.mark.asyncio
async def test_capability_not_supported(client, admin_user, db):
    setup = await _setup_multi(
        db,
        admin_user,
        [
            {
                "base_url": "https://upstream1.test/v1",
                "priority": 100,
                "capabilities": ["stream"],
            }
        ],
    )
    await _configure(db)
    resp = await _post(
        client,
        "/v1/chat/completions",
        _openai_body(setup["model"].name, tools=[{"type": "function"}]),
        setup["plaintext"],
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "capability_not_supported"
    assert "工具调用" in resp.json()["error"]["message"]


@pytest.mark.asyncio
async def test_all_unhealthy_returns_503(client, admin_user, db, upstream_mock):
    setup = await _setup_multi(
        db, admin_user, [{"base_url": "https://upstream1.test/v1", "priority": 100}]
    )
    await _configure(db)
    for _ in range(5):
        await health.record_failure(db, setup["endpoints"][0])

    resp = await _post(
        client, "/v1/chat/completions", _openai_body(setup["model"].name), setup["plaintext"]
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "upstream_unavailable"
    assert upstream_mock.requests == []
