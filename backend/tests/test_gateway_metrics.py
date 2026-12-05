"""WP9 指标测试：P0 Prometheus 指标名称与记录。"""

from decimal import Decimal

from prometheus_client import REGISTRY

from app.core import metrics
from app.services.gateway.metering import TokenUsage


def _value(name: str, labels: dict) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def test_record_request_metrics():
    labels = {
        "protocol": "openai",
        "model": "metrics-model-unique",
        "status": "200",
        "error_code": "",
    }
    before = _value("gateway_requests_total", labels)
    before_input = _value("gateway_tokens_total", {"type": "input"})
    before_cost = _value("gateway_cost_usd_total", {})
    before_upstream = _value("gateway_upstream_status_total", {"status": "200"})
    before_duration = _value(
        "gateway_request_duration_seconds_count",
        {"protocol": "openai", "model": "metrics-model-unique"},
    )

    metrics.record_request(
        protocol="openai",
        model="metrics-model-unique",
        status_code=200,
        error_code=None,
        duration_seconds=0.25,
        first_token_seconds=0.1,
        usage=TokenUsage(
            input_tokens=10,
            output_tokens=5,
            cache_read_tokens=2,
            cache_write_tokens=1,
            reasoning_tokens=1,
            total_tokens=19,
        ),
        cost_usd=Decimal("0.001234"),
        upstream_status=200,
    )

    assert _value("gateway_requests_total", labels) == before + 1
    assert _value("gateway_tokens_total", {"type": "input"}) == before_input + 10
    assert _value("gateway_cost_usd_total", {}) == before_cost + 0.001234
    assert _value("gateway_upstream_status_total", {"status": "200"}) == before_upstream + 1
    assert (
        _value(
            "gateway_request_duration_seconds_count",
            {"protocol": "openai", "model": "metrics-model-unique"},
        )
        == before_duration + 1
    )


def test_rate_limit_and_queue_drop_metrics():
    before_rate = _value("gateway_rate_limit_hits_total", {"protocol": "openai"})
    metrics.record_rate_limit_hit("openai")
    assert _value("gateway_rate_limit_hits_total", {"protocol": "openai"}) == before_rate + 1

    before_drop = _value("gateway_log_queue_dropped_total", {})
    metrics.record_log_queue_drop()
    assert _value("gateway_log_queue_dropped_total", {}) == before_drop + 1
