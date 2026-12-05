# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概览

FastAPI + Vue 3 前后端分离脚手架（对外的 `pyproject` 名称为 `lime-llm-gateway-backend`）。内置 JWT 双 Token 认证、RBAC 权限、后端下发的动态菜单路由，以及用户/角色/权限/菜单/审计日志/文件/字典/系统参数/通知公告等模块。所有业务文档在 `docs/`（`architecture.md`、`configuration.md`、`testing.md`、`deployment.md`、`database.md`、`frontend.md`）——修改相关领域前先查对应文档。

## 常用命令

```bash
make install          # 安装依赖（backend: uv sync；frontend: pnpm install）
make dev-backend      # 后端热重载（端口取根 .env BACKEND_PORT，默认 8000）
make dev-frontend     # 前端 dev（端口取根 .env FRONTEND_PORT，默认 5173）
make check            # 提交前全量自检，命令链与 CI 的 backend+frontend job 一致
make test             # 后端 pytest
make e2e              # Playwright E2E（需前后端已启动且已种子化）
make migrate          # alembic upgrade head
make init-db          # 幂等写入权限/角色/超管/菜单种子
make up / down / logs # Docker Compose 编排
```

单条测试：

```bash
cd backend && PYTHONPATH=. uv run pytest tests/test_auth.py -k "login"
cd frontend && pnpm exec vitest run src/utils/__tests__/request.spec.ts
cd frontend && pnpm exec playwright test e2e/auth.spec.ts
```

代码检查/格式化：`cd backend && uv run ruff check app tests scripts`；`uv run ruff format app tests scripts`；`cd frontend && pnpm lint`（`pnpm build` = `vue-tsc -b && vite build`）。

## 配置：三份 .env，根目录是端口唯一事实源

- **根 `.env`**：`BACKEND_PORT` / `FRONTEND_PORT` / `POSTGRES_PORT` / `REDIS_PORT` 及 `DATABASE_URL` / `REDIS_URL`。被 Docker Compose、后端 Settings、`vite.config.ts`、`playwright.config.ts` 共同读取。改端口只改这里。
- **`backend/.env`**：仅后端特有键（`SECRET_KEY`、Token 有效期、限流、初始超管等）。后端 Settings 用 `env_file=(".env", "../.env")`，因此**必须在 `backend/` 目录下启动**，且 `backend/.env` 优先于根 `.env`。
- **`frontend/.env`**：仅 `VITE_*`（`VITE_API_BASE_URL` 默认 `/api/v1`）。Vite dev 端口不在此文件控制。
- 读取优先级：环境变量 > `backend/.env` > 根 `.env` > 代码默认值。
- `APP_ENV=prod` 时有 fail-fast 护栏：默认 `SECRET_KEY` / `INIT_ADMIN_PASSWORD` 会拒绝启动。
- `.env` 全部被 gitignore；CI 上显式注入 `VITE_API_BASE_URL=/api/v1`。新环境遗漏该变量会导致所有 API 404。

## 后端架构（`backend/app`）

请求链路：`api/v1/<模块>.py`（路由，含权限依赖）→ `services/<模块>.py`（业务逻辑，可单测）→ `models/`（SQLAlchemy ORM）。`schemas/` 是 Pydantic 模型，`core/` 是配置/DB/Redis/JWT/依赖/响应/限流/日志等横切能力。`app/crud/` 是空占位，业务逻辑写在 `services/`。

关键约定：

- **统一响应**：路由一律返回 `success(data, message)`，得到 `{code: 0, message, data}`；业务异常抛 `AppError(http_code, message)`，由 `app_error_handler` 转成 `{code: <http状态码>, message, data}` 并返回对应 HTTP 状态码。
- **认证与权限**：`core/deps.py` 提供 `CurrentUser` 与 `require_permission("user:read")` 依赖工厂。超管 `is_superuser` 视为拥有 `"*"`，跳过所有校验。
- **中间件**：Starlette 的 `add_middleware` 是 `insert(0)`，**后注册的在外层**。`main.py` 注册顺序为 Audit → Log → CORS → RequestID，故实际执行顺序是 RequestID → CORS → Log → Audit（先注册者最内层）。`AuditMiddleware` 是纯 ASGI 中间件（不是 `BaseHTTPMiddleware`），因为它要旁路缓存请求体；仅审计 POST/PUT/PATCH/DELETE，写库失败不影响业务响应。
- **数据库**：全异步 SQLAlchemy 2.0；业务表主键统一用 `app.core.database.BigIntPK`（PG 用 BIGINT，SQLite 降级 INTEGER 以保证自增）；LLM 网关的 `gateway_settings` 例外，使用字符串 `key` 主键。新增模型必须在 `app/models/__init__.py` 导出，否则 Alembic autogenerate 和初始化脚本看不到表。
- **Redis**：`core/redis.py` 定义键前缀（refresh token `app:auth:refresh:{user_id}`、Access 黑名单 `app:auth:blacklist:{jti}`、登录失败计数 `app:auth:login_fail:{username}`）。Refresh Token 每次刷新轮换。
- **路由挂载**：全部 router 在 `main.py` 以 `settings.API_V1_PREFIX`（`/api/v1`）挂载；另外全局有 `/health`、`/metrics`、`/uploads`（StaticFiles）。
- **种子数据**：`scripts/init_db.py` 幂等写入权限码、角色、超管、菜单树。新增模块要把权限码加到 `PERMISSIONS`、必要时补角色权限与菜单项。Docker 启动命令会自动执行迁移 + 种子。

## 前端架构（`frontend/src`）

- **请求层** `utils/request.ts`：axios baseURL 默认 `/api/v1`；请求拦截器自动带 Bearer Token，并在 Token 剩余 <5 分钟时提前续期；响应拦截器把 `{code,message,data}` 解包，401 时走刷新并重放原请求（排除 refresh/logout 自身防止递归）；刷新通过 `stores/user.ts` 里的模块级 `refreshPromise` 做 single-flight，避免并发刷新导致 Token 轮换后互相踢下线。
- **动态路由**：路由表由后端菜单驱动。`stores/permission.ts` **刻意不做持久化**——动态路由只存在于内存 router，刷新后必须重新拉菜单注册，否则页面空白。`router/index.ts` 守卫在首次进入时拉菜单、注册 `menu-*` 路由、补 `/` 重定向与 catch-all。`router/dynamic.ts` 把菜单树扁平化：`component: 'Layout'` 视为目录容器（不生成独立路由，递归收集子页面），所有页面统一挂在顶层 Layout 下，避免布局套布局。
- **组件解析** `router/component-map.ts`：按菜单的 `component` 字符串到 `views/<name>.vue` 匹配（`import.meta.glob`）。新增页面时 `<script setup>` 中 `defineOptions({ name: 'Xxx' })` 必须与菜单 `component` 一致，否则 keep-alive 的 include 匹配不上。
- **状态**：`stores/user.ts`（登录态，持久化 key `fb-user`）、`permission.ts`（菜单/路由）、`tags.ts`（多标签 + keep-alive）、`app.ts`（主题）。`main.ts` 全局注册 Element Plus（中文 locale）、全部图标和 `v-permission` 指令。
- **通用组件**：`components/ProTable.vue`（配置驱动表格，自带分页/搜索/loading）、`ProForm.vue`（配置驱动表单）、`FileUpload.vue`、`TagsView.vue`。新页面优先复用它们而不是手写。

## 新增一个业务模块的完整链路

1. `models/` 建表模型 → 在 `models/__init__.py` 导出。
2. `alembic revision --autogenerate -m "..."` 生成迁移。
3. `schemas/` 定义入参/出参；`services/` 写业务逻辑；`api/v1/` 写路由并加 `require_permission`。
4. `main.py` 导入并 `include_router`。
5. `scripts/init_db.py` 加权限码/菜单项（需要的话）。
6. 前端 `src/api/index.ts` 加接口封装，`src/views/Xxx.vue` 建页面（`defineOptions` 名称与菜单 component 一致）。
7. 补测试：后端 `tests/test_<模块>.py`，前端被测模块旁 `__tests__/<模块>.spec.ts`。

## 测试要点

- 后端 `make test`：pytest + pytest-asyncio（`asyncio_mode=auto`，异步测试不用手动加 marker）。`tests/conftest.py` 用**内存 SQLite + FakeRedis**，无需外部依赖；新增 Redis 命令时**必须同步扩展 FakeRedis**（`get/set/setex/delete/incr/expire/ttl/eval` 等），否则测试报不支持。
- 前端 `pnpm test` 是 `vitest run`；`vitest.config.ts` 排除 `e2e/**`，因为 Playwright 与 Vitest 共用 `*.spec.ts` 后缀。新增测试目录注意同样问题。
- E2E 需要后端（种子数据 `admin/admin123`）+ 前端同时运行；CI 用 `vite preview`（4173）而非 dev server。E2E 第一版只读不写库，避免污染开发数据。

## 运行模式

`docker compose up -d --build`（全 Docker，compose 注入容器内连接串）、`docker compose up -d db redis` + 本地代码（混合）、纯本地。全 Docker 时 `backend/.env` 与 `frontend/.env` 不生效，以 compose 写死环境变量为准。

## LLM 网关需求与原型对齐

- 需求唯一来源：仓库同级目录 `../agents-docs/lime-llm-gateway/llm-gateway-requirements-v2.md`（当前第十轮，2026-12-05）。
- 视觉和交互参考：同目录 `llm-gateway-admin-prototype-v3.html`；原型不是规范，冲突时以需求文档为准。
- 变更顺序：需求文档 → 原型 → 代码和测试。文档没写的先补文档，不从原型反推需求。
- 原型里的演示数据不是种子数据；种子只包含权限、菜单、`admin` 角色和默认设置。
- 开发或评审前先读对应章节和原型页面；实现和测试完成后回查受影响章节和验收项。

## 提交约定

Conventional Commits（`feat:` `fix:` `docs:` `refactor:` `test:` `chore:`）。分支：`main`（生产）/ `develop`（开发）/ `feature/*` / `hotfix/*`。提交前跑 `make check`。


# 表达规范

这份规范约束我在对话和文档中的表达方式。目的是让读者用最少的力气读到准确的信息。

## 用完整的话写

写给人读的内容用完整句子表达，表格、列表、代码块是辅助手段，不能代替说明。

表格适合罗列并列的信息，比如选项、字段、命令参数。步骤用列表。代码块给出可以直接使用的命令。需要解释原因或条件时，用段落写清楚。

不要用表格堆砌一整段话，也不要只给结论不给条件。

## 不造词

沿用项目、框架或官方文档里已有的词。自己在写作过程中临时概括出来的说法，读者在其他地方找不到，会造成理解障碍。

引用原文概念时，括号里给出英文原名，例如"模型作用域（scoped models）"。

同一件事不要换着说法重复。确定一个说法之后全文统一使用。

## 不简化概念

缩写、术语、代号第一次出现时给出完整形式。行话、内部简称、临时记号都要展开。

不要把一个概念换成一个更短的说法，因为更短不等于更清楚。真正需要压缩的是废话，不是概念本身。

## 简短不等于省略

该给的信息要给全。命令参数、字段含义、默认值、前置条件、验证方法，一个都不能少。

要控制的是长度，不是信息量。删掉的是重复、铺垫和无用的修饰，留下的是读者真正需要的。

写完后自问：删掉这段，读者会少知道什么？答案是"不少"，那就可以删。

## 详略得当

按重要性分配篇幅。常用操作和容易出错的地方写详细，次要选项一句话带过。

不要平均用力，也不要把所有内容压缩成同样密度的表格。

## 不重复

同一件事只在一处说。后面需要用到时，引用而不是重述。

不同章节之间不重复同样的表格或结论。如果发现自己在重复前文，说明这一段应该合并进去，或者删掉。

## 写文档时

文档是给不了解背景的读者看的，所以：

- 不出现当前对话里才有的临时内容，比如临时测试用的标识、探出来的中间结果、讨论中出现的报错
- 不出现与具体项目绑定的路径、文件名、绝对路径，示例用能独立成立的样子
- 与具体环境绑定的步骤，抽象成"在你自己的环境里替换成对应值"
- 举例说明时标明哪些是示例值

同时，文档要能脱离对话独立使用。读者只读这一份文档就应该能完成操作，不需要回头看之前的对话。

## 事实

不确定的内容说明这是推断，不要写成确定结论。

涉及具体数值、字段名、命令行为时，优先核实再写。核实不了就不要写，而不是猜一个看起来合理的值。

## 结构

开头一句话说明这份内容解决什么问题，然后按读者的使用顺序组织。

每节开头一句话说明这节讲什么。结尾给出排查方法或下一步。

## 语气

直接说事。不铺垫、不客套、不总结已经说过的内容。

不确定就说不确定，做不到就说做不到。

## 写长篇文档前
- 文中所有专有名词及各自的定义（一词一义，外部同名词避让）；
- 每条技术断言的依据（已核实给出处 / 推断 / 设计意图）；
- 写完从词表反向通读一遍，查同一句里同一词根是否两义。
