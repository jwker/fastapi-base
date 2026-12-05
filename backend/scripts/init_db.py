"""数据初始化：权限 → 角色 → 超管 → 菜单。幂等，可重复执行。

用法：uv run python scripts/init_db.py
"""

import asyncio

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models.config import SysConfig
from app.models.dict import DictItem, DictType
from app.models.gateway import GatewaySetting
from app.models.menu import Menu
from app.models.permission import Permission
from app.models.role import Role
from app.models.user import User

# 核心权限：{resource}:{action}
PERMISSIONS: list[dict] = [
    # 用户
    {"name": "用户查询", "code": "user:read", "resource": "user", "action": "read"},
    {"name": "用户创建", "code": "user:create", "resource": "user", "action": "create"},
    {"name": "用户编辑", "code": "user:update", "resource": "user", "action": "update"},
    {"name": "用户删除", "code": "user:delete", "resource": "user", "action": "delete"},
    # 角色
    {"name": "角色查询", "code": "role:read", "resource": "role", "action": "read"},
    {"name": "角色创建", "code": "role:create", "resource": "role", "action": "create"},
    {"name": "角色编辑", "code": "role:update", "resource": "role", "action": "update"},
    {"name": "角色删除", "code": "role:delete", "resource": "role", "action": "delete"},
    # 菜单
    {"name": "菜单查询", "code": "menu:read", "resource": "menu", "action": "read"},
    {"name": "菜单创建", "code": "menu:create", "resource": "menu", "action": "create"},
    {"name": "菜单编辑", "code": "menu:update", "resource": "menu", "action": "update"},
    {"name": "菜单删除", "code": "menu:delete", "resource": "menu", "action": "delete"},
    # 权限
    {"name": "权限查询", "code": "permission:read", "resource": "permission", "action": "read"},
    {"name": "权限分配", "code": "permission:assign", "resource": "permission", "action": "assign"},
    # 审计日志
    {"name": "操作日志查询", "code": "audit:read", "resource": "audit", "action": "read"},
    {"name": "操作日志删除", "code": "audit:delete", "resource": "audit", "action": "delete"},
    # 文件管理
    {"name": "文件查询", "code": "file:read", "resource": "file", "action": "read"},
    {"name": "文件删除", "code": "file:delete", "resource": "file", "action": "delete"},
    # 数据字典
    {"name": "字典查询", "code": "dict:read", "resource": "dict", "action": "read"},
    {"name": "字典维护", "code": "dict:write", "resource": "dict", "action": "write"},
    # 系统参数
    {"name": "参数查询", "code": "config:read", "resource": "config", "action": "read"},
    {"name": "参数维护", "code": "config:write", "resource": "config", "action": "write"},
    # 通知公告
    {"name": "公告查询", "code": "announce:read", "resource": "announce", "action": "read"},
    {"name": "公告维护", "code": "announce:write", "resource": "announce", "action": "write"},
    # 网关管理
    {"name": "渠道查询", "code": "channel:read", "resource": "gateway", "action": "read"},
    {"name": "渠道创建", "code": "channel:create", "resource": "gateway", "action": "create"},
    {"name": "渠道编辑", "code": "channel:update", "resource": "gateway", "action": "update"},
    {"name": "渠道删除", "code": "channel:delete", "resource": "gateway", "action": "delete"},
    {"name": "模型查询", "code": "model:read", "resource": "gateway", "action": "read"},
    {"name": "模型维护", "code": "model:write", "resource": "gateway", "action": "write"},
    {"name": "密钥查询", "code": "key:read", "resource": "gateway", "action": "read"},
    {"name": "密钥创建", "code": "key:create", "resource": "gateway", "action": "create"},
    {"name": "密钥编辑", "code": "key:update", "resource": "gateway", "action": "update"},
    {"name": "密钥吊销", "code": "key:delete", "resource": "gateway", "action": "delete"},
    {"name": "网关设置", "code": "gateway:config", "resource": "gateway", "action": "config"},
    # 运营监控
    {"name": "用量查询", "code": "usage:read", "resource": "ops", "action": "read"},
    {"name": "请求日志查询", "code": "log:read", "resource": "ops", "action": "read"},
]

# 角色：code -> (名称, 描述, 权限码集合)
ROLES: dict[str, tuple[str, str, list[str]]] = {
    "super_admin": ("超级管理员", "拥有全部权限", []),  # is_superuser 标志，跳过校验
    "admin": (
        "管理员",
        "管理用户/角色/菜单，可分配权限",
        [
            "user:create",
            "user:read",
            "user:update",
            "user:delete",
            "role:create",
            "role:read",
            "role:update",
            "role:delete",
            "menu:create",
            "menu:read",
            "menu:update",
            "menu:delete",
            "permission:read",
            "permission:assign",
            "audit:read",
            "audit:delete",
            "file:read",
            "file:delete",
            "dict:read",
            "dict:write",
            "config:read",
            "config:write",
            "announce:read",
            "announce:write",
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
        ],
    ),
    "user": (
        "普通用户",
        "只读",
        ["user:read", "role:read", "menu:read", "permission:read"],
    ),
}

# 菜单树：(name, path, component, icon, permission_code, [children])
MENUS: list[dict] = [
    {
        "name": "仪表盘",
        "path": "/dashboard",
        "component": "Dashboard",
        "icon": "Odometer",
        "permission_code": None,
        "children": [],
    },
    {
        "name": "系统管理",
        "path": "/system",
        "component": "Layout",
        "icon": "Setting",
        "permission_code": None,
        "children": [
            {
                "name": "用户管理",
                "path": "/users",
                "component": "UserList",
                "icon": "User",
                "permission_code": "user:read",
                "children": [],
            },
            {
                "name": "角色管理",
                "path": "/roles",
                "component": "RoleList",
                "icon": "Avatar",
                "permission_code": "role:read",
                "children": [],
            },
            {
                "name": "权限管理",
                "path": "/permissions",
                "component": "PermissionList",
                "icon": "Lock",
                "permission_code": "permission:read",
                "children": [],
            },
            {
                "name": "菜单管理",
                "path": "/menus",
                "component": "MenuList",
                "icon": "Menu",
                "permission_code": "menu:read",
                "children": [],
            },
            {
                "name": "操作日志",
                "path": "/audit-logs",
                "component": "AuditLogList",
                "icon": "Document",
                "permission_code": "audit:read",
                "children": [],
            },
            {
                "name": "字典管理",
                "path": "/dicts",
                "component": "DictList",
                "icon": "Collection",
                "permission_code": "dict:read",
                "children": [],
            },
            {
                "name": "参数设置",
                "path": "/configs",
                "component": "ConfigList",
                "icon": "Tools",
                "permission_code": "config:read",
                "children": [],
            },
            {
                "name": "公告管理",
                "path": "/notices",
                "component": "NoticeList",
                "icon": "Bell",
                "permission_code": "announce:read",
                "children": [],
            },
        ],
    },
    {
        "name": "公告",
        "path": "/announcements",
        "component": "Announcements",
        "icon": "BellFilled",
        "permission_code": None,
        "children": [],
    },
    {
        "name": "文件管理",
        "path": "/files",
        "component": "FileManager",
        "icon": "Folder",
        "permission_code": "file:read",
        "children": [],
    },
    {
        "name": "网关管理",
        "path": "/gateway",
        "component": "Layout",
        "icon": "Connection",
        "permission_code": None,
        "children": [
            {
                "name": "渠道与端点",
                "path": "/gateway/channels",
                "component": "ChannelList",
                "icon": "Connection",
                "permission_code": "channel:read",
                "children": [],
            },
            {
                "name": "模型与绑定",
                "path": "/gateway/models",
                "component": "ModelList",
                "icon": "Cpu",
                "permission_code": "model:read",
                "children": [],
            },
            {
                "name": "虚拟密钥",
                "path": "/gateway/keys",
                "component": "VirtualKeyList",
                "icon": "Key",
                "permission_code": "key:read",
                "children": [],
            },
            {
                "name": "网关设置",
                "path": "/gateway/settings",
                "component": "GatewaySettings",
                "icon": "Setting",
                "permission_code": "gateway:config",
                "children": [],
            },
        ],
    },
    {
        "name": "运营监控",
        "path": "/ops",
        "component": "Layout",
        "icon": "DataLine",
        "permission_code": None,
        "children": [
            {
                "name": "用量与成本",
                "path": "/ops/usage",
                "component": "UsageList",
                "icon": "TrendCharts",
                "permission_code": "usage:read",
                "children": [],
            },
            {
                "name": "请求日志",
                "path": "/ops/logs",
                "component": "RequestLogList",
                "icon": "List",
                "permission_code": "log:read",
                "children": [],
            },
        ],
    },
]

# 字典种子：type -> (名称, 备注, [(label, value, sort, is_default), ...])
# 系统参数示例（key, value, value_type, remark）
CONFIGS: list[tuple[str, str, str, str]] = [
    ("site_name", "FastAPI Base", "string", "站点名称，前端标题等处展示"),
    ("upload_max_size", "10", "int", "单文件上传大小上限（MB），业务侧校验"),
]

# 网关默认设置：(key, value, value_type, group_name, description)
GATEWAY_SETTINGS: list[tuple[str, str, str, str, str]] = [
    ("connect_timeout", "10", "int", "timeout", "连接超时（秒）"),
    ("first_token_timeout", "30", "int", "timeout", "首 Token 超时（秒）"),
    ("total_timeout", "60", "int", "timeout", "总超时（秒）"),
    ("retry_count", "2", "int", "timeout", "首次尝试之外的重试次数"),
    ("backoff_ms", "500", "int", "timeout", "指数退避起始间隔（毫秒）"),
    (
        "retry_status_codes",
        "[429, 500, 502, 503, 504, 529]",
        "json",
        "timeout",
        "可重试状态码列表",
    ),
    ("default_rpm", "60", "int", "rate_limit", "默认 RPM"),
    ("log_sample_rate", "100", "int", "log", "请求日志采样率，P0 固定 100%"),
    ("log_queue_limit", "10000", "int", "log", "异步日志队列长度上限"),
    ("record_request_body", "false", "bool", "security", "记录请求正文，P1 可用"),
    ("record_response_body", "false", "bool", "security", "记录响应正文，P1 可用"),
    ("cache_enabled", "false", "bool", "cache", "精确缓存开关，P1"),
]

# 值与业务代码实际存储值对齐：
# sys_status -> User/Role.status(int)；file_source -> File.source；
# audit_action -> OperationLog.action（middleware/audit.py infer_action）。
DICTS: dict[str, tuple[str, str, list[tuple[str, str, int, bool]]]] = {
    "sys_status": (
        "系统状态",
        "用户/角色启用禁用状态（1=启用，0=禁用）",
        [
            ("启用", "1", 1, True),
            ("禁用", "0", 2, False),
        ],
    ),
    "file_source": (
        "文件来源",
        "文件上传来源打标（File.source）",
        [
            ("头像", "avatar", 1, False),
            ("素材", "manual", 2, True),
        ],
    ),
    "audit_action": (
        "审计动作",
        "操作日志动作类型（OperationLog.action）",
        [
            ("登录", "login", 1, False),
            ("登出", "logout", 2, False),
            ("新增", "create", 3, False),
            ("修改", "update", 4, False),
            ("删除", "delete", 5, False),
            ("其他", "other", 6, True),
        ],
    ),
    "sys_announce_type": (
        "公告类型",
        "通知公告类型（Announcement.type）",
        [
            ("通知", "notice", 1, True),
            ("公告", "announcement", 2, False),
        ],
    ),
}


async def init_configs(db) -> None:
    """系统参数示例，按 key 增量补缺（幂等，可重复执行；已存在的 key 不覆盖）。"""
    for key, value, value_type, remark in CONFIGS:
        exists = (
            await db.execute(select(SysConfig).where(SysConfig.key == key))
        ).scalar_one_or_none()
        if exists is None:
            db.add(SysConfig(key=key, value=value, value_type=value_type, remark=remark))


async def init_gateway_settings(db) -> None:
    """网关默认设置，按 key 增量补缺；已存在的设置不覆盖。"""
    for key, value, value_type, group_name, description in GATEWAY_SETTINGS:
        exists = await db.get(GatewaySetting, key)
        if exists is None:
            db.add(
                GatewaySetting(
                    key=key,
                    value=value,
                    value_type=value_type,
                    group_name=group_name,
                    description=description,
                )
            )


async def init_dicts(db) -> None:
    """字典类型 + 项，按 type 增量补缺（幂等，可重复执行）。"""
    for type_code, (name, remark, items) in DICTS.items():
        t = (
            await db.execute(select(DictType).where(DictType.type == type_code))
        ).scalar_one_or_none()
        if t is None:
            t = DictType(name=name, type=type_code, remark=remark)
            db.add(t)
            await db.flush()
        # 增量补项：已存在的 value 跳过，缺的补插
        existing_values = {
            i.value
            for i in (await db.execute(select(DictItem).where(DictItem.type_id == t.id))).scalars()
        }
        for label, value, sort, is_default in items:
            if value in existing_values:
                continue
            db.add(
                DictItem(
                    type_id=t.id,
                    label=label,
                    value=value,
                    sort=sort,
                    is_default=is_default,
                    status=1,
                )
            )


async def init_permissions(db) -> dict[str, int]:
    """返回 code -> id 映射。"""
    mapping: dict[str, int] = {}
    for item in PERMISSIONS:
        exists = (
            await db.execute(select(Permission).where(Permission.code == item["code"]))
        ).scalar_one_or_none()
        if not exists:
            exists = Permission(**item)
            db.add(exists)
            await db.flush()
        mapping[item["code"]] = exists.id
    return mapping


async def init_roles(db, perm_mapping: dict[str, int]) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    for code, (name, desc, perm_codes) in ROLES.items():
        role = (await db.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
        if not role:
            role = Role(name=name, code=code, description=desc)
            db.add(role)  # 保持 pending，集合赋值不触发 IO；无需 id
        if perm_codes:
            perms = (
                (await db.execute(select(Permission).where(Permission.code.in_(perm_codes))))
                .scalars()
                .all()
            )
            role.permissions = list(perms)
        roles[code] = role
    return roles


async def init_superuser(db, super_admin_role: Role) -> None:
    username = settings.INIT_ADMIN_USERNAME
    user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if not user:
        user = User(
            username=username,
            password_hash=hash_password(settings.INIT_ADMIN_PASSWORD),
            nickname="超级管理员",
            is_superuser=True,
        )
        user.roles = [super_admin_role]
        db.add(user)


async def init_menus(db, roles: dict[str, Role]) -> None:
    """插入菜单并同步角色菜单分配。

    - 菜单插入幂等 + **增量补缺**：按 (path, parent_id) 逐条查找，缺的补插
      （旧实现"表空才建"导致已有库新增菜单不生效）
    - 角色分配每次执行都同步：admin、user 角色分配全部菜单（主流 RBAC：
      菜单显示 = 角色分配，权限码只做按钮/接口校验）
    """
    from sqlalchemy.orm import selectinload

    async def sync(items: list[dict], parent_id: int | None = None) -> None:
        for item in items:
            menu = (
                await db.execute(
                    select(Menu).where(Menu.path == item["path"], Menu.parent_id == parent_id)
                )
            ).scalar_one_or_none()
            if menu is None:
                menu = Menu(
                    name=item["name"],
                    path=item["path"],
                    component=item.get("component", ""),
                    icon=item.get("icon", ""),
                    permission_code=item.get("permission_code"),
                    parent_id=parent_id,
                )
                db.add(menu)
                await db.flush()  # 立即拿 id 供子菜单关联
            await sync(item.get("children", []), menu.id)

    await sync(MENUS)

    all_menus = (await db.execute(select(Menu))).scalars().all()
    # 网关与运营菜单只分配给 admin；其余菜单保持 admin + user 原有分配
    restricted_prefixes = ("/gateway", "/ops")
    admin_menus = list(all_menus)
    user_menus = [
        menu
        for menu in all_menus
        if not any(
            menu.path == prefix or menu.path.startswith(prefix + "/")
            for prefix in restricted_prefixes
        )
    ]
    assignments = {"admin": admin_menus, "user": user_menus}
    for code, menus in assignments.items():
        role = roles.get(code)
        if not role:
            continue
        # 重新查询并加载 menus 集合，避免对 persistent 对象集合赋值触发 lazy IO
        loaded = (
            await db.execute(
                select(Role).where(Role.id == role.id).options(selectinload(Role.menus))
            )
        ).scalar_one()
        loaded.menus = list(menus)


async def main() -> None:
    async with AsyncSessionLocal() as db:
        # 关闭隐式 autoflush：查询时不要把 pending 角色 flush 成 persistent，
        # 否则后续集合赋值（role.permissions = ...）会触发未加载集合的 lazy IO。
        with db.no_autoflush:
            perm_mapping = await init_permissions(db)
            roles = await init_roles(db, perm_mapping)
            await init_superuser(db, roles["super_admin"])
            await init_menus(db, roles)
            await init_configs(db)
            await init_dicts(db)
            await init_gateway_settings(db)
        await db.commit()
        print(
            f"初始化完成：权限 {len(PERMISSIONS)} 个，角色 {len(ROLES)} 个，"
            f"配置 {len(CONFIGS)} 个，字典 {len(DICTS)} 个，"
            f"网关设置 {len(GATEWAY_SETTINGS)} 个，超管 "
            f"{settings.INIT_ADMIN_USERNAME}/{settings.INIT_ADMIN_PASSWORD}"
        )


if __name__ == "__main__":
    asyncio.run(main())
