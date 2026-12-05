<script setup lang="ts">
defineOptions({ name: 'ChannelList' })
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ProForm, { type ProFormField } from '@/components/ProForm.vue'
import { channelApi } from '@/api'
import {
  AUTH_TYPE_LABELS,
  AUTH_TYPE_OPTIONS,
  CAPABILITY_LABELS,
  CAPABILITY_OPTIONS,
  HEALTH_LABELS,
  PROTOCOL_LABELS,
  PROTOCOL_OPTIONS,
} from '@/constants/gateway'
import type { GatewayChannelListItem, GatewayEndpointRecord } from '@/types'

function protocolLabel(value: string) {
  return PROTOCOL_LABELS[value as keyof typeof PROTOCOL_LABELS] ?? value
}
function authLabel(value: string) {
  return AUTH_TYPE_LABELS[value as keyof typeof AUTH_TYPE_LABELS] ?? value
}
function capabilityLabel(value: string) {
  return CAPABILITY_LABELS[value as keyof typeof CAPABILITY_LABELS] ?? value
}
function healthLabel(value: string) {
  return HEALTH_LABELS[value as keyof typeof HEALTH_LABELS] ?? value
}

const loading = ref(false)
const items = ref<GatewayChannelListItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const keyword = ref('')
const tableRef = ref<any>()
const endpointsMap = reactive<Record<number, GatewayEndpointRecord[]>>({})

async function load() {
  loading.value = true
  try {
    const res = await channelApi.list({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value || undefined,
    })
    items.value = res.data.items
    total.value = res.data.total
  } finally {
    loading.value = false
  }
}

async function loadEndpoints(channelId: number) {
  const res = await channelApi.endpoints(channelId)
  endpointsMap[channelId] = res.data
}

async function toggleRow(row: GatewayChannelListItem) {
  tableRef.value?.toggleRowExpansion(row)
  if (!endpointsMap[row.id]) await loadEndpoints(row.id)
}

function refreshChannel(channelId: number) {
  load()
  loadEndpoints(channelId)
}

// ---------- 渠道抽屉 ----------
const channelDrawer = ref(false)
const editingChannelId = ref<number | null>(null)
const savingChannel = ref(false)
const channelForm = reactive({
  name: '',
  provider: '',
  region: '',
  proxy_url: '',
  credential: '',
  default_weight: 100,
  default_priority: 100,
  account_rpm_limit: null as number | null,
  account_tpm_limit: null as number | null,
  account_concurrency_limit: null as number | null,
  timeout_seconds: null as number | null,
  status: 1,
  remark: '',
})

const channelFields = computed<ProFormField[]>(() => [
  { prop: 'name', label: '渠道名称', required: true, placeholder: '请输入渠道名称' },
  { prop: 'provider', label: '供应商', required: true, placeholder: '请输入供应商' },
  { prop: 'region', label: '区域', placeholder: '请输入区域' },
  { prop: 'proxy_url', label: '代理地址', placeholder: '请输入代理地址' },
  {
    prop: 'credential',
    label: '凭证',
    required: (m) => m === 'create',
    inputType: 'password',
    placeholder: '请输入凭证',
  },
  { prop: 'default_weight', label: '默认权重', type: 'input', placeholder: '请输入默认权重' },
  { prop: 'default_priority', label: '默认优先级', type: 'input', placeholder: '请输入默认优先级' },
  { prop: 'account_rpm_limit', label: '上游 RPM', placeholder: '请输入上游 RPM 限额' },
  { prop: 'account_tpm_limit', label: '上游 TPM', placeholder: '请输入上游 TPM 限额' },
  { prop: 'account_concurrency_limit', label: '上游并发', placeholder: '请输入上游并发限额' },
  { prop: 'timeout_seconds', label: '超时覆盖', placeholder: '请输入超时覆盖（秒）' },
  {
    prop: 'status',
    label: '状态',
    type: 'switch',
    activeValue: 1,
    inactiveValue: 0,
    activeText: '启用',
    inactiveText: '停用',
  },
  { prop: 'remark', label: '备注', type: 'textarea', rows: 2 },
])

function openChannel(row?: GatewayChannelListItem) {
  editingChannelId.value = row?.id ?? null
  Object.assign(channelForm, {
    name: row?.name ?? '',
    provider: row?.provider ?? '',
    region: row?.region ?? '',
    proxy_url: row?.proxy_url ?? '',
    credential: '',
    default_weight: row?.default_weight ?? 100,
    default_priority: row?.default_priority ?? 100,
    account_rpm_limit: row?.account_rpm_limit ?? null,
    account_tpm_limit: row?.account_tpm_limit ?? null,
    account_concurrency_limit: row?.account_concurrency_limit ?? null,
    timeout_seconds: row?.timeout_seconds ?? null,
    status: row?.status ?? 1,
    remark: row?.remark ?? '',
  })
  channelDrawer.value = true
}

function numberOrNull(value: unknown): number | null {
  if (value === '' || value === null || value === undefined) return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

async function submitChannel() {
  savingChannel.value = true
  try {
    const payload: Record<string, unknown> = {
      name: channelForm.name,
      provider: channelForm.provider,
      region: channelForm.region || null,
      proxy_url: channelForm.proxy_url || null,
      default_weight: Number(channelForm.default_weight) || 100,
      default_priority: Number(channelForm.default_priority) || 100,
      account_rpm_limit: numberOrNull(channelForm.account_rpm_limit),
      account_tpm_limit: numberOrNull(channelForm.account_tpm_limit),
      account_concurrency_limit: numberOrNull(channelForm.account_concurrency_limit),
      timeout_seconds: numberOrNull(channelForm.timeout_seconds),
      status: channelForm.status,
      remark: channelForm.remark || null,
    }
    if (channelForm.credential) payload.credential = channelForm.credential
    if (editingChannelId.value) {
      await channelApi.update(editingChannelId.value, payload)
      ElMessage.success('渠道已保存')
    } else {
      await channelApi.create(payload as any)
      ElMessage.success('渠道已创建')
    }
    channelDrawer.value = false
    await load()
  } finally {
    savingChannel.value = false
  }
}

// ---------- 端点抽屉 ----------
const endpointDrawer = ref(false)
const endpointChannelId = ref<number | null>(null)
const editingEndpointId = ref<number | null>(null)
const savingEndpoint = ref(false)
const endpointForm = reactive({
  protocol: 'openai',
  auth_type: 'bearer',
  base_url: '',
  credential: '',
  capabilities: ['stream'] as string[],
  timeout_seconds: null as number | null,
  enabled: true,
})
const headerRows = ref<{ key: string; value: string }[]>([])

const endpointFields = computed<ProFormField[]>(() => [
  {
    prop: 'protocol',
    label: '协议',
    type: 'select',
    options: PROTOCOL_OPTIONS,
    required: true,
  },
  {
    prop: 'auth_type',
    label: '鉴权方式',
    type: 'select',
    options: AUTH_TYPE_OPTIONS,
    required: true,
  },
  {
    prop: 'base_url',
    label: 'Base URL',
    required: true,
    placeholder: 'https://api.example.com/v1',
  },
  {
    prop: 'credential',
    label: '端点凭证',
    inputType: 'password',
    placeholder: '留空使用渠道凭证',
  },
  { prop: 'capabilities', label: '能力标签', type: 'slot', slot: 'capabilities' },
  { prop: 'extra_headers', label: '附加请求头', type: 'slot', slot: 'headers' },
  { prop: 'timeout_seconds', label: '超时覆盖', placeholder: '请输入端点超时（秒）' },
  {
    prop: 'enabled',
    label: '启停状态',
    type: 'switch',
    activeText: '启用',
    inactiveText: '停用',
  },
])

function openEndpoint(channelId: number, row?: GatewayEndpointRecord) {
  endpointChannelId.value = channelId
  editingEndpointId.value = row?.id ?? null
  Object.assign(endpointForm, {
    protocol: row?.protocol ?? 'openai',
    auth_type: row?.auth_type ?? 'bearer',
    base_url: row?.base_url ?? '',
    credential: '',
    capabilities: [...(row?.capabilities ?? ['stream'])],
    timeout_seconds: row?.timeout_seconds ?? null,
    enabled: row?.enabled ?? true,
  })
  headerRows.value = Object.keys(row?.extra_headers ?? {}).map((key) => ({ key, value: '' }))
  endpointDrawer.value = true
}

async function submitEndpoint() {
  if (!endpointChannelId.value) return
  savingEndpoint.value = true
  try {
    const headers: Record<string, string> = {}
    for (const row of headerRows.value) {
      if (row.key.trim()) headers[row.key.trim()] = row.value
    }
    const payload: Record<string, unknown> = {
      protocol: endpointForm.protocol,
      auth_type: endpointForm.auth_type,
      base_url: endpointForm.base_url,
      capabilities: endpointForm.capabilities,
      timeout_seconds: numberOrNull(endpointForm.timeout_seconds),
      enabled: endpointForm.enabled,
      extra_headers: headers,
    }
    if (endpointForm.credential) payload.credential = endpointForm.credential
    if (editingEndpointId.value) {
      await channelApi.updateEndpoint(editingEndpointId.value, payload as any)
      ElMessage.success('端点已保存')
    } else {
      await channelApi.createEndpoint(endpointChannelId.value, payload as any)
      ElMessage.success('端点已添加')
    }
    endpointDrawer.value = false
    refreshChannel(endpointChannelId.value)
  } finally {
    savingEndpoint.value = false
  }
}

async function toggleEndpoint(row: GatewayEndpointRecord) {
  try {
    await channelApi.updateEndpoint(row.id, { enabled: row.enabled })
    ElMessage.success(row.enabled ? '端点已启用' : '端点已停用')
  } catch {
    row.enabled = !row.enabled
  }
}

async function removeChannel(row: GatewayChannelListItem) {
  try {
    await ElMessageBox.confirm(`确定删除渠道「${row.name}」？`, '删除渠道', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await channelApi.remove(row.id)
    ElMessage.success('渠道已删除')
    await load()
  } catch {
    // 409 等错误由请求拦截器提示
  }
}

async function removeEndpoint(channelId: number, row: GatewayEndpointRecord) {
  try {
    await ElMessageBox.confirm(`确定删除端点 ${row.id}？`, '删除端点', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await channelApi.removeEndpoint(row.id)
    ElMessage.success('端点已删除')
    refreshChannel(channelId)
  } catch {
    // 409 等错误由请求拦截器提示
  }
}

function addHeaderRow() {
  headerRows.value.push({ key: '', value: '' })
}

function removeHeaderRow(index: number) {
  headerRows.value.splice(index, 1)
}

onMounted(load)
</script>

<template>
  <div class="page-container">
    <h2 class="page-title">渠道与端点</h2>
    <el-card shadow="never">
      <div class="toolbar">
        <div class="toolbar-left">
          <el-input
            v-model="keyword"
            placeholder="搜索渠道名称 / 供应商"
            clearable
            style="width: 260px"
            @keyup.enter="load"
            @clear="load"
          />
          <el-button type="primary" @click="load">查询</el-button>
          <el-button @click="keyword = ''; load()">重置</el-button>
        </div>
        <el-button type="primary" @click="openChannel()">新建渠道</el-button>
      </div>

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="items"
        row-key="id"
        @row-click="toggleRow"
      >
        <el-table-column type="expand" width="40">
          <template #default="{ row }">
            <div class="endpoint-panel" @click.stop>
              <div class="panel-head">
                <span class="panel-title">协议端点</span>
                <el-button size="small" type="primary" @click="openEndpoint(row.id)">
                  添加端点
                </el-button>
              </div>
              <el-table :data="endpointsMap[row.id] || []" size="small">
                <el-table-column label="端点 / 协议" min-width="160">
                  <template #default="{ row: ep }">
                    <el-tag size="small" :type="ep.protocol === 'openai' ? 'primary' : 'warning'">
                      {{ protocolLabel(ep.protocol) }}
                    </el-tag>
                    <span class="mono">{{ ep.id }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="Base URL / 附加配置" min-width="280">
                  <template #default="{ row: ep }">
                    <div class="mono">{{ ep.base_url }}</div>
                    <div class="cell-sub">
                      附加请求头：{{ ep.has_extra_headers ? '已配置' : '无' }}
                      <span v-if="ep.timeout_seconds"> · 超时 {{ ep.timeout_seconds }} 秒</span>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column label="鉴权方式" width="110">
                  <template #default="{ row: ep }">{{ authLabel(ep.auth_type) }}</template>
                </el-table-column>
                <el-table-column label="能力标签" min-width="200">
                  <template #default="{ row: ep }">
                    <el-tag
                      v-for="cap in ep.capabilities"
                      :key="cap"
                      size="small"
                      class="cap-tag"
                    >
                      {{ capabilityLabel(cap) }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="健康状态" width="100">
                  <template #default="{ row: ep }">
                    <el-tag
                      size="small"
                      :type="
                        ep.health_status === 'healthy'
                          ? 'success'
                          : ep.health_status === 'unavailable'
                            ? 'danger'
                            : ep.health_status === 'degraded'
                              ? 'warning'
                              : 'info'
                      "
                    >
                      {{ healthLabel(ep.health_status) }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="启停" width="80">
                  <template #default="{ row: ep }">
                    <el-switch v-model="ep.enabled" @change="toggleEndpoint(ep)" />
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="130" align="right">
                  <template #default="{ row: ep }">
                    <el-button link size="small" @click="openEndpoint(row.id, ep)">编辑</el-button>
                    <el-button link size="small" type="danger" @click="removeEndpoint(row.id, ep)">
                      删除
                    </el-button>
                  </template>
                </el-table-column>
                <template #empty>
                  <div class="empty-panel">
                    <div>该渠道还没有协议端点</div>
                    <el-button size="small" @click="openEndpoint(row.id)">添加端点</el-button>
                  </div>
                </template>
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="渠道名称" min-width="200">
          <template #default="{ row }">
            <div class="cell-main">{{ row.name }}</div>
            <div class="cell-sub">{{ row.remark || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="供应商" width="130">
          <template #default="{ row }">
            <div>{{ row.provider }}</div>
            <div class="cell-sub">{{ row.region || '未设置区域' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="协议端点" width="150">
          <template #default="{ row }">
            <div>{{ row.endpoint_count }} 个端点</div>
            <div class="cell-sub">
              <template v-if="row.protocols.length">
                <el-tag v-for="p in row.protocols" :key="p" size="small" class="cap-tag">
                  {{ protocolLabel(p) }}
                </el-tag>
              </template>
              <span v-else>未配置端点</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="上游限额" min-width="180">
          <template #default="{ row }">
            <span v-if="row.account_rpm_limit || row.account_tpm_limit">
              {{ row.account_rpm_limit ? `RPM ${row.account_rpm_limit}` : '' }}
              {{ row.account_tpm_limit ? ` · TPM ${row.account_tpm_limit}` : '' }}
            </span>
            <span v-else class="cell-sub">未设置</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status ? 'success' : 'info'">{{ row.status ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="默认权重/优先级" width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.default_weight }} / {{ row.default_priority }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" align="right">
          <template #default="{ row }">
            <el-button link size="small" @click.stop="openChannel(row)">编辑</el-button>
            <el-button link size="small" type="danger" @click.stop="removeChannel(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50, 100]"
        layout="total, sizes, prev, pager, next"
        background
        style="margin-top: 12px; justify-content: flex-end"
        @current-change="load"
        @size-change="load"
      />
    </el-card>

    <el-drawer
      v-model="channelDrawer"
      :title="editingChannelId ? '编辑渠道' : '新建渠道'"
      size="560px"
    >
      <ProForm
        v-model="channelForm"
        :fields="channelFields"
        :mode="editingChannelId ? 'edit' : 'create'"
        :submit-loading="savingChannel"
        submit-text="确定"
        @submit="submitChannel"
        @cancel="channelDrawer = false"
      />
    </el-drawer>

    <el-drawer
      v-model="endpointDrawer"
      :title="editingEndpointId ? '编辑协议端点' : '添加协议端点'"
      size="560px"
    >
      <ProForm
        v-model="endpointForm"
        :fields="endpointFields"
        :mode="editingEndpointId ? 'edit' : 'create'"
        :submit-loading="savingEndpoint"
        submit-text="确定"
        @submit="submitEndpoint"
        @cancel="endpointDrawer = false"
      >
        <template #capabilities>
          <el-checkbox-group v-model="endpointForm.capabilities">
            <el-checkbox v-for="cap in CAPABILITY_OPTIONS" :key="cap.value" :value="cap.value">
              {{ cap.label }}
            </el-checkbox>
          </el-checkbox-group>
        </template>
        <template #headers>
          <div class="header-list">
            <div v-for="(row, index) in headerRows" :key="index" class="header-row">
              <el-input v-model="row.key" placeholder="Header-Name" />
              <el-input v-model="row.value" placeholder="value" />
              <el-button link type="danger" @click="removeHeaderRow(index)">移除</el-button>
            </div>
            <el-button size="small" @click="addHeaderRow">添加请求头</el-button>
          </div>
        </template>
      </ProForm>
    </el-drawer>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  justify-content: space-between;
  margin-bottom: 12px;
}
.toolbar-left {
  display: flex;
  gap: 8px;
}
.endpoint-panel {
  padding: 8px 16px 12px;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.panel-title {
  font-weight: 600;
}
.cell-main {
  font-weight: 500;
}
.cell-sub {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.mono {
  font-family: ui-monospace, Menlo, monospace;
  font-size: 12px;
  margin-left: 6px;
}
.cap-tag {
  margin-right: 4px;
}
.header-row {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: 8px;
  margin-bottom: 8px;
}
.empty-panel {
  padding: 14px;
  text-align: center;
  color: var(--el-text-color-secondary);
}
</style>
