"""LLM 网关 P0 Prometheus 指标。"""

from decimal import Decimal

from prometheus_client import Counter, Histogram

from app.services.gateway.metering import TokenUsage

gateway_requests_total = Counter(
    "gateway_requests_total",
    "网关下游请求数",
    ["protocol", "model", "status", "error_code"],
)
gateway_request_duration_seconds = Histogram(
    "gateway_request_duration_seconds",
    "网关请求总耗时",
    ["protocol", "model"],
)
gateway_first_token_seconds = Histogram(
    "gateway_first_token_seconds",
    "网关首 Token 延迟",
    ["protocol", "model"],
)
gateway_tokens_total = Counter(
    "gateway_tokens_total",
    "网关 Token 用量",
    ["type"],
)
gateway_cost_usd_total = Counter(
    "gateway_cost_usd_total",
    "网关累计成本（美元）",
)
gateway_rate_limit_hits_total = Counter(
    "gateway_rate_limit_hits_total",
    "网关 RPM 限流命中次数",
    ["protocol"],
)
gateway_upstream_status_total = Counter(
    "gateway_upstream_status_total",
    "上游状态码分布",
    ["status"],
)
gateway_log_queue_dropped_total = Counter(
    "gateway_log_queue_dropped_total",
    "异步日志队列丢弃条数",
)


def record_request(
    *,
    protocol: str,
    model: str,
    status_code: int,
    error_code: str | None,
    duration_seconds: float,
    first_token_seconds: float | None,
    usage: TokenUsage,
    cost_usd: Decimal,
    upstream_status: int | None,
) -> None:
    model_label = model or "-"
    gateway_requests_total.labels(
        protocol=protocol,
        model=model_label,
        status=str(status_code),
        error_code=error_code or "",
    ).inc()
    gateway_request_duration_seconds.labels(protocol=protocol, model=model_label).observe(
        duration_seconds
    )
    if first_token_seconds is not None:
        gateway_first_token_seconds.labels(protocol=protocol, model=model_label).observe(
            first_token_seconds
        )

    for token_type, value in (
        ("input", usage.input_tokens),
        ("output", usage.output_tokens),
        ("cache_read", usage.cache_read_tokens),
        ("cache_write", usage.cache_write_tokens),
        ("reasoning", usage.reasoning_tokens),
    ):
        if value:
            gateway_tokens_total.labels(type=token_type).inc(value)

    if cost_usd:
        gateway_cost_usd_total.inc(float(cost_usd))
    if upstream_status is not None:
        gateway_upstream_status_total.labels(status=str(upstream_status)).inc()


def record_rate_limit_hit(protocol: str) -> None:
    gateway_rate_limit_hits_total.labels(protocol=protocol).inc()


def record_log_queue_drop() -> None:
    gateway_log_queue_dropped_total.inc()
