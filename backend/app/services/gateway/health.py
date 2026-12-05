"""被动健康状态：按协议端点统计 60 秒内连续可重试失败，冷却 60 秒。"""

from datetime import UTC, datetime

from loguru import logger

from app.core.redis import (
    GATEWAY_HEALTH_FAILURE_THRESHOLD,
    GATEWAY_HEALTH_TTL_SECONDS,
    KEY_GATEWAY_ENDPOINT_HEALTH,
    redis_client,
)


def _health_key(endpoint_id: int) -> str:
    return KEY_GATEWAY_ENDPOINT_HEALTH.format(endpoint_id=endpoint_id)


async def is_unavailable(endpoint_id: int) -> bool:
    try:
        value = await redis_client.get(_health_key(endpoint_id))
    except Exception:
        logger.exception("读取端点健康状态失败，按可用处理")
        return False
    if value is None:
        return False
    try:
        return int(value) >= GATEWAY_HEALTH_FAILURE_THRESHOLD
    except (TypeError, ValueError):
        return str(value) == "unavailable"


async def record_failure(db, endpoint) -> None:
    key = _health_key(endpoint.id)
    try:
        count = int(await redis_client.incr(key))
        if count == 1:
            await redis_client.expire(key, GATEWAY_HEALTH_TTL_SECONDS)
        if count >= GATEWAY_HEALTH_FAILURE_THRESHOLD:
            await redis_client.expire(key, GATEWAY_HEALTH_TTL_SECONDS)
    except Exception:
        logger.exception("记录端点健康失败计数失败")
        return

    endpoint.last_error_at = datetime.now(UTC)
    if count >= GATEWAY_HEALTH_FAILURE_THRESHOLD:
        endpoint.health_status = "unavailable"
        endpoint.last_error_message = (
            f"连续 {count} 次可重试失败，冷却 {GATEWAY_HEALTH_TTL_SECONDS} 秒"
        )
    else:
        endpoint.health_status = "degraded"
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("更新端点健康状态失败")


async def record_success(db, endpoint) -> None:
    try:
        await redis_client.delete(_health_key(endpoint.id))
    except Exception:
        logger.exception("清理端点健康失败计数失败")

    if endpoint.health_status == "healthy":
        return
    endpoint.health_status = "healthy"
    endpoint.last_checked_at = datetime.now(UTC)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("更新端点健康状态失败")
