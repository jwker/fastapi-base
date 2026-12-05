"""Token 计量与成本：把 OpenAI/Anthropic 的 usage 归一成五类互不重叠的 Token。"""

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MILLION = Decimal("1000000")
COST_QUANT = Decimal("0.000001")


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    usage_missing: bool = False


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _details(usage: dict, key: str) -> dict:
    value = usage.get(key)
    return value if isinstance(value, dict) else {}


def normalize_openai_usage(usage: dict | None) -> TokenUsage:
    if not isinstance(usage, dict):
        return TokenUsage(usage_missing=True)

    prompt = _int(usage.get("prompt_tokens"))
    completion = _int(usage.get("completion_tokens"))
    cached = _int(
        _details(usage, "prompt_tokens_details").get("cached_tokens") or usage.get("cached_tokens")
    )
    reasoning = _int(
        _details(usage, "completion_tokens_details").get("reasoning_tokens")
        or usage.get("reasoning_tokens")
    )
    input_tokens = max(0, prompt - cached)
    output_tokens = max(0, completion - reasoning)
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cached,
        cache_write_tokens=0,
        reasoning_tokens=reasoning,
        total_tokens=input_tokens + output_tokens + cached + reasoning,
    )


def normalize_anthropic_usage(usage: dict | None) -> TokenUsage:
    if not isinstance(usage, dict):
        return TokenUsage(usage_missing=True)

    input_tokens = _int(usage.get("input_tokens"))
    output_tokens = _int(usage.get("output_tokens"))
    cache_read = _int(usage.get("cache_read_input_tokens"))
    cache_write = _int(usage.get("cache_creation_input_tokens"))
    reasoning = _int(usage.get("reasoning_tokens"))
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        reasoning_tokens=reasoning,
        total_tokens=input_tokens + output_tokens + cache_read + cache_write + reasoning,
    )


def _response_usage(content: bytes) -> dict | None:
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usage")
    return usage if isinstance(usage, dict) else None


def extract_openai_response_usage(content: bytes) -> TokenUsage:
    return normalize_openai_usage(_response_usage(content))


def extract_anthropic_response_usage(content: bytes) -> TokenUsage:
    return normalize_anthropic_usage(_response_usage(content))


class SSEUsageAccumulator:
    """从转发的 SSE 字节里提取 usage，不改变响应内容。"""

    def __init__(self, protocol: str):
        self.protocol = protocol
        self._buffer = b""
        self._openai: TokenUsage | None = None
        self._anthropic: dict[str, Any] = {}
        self._found = False

    def feed(self, chunk: bytes) -> None:
        self._buffer += chunk
        while b"\n\n" in self._buffer:
            event, self._buffer = self._buffer.split(b"\n\n", 1)
            self._consume_event(event)

    def _consume_event(self, event: bytes) -> None:
        for line in event.splitlines():
            if not line.startswith(b"data:"):
                continue
            data = line[len(b"data:") :].strip()
            if not data or data == b"[DONE]":
                continue
            try:
                payload = json.loads(data)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            self._consume_payload(payload)

    def _consume_payload(self, payload: dict) -> None:
        if self.protocol == "openai":
            usage = payload.get("usage")
            if isinstance(usage, dict):
                self._openai = normalize_openai_usage(usage)
                self._found = True
            return

        if payload.get("type") == "message_start":
            message = payload.get("message")
            if isinstance(message, dict):
                usage = message.get("usage")
                if isinstance(usage, dict):
                    self._anthropic.update(usage)
                    self._found = True
        elif payload.get("type") == "message_delta":
            usage = payload.get("usage")
            if isinstance(usage, dict):
                self._anthropic.update(usage)
                self._found = True

    def result(self) -> TokenUsage:
        if self._buffer.strip():
            event, self._buffer = self._buffer, b""
            self._consume_event(event)
        if self.protocol == "openai":
            return self._openai or TokenUsage(usage_missing=True)
        if not self._found:
            return TokenUsage(usage_missing=True)
        return normalize_anthropic_usage(self._anthropic)


def calculate_cost(usage: TokenUsage, binding) -> tuple[Decimal, bool]:
    if usage.usage_missing:
        return Decimal("0"), False
    if binding.input_price is None or binding.output_price is None:
        return Decimal("0"), True

    input_price = Decimal(str(binding.input_price))
    output_price = Decimal(str(binding.output_price))
    cache_read_price = (
        Decimal(str(binding.cache_read_price))
        if binding.cache_read_price is not None
        else input_price
    )
    cache_write_price = (
        Decimal(str(binding.cache_write_price))
        if binding.cache_write_price is not None
        else input_price
    )
    reasoning_price = (
        Decimal(str(binding.reasoning_price))
        if binding.reasoning_price is not None
        else output_price
    )

    cost = (
        Decimal(usage.input_tokens) / MILLION * input_price
        + Decimal(usage.output_tokens) / MILLION * output_price
        + Decimal(usage.cache_read_tokens) / MILLION * cache_read_price
        + Decimal(usage.cache_write_tokens) / MILLION * cache_write_price
        + Decimal(usage.reasoning_tokens) / MILLION * reasoning_price
    )
    return cost.quantize(COST_QUANT, rounding=ROUND_HALF_UP), False
