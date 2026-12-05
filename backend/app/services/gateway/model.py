"""逻辑模型与模型绑定服务。

模型名不区分大小写唯一；绑定把模型映射到协议端点与上游模型 ID。
新增绑定只能选择启用端点；编辑已有绑定可以保留当前已停用的端点。
删除模型时显式删除绑定，兼容 SQLite 测试环境未开启外键级联的情况。
"""

from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import AppError
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)
from app.schemas.gateway import BindingCreate, BindingUpdate, ModelCreate, ModelUpdate

BindingRow = tuple[GatewayModelBinding, GatewayChannelEndpoint, GatewayChannel]


def _binding_stmt():
    return (
        select(GatewayModelBinding, GatewayChannelEndpoint, GatewayChannel)
        .join(
            GatewayChannelEndpoint,
            GatewayChannelEndpoint.id == GatewayModelBinding.endpoint_id,
        )
        .join(GatewayChannel, GatewayChannel.id == GatewayChannelEndpoint.channel_id)
        .order_by(GatewayModelBinding.priority.asc(), GatewayModelBinding.id.asc())
    )


async def list_models(
    db: AsyncSession,
    page: int,
    page_size: int,
    keyword: str | None = None,
) -> tuple[int, list[GatewayModel], dict[int, list[BindingRow]]]:
    stmt = select(GatewayModel)
    if keyword:
        stmt = stmt.where(
            GatewayModel.name.contains(keyword) | GatewayModel.display_name.contains(keyword)
        )
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        (
            await db.execute(
                stmt.order_by(GatewayModel.id.asc()).offset((page - 1) * page_size).limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    model_ids = [model.id for model in rows]
    bindings: dict[int, list[BindingRow]] = {model_id: [] for model_id in model_ids}
    if model_ids:
        binding_rows = (
            await db.execute(_binding_stmt().where(GatewayModelBinding.model_id.in_(model_ids)))
        ).all()
        for binding, endpoint, channel in binding_rows:
            bindings.setdefault(binding.model_id, []).append((binding, endpoint, channel))

    return total, list(rows), bindings


async def get_model(db: AsyncSession, model_id: int) -> GatewayModel:
    model = await db.get(GatewayModel, model_id)
    if model is None:
        raise AppError(404, "逻辑模型不存在")
    return model


async def get_model_with_bindings(
    db: AsyncSession, model_id: int
) -> tuple[GatewayModel, list[BindingRow]]:
    model = await get_model(db, model_id)
    rows = (await db.execute(_binding_stmt().where(GatewayModelBinding.model_id == model_id))).all()
    return model, [(binding, endpoint, channel) for binding, endpoint, channel in rows]


async def _ensure_name_available(
    db: AsyncSession, name: str, exclude_id: int | None = None
) -> None:
    stmt = select(GatewayModel.id).where(func.lower(GatewayModel.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(GatewayModel.id != exclude_id)
    if (await db.execute(stmt)).scalar_one_or_none() is not None:
        raise AppError(400, "对外模型名已存在")


async def create_model(db: AsyncSession, data: ModelCreate) -> GatewayModel:
    await _ensure_name_available(db, data.name)
    model = GatewayModel(
        name=data.name,
        display_name=data.display_name,
        context_window=data.context_window,
        modality=list(data.modality),
        capabilities=list(data.capabilities),
        default_input_price=data.default_input_price,
        default_output_price=data.default_output_price,
        description=data.description,
        status=data.status,
    )
    db.add(model)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(400, "对外模型名已存在") from None
    await db.refresh(model)
    return model


async def update_model(db: AsyncSession, model_id: int, data: ModelUpdate) -> GatewayModel:
    model = await get_model(db, model_id)
    changes = data.model_dump(exclude_unset=True)

    name = changes.get("name")
    if name is not None:
        # 大小写变更也要落到库里，但唯一性检查排除自身
        await _ensure_name_available(db, name, exclude_id=model_id)

    for field in ("name", "context_window", "status", "modality", "capabilities"):
        value = changes.get(field)
        if value is not None:
            setattr(model, field, list(value) if field in {"modality", "capabilities"} else value)
    for field in (
        "display_name",
        "default_input_price",
        "default_output_price",
        "description",
    ):
        if field in changes:
            setattr(model, field, changes[field])

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(400, "对外模型名已存在") from None
    await db.refresh(model)
    return model


async def delete_model(db: AsyncSession, model_id: int) -> None:
    model = await get_model(db, model_id)
    await db.execute(sa_delete(GatewayModelBinding).where(GatewayModelBinding.model_id == model_id))
    await db.delete(model)
    await db.commit()


async def list_bindings(db: AsyncSession, model_id: int) -> list[BindingRow]:
    await get_model(db, model_id)
    rows = (await db.execute(_binding_stmt().where(GatewayModelBinding.model_id == model_id))).all()
    return [(binding, endpoint, channel) for binding, endpoint, channel in rows]


async def _get_binding(db: AsyncSession, binding_id: int) -> GatewayModelBinding:
    binding = await db.get(GatewayModelBinding, binding_id)
    if binding is None:
        raise AppError(404, "模型绑定不存在")
    return binding


async def _get_endpoint(db: AsyncSession, endpoint_id: int) -> GatewayChannelEndpoint:
    endpoint = await db.get(GatewayChannelEndpoint, endpoint_id)
    if endpoint is None:
        raise AppError(404, "协议端点不存在")
    return endpoint


async def _ensure_endpoint_available(
    db: AsyncSession,
    model_id: int,
    endpoint_id: int,
    exclude_binding_id: int | None = None,
) -> None:
    stmt = select(GatewayModelBinding.id).where(
        GatewayModelBinding.model_id == model_id,
        GatewayModelBinding.endpoint_id == endpoint_id,
    )
    if exclude_binding_id is not None:
        stmt = stmt.where(GatewayModelBinding.id != exclude_binding_id)
    if (await db.execute(stmt)).scalar_one_or_none() is not None:
        raise AppError(400, "同一模型和同一协议端点只能有一条绑定")


async def _load_binding_view(db: AsyncSession, binding_id: int) -> BindingRow:
    row = (await db.execute(_binding_stmt().where(GatewayModelBinding.id == binding_id))).first()
    if row is None:
        raise AppError(404, "模型绑定不存在")
    return row[0], row[1], row[2]


async def create_binding(db: AsyncSession, model_id: int, data: BindingCreate) -> BindingRow:
    await get_model(db, model_id)
    endpoint = await _get_endpoint(db, data.endpoint_id)
    if not endpoint.enabled:
        raise AppError(400, "新增绑定只能选择启用的协议端点")
    await _ensure_endpoint_available(db, model_id, data.endpoint_id)

    binding = GatewayModelBinding(
        model_id=model_id,
        endpoint_id=data.endpoint_id,
        upstream_model_id=data.upstream_model_id,
        input_price=data.input_price,
        output_price=data.output_price,
        cache_read_price=data.cache_read_price,
        cache_write_price=data.cache_write_price,
        reasoning_price=data.reasoning_price,
        weight=data.weight,
        priority=data.priority,
        status=data.status,
    )
    db.add(binding)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(400, "同一模型和同一协议端点只能有一条绑定") from None
    await db.refresh(binding)
    return await _load_binding_view(db, binding.id)


async def update_binding(db: AsyncSession, binding_id: int, data: BindingUpdate) -> BindingRow:
    binding = await _get_binding(db, binding_id)
    changes = data.model_dump(exclude_unset=True)

    endpoint_id = changes.get("endpoint_id")
    if endpoint_id is not None:
        if endpoint_id != binding.endpoint_id:
            endpoint = await _get_endpoint(db, endpoint_id)
            if not endpoint.enabled:
                raise AppError(400, "不能选择其他停用的协议端点，请先启用该端点")
            await _ensure_endpoint_available(
                db, binding.model_id, endpoint_id, exclude_binding_id=binding_id
            )
        binding.endpoint_id = endpoint_id

    for field in (
        "upstream_model_id",
        "input_price",
        "output_price",
        "weight",
        "priority",
        "status",
    ):
        value = changes.get(field)
        if value is not None:
            setattr(binding, field, value)
    for field in ("cache_read_price", "cache_write_price", "reasoning_price"):
        if field in changes:
            setattr(binding, field, changes[field])

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(400, "同一模型和同一协议端点只能有一条绑定") from None
    await db.refresh(binding)
    return await _load_binding_view(db, binding.id)


async def delete_binding(db: AsyncSession, binding_id: int) -> None:
    binding = await _get_binding(db, binding_id)
    await db.delete(binding)
    await db.commit()
