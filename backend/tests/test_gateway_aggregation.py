"""WP9 按天聚合测试：UTC 日期分组、先删后建、幂等与错误计数。"""

import hashlib
import uuid
from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayRequestLog,
    GatewayUsageDaily,
    GatewayVirtualKey,
)
from app.services.gateway.aggregation import aggregate_day

DAY1 = date(2026, 1, 15)
DAY2 = date(2026, 1, 16)


async def _fixture(db, admin_user):
    suffix = uuid.uuid4().hex[:8]
    key = GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name=f"聚合密钥-{suffix}",
        key_prefix="lgw_sk_agg",
        key_hash=hashlib.sha256(suffix.encode()).hexdigest(),
        key_last4="agg1",
        protocol_scope=["openai"],
        model_scope=["*"],
    )
    model = GatewayModel(
        name=f"aggregate-model-{suffix}",
        context_window=1000,
        modality=["text"],
        capabilities=["stream"],
    )
    channel = GatewayChannel(
        name=f"聚合渠道-{suffix}", provider="OpenAI", credential_ciphertext="x"
    )
    db.add_all([key, model, channel])
    await db.flush()
    endpoint = GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol="openai",
        base_url="https://agg.test/v1",
        auth_type="bearer",
        capabilities=["stream"],
    )
    db.add(endpoint)
    await db.commit()
    await db.refresh(key)
    await db.refresh(model)
    await db.refresh(channel)
    await db.refresh(endpoint)
    return key, model, channel, endpoint


def _log(key, model, channel, endpoint, day: date, *, status: int, tokens: int, cost: str):
    return GatewayRequestLog(
        request_id=f"req-{uuid.uuid4().hex}",
        request_path="/v1/chat/completions",
        created_at=datetime.combine(day, time(12, 0), tzinfo=UTC),
        user_id=key.owner_user_id,
        virtual_key_id=key.id,
        protocol="openai",
        model_name=model.name,
        channel_id=channel.id,
        endpoint_id=endpoint.id,
        status_code=status,
        latency_ms=10,
        input_tokens=tokens,
        output_tokens=tokens,
        total_tokens=tokens * 2,
        cost_usd=Decimal(cost),
    )


@pytest.mark.asyncio
async def test_aggregate_day_is_idempotent_and_groups_by_utc_date(db, admin_user):
    key, model, channel, endpoint = await _fixture(db, admin_user)
    db.add_all(
        [
            _log(key, model, channel, endpoint, DAY1, status=200, tokens=10, cost="0.001"),
            _log(key, model, channel, endpoint, DAY1, status=500, tokens=5, cost="0.002"),
            _log(key, model, channel, endpoint, DAY2, status=200, tokens=99, cost="9.999"),
        ]
    )
    await db.commit()

    first = await aggregate_day(db, DAY1)
    assert first == 1

    rows = (
        (await db.execute(select(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == DAY1)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.user_id == admin_user.id
    assert row.virtual_key_id == key.id
    assert row.model_id == model.id
    assert row.channel_id == channel.id
    assert row.endpoint_id == endpoint.id
    assert row.request_count == 2
    assert row.error_count == 1
    assert row.input_tokens == 15
    assert row.output_tokens == 15
    assert row.total_tokens == 30
    assert row.cost_usd == Decimal("0.003000")

    second = await aggregate_day(db, DAY1)
    assert second == 1
    rows = (
        (await db.execute(select(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == DAY1)))
        .scalars()
        .all()
    )
    assert len(rows) == 1

    day2_rows = (
        (await db.execute(select(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == DAY2)))
        .scalars()
        .all()
    )
    assert day2_rows == []

    await aggregate_day(db, DAY2)
    day2_rows = (
        (await db.execute(select(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == DAY2)))
        .scalars()
        .all()
    )
    assert len(day2_rows) == 1
    assert day2_rows[0].request_count == 1


@pytest.mark.asyncio
async def test_aggregate_empty_day(db):
    removed = await aggregate_day(db, date(2020, 1, 1))
    assert removed == 0
    rows = (
        (
            await db.execute(
                select(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == date(2020, 1, 1))
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


def test_next_aggregation_day_is_previous_utc_day():
    from app.services.gateway.aggregation import previous_utc_day

    assert previous_utc_day(datetime(2026, 1, 16, 0, 10, tzinfo=UTC)) == date(2026, 1, 15)
    assert previous_utc_day(datetime(2026, 1, 16, 23, 59, tzinfo=UTC)) == date(2026, 1, 15)
