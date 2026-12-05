"""渠道与协议端点服务。

渠道和端点分开创建、分开保存；删除前检查引用并返回 409。
凭证与附加请求头加密存储，读取只返回掩码。
"""

import json
from collections import Counter

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.gateway_crypto import GatewayCryptoError, decrypt_secret, encrypt_secret, mask_secret
from app.core.response import AppError
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)
from app.schemas.gateway import ChannelCreate, ChannelUpdate, EndpointCreate, EndpointUpdate

MASKED_HEADER_VALUE = "••••"


async def list_channels(
    db: AsyncSession,
    page: int,
    page_size: int,
    keyword: str | None = None,
) -> tuple[int, list[GatewayChannel], dict[int, int], dict[int, list[str]]]:
    stmt = select(GatewayChannel)
    if keyword:
        stmt = stmt.where(
            GatewayChannel.name.contains(keyword) | GatewayChannel.provider.contains(keyword)
        )
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        (
            await db.execute(
                stmt.order_by(GatewayChannel.id.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    channel_ids = [channel.id for channel in rows]
    counts: Counter[int] = Counter()
    protocols: dict[int, list[str]] = {}
    if channel_ids:
        endpoint_rows = (
            await db.execute(
                select(GatewayChannelEndpoint.channel_id, GatewayChannelEndpoint.protocol).where(
                    GatewayChannelEndpoint.channel_id.in_(channel_ids)
                )
            )
        ).all()
        for channel_id, protocol in endpoint_rows:
            counts[channel_id] += 1
            protocols.setdefault(channel_id, [])
            if protocol not in protocols[channel_id]:
                protocols[channel_id].append(protocol)

    return total, list(rows), dict(counts), {key: sorted(value) for key, value in protocols.items()}


async def get_channel(db: AsyncSession, channel_id: int) -> GatewayChannel:
    channel = await db.get(GatewayChannel, channel_id)
    if channel is None:
        raise AppError(404, "渠道不存在")
    return channel


async def list_endpoints(db: AsyncSession, channel_id: int) -> list[GatewayChannelEndpoint]:
    await get_channel(db, channel_id)
    rows = (
        (
            await db.execute(
                select(GatewayChannelEndpoint)
                .where(GatewayChannelEndpoint.channel_id == channel_id)
                .order_by(GatewayChannelEndpoint.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def create_channel(db: AsyncSession, data: ChannelCreate) -> GatewayChannel:
    exists = (
        await db.execute(select(GatewayChannel.id).where(GatewayChannel.name == data.name))
    ).scalar_one_or_none()
    if exists is not None:
        raise AppError(400, "渠道名称已存在")

    channel = GatewayChannel(
        name=data.name,
        provider=data.provider,
        region=data.region,
        proxy_url=data.proxy_url,
        credential_ciphertext=encrypt_secret(data.credential),
        credential_hint=mask_secret(data.credential),
        default_weight=data.default_weight,
        default_priority=data.default_priority,
        account_rpm_limit=data.account_rpm_limit,
        account_tpm_limit=data.account_tpm_limit,
        account_concurrency_limit=data.account_concurrency_limit,
        timeout_seconds=data.timeout_seconds,
        status=data.status,
        remark=data.remark,
    )
    db.add(channel)
    await db.commit()
    await db.refresh(channel)
    return channel


async def update_channel(db: AsyncSession, channel_id: int, data: ChannelUpdate) -> GatewayChannel:
    channel = await get_channel(db, channel_id)
    changes = data.model_dump(exclude_unset=True)
    credential = changes.pop("credential", None)

    new_name = changes.get("name")
    if new_name is not None and new_name != channel.name:
        exists = (
            await db.execute(
                select(GatewayChannel.id).where(
                    GatewayChannel.name == new_name, GatewayChannel.id != channel_id
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise AppError(400, "渠道名称已存在")

    for field in ("name", "provider", "default_weight", "default_priority", "status"):
        value = changes.get(field)
        if value is not None:
            setattr(channel, field, value)
    for field in (
        "region",
        "proxy_url",
        "account_rpm_limit",
        "account_tpm_limit",
        "account_concurrency_limit",
        "timeout_seconds",
        "remark",
    ):
        if field in changes:
            setattr(channel, field, changes[field])

    if credential:
        channel.credential_ciphertext = encrypt_secret(credential)
        channel.credential_hint = mask_secret(credential)

    await db.commit()
    await db.refresh(channel)
    return channel


async def delete_channel(db: AsyncSession, channel_id: int) -> None:
    channel = await get_channel(db, channel_id)
    endpoint_count = (
        await db.execute(
            select(func.count())
            .select_from(GatewayChannelEndpoint)
            .where(GatewayChannelEndpoint.channel_id == channel_id)
        )
    ).scalar_one()
    if endpoint_count:
        raise AppError(409, f"渠道下还有 {endpoint_count} 个协议端点，请先删除端点")
    await db.delete(channel)
    await db.commit()


async def create_endpoint(
    db: AsyncSession, channel_id: int, data: EndpointCreate
) -> GatewayChannelEndpoint:
    await get_channel(db, channel_id)
    extra_headers_ciphertext = None
    if data.extra_headers:
        extra_headers_ciphertext = encrypt_secret(
            json.dumps(data.extra_headers, ensure_ascii=False)
        )

    credential_ciphertext = None
    credential_hint = None
    if data.credential:
        credential_ciphertext = encrypt_secret(data.credential)
        credential_hint = mask_secret(data.credential)

    endpoint = GatewayChannelEndpoint(
        channel_id=channel_id,
        protocol=data.protocol,
        base_url=data.base_url,
        auth_type=data.auth_type,
        extra_headers_ciphertext=extra_headers_ciphertext,
        credential_ciphertext=credential_ciphertext,
        credential_hint=credential_hint,
        capabilities=list(data.capabilities),
        health_status="unknown",
        enabled=data.enabled,
        timeout_seconds=data.timeout_seconds,
    )
    db.add(endpoint)
    await db.commit()
    await db.refresh(endpoint)
    return endpoint


async def get_endpoint(db: AsyncSession, endpoint_id: int) -> GatewayChannelEndpoint:
    endpoint = await db.get(GatewayChannelEndpoint, endpoint_id)
    if endpoint is None:
        raise AppError(404, "协议端点不存在")
    return endpoint


async def update_endpoint(
    db: AsyncSession, endpoint_id: int, data: EndpointUpdate
) -> GatewayChannelEndpoint:
    endpoint = await get_endpoint(db, endpoint_id)
    changes = data.model_dump(exclude_unset=True)

    credential = changes.pop("credential", None)
    extra_headers = changes.pop("extra_headers", None)
    extra_headers_provided = "extra_headers" in data.model_fields_set

    for field in ("protocol", "base_url", "auth_type", "capabilities", "enabled"):
        value = changes.get(field)
        if value is not None:
            setattr(endpoint, field, list(value) if field == "capabilities" else value)
    if "timeout_seconds" in changes:
        endpoint.timeout_seconds = changes["timeout_seconds"]

    if credential:
        endpoint.credential_ciphertext = encrypt_secret(credential)
        endpoint.credential_hint = mask_secret(credential)

    if extra_headers_provided:
        if extra_headers:
            merged = {}
            if endpoint.extra_headers_ciphertext:
                try:
                    merged = json.loads(decrypt_secret(endpoint.extra_headers_ciphertext))
                except (GatewayCryptoError, ValueError):
                    merged = {}
            for key, value in extra_headers.items():
                if value:
                    merged[key] = value
                elif key in merged:
                    continue
            endpoint.extra_headers_ciphertext = encrypt_secret(
                json.dumps(merged, ensure_ascii=False)
            )
        else:
            endpoint.extra_headers_ciphertext = None

    await db.commit()
    await db.refresh(endpoint)
    return endpoint


async def delete_endpoint(db: AsyncSession, endpoint_id: int) -> None:
    endpoint = await get_endpoint(db, endpoint_id)
    rows = await db.execute(
        select(GatewayModel.name)
        .join(GatewayModelBinding, GatewayModelBinding.model_id == GatewayModel.id)
        .where(GatewayModelBinding.endpoint_id == endpoint_id)
    )
    model_names = sorted({name for name in rows.scalars()})
    if model_names:
        raise AppError(
            409,
            f"端点被模型 {'、'.join(model_names)} 的绑定引用，请先删除绑定",
        )
    await db.delete(endpoint)
    await db.commit()


def masked_extra_headers(endpoint: GatewayChannelEndpoint) -> dict[str, str] | None:
    """返回附加请求头的键和掩码值；不返回真实值。"""
    if not endpoint.extra_headers_ciphertext:
        return None
    try:
        headers = json.loads(decrypt_secret(endpoint.extra_headers_ciphertext))
    except (GatewayCryptoError, ValueError):
        logger.warning("附加请求头解密失败，endpoint_id={}", endpoint.id)
        return {}
    if not isinstance(headers, dict):
        return {}
    return {str(key): MASKED_HEADER_VALUE for key in headers}
