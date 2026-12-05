"""网关管理 API：网关设置。"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, require_permission
from app.core.response import success
from app.schemas.gateway import GatewaySettingGroup, GatewaySettingsOut, GatewaySettingsUpdate
from app.services.gateway import settings as settings_service

router = APIRouter(prefix="/gateway", tags=["网关-设置"])

DbDep = Annotated[AsyncSession, Depends(get_db)]
ConfigPermission = Annotated[CurrentUser, Depends(require_permission("gateway:config"))]


def _out(groups: list[dict]) -> GatewaySettingsOut:
    return GatewaySettingsOut(groups=[GatewaySettingGroup(**group) for group in groups])


@router.get("/settings")
async def get_settings(db: DbDep, _: ConfigPermission):
    return success(_out(await settings_service.get_settings(db)))


@router.put("/settings")
async def update_settings(data: GatewaySettingsUpdate, db: DbDep, _: ConfigPermission):
    groups = await settings_service.update_settings(db, data.values)
    return success(_out(groups), "设置已保存，将在 30 秒内生效")
