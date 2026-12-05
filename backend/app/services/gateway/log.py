"""请求日志查询服务。

列表默认最近 1 小时、按 created_at 倒序；用户、密钥、渠道、端点用可空外键或 ID 关联，
配置删除后日志仍可查询。P0 不返回请求体和响应体。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import AppError
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayRequestLog,
    GatewayVirtualKey,
)
from app.models.user import User

LogRow = tuple[
    GatewayRequestLog,
    User | None,
    GatewayVirtualKey | None,
    GatewayChannel | None,
    GatewayChannelEndpoint | None,
]


def _log_stmt():
    return (
        select(
            GatewayRequestLog,
            User,
            GatewayVirtualKey,
            GatewayChannel,
            GatewayChannelEndpoint,
        )
        .outerjoin(User, User.id == GatewayRequestLog.user_id)
        .outerjoin(GatewayVirtualKey, GatewayVirtualKey.id == GatewayRequestLog.virtual_key_id)
        .outerjoin(GatewayChannel, GatewayChannel.id == GatewayRequestLog.channel_id)
        .outerjoin(
            GatewayChannelEndpoint,
            GatewayChannelEndpoint.id == GatewayRequestLog.endpoint_id,
        )
    )


async def list_logs(
    db: AsyncSession,
    *,
    start: datetime | None,
    end: datetime | None,
    protocol: str | None,
    status_code: int | None,
    model_name: str | None,
    user_id: int | None,
    virtual_key_id: int | None,
    request_id: str | None,
    endpoint_id: int | None,
    page: int,
    page_size: int,
) -> tuple[int, list[LogRow]]:
    if start is None and end is None:
        end = datetime.now(UTC)
        start = end - timedelta(hours=1)

    stmt = _log_stmt()
    if start is not None:
        stmt = stmt.where(GatewayRequestLog.created_at >= start)
    if end is not None:
        stmt = stmt.where(GatewayRequestLog.created_at <= end)
    if protocol:
        stmt = stmt.where(GatewayRequestLog.protocol == protocol)
    if status_code is not None:
        stmt = stmt.where(GatewayRequestLog.status_code == status_code)
    if model_name:
        stmt = stmt.where(GatewayRequestLog.model_name == model_name)
    if user_id is not None:
        stmt = stmt.where(GatewayRequestLog.user_id == user_id)
    if virtual_key_id is not None:
        stmt = stmt.where(GatewayRequestLog.virtual_key_id == virtual_key_id)
    if request_id:
        stmt = stmt.where(GatewayRequestLog.request_id.contains(request_id))
    if endpoint_id is not None:
        stmt = stmt.where(GatewayRequestLog.endpoint_id == endpoint_id)

    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(
            stmt.order_by(GatewayRequestLog.created_at.desc(), GatewayRequestLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return total, [tuple(row) for row in rows]


async def get_log_by_request_id(db: AsyncSession, request_id: str) -> LogRow:
    row = (await db.execute(_log_stmt().where(GatewayRequestLog.request_id == request_id))).first()
    if row is None:
        raise AppError(404, "请求日志不存在")
    return row[0], row[1], row[2], row[3], row[4]
