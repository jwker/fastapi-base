/**
 * 网关设置页测试：分组渲染、只读项、保存可编辑项。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import GatewaySettings from '@/views/GatewaySettings.vue'
import { settingsApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  settingsApi: { get: vi.fn(), update: vi.fn() },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

const groups = [
  {
    name: 'timeout',
    title: '超时与重试',
    items: [
      {
        key: 'connect_timeout',
        value: 10,
        value_type: 'int',
        description: '连接超时（秒），默认 10',
        readonly: false,
      },
      {
        key: 'retry_count',
        value: 2,
        value_type: 'int',
        description: '重试次数',
        readonly: false,
      },
    ],
  },
  {
    name: 'log',
    title: '日志',
    items: [
      {
        key: 'log_sample_rate',
        value: 100,
        value_type: 'int',
        description: 'P0 固定 100% 且只读',
        readonly: true,
      },
    ],
  },
]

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
  ;(settingsApi.get as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { groups },
  })
  const wrapper = mount(GatewaySettings, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('GatewaySettings', () => {
  it('渲染分组、可编辑项和只读项', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()

    expect(settingsApi.get).toHaveBeenCalled()
    expect(wrapper.text()).toContain('超时与重试')
    expect(wrapper.text()).toContain('连接超时')
    expect(wrapper.text()).toContain('采样率')
    expect(wrapper.text()).toContain('100%')
    expect(wrapper.text()).toContain('只读')
    expect(wrapper.find('[data-setting="connect_timeout"] input').exists()).toBe(true)
    expect(wrapper.find('[data-setting="log_sample_rate"] input').exists()).toBe(false)
  })

  it('保存时只提交可编辑项', async () => {
    const wrapper = mountPage()
    await flushPromises()
    ;(settingsApi.update as ReturnType<typeof vi.fn>).mockResolvedValue({
      code: 0,
      data: { groups },
    })

    await wrapper.find('[data-setting="connect_timeout"] input').setValue('15')
    await wrapper.findAll('button').find((b) => b.text().includes('保存设置'))!.trigger('click')
    await flushPromises()

    expect(settingsApi.update).toHaveBeenCalledWith(
      expect.objectContaining({ connect_timeout: 15 }),
    )
    const payload = (settingsApi.update as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(payload).not.toHaveProperty('log_sample_rate')
  })
})
