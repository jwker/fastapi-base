"""数据面 RPM 限流：每个虚拟密钥固定一分钟窗口。"""

import math
import time

from loguru import logger

from app.core.redis import (
    GATEWAY_RPM_LUA,
    GATEWAY_RPM_WINDOW_SECONDS,
    KEY_GATEWAY_RPM,
    redis_client,
)


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__("rate limit exceeded")


async def enforce_rpm(key_id: int, rpm_limit: int | None) -> None:
    """计数一次下游请求；Redis 故障时放行，内部可用性优先。"""
    if not rpm_limit:
        return

    now = time.time()
    epoch_minute = int(now // GATEWAY_RPM_WINDOW_SECONDS)
    key = KEY_GATEWAY_RPM.format(key_id=key_id, epoch_minute=epoch_minute)
    try:
        count = int(await redis_client.eval(GATEWAY_RPM_LUA, 1, key, GATEWAY_RPM_WINDOW_SECONDS))
    except Exception:
        logger.exception("RPM 计数失败，放行请求")
        return

    if count > rpm_limit:
        retry_after = max(
            1, math.ceil(GATEWAY_RPM_WINDOW_SECONDS - (now % GATEWAY_RPM_WINDOW_SECONDS))
        )
        raise RateLimitExceeded(retry_after)
