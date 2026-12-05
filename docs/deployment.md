# 部署说明

## 生产环境部署

### 1. 准备

```bash
git clone <repo> && cd lime-llm-gateway
cp .env.example .env
# 必须修改：
#   SECRET_KEY（≥32 字节随机串，如 openssl rand -hex 32）
#   GATEWAY_ENCRYPTION_KEY（上游凭证加密密钥，如 openssl rand -base64 32）
#   INIT_ADMIN_PASSWORD（初始超管密码）
#   ALLOWED_ORIGINS（真实域名）
#   SENTRY_DSN（如需错误追踪）
```

`GATEWAY_ENCRYPTION_KEY` 只在根 `.env` 配置，Compose 会注入 backend 容器。`APP_ENV=prod` 时该值为空或占位值，backend 会拒绝启动。P0 不支持密钥轮换；密钥丢失或更换后，已保存的上游凭证无法解密，需要在管理后台重新录入所有渠道和端点凭证。

### 2. 构建与启动

```bash
docker compose up -d --build
```

### 3. 验证

```bash
curl http://localhost:8000/health                  # {"code":0,...,"checks":{...}}
curl -I http://localhost:5173/                     # 前端 200
curl -i http://localhost:8000/v1/models            # 无密钥应返回 401，说明数据面已挂载
curl -i http://localhost:8000/chat/completions     # 兼容别名，无密钥应返回 401
```

backend 容器启动时会自动执行 `alembic upgrade head`、`scripts/init_db.py`，重复启动是幂等的。需要 E2E 或演示数据时，额外执行：

```bash
docker compose exec backend python scripts/seed_gateway_demo.py
```

该脚本只写演示数据，不属于生产种子。

## 前端 Nginx 说明（frontend/nginx.conf）

- SPA 路由：`try_files $uri $uri/ /index.html`
- `/api/` 反向代理到 backend 容器
- `/v1/` 反向代理到 backend 容器，供 OpenAI/Anthropic SDK 直接调用网关
- `/chat/completions`、`/messages`、`/messages/count_tokens`、`/models` 四个无 `/v1` 兼容别名同样转发到 backend
- `/uploads/` 指向共享上传卷
- Gzip 压缩与静态资源 30 天缓存

如果在外层再加一层 Nginx 或负载均衡，只需要把域名整体转发到前端容器；`/v1/` 和别名由前端 Nginx 继续转给 backend。也可以选择只把 `/api/`、`/v1/`、别名路径直接转发到 backend，前端页面走另一个入口；两种方式都要求数据面路径最终到达 backend 的 8000 端口。

## 后端容器说明

- 启动命令自动执行：`alembic upgrade head` → `init_db.py`（幂等）→ `uvicorn`
- 生产环境 `APP_ENV=prod`：日志以 JSON 格式输出到 `/app/logs/app.log`，按 20MB 轮转、保留 30 天
- 生产关闭 SQL echo，限流默认 60 次/分钟

## 数据库备份

```bash
# PostgreSQL
docker exec llg-db pg_dump -U fastapi fastapi > backup.sql

# 恢复
docker exec -i llg-db psql -U fastapi fastapi < backup.sql
```

备份数据库时不要遗漏根 `.env` 的 `GATEWAY_ENCRYPTION_KEY`。没有密钥，数据库里的上游凭证密文无法恢复。

## HTTPS（推荐反代方案）

生产建议在 Nginx 前再加一层网关（如 Caddy / Nginx / 云负载均衡）终结 TLS：

```nginx
server {
    listen 443 ssl;
    server_name your-domain.com;
    ssl_certificate     /path/cert.pem;
    ssl_certificate_key /path/key.pem;

    location / {
        proxy_pass http://127.0.0.1:5173;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        # 流式 SSE 不缓冲，尽快把上游分片转给客户端
        proxy_buffering off;
        proxy_read_timeout 300s;
    }
}
```

流式请求依赖 `proxy_buffering off` 和足够的 `proxy_read_timeout`；否则客户端可能等完整响应结束才收到数据。前端 Nginx 对 `/v1/` 的转发也应保持同样的流式设置。

## 升级迁移流程

1. 修改模型 → `uv run alembic revision --autogenerate -m "描述"`
2. 测试环境验证：`uv run alembic upgrade head`
3. 备份生产库
4. 生产执行：`docker compose exec backend alembic upgrade head`
5. 滚动重启 backend 容器

## 监控

- Prometheus 指标：`http://localhost:8000/metrics`
- 健康检查：`GET /health`（可接入负载均衡探活）
- 错误追踪：配置 `SENTRY_DSN` 后自动上报

## 下游接入

数据面网关地址和前端同域时：

```text
OpenAI SDK:    base_url = https://your-domain/v1
Anthropic SDK: base_url = https://your-domain
```

如果反向代理只暴露前端页面、不转发 `/v1/`，后端数据面需要单独暴露端口或补转发规则。完整路径、鉴权头、模型列表、count_tokens、流式和错误结构见 [gateway-api.md](gateway-api.md)。

## 常见问题

| 问题 | 排查 |
| --- | --- |
| 前端 502 | `docker compose logs backend`，多为数据库未就绪或迁移失败 |
| 登录 401 | Redis 未启动（Refresh Token 存储依赖） |
| 端口冲突 | `docker compose down` 后调整 `.env` 中端口 |
| 数据面 401 `invalid_api_key` | 检查虚拟密钥是否完整、是否启用/过期、归属用户是否停用 |
| 数据面 404 `path_not_found` | OpenAI base URL 通常要带 `/v1`，Anthropic base URL 通常不带；原始 HTTP 用 `/v1/...` 规范路径 |
| 流式响应卡住 | 反向代理设置 `proxy_buffering off`，并保证 `proxy_read_timeout` 足够 |
