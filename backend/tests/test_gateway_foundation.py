"""WP0 横切能力测试：配置护栏、错误信封、审计排除、Redis 约定、测试基建、后台任务、健康检查。"""

import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.routing import APIRoute
from sqlalchemy import func, select

from app.core import redis as redis_module
from app.core.config import Settings
from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.operation_log import OperationLog

# ---------- FND-02 GATEWAY_ENCRYPTION_KEY 配置护栏 ----------


def _prod_env(monkeypatch, encryption_key: str | None) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("SECRET_KEY", "a-strong-random-secret-key-0123456789")
    monkeypatch.setenv("INIT_ADMIN_PASSWORD", "a-strong-password-123")
    if encryption_key is None:
        monkeypatch.delenv("GATEWAY_ENCRYPTION_KEY", raising=False)
    else:
        monkeypatch.setenv("GATEWAY_ENCRYPTION_KEY", encryption_key)


def test_prod_rejects_missing_gateway_encryption_key(monkeypatch):
    """prod 环境缺少 GATEWAY_ENCRYPTION_KEY 时拒绝启动。"""
    _prod_env(monkeypatch, None)
    with pytest.raises(ValueError, match="GATEWAY_ENCRYPTION_KEY"):
        Settings(_env_file=None)


def test_prod_rejects_placeholder_gateway_encryption_key(monkeypatch):
    """prod 环境使用默认占位密钥时拒绝启动。"""
    _prod_env(monkeypatch, "change-me-gateway-encryption-key")
    with pytest.raises(ValueError, match="GATEWAY_ENCRYPTION_KEY"):
        Settings(_env_file=None)


def test_prod_accepts_configured_gateway_encryption_key(monkeypatch):
    """prod 环境配置了非默认加密密钥时正常构造。"""
    _prod_env(monkeypatch, "ZmFrZS1rZXktZm9yLXRlc3Rpbmctb25seS0zMi1ieXRlcyE=")
    settings = Settings(_env_file=None)
    assert settings.is_prod
    assert settings.GATEWAY_ENCRYPTION_KEY


def test_non_prod_allows_missing_gateway_encryption_key(monkeypatch):
    """dev/test 环境不要求 GATEWAY_ENCRYPTION_KEY，现有开发流程不受影响。"""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("GATEWAY_ENCRYPTION_KEY", raising=False)
    settings = Settings(_env_file=None)
    assert settings.GATEWAY_ENCRYPTION_KEY == ""


# ---------- FND-04 统一错误信封 ----------


@pytest.mark.asyncio
async def test_validation_error_uses_unified_envelope(client):
    """422 校验错误也返回 {code, message, data} 信封。"""
    resp = await client.post("/api/v1/auth/login", json={})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == 422
    assert isinstance(body["message"], str) and body["message"]
    assert "username" in str(body["data"])


@pytest.mark.asyncio
async def test_unhandled_exception_returns_internal_error_envelope(client):
    """未捕获异常返回 500 统一信封，且不泄露堆栈或异常文本。"""

    async def boom():
        raise RuntimeError("sensitive-stack-marker")

    route = APIRoute("/__wp0_boom__", boom, methods=["GET"])
    app.router.routes.append(route)
    try:
        resp = await client.get("/__wp0_boom__")
    finally:
        app.router.routes.remove(route)

    assert resp.status_code == 500
    assert resp.json() == {"code": 500, "message": "internal_error", "data": None}
    assert "sensitive-stack-marker" not in resp.text


# ---------- FND-05 审计排除 /v1/* ----------


async def _operation_log_count() -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(OperationLog))).scalar_one()


@pytest.mark.asyncio
async def test_audit_skips_data_plane_paths(client):
    """数据面 /v1/* 写请求不写入操作审计。"""
    before = await _operation_log_count()
    resp = await client.post("/v1/audit-probe", json={"model": "gpt-4o"})
    assert resp.status_code == 404
    assert await _operation_log_count() == before


@pytest.mark.asyncio
async def test_audit_skips_data_plane_alias_paths(client):
    """数据面无 /v1 兼容别名同样不写入操作审计。"""
    before = await _operation_log_count()
    resp = await client.post("/chat/completions", json={"model": "gpt-4o"})
    assert resp.status_code == 401
    assert await _operation_log_count() == before


@pytest.mark.asyncio
async def test_audit_keeps_management_writes(client, admin_headers):
    """管理面 /api/v1/* 写请求仍被审计，排除规则不能误伤 /api/v1。"""
    before = await _operation_log_count()
    resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "wp0_audit_user", "password": "wp0pass123"},
    )
    assert resp.status_code in (200, 201)
    assert await _operation_log_count() == before + 1


# ---------- FND-06 Redis 键约定与 FakeRedis RPM Lua ----------


def test_gateway_redis_key_contract():
    """RPM 与被动健康的键、TTL、阈值与需求约定一致。"""
    assert redis_module.KEY_GATEWAY_RPM == "gateway:ratelimit:rpm:{key_id}:{epoch_minute}"
    assert redis_module.GATEWAY_RPM_WINDOW_SECONDS == 60
    assert redis_module.KEY_GATEWAY_ENDPOINT_HEALTH == "gateway:health:endpoint:{endpoint_id}"
    assert redis_module.GATEWAY_HEALTH_TTL_SECONDS == 60
    assert redis_module.GATEWAY_HEALTH_FAILURE_WINDOW_SECONDS == 60
    assert redis_module.GATEWAY_HEALTH_FAILURE_THRESHOLD == 5


@pytest.mark.asyncio
async def test_fake_redis_rpm_lua_sets_ttl_only_on_first_increment(fake_redis):
    """FakeRedis 支持 RPM Lua：首次自增设置 TTL，后续自增不重置 TTL。"""
    key = "gateway:ratelimit:rpm:1:29000000"
    first = await redis_module.redis_client.eval(redis_module.GATEWAY_RPM_LUA, 1, key, 60)
    assert first == 1
    first_ttl = await redis_module.redis_client.ttl(key)
    assert 58 <= first_ttl <= 60

    second = await redis_module.redis_client.eval(redis_module.GATEWAY_RPM_LUA, 1, key, 60)
    assert second == 2
    second_ttl = await redis_module.redis_client.ttl(key)
    assert 58 <= second_ttl <= 60


# ---------- FND-07 上游 MockTransport fixture ----------


@pytest.mark.asyncio
async def test_upstream_mock_fixture_records_requests(upstream_mock):
    """upstream_mock 可注入 httpx.MockTransport，并记录发往上游的请求。"""
    upstream_mock.set_response(httpx.Response(201, json={"upstream": "ok"}))
    async with httpx.AsyncClient(transport=upstream_mock.transport) as http:
        resp = await http.post("https://upstream.test/v1/messages", json={"model": "m"})

    assert resp.status_code == 201
    assert resp.json() == {"upstream": "ok"}
    assert len(upstream_mock.requests) == 1
    assert upstream_mock.requests[0].url.path == "/v1/messages"


# ---------- FND-08 后台日志队列与按天聚合任务 ----------


async def _wait_until(predicate, wait_seconds: float = 1.0) -> None:
    async with asyncio.timeout(wait_seconds):
        while not predicate():  # noqa: ASYNC110 - 轮询测试谓词，无对应事件源
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_log_queue_processes_records_and_drops_when_full():
    """有界日志队列：正常消费；队列满时丢弃并计数。"""
    handled: list[int] = []

    async def handler(item: int) -> None:
        await asyncio.sleep(0)
        handled.append(item)

    queue = redis_module_import("app.core.background").AsyncLogQueue(maxsize=2)
    queue.set_handler(handler)
    await queue.start()
    try:
        assert queue.put_nowait(1) is True
        assert queue.put_nowait(2) is True
        assert queue.put_nowait(3) is False
        assert queue.dropped == 1
        await _wait_until(lambda: len(handled) == 2)
        assert sorted(handled) == [1, 2]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_background_tasks_start_and_stop_are_idempotent():
    """后台任务重复启动/停止不报错，停止后不再持有运行中的任务。"""
    background_module = redis_module_import("app.core.background")
    bg = background_module.GatewayBackground(queue_limit=4)
    await bg.start()
    await bg.start()
    await bg.stop()
    await bg.stop()
    assert bg.log_queue.running is False


@pytest.mark.asyncio
async def test_lifespan_manages_gateway_background_tasks():
    """应用 lifespan 负责启动并优雅停止网关后台任务。"""
    from app.core.background import gateway_background

    async with app.router.lifespan_context(app):
        assert gateway_background.log_queue.running is True
        assert gateway_background.aggregation.running is True
    assert gateway_background.log_queue.running is False
    assert gateway_background.aggregation.running is False


def test_daily_scheduler_next_run_is_utc_0010():
    """按天聚合任务固定在 UTC 00:10 触发。"""
    background_module = redis_module_import("app.core.background")
    after_midnight = background_module.DailyAggregationScheduler(
        clock=lambda: datetime(2026, 12, 5, 0, 30, tzinfo=UTC)
    )
    assert after_midnight.next_run_at() == datetime(2026, 12, 6, 0, 10, tzinfo=UTC)

    before_midnight = background_module.DailyAggregationScheduler(
        clock=lambda: datetime(2026, 12, 5, 23, 59, tzinfo=UTC)
    )
    assert before_midnight.next_run_at() == datetime(2026, 12, 6, 0, 10, tzinfo=UTC)


# ---------- FND-09 健康检查 ----------


@pytest.mark.asyncio
async def test_health_reports_database_and_redis(client):
    """健康检查返回数据库与 Redis 的连接状态，不检查上游端点。"""
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "ok"
    assert body["data"]["checks"] == {"database": "ok", "redis": "ok"}


@pytest.mark.asyncio
async def test_health_returns_503_when_redis_unavailable(client, monkeypatch):
    """Redis 不可用时健康检查返回 503，并标明具体依赖。"""
    from app.core import health as health_module

    async def broken_redis() -> bool:
        return False

    monkeypatch.setattr(health_module, "check_redis", broken_redis)
    resp = await client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["code"] == 503
    assert body["data"]["status"] == "error"
    assert body["data"]["checks"] == {"database": "ok", "redis": "error"}


@pytest.mark.asyncio
async def test_health_returns_503_when_database_unavailable(client, monkeypatch):
    """数据库不可用时健康检查返回 503，并标明具体依赖。"""
    from app.core import health as health_module

    async def broken_db() -> bool:
        return False

    monkeypatch.setattr(health_module, "check_database", broken_db)
    resp = await client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["code"] == 503
    assert body["data"]["status"] == "error"
    assert body["data"]["checks"] == {"database": "error", "redis": "ok"}


def redis_module_import(name: str):
    """延迟导入，保证测试文件在实现模块存在前也能被收集。"""
    import importlib

    return importlib.import_module(name)
