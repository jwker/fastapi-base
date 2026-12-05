"""Redis 客户端（异步）。"""

from redis.asyncio import Redis

from app.core.config import settings

redis_client: Redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)

# 缓存键命名：{app}:{resource}:{id}:{field}
KEY_REFRESH_TOKEN = "app:auth:refresh:{user_id}"
KEY_ACCESS_BLACKLIST = "app:auth:blacklist:{jti}"
KEY_LOGIN_FAIL = "app:auth:login_fail:{username}"
DEFAULT_TTL = 300

# 网关数据面 Redis 键与 TTL 约定
# RPM 使用固定一分钟窗口，键包含 epoch 分钟，窗口切换即换键
KEY_GATEWAY_RPM = "gateway:ratelimit:rpm:{key_id}:{epoch_minute}"
GATEWAY_RPM_WINDOW_SECONDS = 60
# 被动健康状态按协议端点存储，带 TTL；冷却结束后键自然过期即允许再次尝试
KEY_GATEWAY_ENDPOINT_HEALTH = "gateway:health:endpoint:{endpoint_id}"
GATEWAY_HEALTH_TTL_SECONDS = 60
GATEWAY_HEALTH_FAILURE_WINDOW_SECONDS = 60
GATEWAY_HEALTH_FAILURE_THRESHOLD = 5

# 首次自增时设置 TTL，后续自增不重置过期时间（避免窗口被持续滑动）
GATEWAY_RPM_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""
