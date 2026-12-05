/**
 * 模型与绑定页测试：列表、详情抽屉、新建模型、新增绑定。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import ModelList from '@/views/ModelList.vue'
import { channelApi, modelApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  channelApi: { list: vi.fn(), endpoints: vi.fn() },
  modelApi: {
    list: vi.fn(),
    detail: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
    bindings: vi.fn(),
    createBinding: vi.fn(),
    updateBinding: vi.fn(),
    removeBinding: vi.fn(),
  },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

const model = {
  id: 1,
  name: 'gpt-4o',
  display_name: 'GPT-4o',
  context_window: 128000,
  modality: ['text', 'image'],
  capabilities: ['stream', 'tools'],
  default_input_price: 2.5,
  default_output_price: 10,
  description: '',
  status: 1,
  created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
  protocols: ['openai'],
  price_range: { input_min: 2.5, input_max: 2.5, output_min: 10, output_max: 10 },
  bindings: [
    {
      id: 1,
      endpoint_id: 101,
      channel_id: 1,
      channel_name: 'OpenAI 主干',
      endpoint_label: 'OpenAI 主干 · 101',
      protocol: 'openai',
      upstream_model_id: 'gpt-4o',
      status: 1,
    },
  ],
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
  ;(modelApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { total: 1, items: [model] },
  })
  ;(modelApi.detail as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: {
      ...model,
      bindings: [model.bindings[0]],
    },
  })
  ;(channelApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { total: 1, items: [{ id: 1, name: 'OpenAI 主干' }] },
  })
  ;(channelApi.endpoints as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: [
      {
        id: 101,
        channel_id: 1,
        protocol: 'openai',
        base_url: 'https://api.openai.com/v1',
        auth_type: 'bearer',
        credentials: false,
        enabled: true,
        capabilities: ['stream'],
        health_status: 'healthy',
      },
    ],
  })
  const wrapper = mount(ModelList, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('ModelList', () => {
  it('渲染模型列表并在点击行后打开详情抽屉', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()
    expect(modelApi.list).toHaveBeenCalled()
    expect(wrapper.text()).toContain('gpt-4o')
    expect(wrapper.text()).toContain('OpenAI')

    await wrapper.find('.el-table__row').trigger('click')
    await flushPromises()
    await nextTick()
    expect(modelApi.detail).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('OpenAI 主干 · 101')
    expect(wrapper.text()).toContain('gpt-4o')
  })

  it('新建模型：填对外模型名和上下文长度后调用 create', async () => {
    const wrapper = mountPage()
    await flushPromises()
    ;(modelApi.create as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0 })

    await wrapper.findAll('button').find((b) => b.text().includes('新建模型'))!.trigger('click')
    await nextTick()

    await wrapper.find('input[placeholder="请输入对外模型名"]').setValue('new-model')
    await wrapper.find('input[placeholder="请输入上下文长度"]').setValue('1000')
    await wrapper.findAll('button').find((b) => b.text() === '确定')!.trigger('click')
    await flushPromises()

    expect(modelApi.create).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'new-model', context_window: 1000 }),
    )
  })

  it('详情内新增绑定：默认启用端点并提交价格', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.find('.el-table__row').trigger('click')
    await flushPromises()
    await nextTick()
    ;(modelApi.createBinding as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0 })

    await wrapper.findAll('button').find((b) => b.text().includes('新增绑定'))!.trigger('click')
    await nextTick()
    await flushPromises()

    await wrapper.find('input[placeholder="请输入上游模型 ID"]').setValue('gpt-4o-2024')
    await wrapper.find('input[placeholder="请输入输入价格"]').setValue('2.5')
    await wrapper.find('input[placeholder="请输入输出价格"]').setValue('10')
    await wrapper.findAll('button').find((b) => b.text() === '确定')!.trigger('click')
    await flushPromises()

    expect(modelApi.createBinding).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        endpoint_id: 101,
        upstream_model_id: 'gpt-4o-2024',
        input_price: 2.5,
        output_price: 10,
      }),
    )
  })
})
