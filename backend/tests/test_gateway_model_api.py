"""WP4 模型与绑定管理 API 测试：CRUD、大小写唯一、协议/价格区间、绑定规则与权限。"""

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.gateway import GatewayModelBinding

BASE = "/api/v1/gateway"


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


async def _create_channel_and_endpoint(
    client, admin_headers, *, name: str = "测试渠道", enabled: bool = True, **endpoint_overrides
):
    channel_resp = await client.post(
        f"{BASE}/channels",
        headers=admin_headers,
        json={"name": name, "provider": "OpenAI", "credential": "sk-channel-1234"},
    )
    assert channel_resp.status_code == 201, channel_resp.text
    channel = channel_resp.json()["data"]

    endpoint_payload = {
        "protocol": "openai",
        "base_url": "https://api.example.com/v1",
        "auth_type": "bearer",
        "capabilities": ["stream", "tools"],
        "enabled": enabled,
        **endpoint_overrides,
    }
    endpoint_resp = await client.post(
        f"{BASE}/channels/{channel['id']}/endpoints",
        headers=admin_headers,
        json=endpoint_payload,
    )
    assert endpoint_resp.status_code == 201, endpoint_resp.text
    return channel, endpoint_resp.json()["data"]


async def _create_model(client, admin_headers, *, name: str = "gpt-4o", **overrides):
    payload = {
        "name": name,
        "display_name": name.upper(),
        "context_window": 128000,
        "modality": ["text", "image"],
        "capabilities": ["stream", "tools"],
        "default_input_price": "2.500000",
        "default_output_price": "10.000000",
        "description": "测试模型",
        "status": 1,
        **overrides,
    }
    resp = await client.post(f"{BASE}/models", headers=admin_headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _create_binding(client, admin_headers, model_id: int, endpoint_id: int, **overrides):
    payload = {
        "endpoint_id": endpoint_id,
        "upstream_model_id": "upstream-gpt-4o",
        "input_price": "2.500000",
        "output_price": "10.000000",
        "cache_read_price": "1.250000",
        "weight": 100,
        "priority": 100,
        "status": 1,
        **overrides,
    }
    resp = await client.post(
        f"{BASE}/models/{model_id}/bindings", headers=admin_headers, json=payload
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


# ---------- 模型创建 ----------


@pytest.mark.asyncio
async def test_create_model_success(client, admin_headers):
    data = await _create_model(client, admin_headers)
    assert data["name"] == "gpt-4o"
    assert data["display_name"] == "GPT-4O"
    assert data["context_window"] == 128000
    assert data["modality"] == ["text", "image"]
    assert data["capabilities"] == ["stream", "tools"]
    assert float(data["default_input_price"]) == 2.5
    assert data["status"] == 1


@pytest.mark.asyncio
async def test_model_name_is_case_insensitive_unique(client, admin_headers):
    await _create_model(client, admin_headers, name="GPT-4o")
    resp = await client.post(
        f"{BASE}/models",
        headers=admin_headers,
        json={
            "name": "gpt-4o",
            "context_window": 1000,
            "modality": ["text"],
            "capabilities": [],
        },
    )
    assert resp.status_code == 400
    assert "已存在" in resp.json()["message"]


@pytest.mark.asyncio
async def test_update_model_can_change_name_case_for_self(client, admin_headers):
    model = await _create_model(client, admin_headers, name="GPT-4o")
    resp = await client.put(
        f"{BASE}/models/{model['id']}", headers=admin_headers, json={"name": "gpt-4o"}
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["name"] == "gpt-4o"


@pytest.mark.asyncio
async def test_update_model_cannot_take_another_models_name(client, admin_headers):
    await _create_model(client, admin_headers, name="first-model")
    second = await _create_model(client, admin_headers, name="second-model")
    resp = await client.put(
        f"{BASE}/models/{second['id']}", headers=admin_headers, json={"name": "FIRST-MODEL"}
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "context_window": 1000, "modality": ["text"], "capabilities": []},
        {"name": "m", "context_window": 0, "modality": ["text"], "capabilities": []},
        {
            "name": "m",
            "context_window": 1000,
            "modality": ["video"],
            "capabilities": [],
        },
        {
            "name": "m",
            "context_window": 1000,
            "modality": ["text"],
            "capabilities": ["unknown"],
        },
        {
            "name": "m",
            "context_window": 1000,
            "modality": ["text"],
            "capabilities": [],
            "default_input_price": "-1",
        },
        {
            "name": "m",
            "context_window": 1000,
            "modality": ["text"],
            "capabilities": [],
            "status": 2,
        },
    ],
)
async def test_create_model_validation(client, admin_headers, payload):
    resp = await client.post(f"{BASE}/models", headers=admin_headers, json=payload)
    assert resp.status_code == 422
    assert resp.json()["code"] == 422


# ---------- 模型列表与详情 ----------


@pytest.mark.asyncio
async def test_model_list_derives_protocols_and_price_range_from_enabled_bindings(
    client, admin_headers
):
    channel, enabled_endpoint = await _create_channel_and_endpoint(
        client, admin_headers, name="渠道A", protocol="openai"
    )
    _, disabled_endpoint = await _create_channel_and_endpoint(
        client, admin_headers, name="渠道B", protocol="anthropic"
    )

    model = await _create_model(client, admin_headers, name="gpt-4o")
    await _create_binding(
        client,
        admin_headers,
        model["id"],
        enabled_endpoint["id"],
        input_price="2.5",
        output_price="10",
        status=1,
    )
    await _create_binding(
        client,
        admin_headers,
        model["id"],
        disabled_endpoint["id"],
        input_price="99",
        output_price="199",
        status=0,
    )

    no_binding_model = await _create_model(
        client,
        admin_headers,
        name="no-binding-model",
        default_input_price="1",
        default_output_price="2",
    )

    resp = await client.get(f"{BASE}/models", headers=admin_headers)
    assert resp.status_code == 200
    items = {item["name"]: item for item in resp.json()["data"]["items"]}

    item = items["gpt-4o"]
    assert item["protocols"] == ["openai"]
    assert float(item["price_range"]["input_min"]) == 2.5
    assert float(item["price_range"]["input_max"]) == 2.5
    assert float(item["price_range"]["output_min"]) == 10
    assert float(item["price_range"]["output_max"]) == 10
    assert len(item["bindings"]) == 2
    assert all("endpoint_label" in binding for binding in item["bindings"])

    empty = items[no_binding_model["name"]]
    assert empty["protocols"] == []
    assert empty["price_range"] is None
    assert empty["bindings"] == []
    assert float(empty["default_input_price"]) == 1


@pytest.mark.asyncio
async def test_model_detail_returns_bindings(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="渠道详情")
    model = await _create_model(client, admin_headers)
    binding = await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    resp = await client.get(f"{BASE}/models/{model['id']}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["id"] == model["id"]
    assert len(data["bindings"]) == 1
    assert data["bindings"][0]["id"] == binding["id"]
    assert data["bindings"][0]["endpoint_label"].startswith("渠道详情 · ")


@pytest.mark.asyncio
async def test_get_missing_model_returns_404(client, admin_headers):
    resp = await client.get(f"{BASE}/models/999999", headers=admin_headers)
    assert resp.status_code == 404


# ---------- 模型编辑与删除 ----------


@pytest.mark.asyncio
async def test_update_model_fields(client, admin_headers):
    model = await _create_model(client, admin_headers)
    resp = await client.put(
        f"{BASE}/models/{model['id']}",
        headers=admin_headers,
        json={"display_name": "新名称", "context_window": 200000, "status": 0},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["display_name"] == "新名称"
    assert data["context_window"] == 200000
    assert data["status"] == 0


@pytest.mark.asyncio
async def test_delete_model_cascades_bindings(client, admin_headers, db):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="级联渠道")
    model = await _create_model(client, admin_headers)
    await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    resp = await client.delete(f"{BASE}/models/{model['id']}", headers=admin_headers)
    assert resp.status_code == 200

    count = (
        await db.execute(
            select(func.count())
            .select_from(GatewayModelBinding)
            .where(GatewayModelBinding.model_id == model["id"])
        )
    ).scalar_one()
    assert count == 0


# ---------- 绑定创建 ----------


@pytest.mark.asyncio
async def test_create_binding_success(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="绑定渠道")
    model = await _create_model(client, admin_headers)
    data = await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    assert data["model_id"] == model["id"]
    assert data["endpoint_id"] == endpoint["id"]
    assert data["upstream_model_id"] == "upstream-gpt-4o"
    assert data["weight"] == 100
    assert data["priority"] == 100
    assert data["status"] == 1
    assert data["protocol"] == "openai"
    assert data["endpoint_label"] == f"绑定渠道 · {endpoint['id']}"


@pytest.mark.asyncio
async def test_create_binding_rejects_disabled_endpoint(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(
        client, admin_headers, name="停用端点渠道", enabled=False
    )
    model = await _create_model(client, admin_headers)
    resp = await client.post(
        f"{BASE}/models/{model['id']}/bindings",
        headers=admin_headers,
        json={
            "endpoint_id": endpoint["id"],
            "upstream_model_id": "upstream",
            "input_price": 1,
            "output_price": 2,
        },
    )
    assert resp.status_code == 400
    assert "启用" in resp.json()["message"]


@pytest.mark.asyncio
async def test_create_binding_rejects_duplicate_model_endpoint(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="重复绑定渠道")
    model = await _create_model(client, admin_headers)
    await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    resp = await client.post(
        f"{BASE}/models/{model['id']}/bindings",
        headers=admin_headers,
        json={
            "endpoint_id": endpoint["id"],
            "upstream_model_id": "another",
            "input_price": 1,
            "output_price": 2,
        },
    )
    assert resp.status_code == 400
    assert "绑定" in resp.json()["message"]


@pytest.mark.asyncio
async def test_create_binding_missing_endpoint_returns_404(client, admin_headers):
    model = await _create_model(client, admin_headers)
    resp = await client.post(
        f"{BASE}/models/{model['id']}/bindings",
        headers=admin_headers,
        json={
            "endpoint_id": 999999,
            "upstream_model_id": "upstream",
            "input_price": 1,
            "output_price": 2,
        },
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"upstream_model_id": "u", "input_price": -1, "output_price": 2},
        {"upstream_model_id": "u", "input_price": 1, "output_price": -2},
        {"upstream_model_id": "u", "input_price": 1, "output_price": 2, "weight": 0},
        {"upstream_model_id": "u", "input_price": 1, "output_price": 2, "priority": 0},
        {"upstream_model_id": "u", "input_price": 1},
        {"upstream_model_id": "   ", "input_price": 1, "output_price": 2},
    ],
)
async def test_create_binding_validation(client, admin_headers, payload):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="校验渠道")
    model = await _create_model(client, admin_headers)
    body = {"endpoint_id": endpoint["id"], **payload}
    resp = await client.post(
        f"{BASE}/models/{model['id']}/bindings", headers=admin_headers, json=body
    )
    assert resp.status_code == 422


# ---------- 绑定编辑与删除 ----------


@pytest.mark.asyncio
async def test_update_binding_keeps_current_disabled_endpoint(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="保留端点渠道")
    model = await _create_model(client, admin_headers)
    binding = await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    await client.put(
        f"{BASE}/endpoints/{endpoint['id']}", headers=admin_headers, json={"enabled": False}
    )

    resp = await client.put(
        f"{BASE}/bindings/{binding['id']}",
        headers=admin_headers,
        json={"input_price": "3.000000", "priority": 50},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert float(data["input_price"]) == 3
    assert data["priority"] == 50
    assert data["endpoint_id"] == endpoint["id"]


@pytest.mark.asyncio
async def test_update_binding_cannot_select_new_disabled_endpoint(client, admin_headers):
    _, first = await _create_channel_and_endpoint(client, admin_headers, name="端点渠道A")
    _, second = await _create_channel_and_endpoint(
        client, admin_headers, name="端点渠道B", enabled=False
    )
    model = await _create_model(client, admin_headers)
    binding = await _create_binding(client, admin_headers, model["id"], first["id"])

    resp = await client.put(
        f"{BASE}/bindings/{binding['id']}",
        headers=admin_headers,
        json={"endpoint_id": second["id"]},
    )
    assert resp.status_code == 400
    assert "启用" in resp.json()["message"]


@pytest.mark.asyncio
async def test_update_binding_rejects_duplicate_endpoint(client, admin_headers):
    _, first = await _create_channel_and_endpoint(client, admin_headers, name="唯一端点A")
    _, second = await _create_channel_and_endpoint(client, admin_headers, name="唯一端点B")
    model = await _create_model(client, admin_headers)
    first_binding = await _create_binding(client, admin_headers, model["id"], first["id"])
    await _create_binding(client, admin_headers, model["id"], second["id"])

    resp = await client.put(
        f"{BASE}/bindings/{first_binding['id']}",
        headers=admin_headers,
        json={"endpoint_id": second["id"]},
    )
    assert resp.status_code == 400
    assert "绑定" in resp.json()["message"]


@pytest.mark.asyncio
async def test_update_binding_fields(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="更新绑定渠道")
    model = await _create_model(client, admin_headers)
    binding = await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    resp = await client.put(
        f"{BASE}/bindings/{binding['id']}",
        headers=admin_headers,
        json={
            "upstream_model_id": "new-upstream",
            "output_price": "20",
            "status": 0,
        },
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["upstream_model_id"] == "new-upstream"
    assert float(data["output_price"]) == 20
    assert data["status"] == 0


@pytest.mark.asyncio
async def test_list_and_delete_bindings(client, admin_headers):
    _, endpoint = await _create_channel_and_endpoint(client, admin_headers, name="列表绑定渠道")
    model = await _create_model(client, admin_headers)
    binding = await _create_binding(client, admin_headers, model["id"], endpoint["id"])

    listed = await client.get(f"{BASE}/models/{model['id']}/bindings", headers=admin_headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]] == [binding["id"]]

    deleted = await client.delete(f"{BASE}/bindings/{binding['id']}", headers=admin_headers)
    assert deleted.status_code == 200
    after = await client.get(f"{BASE}/models/{model['id']}/bindings", headers=admin_headers)
    assert after.json()["data"] == []


@pytest.mark.asyncio
async def test_binding_operations_missing_resource(client, admin_headers):
    assert (
        await client.get(f"{BASE}/models/999999/bindings", headers=admin_headers)
    ).status_code == 404
    assert (
        await client.put(f"{BASE}/bindings/999999", headers=admin_headers, json={})
    ).status_code == 404
    assert (
        await client.delete(f"{BASE}/bindings/999999", headers=admin_headers)
    ).status_code == 404


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "model_user", "password": "model123"},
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
        "/api/v1/auth/login", json={"username": "model_user", "password": "model123"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_model_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/models", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_model_api_requires_login(client):
    resp = await client.get(f"{BASE}/models")
    assert resp.status_code == 401
