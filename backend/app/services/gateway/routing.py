"""P0 数据面候选构建与排序。

候选只构建一次：入口协议 → 模型/绑定/端点启用 → 能力标签 → 被动健康，
再按端点优先级升序，同一优先级内按权重加权随机。
"""

import random
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)
from app.services.gateway import health

CAPABILITY_LABELS = {
    "stream": "流式",
    "tools": "工具调用",
    "thinking": "扩展思考",
    "prompt_cache": "提示词缓存",
    "structured_output": "结构化输出",
    "multimodal": "多模态",
}


class RoutingError(Exception):
    def __init__(self, http_status: int, error_code: str, message: str):
        self.http_status = http_status
        self.error_code = error_code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class Candidate:
    binding: GatewayModelBinding
    endpoint: GatewayChannelEndpoint
    channel: GatewayChannel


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


def _content_blocks(payload: dict[str, Any]):
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return
    for message in messages:
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        yield block
    system = payload.get("system")
    if isinstance(system, list):
        for block in system:
            if isinstance(block, dict):
                yield block


def required_capabilities(protocol: str, payload: dict[str, Any]) -> set[str]:
    capabilities: set[str] = set()
    if payload.get("stream") is True:
        capabilities.add("stream")

    if protocol == "openai":
        tools = payload.get("tools") or payload.get("functions")
        tool_choice = payload.get("tool_choice")
        if tools or (tool_choice is not None and tool_choice != "none"):
            capabilities.add("tools")
        if payload.get("reasoning_effort") is not None or payload.get("reasoning") is not None:
            capabilities.add("thinking")
        response_format = payload.get("response_format")
        if isinstance(response_format, dict) and response_format.get("type") in {
            "json_object",
            "json_schema",
        }:
            capabilities.add("structured_output")
        for block in _content_blocks(payload):
            if block.get("type") in {"image_url", "input_audio"} or (
                {"image_url", "input_audio"} & set(block)
            ):
                capabilities.add("multimodal")
                break
    else:
        if payload.get("tools"):
            capabilities.add("tools")
        thinking = payload.get("thinking")
        if isinstance(thinking, dict) and thinking.get("type") == "enabled":
            capabilities.add("thinking")
        for block in _content_blocks(payload):
            if "cache_control" in block:
                capabilities.add("prompt_cache")
            if block.get("type") in {"image", "document"}:
                capabilities.add("multimodal")

    return capabilities


def order_candidates(candidates: list[Candidate], rng=None) -> list[Candidate]:
    rng = rng or random
    groups: dict[int, list[Candidate]] = {}
    for candidate in candidates:
        groups.setdefault(candidate.binding.priority, []).append(candidate)

    ordered: list[Candidate] = []
    for priority in sorted(groups):
        remaining = list(groups[priority])
        while remaining:
            weights = [max(1, int(candidate.binding.weight)) for candidate in remaining]
            picked = rng.choices(remaining, weights=weights, k=1)[0]
            ordered.append(picked)
            remaining.remove(picked)
    return ordered


async def build_candidates(
    db: AsyncSession,
    model: GatewayModel,
    protocol: str,
    required: set[str],
) -> list[Candidate]:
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

    if not rows:
        raise RoutingError(400, "protocol_mismatch", f"模型 {model.name} 没有任何协议绑定")

    same_protocol = [row for row in rows if row[1].protocol == protocol]
    if not same_protocol:
        supported = sorted({row[1].protocol for row in rows})
        raise RoutingError(
            400,
            "protocol_mismatch",
            f"模型 {model.name} 没有 {protocol} 协议绑定，该模型支持：{'、'.join(supported)}",
        )

    capable = [
        Candidate(binding=row[0], endpoint=row[1], channel=row[2])
        for row in same_protocol
        if required <= set(row[1].capabilities or [])
    ]
    if not capable:
        union = set()
        for row in same_protocol:
            union.update(row[1].capabilities or [])
        missing = sorted(required - union)
        labels = "、".join(CAPABILITY_LABELS.get(key, key) for key in missing)
        raise RoutingError(
            400,
            "capability_not_supported",
            f"没有同协议端点具备请求所需能力：{labels}",
        )

    enabled = [
        candidate
        for candidate in capable
        if candidate.endpoint.enabled and candidate.channel.status == 1
    ]
    if not enabled:
        raise RoutingError(503, "upstream_unavailable", "同协议候选端点全部不可用，请稍后重试")

    healthy = [
        candidate for candidate in enabled if not await health.is_unavailable(candidate.endpoint.id)
    ]
    if not healthy:
        raise RoutingError(503, "upstream_unavailable", "同协议候选端点全部不可用，请稍后重试")

    return order_candidates(healthy)
