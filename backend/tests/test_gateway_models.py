"""WP1 数据模型测试：八张网关表、字段、约束、索引、时间戳与 Alembic 迁移。"""

import os
import sqlite3
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import JSON, UniqueConstraint
from sqlalchemy.dialects import postgresql, sqlite

from app import models as models_pkg

BACKEND_DIR = Path(__file__).resolve().parent.parent

GATEWAY_TABLES = {
    "GatewayChannel": "gateway_channels",
    "GatewayChannelEndpoint": "gateway_channel_endpoints",
    "GatewayModel": "gateway_models",
    "GatewayModelBinding": "gateway_model_bindings",
    "GatewayVirtualKey": "gateway_virtual_keys",
    "GatewayRequestLog": "gateway_request_logs",
    "GatewayUsageDaily": "gateway_usage_daily",
    "GatewaySetting": "gateway_settings",
}


@pytest.fixture(scope="module")
def gateway_models():
    import app.models.gateway as module

    return module


def _index_column_sets(table) -> set[tuple[str | None, ...]]:
    return {tuple(getattr(col, "name", None) for col in index.columns) for index in table.indexes}


def _unique_signatures(table) -> set[tuple[str, ...]]:
    signatures = set()
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            signatures.add(tuple(col.name for col in constraint.columns))
    for index in table.indexes:
        if index.unique:
            signatures.add(tuple(getattr(col, "name", "") for col in index.columns))
    return signatures


def _foreign_key(table, column: str) -> tuple[str, str | None]:
    fk = next(iter(table.c[column].foreign_keys))
    return fk.target_fullname, fk.ondelete


# ---------- 导出与表名 ----------


def test_eight_gateway_models_are_exported():
    """八张网关表必须加入 models/__init__.py 的导入和 __all__。"""
    for class_name in GATEWAY_TABLES:
        assert hasattr(models_pkg, class_name), f"{class_name} 未从 app.models 导出"
        assert class_name in models_pkg.__all__, f"{class_name} 不在 app.models.__all__"


def test_gateway_table_names(gateway_models):
    for class_name, table_name in GATEWAY_TABLES.items():
        model = getattr(gateway_models, class_name)
        assert model.__tablename__ == table_name


# ---------- 主键与时间戳差异 ----------


def test_gateway_settings_uses_string_key_primary_key(gateway_models):
    table = gateway_models.GatewaySetting.__table__
    assert [col.name for col in table.primary_key.columns] == ["key"]
    assert table.c.key.type.length == 100


def test_timestamp_columns_follow_requirement(gateway_models):
    """请求日志只有 created_at；按天用量和设置只有 updated_at；其余两者都有。"""
    for class_name, table_name in GATEWAY_TABLES.items():
        table = getattr(gateway_models, class_name).__table__
        columns = set(table.c.keys())
        if table_name == "gateway_request_logs":
            assert "created_at" in columns and "updated_at" not in columns
        elif table_name in {"gateway_usage_daily", "gateway_settings"}:
            assert "updated_at" in columns and "created_at" not in columns
        else:
            assert {"created_at", "updated_at"} <= columns


# ---------- 外键与删除规则 ----------


def test_foreign_keys_and_delete_rules(gateway_models):
    endpoints = gateway_models.GatewayChannelEndpoint.__table__
    bindings = gateway_models.GatewayModelBinding.__table__
    keys = gateway_models.GatewayVirtualKey.__table__
    logs = gateway_models.GatewayRequestLog.__table__

    assert _foreign_key(endpoints, "channel_id") == ("gateway_channels.id", "RESTRICT")
    assert _foreign_key(bindings, "model_id") == ("gateway_models.id", "CASCADE")
    assert _foreign_key(bindings, "endpoint_id") == ("gateway_channel_endpoints.id", "RESTRICT")
    assert _foreign_key(keys, "owner_user_id") == ("users.id", "RESTRICT")
    assert _foreign_key(logs, "user_id") == ("users.id", None)
    assert _foreign_key(logs, "virtual_key_id") == ("gateway_virtual_keys.id", None)

    # 请求日志保留历史标识：渠道和端点只存 ID，不建外键，避免配置删除后日志丢失
    assert not logs.c.channel_id.foreign_keys
    assert not logs.c.endpoint_id.foreign_keys


# ---------- 唯一约束 ----------


def test_unique_constraints(gateway_models):
    channels = gateway_models.GatewayChannel.__table__
    models = gateway_models.GatewayModel.__table__
    bindings = gateway_models.GatewayModelBinding.__table__
    keys = gateway_models.GatewayVirtualKey.__table__
    logs = gateway_models.GatewayRequestLog.__table__

    assert ("name",) in _unique_signatures(channels)
    assert ("model_id", "endpoint_id") in _unique_signatures(bindings)
    assert ("key_hash",) in _unique_signatures(keys)
    assert ("request_id",) in _unique_signatures(logs)

    lower_name_indexes = [
        index
        for index in models.indexes
        if index.unique and "lower(name)" in str(index.expressions[0]).lower()
    ]
    assert lower_name_indexes, "gateway_models.name 需要 lower(name) 唯一索引"


# ---------- 索引 ----------


def test_indexes(gateway_models):
    channels = _index_column_sets(gateway_models.GatewayChannel.__table__)
    endpoints = _index_column_sets(gateway_models.GatewayChannelEndpoint.__table__)
    bindings = _index_column_sets(gateway_models.GatewayModelBinding.__table__)
    keys = _index_column_sets(gateway_models.GatewayVirtualKey.__table__)
    logs = _index_column_sets(gateway_models.GatewayRequestLog.__table__)
    usage = _index_column_sets(gateway_models.GatewayUsageDaily.__table__)

    assert {("provider",), ("status",), ("name",)} <= channels
    assert {("channel_id", "protocol", "enabled"), ("health_status",)} <= endpoints
    assert {("model_id", "status"), ("endpoint_id",)} <= bindings
    assert {("owner_user_id",), ("status",), ("key_hash",), ("key_prefix",)} <= keys
    assert {
        ("created_at",),
        ("user_id",),
        ("virtual_key_id",),
        ("protocol",),
        ("model_name",),
        ("status_code",),
        ("error_code",),
        ("request_id",),
    } <= logs
    assert {
        ("stat_date",),
        ("user_id",),
        ("virtual_key_id",),
        ("model_id",),
        ("channel_id",),
        ("endpoint_id",),
    } <= usage


# ---------- 字段类型、长度与 JSON ----------


def test_column_types_and_lengths(gateway_models):
    channels = gateway_models.GatewayChannel.__table__
    endpoints = gateway_models.GatewayChannelEndpoint.__table__
    models = gateway_models.GatewayModel.__table__
    bindings = gateway_models.GatewayModelBinding.__table__
    keys = gateway_models.GatewayVirtualKey.__table__
    logs = gateway_models.GatewayRequestLog.__table__
    usage = gateway_models.GatewayUsageDaily.__table__

    assert channels.c.name.type.length == 100
    assert channels.c.provider.type.length == 50
    assert channels.c.credential_ciphertext.type.__class__.__name__ == "Text"
    assert endpoints.c.protocol.type.length == 20
    assert endpoints.c.health_status.type.length == 20
    assert models.c.context_window.type.__class__.__name__ == "Integer"
    assert bindings.c.input_price.type.precision == 12
    assert bindings.c.input_price.type.scale == 6
    assert keys.c.key_hash.type.length == 64
    assert keys.c.key_last4.type.length == 4
    assert keys.c.monthly_quota_usd.type.precision == 12
    assert keys.c.monthly_quota_usd.type.scale == 2
    assert keys.c.multiplier.type.precision == 6
    assert keys.c.multiplier.type.scale == 4
    assert logs.c.error_message.type.length == 500
    assert logs.c.cost_usd.type.precision == 12
    assert logs.c.cost_usd.type.scale == 6
    assert usage.c.cost_usd.type.precision == 14
    assert usage.c.cost_usd.type.scale == 6
    assert usage.c.stat_date.type.__class__.__name__ == "Date"


def test_json_columns_use_jsonb_on_postgresql(gateway_models):
    json_columns = [
        (gateway_models.GatewayChannelEndpoint.__table__, "capabilities"),
        (gateway_models.GatewayModel.__table__, "modality"),
        (gateway_models.GatewayModel.__table__, "capabilities"),
        (gateway_models.GatewayVirtualKey.__table__, "protocol_scope"),
        (gateway_models.GatewayVirtualKey.__table__, "model_scope"),
        (gateway_models.GatewayRequestLog.__table__, "route_decision"),
    ]
    for table, column in json_columns:
        column_type = table.c[column].type
        assert isinstance(column_type.dialect_impl(sqlite.dialect()), JSON)
        assert isinstance(column_type.dialect_impl(postgresql.dialect()), postgresql.JSONB)


def test_p1_columns_exist_and_are_nullable(gateway_models):
    endpoints = gateway_models.GatewayChannelEndpoint.__table__
    keys = gateway_models.GatewayVirtualKey.__table__

    assert endpoints.c.path_template.nullable is True
    for column in (
        "channel_scope",
        "ip_allowlist",
        "tpm_limit",
        "concurrency_limit",
        "monthly_quota_usd",
        "multiplier",
    ):
        assert keys.c[column].nullable is True


# ---------- ORM 默认值与 JSON 往返 ----------


@pytest.mark.asyncio
async def test_json_defaults_roundtrip(db, gateway_models, admin_user):
    channel = gateway_models.GatewayChannel(
        name="测试渠道", provider="openai", credential_ciphertext="ciphertext"
    )
    db.add(channel)
    await db.flush()

    endpoint = gateway_models.GatewayChannelEndpoint(
        channel_id=channel.id,
        protocol="openai",
        base_url="https://api.example.com/v1",
        auth_type="bearer",
        capabilities=["stream", "tools"],
    )
    model = gateway_models.GatewayModel(
        name="test-model",
        context_window=128000,
        modality=["text", "image"],
        capabilities=["stream"],
    )
    db.add_all([endpoint, model])
    await db.flush()

    binding = gateway_models.GatewayModelBinding(
        model_id=model.id,
        endpoint_id=endpoint.id,
        upstream_model_id="upstream-test-model",
        input_price=Decimal("1.500000"),
        output_price=Decimal("2.500000"),
    )
    key = gateway_models.GatewayVirtualKey(
        owner_user_id=admin_user.id,
        name="测试密钥",
        key_prefix="lgw_sk_test",
        key_hash="a" * 64,
        key_last4="abcd",
        protocol_scope=["openai"],
    )
    db.add_all([binding, key])
    await db.commit()
    await db.refresh(channel)
    await db.refresh(endpoint)
    await db.refresh(binding)
    await db.refresh(key)

    assert channel.status == 1
    assert channel.default_weight == 100
    assert channel.default_priority == 100
    assert endpoint.health_status == "unknown"
    assert endpoint.enabled is True
    assert endpoint.capabilities == ["stream", "tools"]
    assert binding.weight == 100
    assert binding.priority == 100
    assert binding.status == 1
    assert key.model_scope == ["*"]
    assert key.status == 1


# ---------- Alembic 迁移 ----------


def test_alembic_upgrade_head_creates_gateway_tables(tmp_path):
    """在空 SQLite 库上执行 alembic upgrade head，八张网关表全部建立。"""
    db_path = tmp_path / "gateway_migration.db"
    env = os.environ.copy()
    env["APP_ENV"] = "test"
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    with sqlite3.connect(db_path) as conn:
        created = {
            row[0] for row in conn.execute("select name from sqlite_master where type='table'")
        }
    assert set(GATEWAY_TABLES.values()) <= created


def test_alembic_downgrade_removes_gateway_tables(tmp_path):
    """downgrade -1 按逆序删除八张网关表，不影响原有表。"""
    db_path = tmp_path / "gateway_migration_down.db"
    env = os.environ.copy()
    env["APP_ENV"] = "test"
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"

    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert upgrade.returncode == 0, upgrade.stderr

    downgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "downgrade", "-1"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert downgrade.returncode == 0, downgrade.stderr

    with sqlite3.connect(db_path) as conn:
        created = {
            row[0] for row in conn.execute("select name from sqlite_master where type='table'")
        }
    assert not (set(GATEWAY_TABLES.values()) & created)
    assert "users" in created
