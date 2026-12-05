"""SQLAlchemy 模型：LLM 网关 P0 八张表。

按需求第 6 节定义字段、约束与索引：
渠道 → 协议端点 → 模型 → 模型绑定 → 虚拟密钥 → 请求日志 → 按天用量 → 设置。
除 gateway_settings 使用字符串 key 主键外，其余表使用 BigIntPK。

时间戳规则：请求日志只有 created_at；按天用量和设置只有 updated_at；其余表两者都有。
JSON 字段在 PostgreSQL 落 JSONB，在 SQLite 测试环境落 JSON。
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, BigIntPK


def _json_type():
    """PostgreSQL 使用 JSONB，其余方言（SQLite 测试）使用 JSON。"""
    return JSON().with_variant(JSONB(), "postgresql")


def _created_at():
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _updated_at():
    return mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class GatewayChannel(Base):
    """渠道：上游凭证和连接配置的容器。"""

    __tablename__ = "gateway_channels"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False, comment="渠道名称"
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True, comment="供应商")
    region: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="区域")
    proxy_url: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="代理地址")
    credential_ciphertext: Mapped[str] = mapped_column(
        Text, nullable=False, comment="加密后的默认凭证"
    )
    credential_hint: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="凭证末四位或掩码提示"
    )
    default_weight: Mapped[int] = mapped_column(
        Integer, default=100, nullable=False, comment="新建绑定时的默认权重"
    )
    default_priority: Mapped[int] = mapped_column(
        Integer, default=100, nullable=False, comment="新建绑定时的默认优先级"
    )
    account_rpm_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="上游账户 RPM 限额，P0 只记录"
    )
    account_tpm_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="上游账户 TPM 限额，P0 只记录"
    )
    account_concurrency_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="上游账户并发限额，P0 只记录"
    )
    timeout_seconds: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="渠道级超时覆盖（秒）"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger, default=1, nullable=False, index=True, comment="1 启用 / 0 停用"
    )
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="备注")
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class GatewayChannelEndpoint(Base):
    """协议端点：渠道下某个线上协议的接入点。"""

    __tablename__ = "gateway_channel_endpoints"
    __table_args__ = (
        Index(
            "ix_gateway_channel_endpoints_channel_protocol_enabled",
            "channel_id",
            "protocol",
            "enabled",
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("gateway_channels.id", ondelete="RESTRICT"),
        nullable=False,
        comment="所属渠道",
    )
    protocol: Mapped[str] = mapped_column(String(20), nullable=False, comment="openai 或 anthropic")
    base_url: Mapped[str] = mapped_column(String(500), nullable=False, comment="上游 Base URL")
    path_template: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="P1：含变量路径的兼容服务使用"
    )
    auth_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="bearer / x-api-key / api-key / custom"
    )
    extra_headers_ciphertext: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="加密后的附加请求头 JSON"
    )
    credential_ciphertext: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="端点凭证；为空时使用渠道凭证"
    )
    credential_hint: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="端点凭证提示"
    )
    capabilities: Mapped[list] = mapped_column(
        _json_type(), default=list, nullable=False, comment="能力标签"
    )
    health_status: Mapped[str] = mapped_column(
        String(20),
        default="unknown",
        nullable=False,
        index=True,
        comment="unknown / healthy / degraded / unavailable",
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="启停")
    timeout_seconds: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="端点级超时覆盖（秒）"
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近一次健康检查时间"
    )
    last_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近一次错误时间"
    )
    last_error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="最近一次错误摘要"
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class GatewayModel(Base):
    """逻辑模型：下游请求 model 字段的稳定契约。"""

    __tablename__ = "gateway_models"
    __table_args__ = (Index("uq_gateway_models_name_lower", text("lower(name)"), unique=True),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(
        String(100), nullable=False, comment="对外模型名，按 lower(name) 唯一"
    )
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="展示名称")
    context_window: Mapped[int] = mapped_column(Integer, nullable=False, comment="上下文长度")
    modality: Mapped[list] = mapped_column(
        _json_type(), default=list, nullable=False, comment="模态列表"
    )
    capabilities: Mapped[list] = mapped_column(
        _json_type(), default=list, nullable=False, comment="能力标签"
    )
    default_input_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6), nullable=True, comment="展示用默认输入价格（USD / 1M）"
    )
    default_output_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6), nullable=True, comment="展示用默认输出价格（USD / 1M）"
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="描述")
    status: Mapped[int] = mapped_column(
        SmallInteger, default=1, nullable=False, comment="1 启用 / 0 停用"
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class GatewayModelBinding(Base):
    """模型绑定：逻辑模型到协议端点、上游模型 ID 的映射。"""

    __tablename__ = "gateway_model_bindings"
    __table_args__ = (
        UniqueConstraint(
            "model_id",
            "endpoint_id",
            name="uq_gateway_model_bindings_model_endpoint",
        ),
        Index("ix_gateway_model_bindings_model_status", "model_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("gateway_models.id", ondelete="CASCADE"),
        nullable=False,
        comment="逻辑模型",
    )
    endpoint_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("gateway_channel_endpoints.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="协议端点",
    )
    upstream_model_id: Mapped[str] = mapped_column(
        String(200), nullable=False, comment="上游模型 ID"
    )
    input_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, comment="输入价格（USD / 1M）"
    )
    output_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, comment="输出价格（USD / 1M）"
    )
    cache_read_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6), nullable=True, comment="缓存读价格"
    )
    cache_write_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6), nullable=True, comment="缓存写价格"
    )
    reasoning_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6), nullable=True, comment="推理价格"
    )
    weight: Mapped[int] = mapped_column(
        Integer, default=100, nullable=False, comment="加权轮询权重"
    )
    priority: Mapped[int] = mapped_column(
        Integer, default=100, nullable=False, comment="端点优先级，越小越先"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger, default=1, nullable=False, comment="1 启用 / 0 停用"
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class GatewayVirtualKey(Base):
    """虚拟密钥：数据面 API Key，归属现有用户。"""

    __tablename__ = "gateway_virtual_keys"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(
        BigIntPK,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="归属用户",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="密钥名称")
    key_prefix: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True, comment="展示前缀"
    )
    key_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False, comment="SHA-256 哈希"
    )
    key_last4: Mapped[str] = mapped_column(String(4), nullable=False, comment="末四位")
    protocol_scope: Mapped[list] = mapped_column(
        _json_type(), nullable=False, comment="允许的入口协议"
    )
    model_scope: Mapped[list] = mapped_column(
        _json_type(), default=lambda: ["*"], nullable=False, comment="模型范围"
    )
    channel_scope: Mapped[list | None] = mapped_column(
        _json_type(), nullable=True, comment="P1：渠道范围"
    )
    ip_allowlist: Mapped[list | None] = mapped_column(
        _json_type(), nullable=True, comment="P1：来源 IP 白名单"
    )
    rpm_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="每分钟请求数；0 或空表示不限"
    )
    tpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="P1")
    concurrency_limit: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="P1")
    monthly_quota_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True, comment="P1：月度美元额度"
    )
    multiplier: Mapped[Decimal | None] = mapped_column(
        Numeric(6, 4), nullable=True, comment="P1：成本倍率，默认 1.0"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger, default=1, nullable=False, index=True, comment="1 启用 / 0 停用"
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="过期时间"
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="最近使用时间"
    )
    created_by: Mapped[int | None] = mapped_column(
        BigIntPK, ForeignKey("users.id"), nullable=True, comment="创建人"
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="吊销时间"
    )


class GatewayRequestLog(Base):
    """请求日志：一次数据面请求的元数据、Token、成本与路由决策。"""

    __tablename__ = "gateway_request_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False, comment="X-Request-ID"
    )
    request_path: Mapped[str] = mapped_column(String(200), nullable=False, comment="下游请求路径")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
        comment="请求开始时间（UTC）",
    )
    user_id: Mapped[int | None] = mapped_column(
        BigIntPK, ForeignKey("users.id"), nullable=True, index=True, comment="用户"
    )
    virtual_key_id: Mapped[int | None] = mapped_column(
        BigIntPK,
        ForeignKey("gateway_virtual_keys.id"),
        nullable=True,
        index=True,
        comment="虚拟密钥",
    )
    protocol: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True, comment="入口协议"
    )
    model_name: Mapped[str] = mapped_column(
        String(100), nullable=False, index=True, comment="逻辑模型"
    )
    # 渠道和端点只存 ID，不建外键：配置删除后日志仍保留
    channel_id: Mapped[int | None] = mapped_column(
        BigIntPK, nullable=True, index=True, comment="渠道 ID"
    )
    endpoint_id: Mapped[int | None] = mapped_column(
        BigIntPK, nullable=True, index=True, comment="协议端点 ID"
    )
    upstream_model_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True, comment="上游模型 ID"
    )
    stream: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否流式")
    status_code: Mapped[int] = mapped_column(
        Integer, nullable=False, index=True, comment="返回给下游的状态码"
    )
    upstream_status_code: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="上游状态码"
    )
    error_code: Mapped[str | None] = mapped_column(
        String(50), nullable=True, index=True, comment="错误码"
    )
    error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="上游错误信息摘要"
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, comment="总延迟（毫秒）")
    first_token_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="首 Token 延迟（毫秒）"
    )
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    usage_missing: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, comment="上游未返回 usage"
    )
    price_missing: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, comment="输入或输出价格缺失"
    )
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=0, nullable=False, comment="成本（USD）"
    )
    cache_hit: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, comment="是否命中缓存"
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, comment="实际重试次数"
    )
    route_decision: Mapped[dict | None] = mapped_column(
        _json_type(), nullable=True, comment="候选端点、尝试明细、选择原因"
    )
    client_ip: Mapped[str | None] = mapped_column(String(45), nullable=True, comment="客户端 IP")
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)


class GatewayUsageDaily(Base):
    """按天用量：按 UTC 日期聚合到用户、密钥、模型、渠道、端点。"""

    __tablename__ = "gateway_usage_daily"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    stat_date: Mapped[date] = mapped_column(
        Date, nullable=False, index=True, comment="统计日期（UTC）"
    )
    user_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True, index=True)
    virtual_key_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True, index=True)
    model_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True, index=True)
    channel_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True, index=True)
    endpoint_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True, index=True)
    request_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reasoning_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(14, 6), default=0, nullable=False, comment="成本（USD）"
    )
    updated_at: Mapped[datetime] = _updated_at()


class GatewaySetting(Base):
    """网关设置：独立于现有系统参数，使用字符串 key 主键。"""

    __tablename__ = "gateway_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True, comment="设置键")
    value: Mapped[str] = mapped_column(Text, nullable=False, comment="设置值")
    value_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="string / int / bool / json"
    )
    group_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="分组")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="说明")
    updated_at: Mapped[datetime] = _updated_at()
