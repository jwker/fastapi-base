/**
 * 六个网关页面组件名测试：必须与后端菜单 component 和 keep-alive include 一致。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ChannelList from '@/views/ChannelList.vue'
import ModelList from '@/views/ModelList.vue'
import VirtualKeyList from '@/views/VirtualKeyList.vue'
import GatewaySettings from '@/views/GatewaySettings.vue'
import UsageList from '@/views/UsageList.vue'
import RequestLogList from '@/views/RequestLogList.vue'

describe('网关页面组件名', () => {
  it.each([
    [ChannelList, 'ChannelList'],
    [ModelList, 'ModelList'],
    [VirtualKeyList, 'VirtualKeyList'],
    [GatewaySettings, 'GatewaySettings'],
    [UsageList, 'UsageList'],
    [RequestLogList, 'RequestLogList'],
  ])('%s 定义正确的 name', (component, name) => {
    const wrapper = mount(component as any)
    expect((wrapper.vm.$options as any).name).toBe(name)
  })
})
