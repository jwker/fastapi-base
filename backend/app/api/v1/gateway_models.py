"""网关管理 API：逻辑模型与模型绑定。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.schemas.common import Page
from app.schemas.gateway import (
    BindingBrief,
    BindingCreate,
    BindingOut,
    BindingUpdate,
    ModelCreate,
    ModelDetail,
    ModelListItem,
    ModelOut,
    ModelUpdate,
    PriceRange,
)
from app.services.gateway import model as model_service

router = APIRouter(prefix="/gateway", tags=["网关-模型与绑定"])

DbDep = Annotated[AsyncSession, Depends(get_db)]


def _model_out(model) -> ModelOut:
    return ModelOut(
        id=model.id,
        name=model.name,
        display_name=model.display_name,
        context_window=model.context_window,
        modality=list(model.modality or []),
        capabilities=list(model.capabilities or []),
        default_input_price=model.default_input_price,
        default_output_price=model.default_output_price,
        description=model.description,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _binding_out(row) -> BindingOut:
    binding, endpoint, channel = row
    return BindingOut(
        id=binding.id,
        model_id=binding.model_id,
        endpoint_id=binding.endpoint_id,
        channel_id=channel.id,
        channel_name=channel.name,
        endpoint_label=f"{channel.name} · {endpoint.id}",
        protocol=endpoint.protocol,
        upstream_model_id=binding.upstream_model_id,
        input_price=binding.input_price,
        output_price=binding.output_price,
        cache_read_price=binding.cache_read_price,
        cache_write_price=binding.cache_write_price,
        reasoning_price=binding.reasoning_price,
        weight=binding.weight,
        priority=binding.priority,
        status=binding.status,
        created_at=binding.created_at,
        updated_at=binding.updated_at,
    )


def _binding_brief(row) -> BindingBrief:
    binding, endpoint, channel = row
    return BindingBrief(
        id=binding.id,
        endpoint_id=binding.endpoint_id,
        channel_id=channel.id,
        channel_name=channel.name,
        endpoint_label=f"{channel.name} · {endpoint.id}",
        protocol=endpoint.protocol,
        upstream_model_id=binding.upstream_model_id,
        status=binding.status,
    )


def _enabled_binding_rows(rows):
    return [row for row in rows if row[0].status == 1]


def _protocols(rows) -> list[str]:
    return sorted({endpoint.protocol for _, endpoint, _ in _enabled_binding_rows(rows)})


def _price_range(rows) -> PriceRange | None:
    enabled = _enabled_binding_rows(rows)
    if not enabled:
        return None
    inputs = [binding.input_price for binding, _, _ in enabled]
    outputs = [binding.output_price for binding, _, _ in enabled]
    return PriceRange(
        input_min=min(inputs),
        input_max=max(inputs),
        output_min=min(outputs),
        output_max=max(outputs),
    )


@router.get("/models")
async def list_models(
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:read"))],
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    keyword: str | None = Query(None),
):
    total, models, bindings = await model_service.list_models(db, page, page_size, keyword)
    items = [
        ModelListItem(
            **_model_out(model).model_dump(),
            protocols=_protocols(bindings.get(model.id, [])),
            price_range=_price_range(bindings.get(model.id, [])),
            bindings=[_binding_brief(row) for row in bindings.get(model.id, [])],
        )
        for model in models
    ]
    return success(Page[ModelListItem](total=total, items=items))


@router.get("/models/{model_id}")
async def get_model(
    model_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:read"))],
):
    model, bindings = await model_service.get_model_with_bindings(db, model_id)
    return success(
        ModelDetail(
            **_model_out(model).model_dump(),
            bindings=[_binding_out(row) for row in bindings],
        )
    )


@router.post("/models", status_code=201)
async def create_model(
    data: ModelCreate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    model = await model_service.create_model(db, data)
    return success(_model_out(model), "创建成功")


@router.put("/models/{model_id}")
async def update_model(
    model_id: int,
    data: ModelUpdate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    model = await model_service.update_model(db, model_id, data)
    return success(_model_out(model), "更新成功")


@router.delete("/models/{model_id}")
async def delete_model(
    model_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    await model_service.delete_model(db, model_id)
    return success(None, "删除成功")


@router.get("/models/{model_id}/bindings")
async def list_bindings(
    model_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:read"))],
):
    bindings = await model_service.list_bindings(db, model_id)
    return success([_binding_out(row) for row in bindings])


@router.post("/models/{model_id}/bindings", status_code=201)
async def create_binding(
    model_id: int,
    data: BindingCreate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    binding = await model_service.create_binding(db, model_id, data)
    return success(_binding_out(binding), "创建成功")


@router.put("/bindings/{binding_id}")
async def update_binding(
    binding_id: int,
    data: BindingUpdate,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    binding = await model_service.update_binding(db, binding_id, data)
    return success(_binding_out(binding), "更新成功")


@router.delete("/bindings/{binding_id}")
async def delete_binding(
    binding_id: int,
    db: DbDep,
    _: Annotated[CurrentUser, Depends(require_permission("model:write"))],
):
    await model_service.delete_binding(db, binding_id)
    return success(None, "删除成功")
