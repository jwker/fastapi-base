"""用量与成本查询服务。

数据源是 gateway_usage_daily，按 UTC 日期聚合。默认查询本月，
支持按用户、密钥、模型、渠道筛选，以及四张归集表的汇总。
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import AppError
from app.models.gateway import (
    GatewayChannel,
    GatewayModel,
    GatewayUsageDaily,
    GatewayVirtualKey,
)
from app.models.user import User

TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "total_tokens",
)


def resolve_date_range(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    today = datetime.now(UTC).date()
    start = start_date or today.replace(day=1)
    end = end_date or today
    if start > end:
        raise AppError(400, "开始日期不能晚于结束日期")
    return start, end


def _conditions(
    start: date,
    end: date,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
):
    conditions = [
        GatewayUsageDaily.stat_date >= start,
        GatewayUsageDaily.stat_date <= end,
    ]
    if user_id is not None:
        conditions.append(GatewayUsageDaily.user_id == user_id)
    if virtual_key_id is not None:
        conditions.append(GatewayUsageDaily.virtual_key_id == virtual_key_id)
    if model_id is not None:
        conditions.append(GatewayUsageDaily.model_id == model_id)
    if channel_id is not None:
        conditions.append(GatewayUsageDaily.channel_id == channel_id)
    return conditions


def _sums():
    return [func.coalesce(func.sum(getattr(GatewayUsageDaily, field)), 0) for field in TOKEN_FIELDS]


def _decimal(value) -> Decimal:
    return Decimal(str(value or 0))


async def summary(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
) -> dict:
    start, end = resolve_date_range(start_date, end_date)
    conditions = _conditions(start, end, user_id, virtual_key_id, model_id, channel_id)
    row = (
        await db.execute(
            select(
                func.coalesce(func.sum(GatewayUsageDaily.request_count), 0),
                func.coalesce(func.sum(GatewayUsageDaily.error_count), 0),
                *_sums(),
                func.coalesce(func.sum(GatewayUsageDaily.cost_usd), 0),
            ).where(*conditions)
        )
    ).one()
    (
        request_count,
        error_count,
        input_tokens,
        output_tokens,
        cache_read_tokens,
        cache_write_tokens,
        reasoning_tokens,
        total_tokens,
        cost_usd,
    ) = row
    return {
        "request_count": int(request_count or 0),
        "error_count": int(error_count or 0),
        "input_tokens": int(input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "cache_read_tokens": int(cache_read_tokens or 0),
        "cache_write_tokens": int(cache_write_tokens or 0),
        "reasoning_tokens": int(reasoning_tokens or 0),
        "total_tokens": int(total_tokens or 0),
        "cost_usd": _decimal(cost_usd),
    }


async def by_user(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
) -> list[dict]:
    start, end = resolve_date_range(start_date, end_date)
    conditions = _conditions(start, end, user_id, virtual_key_id, model_id, channel_id)
    rows = (
        await db.execute(
            select(
                GatewayUsageDaily.user_id,
                func.sum(GatewayUsageDaily.request_count),
                func.count(func.distinct(GatewayUsageDaily.virtual_key_id)),
                func.sum(GatewayUsageDaily.total_tokens),
                func.sum(GatewayUsageDaily.cost_usd),
            )
            .where(*conditions)
            .group_by(GatewayUsageDaily.user_id)
            .order_by(func.sum(GatewayUsageDaily.cost_usd).desc())
        )
    ).all()

    user_ids = [row[0] for row in rows if row[0] is not None]
    users = {}
    if user_ids:
        users = {
            user.id: user
            for user in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars()
        }

    result = []
    for row_user_id, request_count, key_count, total_tokens, cost_usd in rows:
        user = users.get(row_user_id)
        result.append(
            {
                "user_id": row_user_id,
                "username": user.username if user else None,
                "nickname": user.nickname if user else None,
                "roles": [role.name for role in user.roles] if user else [],
                "key_count": int(key_count or 0),
                "request_count": int(request_count or 0),
                "total_tokens": int(total_tokens or 0),
                "cost_usd": _decimal(cost_usd),
            }
        )
    return result


async def by_model(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
) -> list[dict]:
    start, end = resolve_date_range(start_date, end_date)
    conditions = _conditions(start, end, user_id, virtual_key_id, model_id, channel_id)
    rows = (
        await db.execute(
            select(
                GatewayUsageDaily.model_id,
                GatewayModel.name,
                func.sum(GatewayUsageDaily.request_count),
                func.sum(GatewayUsageDaily.total_tokens),
                func.sum(GatewayUsageDaily.cost_usd),
            )
            .outerjoin(GatewayModel, GatewayModel.id == GatewayUsageDaily.model_id)
            .where(*conditions)
            .group_by(GatewayUsageDaily.model_id, GatewayModel.name)
            .order_by(func.sum(GatewayUsageDaily.cost_usd).desc())
        )
    ).all()
    return [
        {
            "model_id": row_model_id,
            "model_name": model_name,
            "request_count": int(request_count or 0),
            "total_tokens": int(total_tokens or 0),
            "cost_usd": _decimal(cost_usd),
        }
        for row_model_id, model_name, request_count, total_tokens, cost_usd in rows
    ]


async def by_channel(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
) -> list[dict]:
    start, end = resolve_date_range(start_date, end_date)
    conditions = _conditions(start, end, user_id, virtual_key_id, model_id, channel_id)
    rows = (
        await db.execute(
            select(
                GatewayUsageDaily.channel_id,
                GatewayChannel.name,
                func.sum(GatewayUsageDaily.request_count),
                func.sum(GatewayUsageDaily.total_tokens),
                func.sum(GatewayUsageDaily.cost_usd),
            )
            .outerjoin(GatewayChannel, GatewayChannel.id == GatewayUsageDaily.channel_id)
            .where(*conditions)
            .group_by(GatewayUsageDaily.channel_id, GatewayChannel.name)
            .order_by(func.sum(GatewayUsageDaily.cost_usd).desc())
        )
    ).all()
    return [
        {
            "channel_id": row_channel_id,
            "channel_name": channel_name,
            "request_count": int(request_count or 0),
            "total_tokens": int(total_tokens or 0),
            "cost_usd": _decimal(cost_usd),
        }
        for row_channel_id, channel_name, request_count, total_tokens, cost_usd in rows
    ]


async def by_key(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    user_id: int | None,
    virtual_key_id: int | None,
    model_id: int | None,
    channel_id: int | None,
) -> list[dict]:
    start, end = resolve_date_range(start_date, end_date)
    conditions = _conditions(start, end, user_id, virtual_key_id, model_id, channel_id)
    rows = (
        await db.execute(
            select(
                GatewayUsageDaily.virtual_key_id,
                GatewayVirtualKey.name,
                GatewayVirtualKey.key_prefix,
                GatewayVirtualKey.key_last4,
                GatewayVirtualKey.owner_user_id,
                User.username,
                func.sum(GatewayUsageDaily.request_count),
                func.sum(GatewayUsageDaily.total_tokens),
                func.sum(GatewayUsageDaily.cost_usd),
            )
            .outerjoin(
                GatewayVirtualKey,
                GatewayVirtualKey.id == GatewayUsageDaily.virtual_key_id,
            )
            .outerjoin(User, User.id == GatewayVirtualKey.owner_user_id)
            .where(*conditions)
            .group_by(
                GatewayUsageDaily.virtual_key_id,
                GatewayVirtualKey.name,
                GatewayVirtualKey.key_prefix,
                GatewayVirtualKey.key_last4,
                GatewayVirtualKey.owner_user_id,
                User.username,
            )
            .order_by(func.sum(GatewayUsageDaily.cost_usd).desc())
        )
    ).all()
    return [
        {
            "virtual_key_id": row_key_id,
            "key_name": key_name,
            "key_prefix": key_prefix,
            "key_last4": key_last4,
            "owner_user_id": owner_user_id,
            "owner_username": owner_username,
            "request_count": int(request_count or 0),
            "total_tokens": int(total_tokens or 0),
            "cost_usd": _decimal(cost_usd),
        }
        for (
            row_key_id,
            key_name,
            key_prefix,
            key_last4,
            owner_user_id,
            owner_username,
            request_count,
            total_tokens,
            cost_usd,
        ) in rows
    ]
