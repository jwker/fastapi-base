"""E2E 演示数据：渠道、端点、模型、绑定、虚拟密钥、请求日志和按天用量。

只用于 E2E 或人工演示，不属于 init_db 的 P0 种子。
幂等：按名称、路径或 request_id 查找，已存在则跳过。

用法：PYTHONPATH=. GATEWAY_ENCRYPTION_KEY=... uv run python scripts/seed_gateway_demo.py
"""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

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
    GatewayUsageDaily,
    GatewayVirtualKey,
)
from app.models.user import User
from app.services.gateway.virtual_key import generate_virtual_key

CHANNEL_NAME = "E2E 演示渠道"
MODEL_NAME = "e2e-demo-model"
KEY_NAME = "E2E 演示密钥"
UPSTREAM_MODEL = "e2e-upstream-model"


async def seed_gateway_demo(db) -> None:
    admin = (
        await db.execute(select(User).where(User.username == settings.INIT_ADMIN_USERNAME))
    ).scalar_one_or_none()
    if admin is None:
        raise RuntimeError("请先执行 init_db.py 创建初始管理员")

    channel = (
        await db.execute(select(GatewayChannel).where(GatewayChannel.name == CHANNEL_NAME))
    ).scalar_one_or_none()
    if channel is None:
        channel = GatewayChannel(
            name=CHANNEL_NAME,
            provider="OpenAI",
            region="e2e",
            credential_ciphertext=encrypt_secret("sk-e2e-demo"),
            credential_hint="••••demo",
            account_rpm_limit=600,
            status=1,
            remark="E2E 演示数据",
        )
        db.add(channel)
        await db.flush()

    endpoint_specs = [
        ("openai", "https://e2e-openai.test/v1", "bearer"),
        ("anthropic", "https://e2e-anthropic.test", "x-api-key"),
    ]
    endpoints: dict[str, GatewayChannelEndpoint] = {}
    for protocol, base_url, auth_type in endpoint_specs:
        endpoint = (
            await db.execute(
                select(GatewayChannelEndpoint).where(
                    GatewayChannelEndpoint.channel_id == channel.id,
                    GatewayChannelEndpoint.base_url == base_url,
                )
            )
        ).scalar_one_or_none()
        if endpoint is None:
            endpoint = GatewayChannelEndpoint(
                channel_id=channel.id,
                protocol=protocol,
                base_url=base_url,
                auth_type=auth_type,
                capabilities=[
                    "stream",
                    "tools",
                    "thinking",
                    "prompt_cache",
                    "structured_output",
                    "multimodal",
                ],
                health_status="healthy",
                enabled=True,
            )
            db.add(endpoint)
            await db.flush()
        endpoints[protocol] = endpoint

    model = (
        await db.execute(select(GatewayModel).where(GatewayModel.name == MODEL_NAME))
    ).scalar_one_or_none()
    if model is None:
        model = GatewayModel(
            name=MODEL_NAME,
            display_name="E2E 演示模型",
            context_window=128000,
            modality=["text", "image"],
            capabilities=["stream", "tools", "thinking"],
            default_input_price=Decimal("1.000000"),
            default_output_price=Decimal("2.000000"),
            description="E2E 演示数据",
            status=1,
        )
        db.add(model)
        await db.flush()

    binding = (
        await db.execute(
            select(GatewayModelBinding).where(
                GatewayModelBinding.model_id == model.id,
                GatewayModelBinding.endpoint_id == endpoints["openai"].id,
            )
        )
    ).scalar_one_or_none()
    if binding is None:
        db.add(
            GatewayModelBinding(
                model_id=model.id,
                endpoint_id=endpoints["openai"].id,
                upstream_model_id=UPSTREAM_MODEL,
                input_price=Decimal("1.000000"),
                output_price=Decimal("2.000000"),
                cache_read_price=Decimal("0.500000"),
                weight=100,
                priority=100,
                status=1,
            )
        )

    key = (
        await db.execute(select(GatewayVirtualKey).where(GatewayVirtualKey.name == KEY_NAME))
    ).scalar_one_or_none()
    if key is None:
        generated = generate_virtual_key()
        key = GatewayVirtualKey(
            owner_user_id=admin.id,
            name=KEY_NAME,
            key_prefix=generated.key_prefix,
            key_hash=generated.key_hash,
            key_last4=generated.key_last4,
            protocol_scope=["openai", "anthropic"],
            model_scope=["*"],
            rpm_limit=60,
            status=1,
            created_by=admin.id,
        )
        db.add(key)
        await db.flush()

    now = datetime.now(UTC)
    logs = [
        {
            "request_id": "e2e-demo-request-1",
            "status_code": 200,
            "error_code": None,
            "latency_ms": 820,
            "input_tokens": 300,
            "output_tokens": 120,
            "total_tokens": 420,
            "cost_usd": Decimal("0.000540"),
            "route_decision": {
                "candidates": [endpoints["openai"].id],
                "attempts": [
                    {
                        "endpoint_id": endpoints["openai"].id,
                        "status": 200,
                        "error": None,
                        "latency_ms": 820,
                        "result": "成功",
                    }
                ],
                "reason": "唯一候选",
            },
        },
        {
            "request_id": "e2e-demo-request-2",
            "status_code": 500,
            "error_code": "upstream_status",
            "latency_ms": 1600,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "cost_usd": Decimal("0"),
            "route_decision": {
                "candidates": [endpoints["openai"].id],
                "attempts": [
                    {
                        "endpoint_id": endpoints["openai"].id,
                        "status": 500,
                        "error": "upstream_status",
                        "latency_ms": 1600,
                        "result": "失败，候选耗尽",
                    }
                ],
                "reason": "唯一候选",
            },
        },
    ]
    for index, item in enumerate(logs):
        exists = (
            await db.execute(
                select(GatewayRequestLog).where(GatewayRequestLog.request_id == item["request_id"])
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        db.add(
            GatewayRequestLog(
                request_id=item["request_id"],
                request_path="/v1/chat/completions",
                created_at=now - timedelta(minutes=index + 1),
                user_id=admin.id,
                virtual_key_id=key.id,
                protocol="openai",
                model_name=MODEL_NAME,
                channel_id=channel.id,
                endpoint_id=endpoints["openai"].id,
                upstream_model_id=UPSTREAM_MODEL,
                status_code=item["status_code"],
                upstream_status_code=item["status_code"],
                error_code=item["error_code"],
                error_message="E2E 演示错误" if item["error_code"] else None,
                latency_ms=item["latency_ms"],
                input_tokens=item["input_tokens"],
                output_tokens=item["output_tokens"],
                total_tokens=item["total_tokens"],
                cost_usd=item["cost_usd"],
                route_decision=item["route_decision"],
                client_ip="127.0.0.1",
                user_agent="e2e",
            )
        )

    stat_date = now.date()
    usage = (
        await db.execute(
            select(GatewayUsageDaily).where(
                GatewayUsageDaily.stat_date == stat_date,
                GatewayUsageDaily.user_id == admin.id,
                GatewayUsageDaily.virtual_key_id == key.id,
                GatewayUsageDaily.model_id == model.id,
                GatewayUsageDaily.channel_id == channel.id,
                GatewayUsageDaily.endpoint_id == endpoints["openai"].id,
            )
        )
    ).scalar_one_or_none()
    if usage is None:
        db.add(
            GatewayUsageDaily(
                stat_date=stat_date,
                user_id=admin.id,
                virtual_key_id=key.id,
                model_id=model.id,
                channel_id=channel.id,
                endpoint_id=endpoints["openai"].id,
                request_count=2,
                error_count=1,
                input_tokens=300,
                output_tokens=120,
                cache_read_tokens=50,
                cache_write_tokens=0,
                reasoning_tokens=10,
                total_tokens=480,
                cost_usd=Decimal("0.000540"),
            )
        )

    await db.commit()


async def main() -> None:
    async with AsyncSessionLocal() as db:
        await seed_gateway_demo(db)
    print("E2E 演示数据已写入（已存在的记录会跳过）")


if __name__ == "__main__":
    asyncio.run(main())
