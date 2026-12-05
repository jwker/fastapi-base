"""数据面请求的最小校验：只解析路由、鉴权和计量所需的元数据。"""

import json
from typing import Any


class DataPlaneValidationError(Exception):
    """请求体不符合入口协议。"""


def parse_json_object(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise DataPlaneValidationError("请求体不是合法 JSON") from None
    if not isinstance(payload, dict):
        raise DataPlaneValidationError("请求体必须是 JSON 对象")
    return payload


def _require_model(payload: dict[str, Any]) -> str:
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise DataPlaneValidationError("缺少 model 字段")
    return model


def _require_messages(payload: dict[str, Any]) -> None:
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise DataPlaneValidationError("messages 必须是非空数组")


def validate_openai(payload: dict[str, Any]) -> str:
    model = _require_model(payload)
    _require_messages(payload)
    return model


def validate_anthropic(
    payload: dict[str, Any],
    *,
    anthropic_version: str | None,
    require_max_tokens: bool,
) -> str:
    if not anthropic_version or not anthropic_version.strip():
        raise DataPlaneValidationError("缺少 anthropic-version 请求头")
    model = _require_model(payload)
    _require_messages(payload)
    if require_max_tokens:
        max_tokens = payload.get("max_tokens")
        if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens <= 0:
            raise DataPlaneValidationError("max_tokens 必须是正整数")
    return model
