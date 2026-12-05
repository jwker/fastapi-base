"""WP2 虚拟密钥测试：生成、鉴权头选择、作用域校验、错误映射与上下文。"""

import hashlib
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.gateway import GatewayVirtualKey
from app.models.user import User
from app.services.gateway.virtual_key import (
    VirtualKeyAuthError,
    attach_caller_context,
    authenticate_virtual_key,
    generate_virtual_key,
    get_caller_context,
    hash_virtual_key,
    model_scope_matches,
    select_auth_token,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
TEST_PLAINTEXT = "lgw_sk_" + "a" * 43


async def _create_key(
    db,
    owner,
    *,
    plaintext: str = TEST_PLAINTEXT,
    protocol_scope: list[str] | None = None,
    model_scope: list[str] | None = None,
    status: int = 1,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> GatewayVirtualKey:
    key = GatewayVirtualKey(
        owner_user_id=owner.id,
        name="测试密钥",
        key_prefix=plaintext[:12],
        key_hash=hash_virtual_key(plaintext),
        key_last4=plaintext[-4:],
        protocol_scope=protocol_scope if protocol_scope is not None else ["openai", "anthropic"],
        model_scope=model_scope if model_scope is not None else ["*"],
        status=status,
        expires_at=expires_at,
        revoked_at=revoked_at,
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    return key


async def _authenticate(
    db,
    *,
    authorization: str | None = None,
    x_api_key: str | None = None,
    protocol: str = "openai",
    model_name: str | None = "gpt-4o",
    now: datetime = NOW,
):
    return await authenticate_virtual_key(
        db,
        authorization=authorization,
        x_api_key=x_api_key,
        protocol=protocol,
        model_name=model_name,
        now=now,
    )


# ---------- 生成 ----------


def test_generate_virtual_key_format():
    generated = generate_virtual_key()
    assert generated.plaintext.startswith("lgw_sk_")
    suffix = generated.plaintext.removeprefix("lgw_sk_")
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", suffix), "32 字节 URL 安全随机值应为 43 个字符"
    assert generated.key_prefix == generated.plaintext[:12]
    assert generated.key_last4 == generated.plaintext[-4:]
    assert generated.key_hash == hashlib.sha256(generated.plaintext.encode("utf-8")).hexdigest()
    assert len(generated.key_hash) == 64


def test_generate_virtual_keys_are_unique():
    keys = {generate_virtual_key().plaintext for _ in range(200)}
    assert len(keys) == 200


# ---------- 鉴权头选择 ----------


@pytest.mark.parametrize(
    ("authorization", "x_api_key", "expected"),
    [
        (None, "x-key", "x-key"),
        ("", "x-key", "x-key"),
        ("Bearer auth-key", "x-key", "auth-key"),
        ("bearer auth-key", "x-key", "auth-key"),
        ("Bearer   auth-key  ", "x-key", "auth-key"),
        ("   ", "x-key", None),
        ("Bearer ", "x-key", None),
        ("Basic auth-key", "x-key", None),
        (None, None, None),
        (None, "   ", None),
    ],
)
def test_select_auth_token(authorization, x_api_key, expected):
    assert select_auth_token(authorization, x_api_key) == expected


# ---------- 模型范围 ----------


@pytest.mark.parametrize(
    ("model_name", "scopes", "expected"),
    [
        ("gpt-4o", ["gpt-4o"], True),
        ("GPT-4o", ["gpt-4o"], True),
        ("deepseek-chat", ["deepseek-*"], True),
        ("claude-4", ["claude-?"], True),
        ("claude-45", ["claude-?"], False),
        ("anything", ["*"], True),
        ("gpt-4o", ["claude-*", "gpt-*"], True),
        ("gpt-4o", [], False),
        ("", ["*"], False),
        ("a.b", ["a.b"], True),
        ("axb", ["a.b"], False),
    ],
)
def test_model_scope_matches(model_name, scopes, expected):
    assert model_scope_matches(model_name, scopes) is expected


# ---------- 鉴权成功 ----------


@pytest.mark.asyncio
async def test_authenticate_with_authorization_success(db, admin_user):
    key = await _create_key(db, admin_user)
    caller = await _authenticate(db, authorization=f"Bearer {TEST_PLAINTEXT}")

    assert caller.user_id == admin_user.id
    assert caller.username == admin_user.username
    assert caller.virtual_key_id == key.id
    assert caller.key_prefix == TEST_PLAINTEXT[:12]
    assert caller.key_last4 == TEST_PLAINTEXT[-4:]

    await db.refresh(key)
    assert key.last_used_at is not None


@pytest.mark.asyncio
async def test_authenticate_with_x_api_key_success(db, admin_user):
    await _create_key(db, admin_user)
    caller = await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    assert caller.virtual_key_id is not None


@pytest.mark.asyncio
async def test_authorization_takes_priority_over_x_api_key(db, admin_user):
    first = await _create_key(db, admin_user, plaintext="lgw_sk_" + "a" * 43)
    second_plaintext = "lgw_sk_" + "b" * 43
    second = await _create_key(db, admin_user, plaintext=second_plaintext)

    caller = await _authenticate(
        db, authorization=f"Bearer {TEST_PLAINTEXT}", x_api_key=second_plaintext
    )
    assert caller.virtual_key_id == first.id
    assert caller.virtual_key_id != second.id


@pytest.mark.asyncio
async def test_missing_model_name_skips_model_scope_check(db, admin_user):
    """GET /v1/models 没有单一模型，鉴权时只校验密钥本身。"""
    await _create_key(db, admin_user, model_scope=["claude-*"])
    caller = await _authenticate(db, x_api_key=TEST_PLAINTEXT, model_name=None)
    assert caller.virtual_key_id is not None


# ---------- 鉴权失败：401 ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authorization", "x_api_key"),
    [
        (None, None),
        ("Bearer unknown-key", None),
        (None, "unknown-key"),
    ],
)
async def test_invalid_api_key(db, admin_user, authorization, x_api_key):
    await _create_key(db, admin_user)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, authorization=authorization, x_api_key=x_api_key)
    assert exc.value.http_status == 401
    assert exc.value.error_code == "invalid_api_key"


@pytest.mark.asyncio
async def test_invalid_authorization_does_not_fall_back_to_x_api_key(db, admin_user):
    await _create_key(db, admin_user)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, authorization="Bearer wrong-key", x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 401
    assert exc.value.error_code == "invalid_api_key"


@pytest.mark.asyncio
async def test_malformed_authorization_does_not_fall_back_to_x_api_key(db, admin_user):
    await _create_key(db, admin_user)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, authorization="Basic whatever", x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 401
    assert exc.value.error_code == "invalid_api_key"


@pytest.mark.asyncio
async def test_whitespace_authorization_does_not_fall_back_to_x_api_key(db, admin_user):
    await _create_key(db, admin_user)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, authorization="   ", x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 401
    assert exc.value.error_code == "invalid_api_key"


# ---------- 鉴权失败：403 ----------


@pytest.mark.asyncio
async def test_disabled_key_is_rejected(db, admin_user):
    await _create_key(db, admin_user, status=0)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 403
    assert exc.value.error_code == "key_disabled"


@pytest.mark.asyncio
async def test_revoked_key_is_rejected(db, admin_user):
    await _create_key(db, admin_user, status=1, revoked_at=NOW - timedelta(minutes=1))
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 403
    assert exc.value.error_code == "key_disabled"


@pytest.mark.asyncio
async def test_expired_key_is_rejected(db, admin_user):
    await _create_key(db, admin_user, expires_at=NOW)
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 403
    assert exc.value.error_code == "key_expired"


@pytest.mark.asyncio
async def test_owner_disabled_is_rejected(db):
    owner = User(username="disabled_owner", password_hash="x", status=0)
    db.add(owner)
    await db.commit()
    await db.refresh(owner)
    await _create_key(db, owner)

    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    assert exc.value.http_status == 403
    assert exc.value.error_code == "owner_disabled"


@pytest.mark.asyncio
async def test_protocol_not_allowed_is_rejected(db, admin_user):
    await _create_key(db, admin_user, protocol_scope=["anthropic"])
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT, protocol="openai")
    assert exc.value.http_status == 403
    assert exc.value.error_code == "protocol_not_allowed"


@pytest.mark.asyncio
async def test_model_not_allowed_is_rejected(db, admin_user):
    await _create_key(db, admin_user, model_scope=["claude-*"])
    with pytest.raises(VirtualKeyAuthError) as exc:
        await _authenticate(db, x_api_key=TEST_PLAINTEXT, model_name="gpt-4o")
    assert exc.value.http_status == 403
    assert exc.value.error_code == "model_not_allowed"


@pytest.mark.asyncio
async def test_failed_authentication_does_not_update_last_used_at(db, admin_user):
    key = await _create_key(db, admin_user, status=0)
    with pytest.raises(VirtualKeyAuthError):
        await _authenticate(db, x_api_key=TEST_PLAINTEXT)
    await db.refresh(key)
    assert key.last_used_at is None


# ---------- 请求上下文 ----------


def test_attach_and_get_caller_context():
    caller = SimpleNamespace(virtual_key_id=1)
    request = SimpleNamespace(state=SimpleNamespace())
    attach_caller_context(request, caller)
    assert get_caller_context(request) is caller
    assert get_caller_context(SimpleNamespace(state=SimpleNamespace())) is None
