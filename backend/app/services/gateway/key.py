"""虚拟密钥管理服务。

完整密钥只在创建时生成并返回一次；数据库只保存哈希、前缀和末四位。
归属用户不可修改；吊销写入 revoked_at 并停用，不提供硬删除。
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import AppError
from app.models.gateway import GatewayVirtualKey
from app.models.user import User
from app.schemas.gateway import VirtualKeyCreate, VirtualKeyUpdate
from app.services.gateway.virtual_key import generate_virtual_key

KeyRow = tuple[GatewayVirtualKey, User]


async def list_keys(
    db: AsyncSession,
    page: int,
    page_size: int,
    keyword: str | None = None,
) -> tuple[int, list[KeyRow]]:
    stmt = select(GatewayVirtualKey, User).join(User, User.id == GatewayVirtualKey.owner_user_id)
    if keyword:
        stmt = stmt.where(
            GatewayVirtualKey.name.contains(keyword)
            | GatewayVirtualKey.key_prefix.contains(keyword)
        )
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(
            stmt.order_by(GatewayVirtualKey.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return total, [(key, owner) for key, owner in rows]


async def get_key_with_owner(db: AsyncSession, key_id: int) -> KeyRow:
    row = (
        await db.execute(
            select(GatewayVirtualKey, User)
            .join(User, User.id == GatewayVirtualKey.owner_user_id)
            .where(GatewayVirtualKey.id == key_id)
        )
    ).first()
    if row is None:
        raise AppError(404, "虚拟密钥不存在")
    return row[0], row[1]


async def create_key(
    db: AsyncSession,
    data: VirtualKeyCreate,
    created_by: int | None,
) -> tuple[GatewayVirtualKey, User, str]:
    owner = await db.get(User, data.owner_user_id)
    if owner is None:
        raise AppError(400, "归属用户不存在")
    if owner.status != 1:
        raise AppError(400, "归属用户已停用，不能创建虚拟密钥")

    generated = generate_virtual_key()
    key = GatewayVirtualKey(
        owner_user_id=owner.id,
        name=data.name,
        key_prefix=generated.key_prefix,
        key_hash=generated.key_hash,
        key_last4=generated.key_last4,
        protocol_scope=list(data.protocol_scope),
        model_scope=list(data.model_scope),
        rpm_limit=data.rpm_limit,
        status=data.status,
        expires_at=data.expires_at,
        created_by=created_by,
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    return key, owner, generated.plaintext


async def update_key(db: AsyncSession, key_id: int, data: VirtualKeyUpdate) -> KeyRow:
    key, owner = await get_key_with_owner(db, key_id)
    if key.revoked_at is not None:
        raise AppError(400, "虚拟密钥已吊销，不能编辑")

    changes = data.model_dump(exclude_unset=True)
    for field in ("name", "protocol_scope", "model_scope", "status"):
        value = changes.get(field)
        if value is not None:
            setattr(
                key, field, list(value) if field in {"protocol_scope", "model_scope"} else value
            )
    for field in ("expires_at", "rpm_limit"):
        if field in changes:
            setattr(key, field, changes[field])

    await db.commit()
    await db.refresh(key)
    return key, owner


async def revoke_key(db: AsyncSession, key_id: int) -> KeyRow:
    key, owner = await get_key_with_owner(db, key_id)
    if key.revoked_at is not None:
        raise AppError(400, "虚拟密钥已吊销")
    key.revoked_at = datetime.now(UTC)
    key.status = 0
    await db.commit()
    await db.refresh(key)
    return key, owner
