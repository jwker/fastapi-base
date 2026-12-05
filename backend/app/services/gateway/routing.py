"""P0 数据面最小路由：解析模型并选择同协议候选端点。

完整候选构建、能力过滤、加权随机和故障转移属于 WP8；
这里只保证 WP7 的入口、协议和单端点透传。
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)


class RoutingError(Exception):
    def __init__(self, http_status: int, error_code: str, message: str):
        self.http_status = http_status
        self.error_code = error_code
        self.message = message
        super().__init__(message)


async def resolve_model(db: AsyncSession, model_name: str) -> GatewayModel:
    model = (
        await db.execute(
            select(GatewayModel).where(
                func.lower(GatewayModel.name) == model_name.lower(),
                GatewayModel.status == 1,
            )
        )
    ).scalar_one_or_none()
    if model is None:
        raise RoutingError(404, "model_not_found", f"逻辑模型 {model_name} 不存在或已停用")
    return model


async def select_endpoint(
    db: AsyncSession, model: GatewayModel, protocol: str
) -> tuple[GatewayModelBinding, GatewayChannelEndpoint, GatewayChannel]:
    rows = (
        await db.execute(
            select(GatewayModelBinding, GatewayChannelEndpoint, GatewayChannel)
            .join(
                GatewayChannelEndpoint,
                GatewayChannelEndpoint.id == GatewayModelBinding.endpoint_id,
            )
            .join(GatewayChannel, GatewayChannel.id == GatewayChannelEndpoint.channel_id)
            .where(
                GatewayModelBinding.model_id == model.id,
                GatewayModelBinding.status == 1,
            )
            .order_by(GatewayModelBinding.priority.asc(), GatewayModelBinding.id.asc())
        )
    ).all()

    same_protocol = [row for row in rows if row[1].protocol == protocol]
    if not same_protocol:
        supported = sorted({row[1].protocol for row in rows})
        suffix = f"，该模型支持：{'、'.join(supported)}" if supported else ""
        raise RoutingError(
            400,
            "protocol_mismatch",
            f"模型 {model.name} 没有 {protocol} 协议绑定{suffix}",
        )

    available = [row for row in same_protocol if row[1].enabled and row[2].status == 1]
    if not available:
        raise RoutingError(503, "upstream_unavailable", "同协议候选端点全部不可用，请稍后重试")

    binding, endpoint, channel = available[0]
    return binding, endpoint, channel
