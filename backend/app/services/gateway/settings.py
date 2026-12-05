"""网关设置服务。

设置保存在独立的 gateway_settings 表，不写入现有系统参数。
读取走 30 秒进程内缓存，写操作后立即失效；P0 采样率固定 100% 且只读。
"""

import json
import time
from dataclasses import dataclass
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import AppError
from app.models.gateway import GatewaySetting

CACHE_TTL = 30.0
_CACHE: list[dict] | None = None
_CACHE_EXPIRES_AT = 0.0


@dataclass(frozen=True)
class SettingDef:
    key: str
    group: str
    value_type: str
    default: Any
    description: str
    readonly: bool = False
    min_value: int | None = None


GROUP_TITLES = [
    ("entry", "入口协议"),
    ("passthrough", "透传策略"),
    ("timeout", "超时与重试"),
    ("rate_limit", "限流"),
    ("security", "安全"),
    ("log", "日志"),
    ("cache", "缓存（P1）"),
]

SETTING_DEFS: list[SettingDef] = [
    SettingDef(
        "openai_entry_path",
        "entry",
        "string",
        "/v1/chat/completions",
        "OpenAI 入口路径，只读",
        readonly=True,
    ),
    SettingDef(
        "anthropic_entry_path",
        "entry",
        "string",
        "/v1/messages",
        "Anthropic 入口路径，只读",
        readonly=True,
    ),
    SettingDef(
        "protocol_detection",
        "entry",
        "string",
        "path",
        "协议只由请求路径决定，不提供请求头覆盖",
        readonly=True,
    ),
    SettingDef(
        "same_protocol_passthrough",
        "passthrough",
        "bool",
        True,
        "同协议透传，固定开启",
        readonly=True,
    ),
    SettingDef(
        "cross_protocol_translation",
        "passthrough",
        "bool",
        False,
        "跨协议翻译属于 P2，固定关闭",
        readonly=True,
    ),
    SettingDef(
        "count_tokens_passthrough",
        "passthrough",
        "bool",
        True,
        "count_tokens 同协议透传，固定开启",
        readonly=True,
    ),
    SettingDef(
        "connect_timeout",
        "timeout",
        "int",
        10,
        "连接超时（秒），默认 10",
        min_value=1,
    ),
    SettingDef(
        "first_token_timeout",
        "timeout",
        "int",
        30,
        "首 Token 超时（秒），默认 30",
        min_value=1,
    ),
    SettingDef(
        "total_timeout",
        "timeout",
        "int",
        60,
        "总超时（秒），默认 60",
        min_value=1,
    ),
    SettingDef(
        "retry_count",
        "timeout",
        "int",
        2,
        "首次尝试之外的重试次数，默认 2",
        min_value=0,
    ),
    SettingDef(
        "backoff_ms",
        "timeout",
        "int",
        500,
        "指数退避起始间隔（毫秒），默认 500",
        min_value=0,
    ),
    SettingDef(
        "retry_status_codes",
        "timeout",
        "json",
        [429, 500, 502, 503, 504, 529],
        "可重试状态码列表",
    ),
    SettingDef(
        "default_rpm",
        "rate_limit",
        "int",
        60,
        "默认 RPM，虚拟密钥上的值优先",
        min_value=0,
    ),
    SettingDef(
        "upstream_credential_encryption",
        "security",
        "string",
        "AES-256-GCM",
        "上游凭证加密状态，只读",
        readonly=True,
    ),
    SettingDef(
        "log_mask",
        "security",
        "bool",
        True,
        "日志脱敏，固定开启",
        readonly=True,
    ),
    SettingDef(
        "record_request_body",
        "security",
        "bool",
        False,
        "记录请求正文，P1 可用",
        readonly=True,
    ),
    SettingDef(
        "record_response_body",
        "security",
        "bool",
        False,
        "记录响应正文，P1 可用",
        readonly=True,
    ),
    SettingDef(
        "log_retention_days",
        "log",
        "int",
        None,
        "请求日志保留天数，P0 不自动清理",
        readonly=True,
    ),
    SettingDef(
        "log_sample_rate",
        "log",
        "int",
        100,
        "采样率，P0 固定 100% 且只读",
        readonly=True,
        min_value=0,
    ),
    SettingDef(
        "log_queue_limit",
        "log",
        "int",
        10000,
        "异步写入队列长度上限",
        min_value=1,
    ),
    SettingDef(
        "cache_enabled",
        "cache",
        "bool",
        False,
        "精确缓存开关，P1",
        readonly=True,
    ),
    SettingDef(
        "cache_ttl",
        "cache",
        "int",
        300,
        "缓存 TTL（秒），P1",
        readonly=True,
    ),
    SettingDef(
        "cache_isolation",
        "cache",
        "string",
        "key",
        "缓存隔离方式，P1",
        readonly=True,
    ),
]

_DEFS_BY_KEY = {definition.key: definition for definition in SETTING_DEFS}


def invalidate_cache() -> None:
    global _CACHE, _CACHE_EXPIRES_AT
    _CACHE = None
    _CACHE_EXPIRES_AT = 0.0


def _parse_value(value: str, value_type: str) -> Any:
    if value_type == "int":
        return int(value)
    if value_type == "bool":
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if value_type == "json":
        return json.loads(value)
    return value


def _build_groups(values: dict[str, Any]) -> list[dict]:
    groups = []
    for group_name, title in GROUP_TITLES:
        items = [
            {
                "key": definition.key,
                "value": values.get(definition.key, definition.default),
                "value_type": definition.value_type,
                "description": definition.description,
                "readonly": definition.readonly,
            }
            for definition in SETTING_DEFS
            if definition.group == group_name
        ]
        groups.append({"name": group_name, "title": title, "items": items})
    return groups


async def get_settings(db: AsyncSession) -> list[dict]:
    global _CACHE, _CACHE_EXPIRES_AT
    now = time.monotonic()
    if _CACHE is not None and now < _CACHE_EXPIRES_AT:
        return _CACHE

    values = {definition.key: definition.default for definition in SETTING_DEFS}
    rows = (await db.execute(select(GatewaySetting))).scalars().all()
    for row in rows:
        definition = _DEFS_BY_KEY.get(row.key)
        if definition is None:
            continue
        try:
            values[row.key] = _parse_value(row.value, row.value_type)
        except (TypeError, ValueError):
            logger.warning("网关设置值解析失败，key={}，使用默认值", row.key)

    groups = _build_groups(values)
    _CACHE = groups
    _CACHE_EXPIRES_AT = now + CACHE_TTL
    return groups


async def get_values(db: AsyncSession) -> dict[str, Any]:
    groups = await get_settings(db)
    return {item["key"]: item["value"] for group in groups for item in group["items"]}


def _validate_value(definition: SettingDef, value: Any) -> Any:
    if definition.value_type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise AppError(400, f"设置项 {definition.key} 必须是整数")
        if definition.min_value is not None and value < definition.min_value:
            raise AppError(400, f"设置项 {definition.key} 不能小于 {definition.min_value}")
        return value

    if definition.key == "retry_status_codes":
        if (
            not isinstance(value, list)
            or not value
            or any(isinstance(item, bool) or not isinstance(item, int) for item in value)
        ):
            raise AppError(400, "可重试状态码必须是非空整数列表")
        return value

    if definition.value_type == "bool":
        if not isinstance(value, bool):
            raise AppError(400, f"设置项 {definition.key} 必须是布尔值")
        return value

    if definition.value_type == "string":
        if not isinstance(value, str):
            raise AppError(400, f"设置项 {definition.key} 必须是字符串")
        return value

    raise AppError(400, f"设置项 {definition.key} 类型不支持")


def _encode_value(definition: SettingDef, value: Any) -> str:
    if definition.value_type == "json":
        return json.dumps(value, ensure_ascii=False)
    if definition.value_type == "bool":
        return "true" if value else "false"
    return str(value)


async def update_settings(db: AsyncSession, values: dict[str, Any]) -> list[dict]:
    unknown = [key for key in values if key not in _DEFS_BY_KEY]
    if unknown:
        raise AppError(400, f"未知设置项: {', '.join(sorted(unknown))}")

    updated: list[str] = []
    for key, value in values.items():
        definition = _DEFS_BY_KEY[key]
        if definition.readonly:
            continue
        validated = _validate_value(definition, value)
        updated.append(key)
        row = await db.get(GatewaySetting, key)
        encoded = _encode_value(definition, validated)
        if row is None:
            db.add(
                GatewaySetting(
                    key=key,
                    value=encoded,
                    value_type=definition.value_type,
                    group_name=definition.group,
                    description=definition.description,
                )
            )
        else:
            row.value = encoded
            row.value_type = definition.value_type
            row.group_name = definition.group
            row.description = definition.description

    await db.commit()
    invalidate_cache()
    if updated:
        logger.info("网关设置已更新：{}", sorted(updated))
    return await get_settings(db)
