"""虚拟密钥：生成、数据面鉴权头选择、作用域校验与调用方上下文。

鉴权每次按 key_hash 查库并联表校验归属用户，不做正向缓存，
因此吊销、停用、过期和归属用户停用都立即生效。
错误通过 VirtualKeyAuthError 暴露，由数据面按入口协议渲染响应。
"""

import base64
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gateway import GatewayVirtualKey
from app.models.user import User

KEY_PREFIX = "lgw_sk_"
KEY_RANDOM_BYTES = 32
KEY_PREFIX_LENGTH = 12
KEY_LAST4_LENGTH = 4
_DUMMY_HASH = "0" * 64


@dataclass(frozen=True)
class GeneratedVirtualKey:
    plaintext: str
    key_prefix: str
    key_hash: str
    key_last4: str


@dataclass(frozen=True)
class AuthenticatedCaller:
    user_id: int
    username: str
    virtual_key_id: int
    key_prefix: str
    key_last4: str
    protocol_scope: tuple[str, ...]
    model_scope: tuple[str, ...]
    rpm_limit: int | None


class VirtualKeyAuthError(Exception):
    """数据面鉴权失败；http_status 为 401 或 403，error_code 为 4.12 节错误码。"""

    def __init__(self, http_status: int, error_code: str, message: str):
        self.http_status = http_status
        self.error_code = error_code
        self.message = message
        super().__init__(message)


def generate_virtual_key() -> GeneratedVirtualKey:
    """生成 lgw_sk_ + 32 字节 URL 安全随机值，并返回落库所需的哈希与提示。"""
    random_part = (
        base64.urlsafe_b64encode(secrets.token_bytes(KEY_RANDOM_BYTES)).rstrip(b"=").decode("ascii")
    )
    plaintext = KEY_PREFIX + random_part
    return GeneratedVirtualKey(
        plaintext=plaintext,
        key_prefix=plaintext[:KEY_PREFIX_LENGTH],
        key_hash=hash_virtual_key(plaintext),
        key_last4=plaintext[-KEY_LAST4_LENGTH:],
    )


def hash_virtual_key(plaintext: str) -> str:
    return sha256(plaintext.encode("utf-8")).hexdigest()


def select_auth_token(authorization: str | None, x_api_key: str | None) -> str | None:
    """Authorization 非空时只使用它，不回退 x-api-key；空时才看 x-api-key。"""
    if authorization:
        scheme, separator, token = authorization.partition(" ")
        if not separator or scheme.lower() != "bearer":
            return None
        return token.strip() or None
    if x_api_key:
        return x_api_key.strip() or None
    return None


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    parts: list[str] = []
    for char in pattern:
        if char == "*":
            parts.append(".*")
        elif char == "?":
            parts.append(".")
        else:
            parts.append(re.escape(char))
    return re.compile("^" + "".join(parts) + "$", re.IGNORECASE)


def model_scope_matches(model_name: str, scopes: list[str] | tuple[str, ...] | None) -> bool:
    """模型范围匹配：精确名、* 任意长度、? 单字符，不区分大小写。"""
    if not model_name:
        return False
    for scope in scopes or []:
        if not isinstance(scope, str):
            continue
        pattern = scope.strip()
        if pattern and _glob_to_regex(pattern).match(model_name):
            return True
    return False


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _invalid_api_key() -> VirtualKeyAuthError:
    return VirtualKeyAuthError(401, "invalid_api_key", "鉴权失败")


async def authenticate_virtual_key(
    db: AsyncSession,
    *,
    authorization: str | None,
    x_api_key: str | None,
    protocol: str,
    model_name: str | None = None,
    now: datetime | None = None,
) -> AuthenticatedCaller:
    """校验虚拟密钥并返回调用方信息；成功后更新 last_used_at。"""
    token = select_auth_token(authorization, x_api_key)
    if not token:
        raise _invalid_api_key()

    computed_hash = hash_virtual_key(token)
    row = (
        await db.execute(
            select(GatewayVirtualKey, User)
            .join(User, User.id == GatewayVirtualKey.owner_user_id)
            .where(GatewayVirtualKey.key_hash == computed_hash)
        )
    ).first()
    if row is None:
        # 常数时间比较一次，避免在“密钥不存在”路径上出现明显差异
        hmac.compare_digest(computed_hash, _DUMMY_HASH)
        raise _invalid_api_key()

    key, owner = row
    if not hmac.compare_digest(key.key_hash, computed_hash):
        raise _invalid_api_key()

    if key.status != 1 or key.revoked_at is not None:
        raise VirtualKeyAuthError(403, "key_disabled", "虚拟密钥已停用")

    current = _as_utc(now) if now is not None else datetime.now(UTC)
    if key.expires_at is not None and _as_utc(key.expires_at) <= current:
        raise VirtualKeyAuthError(403, "key_expired", "虚拟密钥已过期")

    if owner.status != 1:
        raise VirtualKeyAuthError(403, "owner_disabled", "归属用户已停用")

    protocol_scope = {str(item).lower() for item in (key.protocol_scope or [])}
    if protocol.lower() not in protocol_scope:
        raise VirtualKeyAuthError(403, "protocol_not_allowed", "该密钥不允许调用当前入口协议")

    if model_name is not None and not model_scope_matches(model_name, key.model_scope or []):
        raise VirtualKeyAuthError(403, "model_not_allowed", f"模型 {model_name} 不在密钥范围内")

    key.last_used_at = current
    await db.commit()

    return AuthenticatedCaller(
        user_id=owner.id,
        username=owner.username,
        virtual_key_id=key.id,
        key_prefix=key.key_prefix,
        key_last4=key.key_last4,
        protocol_scope=tuple(str(item) for item in (key.protocol_scope or [])),
        model_scope=tuple(str(item) for item in (key.model_scope or [])),
        rpm_limit=key.rpm_limit,
    )


def attach_caller_context(request: Any, caller: AuthenticatedCaller) -> None:
    """把调用方信息写入 request.state，供路由、计量和日志读取。"""
    request.state.gateway_caller = caller


def get_caller_context(request: Any) -> AuthenticatedCaller | None:
    return getattr(request.state, "gateway_caller", None)
