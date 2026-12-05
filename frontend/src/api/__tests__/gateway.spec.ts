/**
 * 网关 API 封装测试：路径、方法和参数与后端契约一致。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import request from '@/utils/request'
import {
  channelApi,
  keyApi,
  logApi,
  modelApi,
  settingsApi,
  usageApi,
} from '@/api'

vi.mock('@/utils/request', () => ({
  default: {
    get: vi.fn().mockResolvedValue({ data: {} }),
    post: vi.fn().mockResolvedValue({ data: {} }),
    put: vi.fn().mockResolvedValue({ data: {} }),
    delete: vi.fn().mockResolvedValue({ data: {} }),
  },
}))

const get = vi.mocked(request.get)
const post = vi.mocked(request.post)
const put = vi.mocked(request.put)
const del = vi.mocked(request.delete)

beforeEach(() => {
  vi.clearAllMocks()
})

describe('channelApi', () => {
  it('覆盖渠道和端点的增删改查路径', async () => {
    const params = { page: 1, page_size: 10 }
    await channelApi.list(params)
    expect(get).toHaveBeenCalledWith('/gateway/channels', { params })

    await channelApi.detail(1)
    expect(get).toHaveBeenCalledWith('/gateway/channels/1')

    await channelApi.create({ name: 'c', provider: 'p', credential: 'x' })
    expect(post).toHaveBeenCalledWith('/gateway/channels', {
      name: 'c',
      provider: 'p',
      credential: 'x',
    })

    await channelApi.update(1, { name: 'c2' })
    expect(put).toHaveBeenCalledWith('/gateway/channels/1', { name: 'c2' })

    await channelApi.remove(1)
    expect(del).toHaveBeenCalledWith('/gateway/channels/1')

    await channelApi.endpoints(1)
    expect(get).toHaveBeenCalledWith('/gateway/channels/1/endpoints')

    await channelApi.createEndpoint(1, {
      protocol: 'openai',
      base_url: 'https://x.test',
      auth_type: 'bearer',
    })
    expect(post).toHaveBeenCalledWith('/gateway/channels/1/endpoints', {
      protocol: 'openai',
      base_url: 'https://x.test',
      auth_type: 'bearer',
    })

    await channelApi.updateEndpoint(2, { enabled: false })
    expect(put).toHaveBeenCalledWith('/gateway/endpoints/2', { enabled: false })

    await channelApi.removeEndpoint(2)
    expect(del).toHaveBeenCalledWith('/gateway/endpoints/2')
  })
})

describe('modelApi', () => {
  it('覆盖模型和绑定的增删改查路径', async () => {
    await modelApi.list({ page: 1, page_size: 10 })
    expect(get).toHaveBeenCalledWith('/gateway/models', {
      params: { page: 1, page_size: 10 },
    })

    await modelApi.detail(1)
    expect(get).toHaveBeenCalledWith('/gateway/models/1')

    await modelApi.create({ name: 'm', context_window: 1000 })
    expect(post).toHaveBeenCalledWith('/gateway/models', {
      name: 'm',
      context_window: 1000,
    })

    await modelApi.update(1, { status: 0 })
    expect(put).toHaveBeenCalledWith('/gateway/models/1', { status: 0 })

    await modelApi.remove(1)
    expect(del).toHaveBeenCalledWith('/gateway/models/1')

    await modelApi.bindings(1)
    expect(get).toHaveBeenCalledWith('/gateway/models/1/bindings')

    await modelApi.createBinding(1, {
      endpoint_id: 2,
      upstream_model_id: 'u',
      input_price: 1,
      output_price: 2,
    })
    expect(post).toHaveBeenCalledWith('/gateway/models/1/bindings', {
      endpoint_id: 2,
      upstream_model_id: 'u',
      input_price: 1,
      output_price: 2,
    })

    await modelApi.updateBinding(3, { weight: 50 })
    expect(put).toHaveBeenCalledWith('/gateway/bindings/3', { weight: 50 })

    await modelApi.removeBinding(3)
    expect(del).toHaveBeenCalledWith('/gateway/bindings/3')
  })
})

describe('keyApi', () => {
  it('覆盖虚拟密钥路径和吊销', async () => {
    await keyApi.list({ page: 1, page_size: 10 })
    expect(get).toHaveBeenCalledWith('/gateway/keys', {
      params: { page: 1, page_size: 10 },
    })

    await keyApi.detail(1)
    expect(get).toHaveBeenCalledWith('/gateway/keys/1')

    await keyApi.create({ name: 'k', owner_user_id: 1, protocol_scope: ['openai'] })
    expect(post).toHaveBeenCalledWith('/gateway/keys', {
      name: 'k',
      owner_user_id: 1,
      protocol_scope: ['openai'],
    })

    await keyApi.update(1, { rpm_limit: 120 })
    expect(put).toHaveBeenCalledWith('/gateway/keys/1', { rpm_limit: 120 })

    await keyApi.revoke(1)
    expect(post).toHaveBeenCalledWith('/gateway/keys/1/revoke')
  })
})

describe('logApi / usageApi / settingsApi', () => {
  it('覆盖日志、用量和设置路径', async () => {
    await logApi.list({ page: 1, page_size: 10 })
    expect(get).toHaveBeenCalledWith('/gateway/logs', {
      params: { page: 1, page_size: 10 },
    })

    await logApi.detail('req-1')
    expect(get).toHaveBeenCalledWith('/gateway/logs/req-1')

    await usageApi.summary({ start_date: '2026-01-01' })
    expect(get).toHaveBeenCalledWith('/gateway/usage/summary', {
      params: { start_date: '2026-01-01' },
    })

    await usageApi.byUser({ start_date: '2026-01-01' })
    expect(get).toHaveBeenCalledWith('/gateway/usage/by-user', {
      params: { start_date: '2026-01-01' },
    })

    await usageApi.byModel({})
    expect(get).toHaveBeenCalledWith('/gateway/usage/by-model', { params: {} })

    await usageApi.byChannel({})
    expect(get).toHaveBeenCalledWith('/gateway/usage/by-channel', { params: {} })

    await usageApi.byKey({})
    expect(get).toHaveBeenCalledWith('/gateway/usage/by-key', { params: {} })

    await settingsApi.get()
    expect(get).toHaveBeenCalledWith('/gateway/settings')

    await settingsApi.update({ connect_timeout: 15 })
    expect(put).toHaveBeenCalledWith('/gateway/settings', {
      values: { connect_timeout: 15 },
    })
  })
})
