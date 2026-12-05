<script setup lang="ts">
defineOptions({ name: 'UsageList' })
import { onMounted, reactive, ref } from 'vue'
import { channelApi, keyApi, modelApi, usageApi, userApi } from '@/api'
import type {
  GatewayChannelListItem,
  GatewayModelRecord,
  GatewayUsageByChannel,
  GatewayUsageByKey,
  GatewayUsageByModel,
  GatewayUsageByUser,
  GatewayUsageSummary,
  GatewayVirtualKeyRecord,
  UserRecord,
} from '@/types'

function pad(value: number) {
  return String(value).padStart(2, '0')
}

function firstOfMonth() {
  const now = new Date()
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-01`
}

function today() {
  const now = new Date()
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

const filters = reactive({
  start_date: firstOfMonth(),
  end_date: today(),
  user_id: null as number | null,
  virtual_key_id: null as number | null,
  model_id: null as number | null,
  channel_id: null as number | null,
})

const users = ref<UserRecord[]>([])
const keys = ref<GatewayVirtualKeyRecord[]>([])
const models = ref<GatewayModelRecord[]>([])
const channels = ref<GatewayChannelListItem[]>([])

const loading = ref(false)
const summary = ref<GatewayUsageSummary>({
  request_count: 0,
  error_count: 0,
  input_tokens: 0,
  output_tokens: 0,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  reasoning_tokens: 0,
  total_tokens: 0,
  cost_usd: 0,
})
const byUser = ref<GatewayUsageByUser[]>([])
const byModel = ref<GatewayUsageByModel[]>([])
const byChannel = ref<GatewayUsageByChannel[]>([])
const byKey = ref<GatewayUsageByKey[]>([])

function query() {
  return {
    start_date: filters.start_date,
    end_date: filters.end_date,
    user_id: filters.user_id ?? undefined,
    virtual_key_id: filters.virtual_key_id ?? undefined,
    model_id: filters.model_id ?? undefined,
    channel_id: filters.channel_id ?? undefined,
  }
}

async function loadAll() {
  loading.value = true
  try {
    const [summaryRes, userRes, modelRes, channelRes, keyRes] = await Promise.all([
      usageApi.summary(query()),
      usageApi.byUser(query()),
      usageApi.byModel(query()),
      usageApi.byChannel(query()),
      usageApi.byKey(query()),
    ])
    summary.value = summaryRes.data
    byUser.value = userRes.data
    byModel.value = modelRes.data
    byChannel.value = channelRes.data
    byKey.value = keyRes.data
  } finally {
    loading.value = false
  }
}

async function loadOptions() {
  const [userRes, keyRes, modelRes, channelRes] = await Promise.all([
    userApi.list({ page: 1, page_size: 100 }),
    keyApi.list({ page: 1, page_size: 100 }),
    modelApi.list({ page: 1, page_size: 100 }),
    channelApi.list({ page: 1, page_size: 100 }),
  ])
  users.value = userRes.data.items
  keys.value = keyRes.data.items
  models.value = modelRes.data.items
  channels.value = channelRes.data.items
}

function reset() {
  Object.assign(filters, {
    start_date: firstOfMonth(),
    end_date: today(),
    user_id: null,
    virtual_key_id: null,
    model_id: null,
    channel_id: null,
  })
  loadAll()
}

function fmt(value: unknown) {
  return Number(value || 0).toLocaleString('en-US')
}

function usd(value: unknown) {
  return `$${Number(value || 0).toFixed(6)}`
}

onMounted(() => {
  loadAll()
  loadOptions()
})
</script>

<template>
  <div v-loading="loading" class="page-container usage-page">
    <h2 class="page-title">用量与成本</h2>
    <el-card shadow="never" class="filter-card">
      <div class="filter-row">
        <label>开始日期<el-input v-model="filters.start_date" type="date" /></label>
        <label>结束日期<el-input v-model="filters.end_date" type="date" /></label>
        <label>
          用户
          <el-select v-model="filters.user_id" clearable placeholder="全部用户">
            <el-option
              v-for="user in users"
              :key="user.id"
              :label="user.nickname || user.username"
              :value="user.id"
            />
          </el-select>
        </label>
        <label>
          虚拟密钥
          <el-select v-model="filters.virtual_key_id" clearable placeholder="全部密钥">
            <el-option
              v-for="key in keys"
              :key="key.id"
              :label="key.name"
              :value="key.id"
            />
          </el-select>
        </label>
        <label>
          模型
          <el-select v-model="filters.model_id" clearable placeholder="全部模型">
            <el-option
              v-for="model in models"
              :key="model.id"
              :label="model.name"
              :value="model.id"
            />
          </el-select>
        </label>
        <label>
          渠道
          <el-select v-model="filters.channel_id" clearable placeholder="全部渠道">
            <el-option
              v-for="channel in channels"
              :key="channel.id"
              :label="channel.name"
              :value="channel.id"
            />
          </el-select>
        </label>
        <div class="filter-actions">
          <el-button type="primary" @click="loadAll">查询</el-button>
          <el-button @click="reset">重置</el-button>
        </div>
      </div>
    </el-card>

    <div class="metric-grid">
      <div class="metric"><div class="metric-key">请求数</div><div class="metric-val">{{ fmt(summary.request_count) }}</div></div>
      <div class="metric"><div class="metric-key">错误数</div><div class="metric-val">{{ fmt(summary.error_count) }}</div></div>
      <div class="metric"><div class="metric-key">输入 Token</div><div class="metric-val">{{ fmt(summary.input_tokens) }}</div></div>
      <div class="metric"><div class="metric-key">输出 Token</div><div class="metric-val">{{ fmt(summary.output_tokens) }}</div></div>
      <div class="metric"><div class="metric-key">缓存读 Token</div><div class="metric-val">{{ fmt(summary.cache_read_tokens) }}</div></div>
      <div class="metric"><div class="metric-key">缓存写 Token</div><div class="metric-val">{{ fmt(summary.cache_write_tokens) }}</div></div>
      <div class="metric"><div class="metric-key">推理 Token</div><div class="metric-val">{{ fmt(summary.reasoning_tokens) }}</div></div>
      <div class="metric"><div class="metric-key">总成本</div><div class="metric-val">{{ usd(summary.cost_usd) }}</div></div>
    </div>

    <div class="usage-grid">
      <el-card shadow="never">
        <template #header><span>按用户归集</span></template>
        <el-table :data="byUser" size="small">
          <el-table-column label="用户" min-width="120">
            <template #default="{ row }">{{ row.nickname || row.username || '—' }}</template>
          </el-table-column>
          <el-table-column label="角色" min-width="100">
            <template #default="{ row }">{{ row.roles.join('、') || '—' }}</template>
          </el-table-column>
          <el-table-column prop="key_count" label="密钥数" width="80" />
          <el-table-column prop="request_count" label="请求数" width="80" />
          <el-table-column prop="total_tokens" label="Token" width="100" />
          <el-table-column label="成本" width="120">
            <template #default="{ row }">{{ usd(row.cost_usd) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header><span>按模型归集</span></template>
        <el-table :data="byModel" size="small">
          <el-table-column prop="model_name" label="模型" min-width="140" />
          <el-table-column prop="request_count" label="请求数" width="90" />
          <el-table-column prop="total_tokens" label="Token" width="110" />
          <el-table-column label="成本" width="130">
            <template #default="{ row }">{{ usd(row.cost_usd) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header><span>按渠道归集</span></template>
        <el-table :data="byChannel" size="small">
          <el-table-column prop="channel_name" label="渠道" min-width="140" />
          <el-table-column prop="request_count" label="请求数" width="90" />
          <el-table-column prop="total_tokens" label="Token" width="110" />
          <el-table-column label="成本" width="130">
            <template #default="{ row }">{{ usd(row.cost_usd) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header><span>按密钥归集</span></template>
        <el-table :data="byKey" size="small">
          <el-table-column label="密钥" min-width="160">
            <template #default="{ row }">
              <div>{{ row.key_name }}</div>
              <div class="cell-sub">{{ row.key_prefix }}…{{ row.key_last4 }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="owner_username" label="归属用户" min-width="110" />
          <el-table-column prop="request_count" label="请求数" width="90" />
          <el-table-column prop="total_tokens" label="Token" width="100" />
          <el-table-column label="成本" width="130">
            <template #default="{ row }">{{ usd(row.cost_usd) }}</template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>
  </div>
</template>

<style scoped>
.usage-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}
.filter-row label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.filter-actions {
  display: flex;
  gap: 8px;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metric {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 14px;
}
.metric-key {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.metric-val {
  margin-top: 6px;
  font-size: 20px;
  font-weight: 650;
}
.usage-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.cell-sub {
  color: var(--el-text-color-secondary);
  font-size: 11px;
}
</style>
