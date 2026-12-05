"""WP3 渠道与端点管理 API 测试：CRUD、校验、掩码、引用冲突与权限。"""

import json

import pytest

from app.core.config import settings
from app.core.gateway_crypto import decrypt_secret
from app.models.gateway import (
    GatewayChannel,
    GatewayChannelEndpoint,
    GatewayModel,
    GatewayModelBinding,
)

BASE = "/api/v1/gateway"


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


async def _create_channel(client, admin_headers, *, name: str = "测试渠道", **overrides):
    payload = {
        "name": name,
        "provider": "OpenAI",
        "credential": "sk-channel-1234",
        **overrides,
    }
    resp = await client.post(f"{BASE}/channels", headers=admin_headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _create_endpoint(client, admin_headers, channel_id: int, **overrides):
    payload = {
        "protocol": "openai",
        "base_url": "https://api.example.com/v1",
        "auth_type": "bearer",
        "capabilities": ["stream"],
        **overrides,
    }
    resp = await client.post(
        f"{BASE}/channels/{channel_id}/endpoints", headers=admin_headers, json=payload
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _load_channel(db, channel_id: int) -> GatewayChannel:
    db.expire_all()
    channel = await db.get(GatewayChannel, channel_id)
    assert channel is not None
    return channel


# ---------- 渠道创建 ----------


@pytest.mark.asyncio
async def test_create_channel_without_endpoints(client, admin_headers, db):
    data = await _create_channel(client, admin_headers)
    assert data["name"] == "测试渠道"
    assert data["provider"] == "OpenAI"
    assert data["credential_hint"] == "••••1234"
    assert data["default_weight"] == 100
    assert data["default_priority"] == 100
    assert data["status"] == 1
    assert "credential_ciphertext" not in data
    assert "credential" not in data

    channel = await _load_channel(db, data["id"])
    assert decrypt_secret(channel.credential_ciphertext) == "sk-channel-1234"


@pytest.mark.asyncio
async def test_create_duplicate_channel_name_rejected(client, admin_headers):
    await _create_channel(client, admin_headers, name="重复渠道")
    resp = await client.post(
        f"{BASE}/channels",
        headers=admin_headers,
        json={"name": "重复渠道", "provider": "Anthropic", "credential": "sk-other"},
    )
    assert resp.status_code == 400
    assert "已存在" in resp.json()["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "provider": "OpenAI", "credential": "sk-x"},
        {"name": "渠道", "provider": "OpenAI", "credential": "sk-x", "default_weight": 0},
        {"name": "渠道", "provider": "OpenAI", "credential": "sk-x", "default_priority": 0},
        {"name": "渠道", "provider": "OpenAI", "credential": "sk-x", "account_rpm_limit": -1},
        {"name": "渠道", "provider": "OpenAI", "credential": "sk-x", "timeout_seconds": 0},
        {"name": "渠道", "provider": "OpenAI", "credential": "sk-x", "status": 2},
    ],
)
async def test_create_channel_validation(client, admin_headers, payload):
    resp = await client.post(f"{BASE}/channels", headers=admin_headers, json=payload)
    assert resp.status_code == 422
    assert resp.json()["code"] == 422


# ---------- 渠道列表与详情 ----------


@pytest.mark.asyncio
async def test_list_channels_with_endpoint_count_and_protocols(client, admin_headers):
    first = await _create_channel(client, admin_headers, name="渠道A")
    await _create_channel(client, admin_headers, name="渠道B")
    await _create_endpoint(client, admin_headers, first["id"], protocol="openai")
    await _create_endpoint(client, admin_headers, first["id"], protocol="anthropic")

    resp = await client.get(f"{BASE}/channels", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] == 2
    items = {item["name"]: item for item in data["items"]}
    assert items["渠道A"]["endpoint_count"] == 2
    assert set(items["渠道A"]["protocols"]) == {"openai", "anthropic"}
    assert items["渠道B"]["endpoint_count"] == 0
    assert items["渠道B"]["protocols"] == []
    assert "endpoints" not in items["渠道A"]
    assert "credential_ciphertext" not in resp.text


@pytest.mark.asyncio
async def test_channel_detail_returns_endpoints(client, admin_headers):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(client, admin_headers, channel["id"])

    resp = await client.get(f"{BASE}/channels/{channel['id']}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["id"] == channel["id"]
    assert len(data["endpoints"]) == 1
    assert data["endpoints"][0]["id"] == endpoint["id"]
    assert "credential_ciphertext" not in resp.text


@pytest.mark.asyncio
async def test_get_missing_channel_returns_404(client, admin_headers):
    resp = await client.get(f"{BASE}/channels/999999", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 渠道编辑 ----------


@pytest.mark.asyncio
async def test_update_channel_keeps_credential_when_blank(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    before = (await _load_channel(db, channel["id"])).credential_ciphertext

    resp = await client.put(
        f"{BASE}/channels/{channel['id']}",
        headers=admin_headers,
        json={"name": "改名渠道", "credential": "", "region": "us-east-1"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["name"] == "改名渠道"
    assert data["credential_hint"] == "••••1234"

    after = await _load_channel(db, channel["id"])
    assert after.credential_ciphertext == before


@pytest.mark.asyncio
async def test_update_channel_replaces_credential(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    resp = await client.put(
        f"{BASE}/channels/{channel['id']}",
        headers=admin_headers,
        json={"credential": "sk-new-secret-9999"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["credential_hint"] == "••••9999"

    row = await _load_channel(db, channel["id"])
    assert decrypt_secret(row.credential_ciphertext) == "sk-new-secret-9999"


@pytest.mark.asyncio
async def test_update_missing_channel_returns_404(client, admin_headers):
    resp = await client.put(
        f"{BASE}/channels/999999", headers=admin_headers, json={"name": "不存在"}
    )
    assert resp.status_code == 404


# ---------- 渠道删除 ----------


@pytest.mark.asyncio
async def test_delete_zero_endpoint_channel(client, admin_headers):
    channel = await _create_channel(client, admin_headers)
    resp = await client.delete(f"{BASE}/channels/{channel['id']}", headers=admin_headers)
    assert resp.status_code == 200

    missing = await client.get(f"{BASE}/channels/{channel['id']}", headers=admin_headers)
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_delete_channel_with_endpoints_returns_409(client, admin_headers):
    channel = await _create_channel(client, admin_headers)
    await _create_endpoint(client, admin_headers, channel["id"])

    resp = await client.delete(f"{BASE}/channels/{channel['id']}", headers=admin_headers)
    assert resp.status_code == 409
    assert "端点" in resp.json()["message"]


# ---------- 端点创建 ----------


@pytest.mark.asyncio
async def test_create_endpoint_defaults_and_masking(client, admin_headers):
    channel = await _create_channel(client, admin_headers)
    data = await _create_endpoint(client, admin_headers, channel["id"])

    assert data["channel_id"] == channel["id"]
    assert data["protocol"] == "openai"
    assert data["health_status"] == "unknown"
    assert data["enabled"] is True
    assert data["has_credential"] is False
    assert data["credential_hint"] is None
    assert data["capabilities"] == ["stream"]
    assert "credential_ciphertext" not in data
    assert "extra_headers_ciphertext" not in data


@pytest.mark.asyncio
async def test_create_endpoint_with_extra_headers_masks_values(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    data = await _create_endpoint(
        client,
        admin_headers,
        channel["id"],
        extra_headers={"X-Trace": "gateway-prod", "Authorization": "secret-header"},
    )
    assert data["has_extra_headers"] is True
    assert data["extra_headers"] == {"X-Trace": "••••", "Authorization": "••••"}
    assert "gateway-prod" not in json.dumps(data)

    db.expire_all()
    endpoint = await db.get(GatewayChannelEndpoint, data["id"])
    headers = json.loads(decrypt_secret(endpoint.extra_headers_ciphertext))
    assert headers == {"X-Trace": "gateway-prod", "Authorization": "secret-header"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"protocol": "gemini", "base_url": "https://x.test", "auth_type": "bearer"},
        {"protocol": "openai", "base_url": "ftp://x.test", "auth_type": "bearer"},
        {"protocol": "openai", "base_url": "https://x.test", "auth_type": "basic"},
        {
            "protocol": "openai",
            "base_url": "https://x.test",
            "auth_type": "bearer",
            "capabilities": ["unknown"],
        },
        {
            "protocol": "openai",
            "base_url": "https://x.test",
            "auth_type": "bearer",
            "timeout_seconds": 0,
        },
    ],
)
async def test_create_endpoint_validation(client, admin_headers, payload):
    channel = await _create_channel(client, admin_headers)
    resp = await client.post(
        f"{BASE}/channels/{channel['id']}/endpoints", headers=admin_headers, json=payload
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_list_endpoints_missing_channel_returns_404(client, admin_headers):
    resp = await client.get(f"{BASE}/channels/999999/endpoints", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 端点编辑 ----------


@pytest.mark.asyncio
async def test_update_endpoint_toggles_enabled_and_keeps_credential(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(
        client, admin_headers, channel["id"], credential="ep-secret-1234"
    )
    db.expire_all()
    before = (await db.get(GatewayChannelEndpoint, endpoint["id"])).credential_ciphertext

    resp = await client.put(
        f"{BASE}/endpoints/{endpoint['id']}",
        headers=admin_headers,
        json={"enabled": False, "credential": ""},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["enabled"] is False
    assert data["credential_hint"] == "••••1234"

    db.expire_all()
    after = await db.get(GatewayChannelEndpoint, endpoint["id"])
    assert after.credential_ciphertext == before


@pytest.mark.asyncio
async def test_update_endpoint_replaces_credential(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(client, admin_headers, channel["id"])
    resp = await client.put(
        f"{BASE}/endpoints/{endpoint['id']}",
        headers=admin_headers,
        json={"credential": "ep-new-5678"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["credential_hint"] == "••••5678"

    db.expire_all()
    row = await db.get(GatewayChannelEndpoint, endpoint["id"])
    assert decrypt_secret(row.credential_ciphertext) == "ep-new-5678"


@pytest.mark.asyncio
async def test_update_endpoint_blank_headers_keep_existing_values(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(
        client, admin_headers, channel["id"], extra_headers={"X-Trace": "v1"}
    )

    resp = await client.put(
        f"{BASE}/endpoints/{endpoint['id']}",
        headers=admin_headers,
        json={"extra_headers": {"X-Trace": "", "X-New": "v2"}},
    )
    assert resp.status_code == 200

    db.expire_all()
    row = await db.get(GatewayChannelEndpoint, endpoint["id"])
    headers = json.loads(decrypt_secret(row.extra_headers_ciphertext))
    assert headers == {"X-Trace": "v1", "X-New": "v2"}


@pytest.mark.asyncio
async def test_update_endpoint_headers_none_keeps_and_empty_clears(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(
        client, admin_headers, channel["id"], extra_headers={"X-Trace": "v1"}
    )
    db.expire_all()
    before = (await db.get(GatewayChannelEndpoint, endpoint["id"])).extra_headers_ciphertext

    resp = await client.put(
        f"{BASE}/endpoints/{endpoint['id']}",
        headers=admin_headers,
        json={"timeout_seconds": 30},
    )
    assert resp.status_code == 200
    db.expire_all()
    kept = await db.get(GatewayChannelEndpoint, endpoint["id"])
    assert kept.extra_headers_ciphertext == before

    resp = await client.put(
        f"{BASE}/endpoints/{endpoint['id']}",
        headers=admin_headers,
        json={"extra_headers": {}},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["has_extra_headers"] is False
    db.expire_all()
    cleared = await db.get(GatewayChannelEndpoint, endpoint["id"])
    assert cleared.extra_headers_ciphertext is None


# ---------- 端点删除 ----------


@pytest.mark.asyncio
async def test_delete_endpoint_without_binding_succeeds(client, admin_headers):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(client, admin_headers, channel["id"])

    resp = await client.delete(f"{BASE}/endpoints/{endpoint['id']}", headers=admin_headers)
    assert resp.status_code == 200

    detail = await client.get(f"{BASE}/channels/{channel['id']}", headers=admin_headers)
    assert detail.json()["data"]["endpoints"] == []


@pytest.mark.asyncio
async def test_delete_endpoint_with_binding_returns_409_even_if_disabled(client, admin_headers, db):
    channel = await _create_channel(client, admin_headers)
    endpoint = await _create_endpoint(client, admin_headers, channel["id"], enabled=False)

    model = GatewayModel(
        name="bound-model",
        context_window=128000,
        modality=["text"],
        capabilities=["stream"],
    )
    db.add(model)
    await db.flush()
    binding = GatewayModelBinding(
        model_id=model.id,
        endpoint_id=endpoint["id"],
        upstream_model_id="upstream",
        input_price=1,
        output_price=2,
        status=0,
    )
    db.add(binding)
    await db.commit()

    resp = await client.delete(f"{BASE}/endpoints/{endpoint['id']}", headers=admin_headers)
    assert resp.status_code == 409
    assert "bound-model" in resp.json()["message"]


@pytest.mark.asyncio
async def test_delete_missing_endpoint_returns_404(client, admin_headers):
    resp = await client.delete(f"{BASE}/endpoints/999999", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "channel_user", "password": "channel123"},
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
        "/api/v1/auth/login", json={"username": "channel_user", "password": "channel123"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_channel_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/channels", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_channel_api_requires_login(client):
    resp = await client.get(f"{BASE}/channels")
    assert resp.status_code == 401
