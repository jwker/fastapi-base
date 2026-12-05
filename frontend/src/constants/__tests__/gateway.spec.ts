/**
 * 网关展示常量测试：取值与后端契约一致。
 */
import { describe, expect, it } from 'vitest'
import {
  AUTH_TYPE_LABELS,
  AUTH_TYPE_OPTIONS,
  CAPABILITY_LABELS,
  CAPABILITY_OPTIONS,
  HEALTH_LABELS,
  HEALTH_OPTIONS,
  MODALITY_LABELS,
  MODALITY_OPTIONS,
  PROTOCOL_LABELS,
  PROTOCOL_OPTIONS,
} from '@/constants/gateway'

describe('网关展示常量', () => {
  it('协议标签与选项', () => {
    expect(PROTOCOL_LABELS).toEqual({ openai: 'OpenAI', anthropic: 'Anthropic' })
    expect(PROTOCOL_OPTIONS.map((o) => o.value)).toEqual(['openai', 'anthropic'])
  })

  it('能力标签覆盖六项', () => {
    expect(CAPABILITY_LABELS).toEqual({
      stream: '流式',
      tools: '工具调用',
      thinking: '扩展思考',
      prompt_cache: '提示词缓存',
      structured_output: '结构化输出',
      multimodal: '多模态',
    })
    expect(CAPABILITY_OPTIONS).toHaveLength(6)
  })

  it('健康状态标签', () => {
    expect(HEALTH_LABELS).toEqual({
      unknown: '未知',
      healthy: '健康',
      degraded: '降级',
      unavailable: '不可用',
    })
    expect(HEALTH_OPTIONS.map((o) => o.value)).toEqual([
      'unknown',
      'healthy',
      'degraded',
      'unavailable',
    ])
  })

  it('模态与鉴权方式标签', () => {
    expect(MODALITY_LABELS).toEqual({ text: '文本', image: '图像', audio: '音频' })
    expect(MODALITY_OPTIONS.map((o) => o.value)).toEqual(['text', 'image', 'audio'])
    expect(AUTH_TYPE_LABELS).toEqual({
      bearer: 'Bearer',
      'x-api-key': 'x-api-key',
      'api-key': 'api-key',
      custom: '自定义请求头',
    })
    expect(AUTH_TYPE_OPTIONS.map((o) => o.value)).toEqual([
      'bearer',
      'x-api-key',
      'api-key',
      'custom',
    ])
  })
})
