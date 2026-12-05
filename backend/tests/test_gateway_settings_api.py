"""WP6 网关设置 API 测试：分组默认值、批量更新、只读项、校验与缓存。"""

import pytest
from sqlalchemy import select

from app.models.gateway import GatewaySetting
from app.services.gateway import settings as settings_service

BASE = "/api/v1/gateway"


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """设置的进程内缓存跨测试共享，每个用例前后清空。"""
    settings_service.invalidate_cache()
    yield
    settings_service.invalidate_cache()


def _items(groups: list[dict]) -> dict[str, dict]:
    return {item["key"]: item for group in groups for item in group["items"]}


@pytest.mark.asyncio
async def test_get_settings_defaults(client, admin_headers):
    resp = await client.get(f"{BASE}/settings", headers=admin_headers)
    assert resp.status_code == 200
    groups = resp.json()["data"]["groups"]
    names = [group["name"] for group in groups]
    assert names == ["entry", "passthrough", "timeout", "rate_limit", "security", "log", "cache"]

    items = _items(groups)
    assert items["openai_entry_path"]["value"] == "/v1/chat/completions"
    assert items["openai_entry_path"]["readonly"] is True
    assert items["connect_timeout"]["value"] == 10
    assert items["connect_timeout"]["readonly"] is False
    assert items["first_token_timeout"]["value"] == 30
    assert items["total_timeout"]["value"] == 60
    assert items["retry_count"]["value"] == 2
    assert items["backoff_ms"]["value"] == 500
    assert items["retry_status_codes"]["value"] == [429, 500, 502, 503, 504, 529]
    assert items["default_rpm"]["value"] == 60
    assert items["log_sample_rate"]["value"] == 100
    assert items["log_sample_rate"]["readonly"] is True
    assert items["log_queue_limit"]["value"] == 10000
    assert items["record_request_body"]["readonly"] is True


@pytest.mark.asyncio
async def test_update_settings_and_read_back(client, admin_headers):
    update = {
        "values": {
            "connect_timeout": 15,
            "first_token_timeout": 45,
            "total_timeout": 90,
            "retry_count": 3,
            "backoff_ms": 800,
            "retry_status_codes": [429, 500, 529],
            "default_rpm": 120,
            "log_queue_limit": 20000,
        }
    }
    resp = await client.put(f"{BASE}/settings", headers=admin_headers, json=update)
    assert resp.status_code == 200
    items = _items(resp.json()["data"]["groups"])
    assert items["connect_timeout"]["value"] == 15
    assert items["retry_status_codes"]["value"] == [429, 500, 529]

    read_back = await client.get(f"{BASE}/settings", headers=admin_headers)
    items = _items(read_back.json()["data"]["groups"])
    assert items["connect_timeout"]["value"] == 15
    assert items["total_timeout"]["value"] == 90
    assert items["default_rpm"]["value"] == 120


@pytest.mark.asyncio
async def test_update_ignores_sample_rate_and_readonly_items(client, admin_headers):
    resp = await client.put(
        f"{BASE}/settings",
        headers=admin_headers,
        json={
            "values": {
                "log_sample_rate": 50,
                "openai_entry_path": "/changed",
                "same_protocol_passthrough": False,
                "connect_timeout": 20,
            }
        },
    )
    assert resp.status_code == 200
    items = _items(resp.json()["data"]["groups"])
    assert items["log_sample_rate"]["value"] == 100
    assert items["openai_entry_path"]["value"] == "/v1/chat/completions"
    assert items["same_protocol_passthrough"]["value"] is True
    assert items["connect_timeout"]["value"] == 20


@pytest.mark.asyncio
async def test_update_rejects_unknown_and_invalid_values(client, admin_headers):
    unknown = await client.put(
        f"{BASE}/settings", headers=admin_headers, json={"values": {"unknown_key": 1}}
    )
    assert unknown.status_code == 400

    cases = [
        {"connect_timeout": 0},
        {"retry_count": -1},
        {"retry_status_codes": ["bad"]},
        {"log_queue_limit": 0},
        {"default_rpm": -1},
    ]
    for values in cases:
        resp = await client.put(f"{BASE}/settings", headers=admin_headers, json={"values": values})
        assert resp.status_code == 400, values


@pytest.mark.asyncio
async def test_settings_read_cache_and_invalidation(client, admin_headers, db):
    first = await client.get(f"{BASE}/settings", headers=admin_headers)
    assert _items(first.json()["data"]["groups"])["connect_timeout"]["value"] == 10

    row = await db.get(GatewaySetting, "connect_timeout")
    if row is None:
        db.add(
            GatewaySetting(
                key="connect_timeout",
                value="99",
                value_type="int",
                group_name="timeout",
                description="测试直写数据库",
            )
        )
    else:
        row.value = "99"
    await db.commit()

    cached = await client.get(f"{BASE}/settings", headers=admin_headers)
    assert _items(cached.json()["data"]["groups"])["connect_timeout"]["value"] == 10

    settings_service.invalidate_cache()
    refreshed = await client.get(f"{BASE}/settings", headers=admin_headers)
    assert _items(refreshed.json()["data"]["groups"])["connect_timeout"]["value"] == 99


@pytest.mark.asyncio
async def test_settings_update_persists_rows(client, admin_headers, db):
    await client.put(
        f"{BASE}/settings",
        headers=admin_headers,
        json={"values": {"connect_timeout": 25, "retry_status_codes": [429]}},
    )
    rows = (await db.execute(select(GatewaySetting))).scalars().all()
    by_key = {row.key: row for row in rows}
    assert by_key["connect_timeout"].value == "25"
    assert by_key["connect_timeout"].value_type == "int"
    assert by_key["retry_status_codes"].value == "[429]"
    assert by_key["retry_status_codes"].value_type == "json"


def test_settings_cache_ttl_is_30_seconds():
    assert settings_service.CACHE_TTL == 30.0


# ---------- 权限 ----------


async def _regular_headers(client, admin_headers) -> dict:
    created = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "settings_user", "password": "settings123"},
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
        "/api/v1/auth/login", json={"username": "settings_user", "password": "settings123"}
    )
    token = login.json()["data"]["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_settings_api_requires_permission(client, admin_headers):
    headers = await _regular_headers(client, admin_headers)
    resp = await client.get(f"{BASE}/settings", headers=headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_settings_api_requires_login(client):
    resp = await client.get(f"{BASE}/settings")
    assert resp.status_code == 401
