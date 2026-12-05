"""WP12 种子测试：13 个权限、菜单分组、角色分配、默认设置与幂等。"""

import pytest
from sqlalchemy import func, select

from app.models.gateway import (
    GatewayChannel,
    GatewayModel,
    GatewaySetting,
    GatewayVirtualKey,
)
from app.models.menu import Menu
from app.models.permission import Permission
from app.models.role import Role
from scripts.init_db import (
    init_gateway_settings,
    init_menus,
    init_permissions,
    init_roles,
)

GATEWAY_PERMISSIONS = {
    "channel:read",
    "channel:create",
    "channel:update",
    "channel:delete",
    "model:read",
    "model:write",
    "key:read",
    "key:create",
    "key:update",
    "key:delete",
    "usage:read",
    "log:read",
    "gateway:config",
}


async def _role_by_code(db, code: str) -> Role:
    return (await db.execute(select(Role).where(Role.code == code))).scalar_one()


@pytest.mark.asyncio
async def test_gateway_permissions_seeded(db):
    rows = (
        (await db.execute(select(Permission).where(Permission.code.in_(GATEWAY_PERMISSIONS))))
        .scalars()
        .all()
    )
    assert {row.code for row in rows} == GATEWAY_PERMISSIONS

    resources = {row.code: row.resource for row in rows}
    for code, resource in resources.items():
        expected = "ops" if code in {"usage:read", "log:read"} else "gateway"
        assert resource == expected, code


@pytest.mark.asyncio
async def test_role_permission_assignment(db):
    admin = await _role_by_code(db, "admin")
    user = await _role_by_code(db, "user")
    admin_codes = {permission.code for permission in admin.permissions}
    user_codes = {permission.code for permission in user.permissions}

    assert GATEWAY_PERMISSIONS <= admin_codes
    assert not (GATEWAY_PERMISSIONS & user_codes)


@pytest.mark.asyncio
async def test_gateway_and_ops_menus_seeded(db):
    gateway = (await db.execute(select(Menu).where(Menu.path == "/gateway"))).scalar_one_or_none()
    ops = (await db.execute(select(Menu).where(Menu.path == "/ops"))).scalar_one_or_none()
    assert gateway is not None and gateway.component == "Layout"
    assert ops is not None and ops.component == "Layout"

    gateway_children = (
        (await db.execute(select(Menu).where(Menu.parent_id == gateway.id))).scalars().all()
    )
    ops_children = (await db.execute(select(Menu).where(Menu.parent_id == ops.id))).scalars().all()

    assert {child.path: child.component for child in gateway_children} == {
        "/gateway/channels": "ChannelList",
        "/gateway/models": "ModelList",
        "/gateway/keys": "VirtualKeyList",
        "/gateway/settings": "GatewaySettings",
    }
    assert {child.path: child.component for child in ops_children} == {
        "/ops/usage": "UsageList",
        "/ops/logs": "RequestLogList",
    }


@pytest.mark.asyncio
async def test_gateway_menus_assigned_to_admin_only(db):
    async def menu_paths(role_code: str) -> set[str]:
        role = await _role_by_code(db, role_code)
        return {menu.path for menu in role.menus}

    admin_paths = await menu_paths("admin")
    user_paths = await menu_paths("user")

    gateway_paths = {
        "/gateway",
        "/gateway/channels",
        "/gateway/models",
        "/gateway/keys",
        "/gateway/settings",
        "/ops",
        "/ops/usage",
        "/ops/logs",
    }
    assert gateway_paths <= admin_paths
    assert not (gateway_paths & user_paths)
    # 原有系统菜单仍同时分配给 admin 和 user
    assert {"/dashboard", "/system", "/users"} <= user_paths


@pytest.mark.asyncio
async def test_gateway_default_settings_seeded(db):
    rows = (await db.execute(select(GatewaySetting))).scalars().all()
    values = {row.key: row.value for row in rows}
    assert values["connect_timeout"] == "10"
    assert values["first_token_timeout"] == "30"
    assert values["total_timeout"] == "60"
    assert values["retry_count"] == "2"
    assert values["backoff_ms"] == "500"
    assert values["default_rpm"] == "60"
    assert values["log_sample_rate"] == "100"
    assert values["log_queue_limit"] == "10000"
    assert values["record_request_body"] == "false"
    assert values["record_response_body"] == "false"
    assert values["cache_enabled"] == "false"


@pytest.mark.asyncio
async def test_seed_is_idempotent_and_has_no_demo_data(db):
    async def counts():
        return (
            (await db.execute(select(func.count()).select_from(Permission))).scalar_one(),
            (await db.execute(select(func.count()).select_from(Menu))).scalar_one(),
            (await db.execute(select(func.count()).select_from(GatewaySetting))).scalar_one(),
            (await db.execute(select(func.count()).select_from(GatewayChannel))).scalar_one(),
            (await db.execute(select(func.count()).select_from(GatewayModel))).scalar_one(),
            (await db.execute(select(func.count()).select_from(GatewayVirtualKey))).scalar_one(),
        )

    before = await counts()
    with db.no_autoflush:
        perm_mapping = await init_permissions(db)
        roles = await init_roles(db, perm_mapping)
        await init_menus(db, roles)
        await init_gateway_settings(db)
    await db.commit()
    after = await counts()

    assert after == before
    assert after[3:] == (0, 0, 0)
