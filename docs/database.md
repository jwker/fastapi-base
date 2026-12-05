# 数据库设计

## ER 关系

```
users ──< user_roles >── roles ──< role_permissions >── permissions
                              │
                              └──< role_menus >── menus (自引用树)
```

## 表结构

### users 用户表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | BIGINT PK | 主键 |
| username | VARCHAR(50) UNIQUE | 登录名 |
| password_hash | VARCHAR(255) | bcrypt 哈希 |
| nickname | VARCHAR(50) | 昵称 |
| email | VARCHAR(100) | 邮箱 |
| phone | VARCHAR(20) | 手机号 |
| avatar | VARCHAR(255) | 头像 URL |
| status | INT | 1 启用 / 0 禁用 |
| is_superuser | BOOLEAN | 超管标志（跳过权限校验） |
| last_login_at | TIMESTAMP | 最后登录时间 |
| created_at / updated_at | TIMESTAMP | 时间戳 |

### roles 角色表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | BIGINT PK | 主键 |
| name | VARCHAR(50) | 角色名称 |
| code | VARCHAR(50) UNIQUE | 角色编码（super_admin / admin / user） |
| description | VARCHAR(255) | 描述 |
| status | INT | 1 启用 / 0 禁用 |
| created_at / updated_at | TIMESTAMP | 时间戳 |

### permissions 权限表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | BIGINT PK | 主键 |
| name | VARCHAR(50) | 权限名称 |
| code | VARCHAR(100) UNIQUE | 权限码（`resource:action`） |
| resource | VARCHAR(50) | 资源（user / role / menu / permission） |
| action | VARCHAR(50) | 动作（create / read / update / delete / assign） |
| description | VARCHAR(255) | 描述 |
| created_at | TIMESTAMP | 时间戳 |

### menus 菜单表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | BIGINT PK | 主键 |
| parent_id | BIGINT FK→menus.id | 父菜单（NULL=顶级），级联删除 |
| name | VARCHAR(50) | 菜单名称 |
| path | VARCHAR(100) | 路由路径 |
| component | VARCHAR(100) | 前端组件名（如 UserList / Layout） |
| icon | VARCHAR(50) | 图标名 |
| sort_order | INT | 排序 |
| is_visible | BOOLEAN | 是否显示 |
| permission_code | VARCHAR(100) NULL | 关联权限码（空=登录可见） |
| created_at / updated_at | TIMESTAMP | 时间戳 |

### 关联表（复合主键，级联删除）

- `user_roles`：user_id + role_id
- `role_permissions`：role_id + permission_id
- `role_menus`：role_id + menu_id

## LLM 网关表

网关数据与脚手架原有表共用同一个数据库，分为八张表：

| 表 | 主要字段 | 关键约束与索引 |
| --- | --- | --- |
| `gateway_channels` | 名称、供应商、区域、代理、加密凭证、凭证提示、默认权重/优先级、上游 RPM/TPM/并发、超时、状态、备注 | `name` 唯一；`provider`、`status` 索引 |
| `gateway_channel_endpoints` | 渠道、协议、Base URL、鉴权方式、加密附加请求头、端点加密凭证、能力标签、健康状态、启停、超时、最近检查/错误信息 | `channel_id` 外键 RESTRICT；`(channel_id, protocol, enabled)`、`health_status` 索引；`path_template` 为 P1 可空列 |
| `gateway_models` | 对外模型名、展示名称、上下文长度、模态、能力、默认输入/输出价格、描述、状态 | `lower(name)` 唯一索引，保证大小写不敏感唯一 |
| `gateway_model_bindings` | 模型、端点、上游模型 ID、五类价格、权重、端点优先级、状态 | `model_id` 外键 CASCADE，`endpoint_id` 外键 RESTRICT；`(model_id, endpoint_id)` 唯一；`(model_id, status)`、`endpoint_id` 索引 |
| `gateway_virtual_keys` | 归属用户、名称、前缀、SHA-256 哈希、末四位、协议范围、模型范围、RPM、状态、过期/最近使用/吊销时间、P1 占位列 | `owner_user_id` 外键 RESTRICT；`key_hash` 唯一；`owner_user_id`、`key_prefix`、`status` 索引 |
| `gateway_request_logs` | 请求 ID、路径、时间、用户、密钥、协议、模型、渠道/端点 ID、上游模型、状态码、延迟、五类 Token、成本、标记、路由决策、客户端信息 | `request_id` 唯一；时间、用户、密钥、模型、状态码、错误码等索引；渠道和端点只存 ID，不建外键 |
| `gateway_usage_daily` | UTC 日期、用户/密钥/模型/渠道/端点维度、请求数、错误数、五类 Token、总 Token、成本 | 各维度索引；不设唯一约束，聚合任务先删后建保证幂等 |
| `gateway_settings` | 设置键、值、值类型、分组、说明、更新时间 | `key` 字符串主键 |

### 主键与时间戳例外

- 除 `gateway_settings` 使用字符串 `key` 主键外，其余网关表使用 `BigIntPK`。
- `gateway_request_logs` 只有 `created_at`。
- `gateway_usage_daily` 和 `gateway_settings` 只有 `updated_at`。
- 其余网关表同时有 `created_at` 和 `updated_at`。

### 关系和删除规则

- 渠道 1:N 协议端点。渠道允许零端点；零端点渠道不参与路由，可以直接删除。有端点时删除渠道返回 409，必须先删端点。
- 协议端点 1:N 模型绑定。端点存在绑定时不允许删除，返回 409；停用端点或停用绑定不会解除引用。
- 逻辑模型 1:N 模型绑定。删除模型时级联删除该模型的全部绑定。
- 用户 1:N 虚拟密钥。用户删除前必须没有密钥，外键 RESTRICT。
- 虚拟密钥 1:N 请求日志。密钥只做吊销，不硬删除，历史请求日志保留原密钥标识。
- 请求日志的 `user_id`、`virtual_key_id` 是可空外键；`channel_id`、`endpoint_id` 只存 ID，不建外键，配置删除后日志仍然保留。
- 按天用量只保存维度 ID 和汇总值，不依赖配置表的外键。

### 迁移顺序

网关迁移按渠道、协议端点、模型、模型绑定、虚拟密钥、请求日志、按天用量、设置的顺序建表。新增模型必须先在 `app/models/__init__.py` 导出，再生成 Alembic 迁移。

## 预置数据（scripts/init_db.py，幂等）

- 权限 37 个：原有 24 个系统权限 + 13 个网关权限。
- 角色 3 个：super_admin（超管）、admin（全量管理）、user（只读）。
- 菜单：原有仪表盘、系统管理、公告、文件管理；新增网关管理（渠道与端点、模型与绑定、虚拟密钥、网关设置）和运营监控（用量与成本、请求日志）。网关与运营菜单只分配给 admin。
- 网关默认设置 12 项，包括超时、重试、退避、可重试状态码、默认 RPM、采样率、日志队列上限和 P1 关闭状态。
- 超管：admin / admin123（可用环境变量覆盖）。
- `init_db.py` 不写入示例渠道、模型、绑定或密钥。E2E 或演示用数据用 `scripts/seed_gateway_demo.py` 单独写入。

## 迁移

```bash
cd backend
uv run alembic revision --autogenerate -m "描述"   # 生成迁移
uv run alembic upgrade head                        # 执行迁移
```

- SQLite 下主键自动映射为 INTEGER（保证自增）；PostgreSQL 为 BIGINT
- 生产迁移前需在测试环境验证
