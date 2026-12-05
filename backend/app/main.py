"""FastAPI 应用入口。"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.data_plane import data_plane_app
from app.api.data_plane.app import (
    anthropic_count_tokens,
    anthropic_messages,
    chat_completions,
    handle_http_exception,
    handle_unhandled_exception,
    list_models,
)
from app.api.v1 import (
    announcements,
    audit_logs,
    auth,
    configs,
    dicts,
    files,
    gateway_channels,
    gateway_keys,
    gateway_logs,
    gateway_models,
    gateway_settings,
    gateway_usage,
    menus,
    permissions,
    roles,
    stats,
    users,
)
from app.core import health as health_checks
from app.core.background import gateway_background
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.response import AppError, app_error_handler, error, success
from app.middleware.audit import AuditMiddleware
from app.middleware.log import RequestLogMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.services.gateway import errors as gateway_errors
from app.services.gateway.aggregation import aggregate_previous_day


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    logger.info("应用启动：{}", settings.APP_NAME)
    if settings.SENTRY_DSN:
        import sentry_sdk

        sentry_sdk.init(dsn=settings.SENTRY_DSN, environment=settings.APP_ENV)
    gateway_background.register_aggregation_handler(aggregate_previous_day)
    await gateway_background.start()
    try:
        yield
    finally:
        await gateway_background.stop()


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# 中间件（后添加的先执行，故顺序：Audit → RequestID → CORS → Log）
# Audit 置于最外层：覆盖所有写请求，旁路缓存 body，不影响业务读取
app.add_middleware(AuditMiddleware)
app.add_middleware(RequestLogMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestIDMiddleware)

# 统一异常
app.add_exception_handler(AppError, app_error_handler)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(_: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429, content={"code": 429, "message": "请求过于频繁", "data": None}
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError):
    """管理 API 的 422 校验错误也使用统一信封。"""
    return JSONResponse(
        status_code=422,
        content=error(422, "请求参数校验失败", jsonable_encoder(exc.errors())),
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """数据面兼容别名沿用数据面错误结构；其他路径保留默认 404/405 响应。"""
    if gateway_errors.is_alias_path(request.url.path):
        return await handle_http_exception(request, exc)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """兜底 500：只返回错误标识，不向客户端泄露堆栈或异常文本。"""
    if gateway_errors.is_alias_path(request.url.path):
        return await handle_unhandled_exception(request, exc)
    logger.error("未处理异常：{}", exc)
    return JSONResponse(status_code=500, content=error(500, "internal_error"))


# 路由
app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(users.router, prefix=settings.API_V1_PREFIX)
app.include_router(roles.router, prefix=settings.API_V1_PREFIX)
app.include_router(permissions.router, prefix=settings.API_V1_PREFIX)
app.include_router(menus.router, prefix=settings.API_V1_PREFIX)
app.include_router(stats.router, prefix=settings.API_V1_PREFIX)
app.include_router(audit_logs.router, prefix=settings.API_V1_PREFIX)
app.include_router(files.router, prefix=settings.API_V1_PREFIX)
app.include_router(dicts.router, prefix=settings.API_V1_PREFIX)
app.include_router(configs.router, prefix=settings.API_V1_PREFIX)
app.include_router(announcements.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_channels.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_models.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_keys.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_logs.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_usage.router, prefix=settings.API_V1_PREFIX)
app.include_router(gateway_settings.router, prefix=settings.API_V1_PREFIX)

# 数据面无 /v1 兼容别名：复用数据面处理函数，保留与 /v1 路径一致的行为
app.add_api_route("/chat/completions", chat_completions, methods=["POST"], include_in_schema=False)
app.add_api_route(
    "/messages/count_tokens",
    anthropic_count_tokens,
    methods=["POST"],
    include_in_schema=False,
)
app.add_api_route("/messages", anthropic_messages, methods=["POST"], include_in_schema=False)
app.add_api_route("/models", list_models, methods=["GET"], include_in_schema=False)


# 上传文件静态访问（开发直连 FastAPI；生产由 Nginx 托管 uploads 共享卷，不走 Python）
Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# LLM 数据面挂在根路径 /v1，与管理面 /api/v1 完全分开
app.mount("/v1", data_plane_app)


@app.get("/health", tags=["系统"])
async def health():
    """检查数据库和 Redis；任一不可用返回 503。不检查上游端点。"""
    database_ok = await health_checks.check_database()
    redis_ok = await health_checks.check_redis()
    checks = {
        "database": "ok" if database_ok else "error",
        "redis": "ok" if redis_ok else "error",
    }
    if database_ok and redis_ok:
        return success({"status": "ok", "checks": checks})
    return JSONResponse(
        status_code=503,
        content=error(503, "service_unavailable", {"status": "error", "checks": checks}),
    )


@app.get("/", tags=["系统"])
async def root():
    return success({"app": settings.APP_NAME, "docs": "/docs"})


# Prometheus 指标
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
