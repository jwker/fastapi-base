/**
 * LLM 网关展示常量：取值与后端契约保持一致。
 */
import type {
  GatewayAuthType,
  GatewayCapability,
  GatewayEffectiveKeyStatus,
  GatewayHealthStatus,
  GatewayModality,
  GatewayProtocol,
} from '@/types'

export interface GatewayOption<T extends string = string> {
  label: string
  value: T
}

export const PROTOCOL_LABELS: Record<GatewayProtocol, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
}

export const PROTOCOL_OPTIONS: GatewayOption<GatewayProtocol>[] = [
  { label: 'OpenAI', value: 'openai' },
  { label: 'Anthropic', value: 'anthropic' },
]

export const CAPABILITY_LABELS: Record<GatewayCapability, string> = {
  stream: '流式',
  tools: '工具调用',
  thinking: '扩展思考',
  prompt_cache: '提示词缓存',
  structured_output: '结构化输出',
  multimodal: '多模态',
}

export const CAPABILITY_OPTIONS: GatewayOption<GatewayCapability>[] = [
  { label: '流式', value: 'stream' },
  { label: '工具调用', value: 'tools' },
  { label: '扩展思考', value: 'thinking' },
  { label: '提示词缓存', value: 'prompt_cache' },
  { label: '结构化输出', value: 'structured_output' },
  { label: '多模态', value: 'multimodal' },
]

export const HEALTH_LABELS: Record<GatewayHealthStatus, string> = {
  unknown: '未知',
  healthy: '健康',
  degraded: '降级',
  unavailable: '不可用',
}

export const HEALTH_OPTIONS: GatewayOption<GatewayHealthStatus>[] = [
  { label: '未知', value: 'unknown' },
  { label: '健康', value: 'healthy' },
  { label: '降级', value: 'degraded' },
  { label: '不可用', value: 'unavailable' },
]

export const MODALITY_LABELS: Record<GatewayModality, string> = {
  text: '文本',
  image: '图像',
  audio: '音频',
}

export const MODALITY_OPTIONS: GatewayOption<GatewayModality>[] = [
  { label: '文本', value: 'text' },
  { label: '图像', value: 'image' },
  { label: '音频', value: 'audio' },
]

export const AUTH_TYPE_LABELS: Record<GatewayAuthType, string> = {
  bearer: 'Bearer',
  'x-api-key': 'x-api-key',
  'api-key': 'api-key',
  custom: '自定义请求头',
}

export const AUTH_TYPE_OPTIONS: GatewayOption<GatewayAuthType>[] = [
  { label: 'Bearer', value: 'bearer' },
  { label: 'x-api-key', value: 'x-api-key' },
  { label: 'api-key', value: 'api-key' },
  { label: '自定义请求头', value: 'custom' },
]

export const EFFECTIVE_KEY_STATUS_LABELS: Record<GatewayEffectiveKeyStatus, string> = {
  enabled: '启用',
  disabled: '已停用',
  expired: '已过期',
  revoked: '已吊销',
}

export const SETTING_LABELS: Record<string, string> = {
  openai_entry_path: 'OpenAI 入口路径',
  anthropic_entry_path: 'Anthropic 入口路径',
  protocol_detection: '协议识别',
  same_protocol_passthrough: '同协议透传',
  cross_protocol_translation: '跨协议翻译',
  count_tokens_passthrough: 'count_tokens 透传',
  connect_timeout: '连接超时',
  first_token_timeout: '首 Token 超时',
  total_timeout: '总超时',
  retry_count: '重试次数',
  backoff_ms: '退避起始间隔',
  retry_status_codes: '可重试状态码列表',
  default_rpm: '默认 RPM',
  upstream_credential_encryption: '上游凭证加密状态',
  log_mask: '日志脱敏',
  record_request_body: '记录请求正文',
  record_response_body: '记录响应正文',
  log_retention_days: '请求日志保留天数',
  log_sample_rate: '采样率',
  log_queue_limit: '异步写入队列长度上限',
  cache_enabled: '精确缓存开关',
  cache_ttl: '缓存 TTL',
  cache_isolation: '隔离方式',
}
