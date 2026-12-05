"""WP6 用量与成本 API 测试：默认本月、汇总、四张归集表、筛选与权限。"""

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models.gateway import (
    GatewayChannel,
    GatewayModel,
    GatewayUsageDaily,
    GatewayVirtualKey,
)
from app.models.role import Role
from app.models.user import User

BASE = "/api/v1/gateway"
TODAY = datetime.now(UTC).date()
MONTH_START = TODAY.replace(day=1)
PREVIOUS_MONTH = MONTH_START - timedelta(days=1)


async def _create_user(db, username: str, role_name: str | None = None):
    roles = []
    if role_name:
        role = Role(name=role_name, code=f"role-{username}", status=1)
        roles.append(role)
    user = User(username=username, password_hash="x", nickname=username, roles=roles)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _create_key(db, owner, name: str, prefix: str):
    key = GatewayVirtualKey(
        owner_user_id=owner.id,
        name=name,
        key_prefix=prefix,
        key_hash=hashlib.sha256(f"{owner.id}-{name}".encode()).hexdigest(),
        key_last4="abcd",
        protocol_scope=["openai"],
        model_scope=["*"],
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    return key


async def _create_model(db, name: str):
    model = GatewayModel(
        name=name,
        context_window=128000,
        modality=["text"],
        capabilities=["stream"],
    )
    db.add(model)
    await db.commit()
    await db.refresh(model)
    return model


async def _create_channel(db, name: str):
    channel = GatewayChannel(name=name, provider="OpenAI", credential_ciphertext="ciphertext")
    db.add(channel)
    await db.commit()
    await db.refresh(channel)
    return channel


async def _create_usage(
    db,
    stat_date,
    user,
    key,
    model,
    channel,
    *,
    request_count: int,
    error_count: int,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
    cost_usd: str,
):
    total_tokens = (
        input_tokens + output_tokens + cache_read_tokens + cache_write_tokens + reasoning_tokens
    )
    row = GatewayUsageDaily(
        stat_date=stat_date,
        user_id=user.id,
        virtual_key_id=key.id,
        model_id=model.id,
        channel_id=channel.id,
        request_count=request_count,
        error_count=error_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        reasoning_tokens=reasoning_tokens,
        total_tokens=total_tokens,
        cost_usd=Decimal(cost_usd),
    )
    db.add(row)
    await db.commit()
    return row


async def _fixture_set(db):
    user1 = await _create_user(db, "usage_user_1", role_name="研发")
    user2 = await _create_user(db, "usage_user_2")
    key1 = await _create_key(db, user1, "用量密钥1", "lgw_sk_u1")
    key2 = await _create_key(db, user1, "用量密钥2", "lgw_sk_u2")
    key3 = await _create_key(db, user2, "用量密钥3", "lgw_sk_u3")
    model1 = await _create_model(db, "usage-model-1")
    model2 = await _create_model(db, "usage-model-2")
    channel1 = await _create_channel(db, "用量渠道1")
    channel2 = await _create_channel(db, "用量渠道2")

    row1 = await _create_usage(
        db,
        TODAY,
        user1,
        key1,
        model1,
        channel1,
        request_count=10,
        error_count=1,
        input_tokens=100,
        output_tokens=50,
        cache_read_tokens=10,
        cache_write_tokens=5,
        reasoning_tokens=2,
        cost_usd="1.230000",
    )
    row2 = await _create_usage(
        db,
        TODAY,
        user1,
        key2,
        model1,
        channel1,
        request_count=5,
        error_count=0,
        input_tokens=40,
        output_tokens=20,
        cost_usd="0.500000",
    )
    row3 = await _create_usage(
        db,
        TODAY,
        user2,
        key3,
        model2,
        channel2,
        request_count=2,
        error_count=0,
        input_tokens=10,
        output_tokens=5,
        cost_usd="0.100000",
    )
    previous = await _create_usage(
        db,
        PREVIOUS_MONTH,
        user1,
        key1,
        model1,
        channel1,
        request_count=99,
        error_count=9,
        input_tokens=999,
        output_tokens=999,
        cost_usd="9.990000",
    )
    return {
        "user1": user1,
        "user2": user2,
        "key1": key1,
        "key2": key2,
        "key3": key3,
        "model1": model1,
        "model2": model2,
        "channel1": channel1,
        "channel2": channel2,
        "row1": row1,
        "row2": row2,
        "row3": row3,
        "previous": previous,
    }


@pytest.mark.asyncio
async def test_summary_defaults_to_current_month_and_applies_filters(client, admin_headers, db):
    data = await _fixture_set(db)

    resp = await client.get(f"{BASE}/usage/summary", headers=admin_headers)
    assert resp.status_code == 200
    summary = resp.json()["data"]
    assert summary["request_count"] == 17
    assert summary["error_count"] == 1
    assert summary["input_tokens"] == 150
    assert summary["output_tokens"] == 75
    assert summary["cache_read_tokens"] == 10
    assert summary["cache_write_tokens"] == 5
    assert summary["reasoning_tokens"] == 2
    assert summary["total_tokens"] == 242
    assert float(summary["cost_usd"]) == pytest.approx(1.83)

    by_user = await client.get(
        f"{BASE}/usage/summary?user_id={data['user1'].id}", headers=admin_headers
    )
    assert by_user.json()["data"]["request_count"] == 15

    by_key = await client.get(
        f"{BASE}/usage/summary?virtual_key_id={data['key2'].id}", headers=admin_headers
    )
    assert by_key.json()["data"]["request_count"] == 5

    by_model = await client.get(
        f"{BASE}/usage/summary?model_id={data['model2'].id}", headers=admin_headers
    )
    assert by_model.json()["data"]["request_count"] == 2

    by_channel = await client.get(
        f"{BASE}/usage/summary?channel_id={data['channel1'].id}", headers=admin_headers
    )
    assert by_channel.json()["data"]["request_count"] == 15

    date_filtered = await client.get(
        f"{BASE}/usage/summary?start_date={PREVIOUS_MONTH.isoformat()}"
        f"&end_date={PREVIOUS_MONTH.isoformat()}",
        headers=admin_headers,
    )
    assert date_filtered.json()["data"]["request_count"] == 99


@pytest.mark.asyncio
async def test_usage_by_user(client, admin_headers, db):
    await _fixture_set(db)
    resp = await client.get(f"{BASE}/usage/by-user", headers=admin_headers)
    assert resp.status_code == 200
    items = {item["username"]: item for item in resp.json()["data"]}

    first = items["usage_user_1"]
    assert first["key_count"] == 2
    assert first["request_count"] == 15
    assert first["total_tokens"] == 227
    assert float(first["cost_usd"]) == pytest.approx(1.73)
    assert first["roles"] == ["研发"]

    second = items["usage_user_2"]
    assert second["key_count"] == 1
    assert second["request_count"] == 2
    assert second["roles"] == []


@pytest.mark.asyncio
async def test_usage_by_model_channel_and_key(client, admin_headers, db):
    await _fixture_set(db)

    by_model = await client.get(f"{BASE}/usage/by-model", headers=admin_headers)
    models = {item["model_name"]: item for item in by_model.json()["data"]}
    assert models["usage-model-1"]["request_count"] == 15
    assert models["usage-model-2"]["request_count"] == 2

    by_channel = await client.get(f"{BASE}/usage/by-channel", headers=admin_headers)
    channels = {item["channel_name"]: item for item in by_channel.json()["data"]}
    assert channels["用量渠道1"]["request_count"] == 15
    assert channels["用量渠道2"]["request_count"] == 2

    by_key = await client.get(f"{BASE}/usage/by-key", headers=admin_headers)
    keys = {item["key_name"]: item for item in by_key.json()["data"]}
    assert keys["用量密钥1"]["request_count"] == 10
    assert keys["用量密钥2"]["request_count"] == 5
    assert keys["用量密钥3"]["owner_username"] == "usage_user_2"
    assert keys["用量密钥2"]["key_prefix"] == "lgw_sk_u2"


@pytest.mark.asyncio
async def test_usage_empty_filter_and_invalid_range(client, admin_headers, db):
    await _fixture_set(db)

    empty = await client.get(f"{BASE}/usage/summary?user_id=999999", headers=admin_headers)
    summary = empty.json()["data"]
    assert summary["request_count"] == 0
    assert summary["total_tokens"] == 0
    assert float(summary["cost_usd"]) == 0

    by_user = await client.get(f"{BASE}/usage/by-user?user_id=999999", headers=admin_headers)
    assert by_user.json()["data"] == []

    invalid = await client.get(
        f"{BASE}/usage/summary?start_date=2026-12-31&end_date=2026-01-01", headers=admin_headers
    )
    assert invalid.status_code == 400


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "usage_api_user", "password": "usage123"},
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
        "/api/v1/auth/login", json={"username": "usage_api_user", "password": "usage123"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_usage_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/usage/summary", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_usage_api_requires_login(client):
    resp = await client.get(f"{BASE}/usage/summary")
    assert resp.status_code == 401
