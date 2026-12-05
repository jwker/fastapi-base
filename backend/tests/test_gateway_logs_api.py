"""WP6 请求日志 API 测试：默认时间范围、筛选、倒序、分页、详情与权限。"""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayRequestLog,
    GatewayVirtualKey,
)

BASE = "/api/v1/gateway"


async def _create_related(db, admin_user):
    key = GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name="日志密钥",
        key_prefix="lgw_sk_log",
        key_hash=hashlib.sha256(b"log-key").hexdigest(),
        key_last4="log1",
        protocol_scope=["openai"],
        model_scope=["*"],
    )
    channel = GatewayChannel(name="日志渠道", provider="OpenAI", credential_ciphertext="ciphertext")
    db.add_all([key, channel])
    await db.flush()
    endpoint = GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol="openai",
        base_url="https://api.example.com/v1",
        auth_type="bearer",
        capabilities=["stream"],
    )
    db.add(endpoint)
    await db.commit()
    await db.refresh(key)
    await db.refresh(channel)
    await db.refresh(endpoint)
    return key, channel, endpoint


async def _create_log(db, admin_user, key, channel, endpoint, **overrides):
    payload = {
        "request_id": f"req-{uuid.uuid4().hex}",
        "request_path": "/v1/chat/completions",
        "created_at": datetime.now(UTC),
        "protocol": "openai",
        "model_name": "gpt-4o",
        "status_code": 200,
        "latency_ms": 100,
        "user_id": admin_user.id,
        "virtual_key_id": key.id,
        "channel_id": channel.id,
        "endpoint_id": endpoint.id,
        "upstream_model_id": "gpt-4o",
        "input_tokens": 10,
        "output_tokens": 5,
        "total_tokens": 15,
        "cost_usd": Decimal("0.001000"),
        "route_decision": {"candidates": [endpoint.id], "attempts": [], "reason": "唯一候选"},
    }
    payload.update(overrides)
    log = GatewayRequestLog(**payload)
    db.add(log)
    await db.commit()
    await db.refresh(log)
    return log


@pytest.mark.asyncio
async def test_list_defaults_to_last_hour(client, admin_headers, admin_user, db):
    key, channel, endpoint = await _create_related(db, admin_user)
    recent = await _create_log(db, admin_user, key, channel, endpoint)
    await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        created_at=datetime.now(UTC) - timedelta(hours=2),
        request_id="req-old",
    )

    resp = await client.get(f"{BASE}/logs", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["request_id"] == recent.request_id


@pytest.mark.asyncio
async def test_list_orders_by_created_at_desc(client, admin_headers, admin_user, db):
    key, channel, endpoint = await _create_related(db, admin_user)
    older = await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        created_at=datetime.now(UTC) - timedelta(minutes=20),
        request_id="req-older",
    )
    newer = await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        created_at=datetime.now(UTC) - timedelta(minutes=5),
        request_id="req-newer",
    )

    resp = await client.get(f"{BASE}/logs", headers=admin_headers)
    ids = [item["request_id"] for item in resp.json()["data"]["items"]]
    assert ids[0] == newer.request_id
    assert ids[1] == older.request_id


@pytest.mark.asyncio
async def test_list_filters(client, admin_headers, admin_user, db):
    key, channel, endpoint = await _create_related(db, admin_user)
    target = await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        protocol="anthropic",
        request_path="/v1/messages",
        model_name="claude-sonnet",
        status_code=429,
        error_code="rate_limit_exceeded",
        request_id="req-target-123",
    )
    await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        protocol="openai",
        model_name="gpt-4o",
        status_code=200,
    )

    cases = [
        "protocol=anthropic",
        "status_code=429",
        "model_name=claude-sonnet",
        f"user_id={admin_user.id}",
        f"virtual_key_id={key.id}",
        "request_id=target",
        f"endpoint_id={endpoint.id}",
    ]
    for query in cases:
        resp = await client.get(f"{BASE}/logs?{query}", headers=admin_headers)
        assert resp.status_code == 200, query
        ids = [item["request_id"] for item in resp.json()["data"]["items"]]
        assert target.request_id in ids, query


@pytest.mark.asyncio
async def test_list_pagination(client, admin_headers, admin_user, db):
    key, channel, endpoint = await _create_related(db, admin_user)
    for index in range(3):
        await _create_log(db, admin_user, key, channel, endpoint, request_id=f"req-page-{index}")

    resp = await client.get(f"{BASE}/logs?page=2&page_size=1", headers=admin_headers)
    data = resp.json()["data"]
    assert data["total"] == 3
    assert len(data["items"]) == 1


@pytest.mark.asyncio
async def test_log_detail_and_missing(client, admin_headers, admin_user, db):
    key, channel, endpoint = await _create_related(db, admin_user)
    log = await _create_log(
        db,
        admin_user,
        key,
        channel,
        endpoint,
        error_code="upstream_unavailable",
        error_message="上游暂不可用",
        retry_count=2,
        stream=True,
        first_token_ms=120,
    )

    resp = await client.get(f"{BASE}/logs/{log.request_id}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["request_id"] == log.request_id
    assert data["username"] == admin_user.username
    assert data["key_prefix"] == "lgw_sk_log"
    assert data["channel_name"] == "日志渠道"
    assert data["endpoint_label"] == f"日志渠道 · {endpoint.id}"
    assert data["error_code"] == "upstream_unavailable"
    assert data["error_message"] == "上游暂不可用"
    assert data["retry_count"] == 2
    assert data["route_decision"]["reason"] == "唯一候选"
    assert "request_body" not in resp.text
    assert "response_body" not in resp.text

    missing = await client.get(f"{BASE}/logs/req-missing", headers=admin_headers)
    assert missing.status_code == 404


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "log_user", "password": "log12345"},
    )
    user_id = created.json()["data"]["id"]
    roles = (await client.get("/api/v1/roles", headers=admin_headers)).json()["data"]["items"]
    user_role = next(role for role in roles if role["code"] == "user")
    await client.put(
        f"/api/v1/users/{user_id}",
        headers=admin_headers,
        json={"role_ids": [user_role["id"]]},
    )
    login = await client.post(
        "/api/v1/auth/login", json={"username": "log_user", "password": "log12345"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_log_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/logs", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_log_api_requires_login(client):
    resp = await client.get(f"{BASE}/logs")
    assert resp.status_code == 401
