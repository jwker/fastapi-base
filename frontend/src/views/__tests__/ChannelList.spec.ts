/**
 * 渠道与端点页测试：列表、展开端点、新建渠道、添加端点。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import ChannelList from '@/views/ChannelList.vue'
import { channelApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  channelApi: {
    list: vi.fn(),
    detail: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
    endpoints: vi.fn(),
    createEndpoint: vi.fn(),
    updateEndpoint: vi.fn(),
    removeEndpoint: vi.fn(),
  },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

const channel = {
  id: 1,
  name: 'OpenAI 主干',
  provider: 'OpenAI',
  region: 'us-east-1',
  proxy_url: null,
  credential_hint: '••••7f3a',
  default_weight: 100,
  default_priority: 100,
  account_rpm_limit: 600,
  account_tpm_limit: null,
  account_concurrency_limit: null,
  timeout_seconds: null,
  status: 1,
  remark: '主用渠道',
  created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
  endpoint_count: 1,
  protocols: ['openai'],
}

const endpoint = {
  id: 101,
  channel_id: 1,
  protocol: 'openai',
  base_url: 'https://api.openai.com/v1',
  path_template: null,
  auth_type: 'bearer',
  credential_hint: null,
  has_credential: false,
  extra_headers: null,
  has_extra_headers: false,
  capabilities: ['stream', 'tools'],
  health_status: 'healthy',
  enabled: true,
  timeout_seconds: null,
  last_checked_at: null,
  last_error_at: null,
  last_error_message: null,
  created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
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
  ;(channelApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { total: 1, items: [channel] },
  })
  ;(channelApi.endpoints as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [endpoint],
  })
  const wrapper = mount(ChannelList, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('ChannelList', () => {
  it('渲染渠道列表并展开端点面板', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()
    expect(channelApi.list).toHaveBeenCalled()
    expect(wrapper.text()).toContain('OpenAI 主干')
    expect(wrapper.text()).toContain('1 个端点')

    await wrapper.find('.el-table__row').trigger('click')
    await flushPromises()
    await nextTick()
    expect(channelApi.endpoints).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('https://api.openai.com/v1')
    expect(wrapper.text()).toContain('健康')
  })

  it('新建渠道：填名称、供应商、凭证后调用 create', async () => {
    const wrapper = mountPage()
    await flushPromises()
    ;(channelApi.create as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0 })

    await wrapper.findAll('button').find((b) => b.text().includes('新建渠道'))!.trigger('click')
    await nextTick()

    await wrapper.find('input[placeholder="请输入渠道名称"]').setValue('新渠道')
    await wrapper.find('input[placeholder="请输入供应商"]').setValue('OpenAI')
    await wrapper.find('input[placeholder="请输入凭证"]').setValue('sk-test-1234')
    await wrapper.findAll('button').find((b) => b.text() === '确定')!.trigger('click')
    await flushPromises()

    expect(channelApi.create).toHaveBeenCalledWith(
      expect.objectContaining({
        name: '新渠道',
        provider: 'OpenAI',
        credential: 'sk-test-1234',
      }),
    )
  })

  it('展开后添加端点：保存时调用 createEndpoint', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.el-table__row').trigger('click')
    await flushPromises()
    await nextTick()
    ;(channelApi.createEndpoint as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0 })

    await wrapper.findAll('button').find((b) => b.text().includes('添加端点'))!.trigger('click')
    await nextTick()

    await wrapper
      .find('input[placeholder="https://api.example.com/v1"]')
      .setValue('https://new.test/v1')
    await wrapper.findAll('button').find((b) => b.text() === '确定')!.trigger('click')
    await flushPromises()

    expect(channelApi.createEndpoint).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        protocol: 'openai',
        base_url: 'https://new.test/v1',
        auth_type: 'bearer',
      }),
    )
  })
})
