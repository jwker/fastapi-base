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
