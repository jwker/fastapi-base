"""按天用量聚合：按 UTC 日期先删除旧汇总，再从请求日志重建，保证幂等。"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from loguru import logger
from sqlalchemy import case, delete, func, select

from app.core.database import AsyncSessionLocal
from app.models.gateway import GatewayModel, GatewayRequestLog, GatewayUsageDaily


def previous_utc_day(now: datetime | None = None) -> date:
    current = now or datetime.now(UTC)
    return current.astimezone(UTC).date() - timedelta(days=1)


async def aggregate_day(db, day: date) -> int:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    end = start + timedelta(days=1)

    await db.execute(delete(GatewayUsageDaily).where(GatewayUsageDaily.stat_date == day))

    model_name_matches = func.lower(GatewayModel.name) == func.lower(GatewayRequestLog.model_name)
    rows = (
        await db.execute(
            select(
                GatewayRequestLog.user_id,
                GatewayRequestLog.virtual_key_id,
                GatewayModel.id,
                GatewayRequestLog.channel_id,
                GatewayRequestLog.endpoint_id,
                func.count(),
                func.sum(case((GatewayRequestLog.status_code >= 400, 1), else_=0)),
                func.sum(GatewayRequestLog.input_tokens),
                func.sum(GatewayRequestLog.output_tokens),
                func.sum(GatewayRequestLog.cache_read_tokens),
                func.sum(GatewayRequestLog.cache_write_tokens),
                func.sum(GatewayRequestLog.reasoning_tokens),
                func.sum(GatewayRequestLog.total_tokens),
                func.sum(GatewayRequestLog.cost_usd),
            )
            .outerjoin(GatewayModel, model_name_matches)
            .where(
                GatewayRequestLog.created_at >= start,
                GatewayRequestLog.created_at < end,
            )
            .group_by(
                GatewayRequestLog.user_id,
                GatewayRequestLog.virtual_key_id,
                GatewayModel.id,
                GatewayRequestLog.channel_id,
                GatewayRequestLog.endpoint_id,
            )
        )
    ).all()

    for row in rows:
        (
            user_id,
            virtual_key_id,
            model_id,
            channel_id,
            endpoint_id,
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
        db.add(
            GatewayUsageDaily(
                stat_date=day,
                user_id=user_id,
                virtual_key_id=virtual_key_id,
                model_id=model_id,
                channel_id=channel_id,
                endpoint_id=endpoint_id,
                request_count=int(request_count or 0),
                error_count=int(error_count or 0),
                input_tokens=int(input_tokens or 0),
                output_tokens=int(output_tokens or 0),
                cache_read_tokens=int(cache_read_tokens or 0),
                cache_write_tokens=int(cache_write_tokens or 0),
                reasoning_tokens=int(reasoning_tokens or 0),
                total_tokens=int(total_tokens or 0),
                cost_usd=Decimal(str(cost_usd or 0)),
            )
        )

    await db.commit()
    return len(rows)


async def aggregate_previous_day() -> None:
    day = previous_utc_day()
    async with AsyncSessionLocal() as db:
        count = await aggregate_day(db, day)
    logger.info("网关按天聚合完成：date={}，rows={}", day, count)
