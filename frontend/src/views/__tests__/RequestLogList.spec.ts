/**
 * 请求日志页测试：默认最近 1 小时、列表、详情抽屉和请求 ID 复制。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import RequestLogList from '@/views/RequestLogList.vue'
import { logApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  logApi: { list: vi.fn(), detail: vi.fn() },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

const log = {
  id: 1,
  request_id: 'req_abc123',
  created_at: '2026-12-05T10:00:00Z',
  request_path: '/v1/chat/completions',
  protocol: 'openai',
  model_name: 'gpt-4o',
  user_id: 1,
  username: 'zhangming',
  virtual_key_id: 1,
  key_prefix: 'lgw_sk_9f2a',
  key_last4: 'c81d',
  channel_id: 1,
  channel_name: 'OpenAI 主干',
  endpoint_id: 101,
  endpoint_label: 'OpenAI 主干 · 101',
  upstream_model_id: 'gpt-4o',
  stream: false,
  status_code: 200,
  upstream_status_code: 200,
  error_code: null,
  error_message: null,
  latency_ms: 820,
  first_token_ms: null,
  input_tokens: 80,
  output_tokens: 40,
  cache_read_tokens: 20,
  cache_write_tokens: 0,
  reasoning_tokens: 10,
  total_tokens: 150,
  usage_missing: false,
  price_missing: false,
  cost_usd: 0.0002,
  cache_hit: false,
  retry_count: 1,
  route_decision: {
    candidates: [101],
    attempts: [
      {
        endpoint_id: 101,
        status: 503,
        error: 'upstream_status',
        latency_ms: 100,
        result: '失败，切换候选',
      },
      {
        endpoint_id: 102,
        status: 200,
        error: null,
        latency_ms: 90,
        result: '成功',
      },
    ],
    reason: '优先级',
  },
  client_ip: '10.0.0.1',
  user_agent: 'OpenAI/Python',
}

function mountPage() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useUserStore()
  store.userInfo = {
    id: 1,
    username: 'admin',
    nickname: '',
    email: '',
    avatar: '',
    is_superuser: true,
    permissions: [],
    roles: [],
  } as any
  ;(logApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { total: 1, items: [log] },
  })
  ;(logApi.detail as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0, data: log })
  const wrapper = mount(RequestLogList, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('RequestLogList', () => {
  it('默认最近 1 小时并渲染日志列', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()

    expect(logApi.list).toHaveBeenCalled()
    const params = (logApi.list as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(params.page).toBe(1)
    expect(params.page_size).toBe(10)
    expect(params.start).toBeTruthy()
    expect(params.end).toBeTruthy()

    const text = wrapper.text()
    expect(text).toContain('gpt-4o')
    expect(text).toContain('req_abc123')
    expect(text).toContain('未命中')
    expect(text).toContain('$0.000200')
  })

  it('点击行打开详情抽屉并展示尝试明细', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.el-table__row').trigger('click')
    await flushPromises()
    await nextTick()

    expect(logApi.detail).toHaveBeenCalledWith('req_abc123')
    const text = wrapper.text()
    expect(text).toContain('尝试明细')
    expect(text).toContain('失败，切换候选')
    expect(text).toContain('优先级')
  })

  it('复制请求 ID', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })

    await wrapper.find('[data-copy="req_abc123"]').trigger('click')
    await flushPromises()

    expect(writeText).toHaveBeenCalledWith('req_abc123')
  })
})
