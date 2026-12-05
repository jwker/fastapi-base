"""LLM 网关管理接口 schema：渠道与协议端点。"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Protocol = Literal["openai", "anthropic"]
Modality = Literal["text", "image", "audio"]
AuthType = Literal["bearer", "x-api-key", "api-key", "custom"]
Capability = Literal[
    "stream",
    "tools",
    "thinking",
    "prompt_cache",
    "structured_output",
    "multimodal",
]


class GatewaySchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ChannelCreate(GatewaySchema):
    name: str = Field(min_length=1, max_length=100, description="渠道名称")
    provider: str = Field(min_length=1, max_length=50, description="供应商")
    region: str | None = Field(default=None, max_length=50)
    proxy_url: str | None = Field(default=None, max_length=500)
    credential: str = Field(min_length=1, description="渠道默认凭证，保存后只返回掩码")
    default_weight: int = Field(default=100, ge=1)
    default_priority: int = Field(default=100, ge=1)
    account_rpm_limit: int | None = Field(default=None, ge=0)
    account_tpm_limit: int | None = Field(default=None, ge=0)
    account_concurrency_limit: int | None = Field(default=None, ge=0)
    timeout_seconds: int | None = Field(default=None, ge=1)
    status: int = Field(default=1, ge=0, le=1)
    remark: str | None = Field(default=None, max_length=255)


class ChannelUpdate(GatewaySchema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    provider: str | None = Field(default=None, min_length=1, max_length=50)
    region: str | None = Field(default=None, max_length=50)
    proxy_url: str | None = Field(default=None, max_length=500)
    credential: str | None = Field(default=None, description="留空表示不修改")
    default_weight: int | None = Field(default=None, ge=1)
    default_priority: int | None = Field(default=None, ge=1)
    account_rpm_limit: int | None = Field(default=None, ge=0)
    account_tpm_limit: int | None = Field(default=None, ge=0)
    account_concurrency_limit: int | None = Field(default=None, ge=0)
    timeout_seconds: int | None = Field(default=None, ge=1)
    status: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = Field(default=None, max_length=255)


class ChannelOut(GatewaySchema):
    id: int
    name: str
    provider: str
    region: str | None
    proxy_url: str | None
    credential_hint: str | None
    default_weight: int
    default_priority: int
    account_rpm_limit: int | None
    account_tpm_limit: int | None
    account_concurrency_limit: int | None
    timeout_seconds: int | None
    status: int
    remark: str | None
    created_at: datetime
    updated_at: datetime


class EndpointCreate(GatewaySchema):
    protocol: Protocol
    base_url: str = Field(min_length=1, max_length=500)
    auth_type: AuthType
    extra_headers: dict[str, str] | None = None
    credential: str | None = Field(default=None, description="为空时使用渠道凭证")
    capabilities: list[Capability] = Field(default_factory=list)
    enabled: bool = True
    timeout_seconds: int | None = Field(default=None, ge=1)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        return value


class EndpointUpdate(GatewaySchema):
    protocol: Protocol | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=500)
    auth_type: AuthType | None = None
    extra_headers: dict[str, str] | None = Field(default=None, description="空对象表示清空")
    credential: str | None = Field(default=None, description="留空表示不修改")
    capabilities: list[Capability] | None = None
    enabled: bool | None = None
    timeout_seconds: int | None = Field(default=None, ge=1)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str | None) -> str | None:
        if value is not None and not value.lower().startswith(("http://", "https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        return value


class EndpointOut(GatewaySchema):
    id: int
    channel_id: int
    protocol: Protocol
    base_url: str
    path_template: str | None
    auth_type: AuthType
    credential_hint: str | None
    has_credential: bool
    extra_headers: dict[str, str] | None
    has_extra_headers: bool
    capabilities: list[Capability]
    health_status: str
    enabled: bool
    timeout_seconds: int | None
    last_checked_at: datetime | None
    last_error_at: datetime | None
    last_error_message: str | None
    created_at: datetime
    updated_at: datetime


class ChannelListItem(ChannelOut):
    endpoint_count: int
    protocols: list[Protocol]


class ChannelDetail(ChannelOut):
    endpoints: list[EndpointOut]


class ModelCreate(GatewaySchema):
    name: str = Field(min_length=1, max_length=100, description="对外模型名")
    display_name: str | None = Field(default=None, max_length=100)
    context_window: int = Field(gt=0, description="上下文长度")
    modality: list[Modality] = Field(default_factory=list)
    capabilities: list[Capability] = Field(default_factory=list)
    default_input_price: Decimal | None = Field(default=None, ge=0)
    default_output_price: Decimal | None = Field(default=None, ge=0)
    description: str | None = None
    status: int = Field(default=1, ge=0, le=1)


class ModelUpdate(GatewaySchema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=100)
    context_window: int | None = Field(default=None, gt=0)
    modality: list[Modality] | None = None
    capabilities: list[Capability] | None = None
    default_input_price: Decimal | None = Field(default=None, ge=0)
    default_output_price: Decimal | None = Field(default=None, ge=0)
    description: str | None = None
    status: int | None = Field(default=None, ge=0, le=1)


class ModelOut(GatewaySchema):
    id: int
    name: str
    display_name: str | None
    context_window: int
    modality: list[Modality]
    capabilities: list[Capability]
    default_input_price: Decimal | None
    default_output_price: Decimal | None
    description: str | None
    status: int
    created_at: datetime
    updated_at: datetime


class BindingCreate(GatewaySchema):
    endpoint_id: int
    upstream_model_id: str = Field(min_length=1, max_length=200)
    input_price: Decimal = Field(ge=0)
    output_price: Decimal = Field(ge=0)
    cache_read_price: Decimal | None = Field(default=None, ge=0)
    cache_write_price: Decimal | None = Field(default=None, ge=0)
    reasoning_price: Decimal | None = Field(default=None, ge=0)
    weight: int = Field(default=100, ge=1)
    priority: int = Field(default=100, ge=1)
    status: int = Field(default=1, ge=0, le=1)


class BindingUpdate(GatewaySchema):
    endpoint_id: int | None = None
    upstream_model_id: str | None = Field(default=None, min_length=1, max_length=200)
    input_price: Decimal | None = Field(default=None, ge=0)
    output_price: Decimal | None = Field(default=None, ge=0)
    cache_read_price: Decimal | None = Field(default=None, ge=0)
    cache_write_price: Decimal | None = Field(default=None, ge=0)
    reasoning_price: Decimal | None = Field(default=None, ge=0)
    weight: int | None = Field(default=None, ge=1)
    priority: int | None = Field(default=None, ge=1)
    status: int | None = Field(default=None, ge=0, le=1)


class BindingBrief(GatewaySchema):
    id: int
    endpoint_id: int
    channel_id: int
    channel_name: str
    endpoint_label: str
    protocol: Protocol
    upstream_model_id: str
    status: int


class BindingOut(BindingBrief):
    model_id: int
    input_price: Decimal
    output_price: Decimal
    cache_read_price: Decimal | None
    cache_write_price: Decimal | None
    reasoning_price: Decimal | None
    weight: int
    priority: int
    created_at: datetime
    updated_at: datetime


class PriceRange(GatewaySchema):
    input_min: Decimal
    input_max: Decimal
    output_min: Decimal
    output_max: Decimal


class ModelListItem(ModelOut):
    protocols: list[Protocol]
    price_range: PriceRange | None
    bindings: list[BindingBrief]


class ModelDetail(ModelOut):
    bindings: list[BindingOut]


EffectiveKeyStatus = Literal["enabled", "disabled", "expired", "revoked"]


def _normalize_model_scope(values: list[str]) -> list[str]:
    cleaned = [value.strip() for value in values if value and value.strip()]
    if not cleaned:
        raise ValueError("模型范围不能为空")
    return cleaned


class VirtualKeyCreate(GatewaySchema):
    name: str = Field(min_length=1, max_length=100, description="密钥名称")
    owner_user_id: int
    protocol_scope: list[Protocol] = Field(min_length=1)
    model_scope: list[str] = Field(default_factory=lambda: ["*"])
    expires_at: datetime | None = None
    rpm_limit: int | None = Field(default=60, ge=0, description="0 或空表示不限制")
    status: int = Field(default=1, ge=0, le=1)

    @field_validator("model_scope")
    @classmethod
    def validate_model_scope(cls, value: list[str]) -> list[str]:
        return _normalize_model_scope(value)


class VirtualKeyUpdate(GatewaySchema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    protocol_scope: list[Protocol] | None = Field(default=None, min_length=1)
    model_scope: list[str] | None = None
    expires_at: datetime | None = None
    rpm_limit: int | None = Field(default=None, ge=0)
    status: int | None = Field(default=None, ge=0, le=1)

    @field_validator("model_scope")
    @classmethod
    def validate_model_scope(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _normalize_model_scope(value)


class VirtualKeyOut(GatewaySchema):
    id: int
    name: str
    key_prefix: str
    key_last4: str
    owner_user_id: int
    owner_username: str
    owner_nickname: str
    owner_enabled: bool
    protocol_scope: list[Protocol]
    model_scope: list[str]
    rpm_limit: int | None
    status: int
    effective_status: EffectiveKeyStatus
    expires_at: datetime | None
    last_used_at: datetime | None
    created_by: int | None
    created_at: datetime
    updated_at: datetime
    revoked_at: datetime | None


class VirtualKeyCreateResult(VirtualKeyOut):
    full_key: str


class RequestLogOut(GatewaySchema):
    id: int
    request_id: str
    created_at: datetime
    request_path: str
    protocol: Protocol
    model_name: str
    user_id: int | None
    username: str | None
    virtual_key_id: int | None
    key_prefix: str | None
    key_last4: str | None
    channel_id: int | None
    channel_name: str | None
    endpoint_id: int | None
    endpoint_label: str | None
    upstream_model_id: str | None
    stream: bool
    status_code: int
    upstream_status_code: int | None
    error_code: str | None
    error_message: str | None
    latency_ms: int
    first_token_ms: int | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    reasoning_tokens: int
    total_tokens: int
    usage_missing: bool
    price_missing: bool
    cost_usd: Decimal
    cache_hit: bool
    retry_count: int
    route_decision: dict | None
    client_ip: str | None
    user_agent: str | None


class UsageSummary(GatewaySchema):
    request_count: int
    error_count: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    reasoning_tokens: int
    total_tokens: int
    cost_usd: Decimal


class UsageByUser(GatewaySchema):
    user_id: int | None
    username: str | None
    nickname: str | None
    roles: list[str]
    key_count: int
    request_count: int
    total_tokens: int
    cost_usd: Decimal


class UsageByModel(GatewaySchema):
    model_id: int | None
    model_name: str | None
    request_count: int
    total_tokens: int
    cost_usd: Decimal


class UsageByChannel(GatewaySchema):
    channel_id: int | None
    channel_name: str | None
    request_count: int
    total_tokens: int
    cost_usd: Decimal


class UsageByKey(GatewaySchema):
    virtual_key_id: int | None
    key_name: str | None
    key_prefix: str | None
    key_last4: str | None
    owner_user_id: int | None
    owner_username: str | None
    request_count: int
    total_tokens: int
    cost_usd: Decimal


class GatewaySettingItem(GatewaySchema):
    key: str
    value: Any
    value_type: str
    description: str
    readonly: bool


class GatewaySettingGroup(GatewaySchema):
    name: str
    title: str
    items: list[GatewaySettingItem]


class GatewaySettingsOut(GatewaySchema):
    groups: list[GatewaySettingGroup]


class GatewaySettingsUpdate(GatewaySchema):
    values: dict[str, Any]
