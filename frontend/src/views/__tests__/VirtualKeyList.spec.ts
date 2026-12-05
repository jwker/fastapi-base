/**
 * 虚拟密钥页测试：列表、创建后一次性完整密钥、吊销。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import VirtualKeyList from '@/views/VirtualKeyList.vue'
import { keyApi, userApi } from '@/api'
import { useUserStore } from '@/stores/user'

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

vi.mock('@/api', () => ({
  keyApi: { list: vi.fn(), detail: vi.fn(), create: vi.fn(), update: vi.fn(), revoke: vi.fn() },
  userApi: { list: vi.fn() },
}))

const wrappers: VueWrapper[] = []
afterEach(() => wrappers.splice(0).forEach((w) => w.unmount()))
beforeEach(() => vi.clearAllMocks())

const key = {
  id: 1,
  name: '研发-代码助手',
  key_prefix: 'lgw_sk_9f2a',
  key_last4: 'c81d',
  owner_user_id: 1,
  owner_username: 'zhangming',
  owner_nickname: '张明',
  owner_enabled: true,
  protocol_scope: ['openai', 'anthropic'],
  model_scope: ['*'],
  rpm_limit: 60,
  status: 1,
  effective_status: 'enabled',
  expires_at: null,
  last_used_at: null,
  created_by: 1,
  created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
  revoked_at: null,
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
  ;(keyApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: { total: 1, items: [key] },
  })
  ;(userApi.list as ReturnType<typeof vi.fn>).mockResolvedValue({
    code: 0,
    data: {
      total: 1,
      items: [{ id: 1, username: 'zhangming', nickname: '张明', status: 1 }],
    },
  })
  const wrapper = mount(VirtualKeyList, { global: { plugins: [pinia, ElementPlus] } })
  wrappers.push(wrapper)
  return wrapper
}

describe('VirtualKeyList', () => {
  it('渲染密钥列表和状态', async () => {
    const wrapper = mountPage()
    await flushPromises()
    await nextTick()
    expect(keyApi.list).toHaveBeenCalled()
    expect(wrapper.text()).toContain('lgw_sk_9f2a')
    expect(wrapper.text()).toContain('研发-代码助手')
    expect(wrapper.text()).toContain('张明')
    expect(wrapper.text()).toContain('启用')
  })

  it('创建成功弹出一次性完整密钥', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const fullKey = 'lgw_sk_full_test_key_1234567890'
    ;(keyApi.create as ReturnType<typeof vi.fn>).mockResolvedValue({
      code: 0,
      data: { ...key, id: 2, full_key: fullKey },
    })

    await wrapper
      .findAll('button')
      .find((b) => b.text().includes('新建虚拟密钥'))!
      .trigger('click')
    await nextTick()

    await wrapper.find('input[placeholder="请输入密钥名称"]').setValue('新密钥')
    await wrapper.findAll('button').find((b) => b.text() === '确定')!.trigger('click')
    await flushPromises()
    await nextTick()

    expect(keyApi.create).toHaveBeenCalledWith(
      expect.objectContaining({ name: '新密钥', owner_user_id: 1 }),
    )
    expect(wrapper.text()).toContain(fullKey)
    expect(wrapper.text()).toContain('请立即复制并妥善保存完整密钥')
  })

  it('吊销前二次确认并调用 revoke', async () => {
    const wrapper = mountPage()
    await flushPromises()
    ;(keyApi.revoke as ReturnType<typeof vi.fn>).mockResolvedValue({ code: 0 })
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm' as any)

    const revokeBtn = wrapper
      .find('.el-table__row')
      .findAll('button')
      .find((b) => b.text().includes('吊销'))!
    await revokeBtn.trigger('click')
    await flushPromises()

    expect(confirmSpy).toHaveBeenCalled()
    expect(keyApi.revoke).toHaveBeenCalledWith(1)
    confirmSpy.mockRestore()
  })
})
