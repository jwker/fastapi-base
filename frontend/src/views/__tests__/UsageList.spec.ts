/**
 * 用量与成本页测试：默认本月、汇总卡与四张归集表。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import UsageList from '@/views/UsageList.vue'
import { channelApi, keyApi, modelApi, usageApi, userApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  usageApi: {
    summary: vi.fn(),
    byUser: vi.fn(),
    byModel: vi.fn(),
    byChannel: vi.fn(),
    byKey: vi.fn(),
  },
  userApi: { list: vi.fn() },
  keyApi: { list: vi.fn() },
  modelApi: { list: vi.fn() },
  channelApi: { list: vi.fn() },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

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
  ;(usageApi.summary as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: {
      request_count: 17,
      error_count: 1,
      input_tokens: 150,
      output_tokens: 75,
      cache_read_tokens: 10,
      cache_write_tokens: 5,
      reasoning_tokens: 2,
      total_tokens: 242,
      cost_usd: 1.83,
    },
  })
  ;(usageApi.byUser as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [
      {
        user_id: 1,
        username: 'zhangming',
        nickname: '张明',
        roles: ['研发'],
        key_count: 2,
        request_count: 15,
        total_tokens: 227,
        cost_usd: 1.73,
      },
    ],
  })
  ;(usageApi.byModel as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [
      { model_id: 1, model_name: 'gpt-4o', request_count: 15, total_tokens: 227, cost_usd: 1.73 },
    ],
  })
  ;(usageApi.byChannel as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [
      { channel_id: 1, channel_name: 'OpenAI 主干', request_count: 15, total_tokens: 227, cost_usd: 1.73 },
    ],
  })
  ;(usageApi.byKey as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [
      {
        virtual_key_id: 1,
        key_name: '研发-代码助手',
        key_prefix: 'lgw_sk_9f2a',
        key_last4: 'c81d',
        owner_user_id: 1,
        owner_username: 'zhangming',
        request_count: 15,
        total_tokens: 227,
        cost_usd: 1.73,
      },
    ],
  })
  for (const api of [userApi, keyApi, modelApi, channelApi]) {
    ;(api.list as ReturnType<typeof vi.fn>).mockResolvedValue({
      code: 0,
      data: { total: 0, items: [] },
    })
  }
  const wrapper = mount(UsageList, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('UsageList', () => {
  it('默认本月并渲染汇总卡和四张归集表', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()

    expect(usageApi.summary).toHaveBeenCalled()
    expect(usageApi.byUser).toHaveBeenCalled()
    expect(usageApi.byModel).toHaveBeenCalled()
    expect(usageApi.byChannel).toHaveBeenCalled()
    expect(usageApi.byKey).toHaveBeenCalled()

    const params = (usageApi.summary as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(params.start_date).toMatch(/^\d{4}-\d{2}-01$/)
    expect(params.end_date).toMatch(/^\d{4}-\d{2}-\d{2}$/)

    const text = wrapper.text()
    expect(text).toContain('请求数')
    expect(text).toContain('17')
    expect(text).toContain('$1.830000')
    expect(text).toContain('按用户归集')
    expect(text).toContain('按模型归集')
    expect(text).toContain('按渠道归集')
    expect(text).toContain('按密钥归集')
    expect(text).toContain('zhangming')
    expect(text).toContain('gpt-4o')
    expect(text).toContain('OpenAI 主干')
    expect(text).toContain('研发-代码助手')
  })

  it('点击查询按当前筛选重新请求', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const before = (usageApi.summary as ReturnType<typeof vi.fn>).mock.calls.length

    await wrapper.findAll('button').find((b) => b.text().includes('查询'))!.trigger('click')
    await flushPromises()

    expect((usageApi.summary as ReturnType<typeof vi.fn>).mock.calls.length).toBe(before + 1)
  })
})
