"""WP9 计量测试：OpenAI/Anthropic 五类 Token 归一化、SSE usage 与成本。"""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.gateway.metering import (
    SSEUsageAccumulator,
    TokenUsage,
    calculate_cost,
    extract_anthropic_response_usage,
    extract_openai_response_usage,
    normalize_anthropic_usage,
    normalize_openai_usage,
)


def test_normalize_openai_usage():
    usage = normalize_openai_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "prompt_tokens_details": {"cached_tokens": 20},
            "completion_tokens_details": {"reasoning_tokens": 10},
        }
    )
    assert usage == TokenUsage(
        input_tokens=80,
        output_tokens=40,
        cache_read_tokens=20,
        cache_write_tokens=0,
        reasoning_tokens=10,
        total_tokens=150,
        usage_missing=False,
    )


def test_normalize_anthropic_usage():
    usage = normalize_anthropic_usage(
        {
            "input_tokens": 100,
            "output_tokens": 40,
            "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 10,
            "reasoning_tokens": 5,
        }
    )
    assert usage == TokenUsage(
        input_tokens=100,
        output_tokens=40,
        cache_read_tokens=20,
        cache_write_tokens=10,
        reasoning_tokens=5,
        total_tokens=175,
        usage_missing=False,
    )


def test_missing_usage():
    assert normalize_openai_usage(None).usage_missing is True
    assert normalize_anthropic_usage(None).usage_missing is True
    assert normalize_openai_usage(None).total_tokens == 0


def test_extract_non_stream_usage():
    openai = extract_openai_response_usage(
        json.dumps({"usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
    )
    assert openai.input_tokens == 10
    assert openai.output_tokens == 5

    anthropic = extract_anthropic_response_usage(
        json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}).encode()
    )
    assert anthropic.input_tokens == 10
    assert anthropic.output_tokens == 5

    assert extract_openai_response_usage(b"not-json").usage_missing is True


def test_openai_sse_usage():
    accumulator = SSEUsageAccumulator("openai")
    accumulator.feed(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n')
    accumulator.feed(b'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":8}}\n\n')
    accumulator.feed(b"data: [DONE]\n\n")
    usage = accumulator.result()
    assert usage.input_tokens == 12
    assert usage.output_tokens == 8
    assert usage.usage_missing is False


def test_anthropic_sse_usage():
    accumulator = SSEUsageAccumulator("anthropic")
    accumulator.feed(
        b'data: {"type":"message_start","message":{"usage":'
        b'{"input_tokens":12,"cache_read_input_tokens":3,"cache_creation_input_tokens":2}}}\n\n'
    )
    accumulator.feed(b'data: {"type":"message_delta","usage":{"output_tokens":8}}\n\n')
    usage = accumulator.result()
    assert usage.input_tokens == 12
    assert usage.cache_read_tokens == 3
    assert usage.cache_write_tokens == 2
    assert usage.output_tokens == 8
    assert usage.total_tokens == 25


def test_sse_event_split_across_chunks():
    accumulator = SSEUsageAccumulator("openai")
    accumulator.feed(b'data: {"choices":[],"usage":{"prompt_tokens":1,')
    accumulator.feed(b'"completion_tokens":2}}\n\n')
    usage = accumulator.result()
    assert usage.input_tokens == 1
    assert usage.output_tokens == 2


def test_calculate_cost_and_fallbacks():
    binding = SimpleNamespace(
        input_price=Decimal("1.000000"),
        output_price=Decimal("2.000000"),
        cache_read_price=Decimal("0.500000"),
        cache_write_price=None,
        reasoning_price=None,
    )
    usage = TokenUsage(
        input_tokens=100,
        output_tokens=50,
        cache_read_tokens=20,
        cache_write_tokens=10,
        reasoning_tokens=5,
        total_tokens=185,
    )
    cost, price_missing = calculate_cost(usage, binding)
    # 100*1 + 50*2 + 20*0.5 + 10*1（回退输入） + 5*2（回退输出）= 230 USD/1M
    assert cost == Decimal("0.000230")
    assert price_missing is False


def test_calculate_cost_missing_usage_or_price():
    binding = SimpleNamespace(
        input_price=Decimal("1"),
        output_price=Decimal("2"),
        cache_read_price=None,
        cache_write_price=None,
        reasoning_price=None,
    )
    missing_usage = TokenUsage(usage_missing=True)
    assert calculate_cost(missing_usage, binding) == (Decimal("0"), False)

    no_price = SimpleNamespace(
        input_price=None,
        output_price=Decimal("2"),
        cache_read_price=None,
        cache_write_price=None,
        reasoning_price=None,
    )
    usage = TokenUsage(input_tokens=10, output_tokens=1, total_tokens=11)
    assert calculate_cost(usage, no_price) == (Decimal("0"), True)


@pytest.mark.parametrize(
    ("usage_dict", "expected"),
    [
        ({"prompt_tokens": 3, "completion_tokens": 4}, (3, 4)),
        ({"prompt_tokens": 3, "completion_tokens": 4, "cached_tokens": 1}, (2, 4)),
    ],
)
def test_openai_usage_variants(usage_dict, expected):
    usage = normalize_openai_usage(usage_dict)
    assert (usage.input_tokens, usage.output_tokens) == expected
