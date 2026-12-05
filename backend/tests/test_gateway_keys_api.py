"""WP5 虚拟密钥管理 API 测试：一次性完整密钥、列表/详情、编辑、吊销与权限。"""

import hashlib

import pytest

from app.models.gateway import GatewayVirtualKey
from app.models.user import User
from app.services.gateway.virtual_key import VirtualKeyAuthError, authenticate_virtual_key

BASE = "/api/v1/gateway"


async def _create_key(client, admin_headers, *, owner_user_id: int, **overrides):
    payload = {
        "name": "测试密钥",
        "owner_user_id": owner_user_id,
        "protocol_scope": ["openai", "anthropic"],
        "model_scope": ["*"],
        "rpm_limit": 60,
        "status": 1,
        **overrides,
    }
    resp = await client.post(f"{BASE}/keys", headers=admin_headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _load_key(db, key_id: int) -> GatewayVirtualKey:
    db.expire_all()
    key = await db.get(GatewayVirtualKey, key_id)
    assert key is not None
    return key


# ---------- 创建 ----------


@pytest.mark.asyncio
async def test_create_key_returns_full_key_once(client, admin_headers, admin_user, db):
    data = await _create_key(client, admin_headers, owner_user_id=admin_user.id)
    full_key = data["full_key"]

    assert full_key.startswith("lgw_sk_")
    assert len(full_key) == 50
    assert data["key_prefix"] == full_key[:12]
    assert data["key_last4"] == full_key[-4:]
    assert data["owner_user_id"] == admin_user.id
    assert data["owner_username"] == "admin"
    assert data["owner_enabled"] is True
    assert data["effective_status"] == "enabled"
    assert data["model_scope"] == ["*"]
    assert data["rpm_limit"] == 60
    assert "key_hash" not in data

    key = await _load_key(db, data["id"])
    assert key.key_hash == hashlib.sha256(full_key.encode("utf-8")).hexdigest()

    detail = await client.get(f"{BASE}/keys/{data['id']}", headers=admin_headers)
    assert detail.status_code == 200
    assert "full_key" not in detail.json()["data"]
    assert "key_hash" not in detail.json()["data"]


@pytest.mark.asyncio
async def test_create_key_defaults(client, admin_headers, admin_user):
    resp = await client.post(
        f"{BASE}/keys",
        headers=admin_headers,
        json={
            "name": "默认密钥",
            "owner_user_id": admin_user.id,
            "protocol_scope": ["openai"],
        },
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["model_scope"] == ["*"]
    assert data["rpm_limit"] == 60
    assert data["status"] == 1


@pytest.mark.asyncio
async def test_create_key_with_disabled_owner_rejected(client, admin_headers, db):
    owner = User(username="disabled_key_owner", password_hash="x", status=0)
    db.add(owner)
    await db.commit()
    await db.refresh(owner)

    resp = await client.post(
        f"{BASE}/keys",
        headers=admin_headers,
        json={
            "name": "停用用户密钥",
            "owner_user_id": owner.id,
            "protocol_scope": ["openai"],
        },
    )
    assert resp.status_code == 400
    assert "用户" in resp.json()["message"]


@pytest.mark.asyncio
async def test_create_key_with_missing_owner_rejected(client, admin_headers):
    resp = await client.post(
        f"{BASE}/keys",
        headers=admin_headers,
        json={"name": "无主密钥", "owner_user_id": 999999, "protocol_scope": ["openai"]},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "protocol_scope": ["openai"]},
        {"name": "密钥", "protocol_scope": []},
        {"name": "密钥", "protocol_scope": ["gemini"]},
        {"name": "密钥", "protocol_scope": ["openai"], "model_scope": []},
        {"name": "密钥", "protocol_scope": ["openai"], "model_scope": ["  "]},
        {"name": "密钥", "protocol_scope": ["openai"], "rpm_limit": -1},
        {"name": "密钥", "protocol_scope": ["openai"], "status": 2},
    ],
)
async def test_create_key_validation(client, admin_headers, admin_user, payload):
    resp = await client.post(
        f"{BASE}/keys",
        headers=admin_headers,
        json={"owner_user_id": admin_user.id, **payload},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == 422


# ---------- 列表与详情 ----------


@pytest.mark.asyncio
async def test_list_keys_with_status_and_owner_state(client, admin_headers, admin_user, db):
    admin_id = admin_user.id
    await _create_key(client, admin_headers, owner_user_id=admin_id, name="活跃密钥")
    await _create_key(
        client,
        admin_headers,
        owner_user_id=admin_id,
        name="过期密钥",
        expires_at="2020-01-01T00:00:00Z",
    )
    revoked = await _create_key(client, admin_headers, owner_user_id=admin_id, name="吊销密钥")
    await client.post(f"{BASE}/keys/{revoked['id']}/revoke", headers=admin_headers)

    disabled_owner = User(username="list_disabled_owner", password_hash="x", status=0)
    db.add(disabled_owner)
    await db.commit()
    await db.refresh(disabled_owner)
    disabled_owner_id = disabled_owner.id
    orphan = await _create_key(client, admin_headers, owner_user_id=admin_id, name="归属停用密钥")
    key_row = await _load_key(db, orphan["id"])
    key_row.owner_user_id = disabled_owner_id
    await db.commit()

    resp = await client.get(f"{BASE}/keys", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    items = {item["name"]: item for item in data["items"]}
    assert items["活跃密钥"]["effective_status"] == "enabled"
    assert items["过期密钥"]["effective_status"] == "expired"
    assert items["吊销密钥"]["effective_status"] == "revoked"
    assert items["归属停用密钥"]["owner_enabled"] is False
    assert "full_key" not in resp.text
    assert "key_hash" not in resp.text


@pytest.mark.asyncio
async def test_get_missing_key_returns_404(client, admin_headers):
    resp = await client.get(f"{BASE}/keys/999999", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 编辑 ----------


@pytest.mark.asyncio
async def test_update_key_fields_without_changing_key_value_or_owner(
    client, admin_headers, admin_user, db
):
    admin_id = admin_user.id
    data = await _create_key(client, admin_headers, owner_user_id=admin_id)
    before = await _load_key(db, data["id"])
    before_hash = before.key_hash
    before_prefix = before.key_prefix
    before_last4 = before.key_last4

    other = User(username="other_owner", password_hash="x")
    db.add(other)
    await db.commit()
    await db.refresh(other)
    other_id = other.id

    resp = await client.put(
        f"{BASE}/keys/{data['id']}",
        headers=admin_headers,
        json={
            "name": "改名密钥",
            "protocol_scope": ["anthropic"],
            "model_scope": ["claude-*"],
            "rpm_limit": 120,
            "status": 0,
            "owner_user_id": other_id,
            "key_hash": "tampered",
        },
    )
    assert resp.status_code == 200
    updated = resp.json()["data"]
    assert updated["name"] == "改名密钥"
    assert updated["protocol_scope"] == ["anthropic"]
    assert updated["model_scope"] == ["claude-*"]
    assert updated["rpm_limit"] == 120
    assert updated["status"] == 0
    assert updated["owner_user_id"] == admin_id

    after = await _load_key(db, data["id"])
    assert after.key_hash == before_hash
    assert after.key_prefix == before_prefix
    assert after.key_last4 == before_last4
    assert after.owner_user_id == admin_id


@pytest.mark.asyncio
async def test_update_missing_key_returns_404(client, admin_headers):
    resp = await client.put(f"{BASE}/keys/999999", headers=admin_headers, json={"name": "x"})
    assert resp.status_code == 404


# ---------- 吊销 ----------


@pytest.mark.asyncio
async def test_revoke_key_immediately_and_keeps_record(client, admin_headers, admin_user, db):
    data = await _create_key(client, admin_headers, owner_user_id=admin_user.id)
    full_key = data["full_key"]

    resp = await client.post(f"{BASE}/keys/{data['id']}/revoke", headers=admin_headers)
    assert resp.status_code == 200
    revoked = resp.json()["data"]
    assert revoked["revoked_at"] is not None
    assert revoked["status"] == 0
    assert revoked["effective_status"] == "revoked"

    detail = await client.get(f"{BASE}/keys/{data['id']}", headers=admin_headers)
    assert detail.status_code == 200

    with pytest.raises(VirtualKeyAuthError) as exc:
        await authenticate_virtual_key(
            db,
            authorization=f"Bearer {full_key}",
            x_api_key=None,
            protocol="openai",
            model_name="gpt-4o",
        )
    assert exc.value.error_code == "key_disabled"


@pytest.mark.asyncio
async def test_revoke_twice_returns_400(client, admin_headers, admin_user):
    data = await _create_key(client, admin_headers, owner_user_id=admin_user.id)
    await client.post(f"{BASE}/keys/{data['id']}/revoke", headers=admin_headers)
    resp = await client.post(f"{BASE}/keys/{data['id']}/revoke", headers=admin_headers)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_update_revoked_key_returns_400(client, admin_headers, admin_user):
    data = await _create_key(client, admin_headers, owner_user_id=admin_user.id)
    await client.post(f"{BASE}/keys/{data['id']}/revoke", headers=admin_headers)
    resp = await client.put(
        f"{BASE}/keys/{data['id']}", headers=admin_headers, json={"name": "改名"}
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_revoke_missing_key_returns_404(client, admin_headers):
    resp = await client.post(f"{BASE}/keys/999999/revoke", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "key_user", "password": "key12345"},
    )
    user_id = created.json()["data"]["id"]
    roles = (await client.get("/api/v1/roles", headers=admin_headers)).json()["data"]["items"]
    user_role = next(role for role in roles if role["code"] == "user")
    await client.put(
        f"/api/v1/users/{user_id}",
        headers=admin_headers,
        json={"role_ids": [user_role["id"]]},
    )
    login = await client.post(
        "/api/v1/auth/login", json={"username": "key_user", "password": "key12345"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_key_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/keys", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_key_api_requires_login(client):
    resp = await client.get(f"{BASE}/keys")
    assert resp.status_code == 401
