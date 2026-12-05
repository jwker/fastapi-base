"""数据面错误渲染：按入口协议生成 OpenAI 或 Anthropic 错误结构。"""

from fastapi.responses import JSONResponse

SUPPORTED_ENTRIES = (
    "POST /v1/chat/completions、POST /chat/completions、"
    "POST /v1/messages、POST /messages、"
    "POST /v1/messages/count_tokens、POST /messages/count_tokens、"
    "GET /v1/models、GET /models"
)

_ANTHROPIC_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    405: "invalid_request_error",
    429: "rate_limit_error",
    500: "api_error",
    503: "api_error",
    504: "api_error",
}


ALIAS_PATHS = {"/chat/completions", "/messages", "/messages/count_tokens", "/models"}


def is_alias_path(path: str) -> bool:
    return path in ALIAS_PATHS or path.startswith("/messages/") or path.startswith("/models/")


def infer_protocol(path: str, anthropic_version: str | None = None) -> str:
    if path == "/messages" or path.startswith("/messages/"):
        return "anthropic"
    if path.startswith("/v1/messages/"):
        return "anthropic"
    if anthropic_version:
        return "anthropic"
    return "openai"


def openai_error(
    status_code: int,
    error_code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error_type = "server_error" if status_code >= 500 else "invalid_request_error"
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": error_code,
            }
        },
        headers=headers,
    )


def anthropic_error(
    status_code: int,
    error_code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error_type = _ANTHROPIC_TYPES.get(
        status_code, "api_error" if status_code >= 500 else "invalid_request_error"
    )
    if error_code == "path_not_found":
        error_type = "not_found_error"
    return JSONResponse(
        status_code=status_code,
        content={"type": "error", "error": {"type": error_type, "message": message}},
        headers=headers,
    )


def render_error(
    protocol: str,
    status_code: int,
    error_code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    if protocol == "anthropic":
        return anthropic_error(status_code, error_code, message, headers)
    return openai_error(status_code, error_code, message, headers)


def path_not_found_message(path: str) -> str:
    return f"路径 {path} 不存在。支持的入口：{SUPPORTED_ENTRIES}"


def method_not_allowed_message(method: str, allowed: list[str]) -> str:
    return f"方法 {method} 不被支持。该路径仅支持 {'/'.join(allowed)}。"
