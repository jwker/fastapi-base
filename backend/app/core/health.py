"""健康检查：数据库与 Redis 连接状态。不检查上游端点。"""

from loguru import logger
from sqlalchemy import text

from app.core.database import engine
from app.core.redis import redis_client


async def check_database() -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.exception("健康检查：数据库连接失败")
        return False


async def check_redis() -> bool:
    try:
        return bool(await redis_client.ping())
    except Exception:
        logger.exception("健康检查：Redis 连接失败")
        return False
