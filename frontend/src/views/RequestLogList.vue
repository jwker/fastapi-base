<script setup lang="ts">
defineOptions({ name: 'RequestLogList' })
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { logApi } from '@/api'
import { PROTOCOL_LABELS, PROTOCOL_OPTIONS } from '@/constants/gateway'
import type { GatewayProtocol, GatewayRequestLogRecord } from '@/types'

function protocolLabel(value: string) {
  return PROTOCOL_LABELS[value as keyof typeof PROTOCOL_LABELS] ?? value
}

function pad(value: number) {
  return String(value).padStart(2, '0')
}

function toLocalInput(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`
}

const now = new Date()
const filters = reactive({
  start: toLocalInput(new Date(now.getTime() - 60 * 60 * 1000)),
  end: toLocalInput(now),
  protocol: '' as GatewayProtocol | '',
  status_code: null as number | null,
  model_name: '',
  user_id: null as number | null,
  virtual_key_id: null as number | null,
  request_id: '',
  endpoint_id: null as number | null,
})

const loading = ref(false)
const items = ref<GatewayRequestLogRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)

function numberOrUndefined(value: number | string | null | undefined) {
  if (value === null || value === undefined || value === '') return undefined
  const num = Number(value)
  return Number.isFinite(num) ? num : undefined
}

async function load() {
  loading.value = true
  try {
    const res = await logApi.list({
      page: page.value,
      page_size: pageSize.value,
      start: filters.start || undefined,
      end: filters.end || undefined,
      protocol: filters.protocol || undefined,
      status_code: numberOrUndefined(filters.status_code),
      model_name: filters.model_name || undefined,
      user_id: numberOrUndefined(filters.user_id),
      virtual_key_id: numberOrUndefined(filters.virtual_key_id),
      request_id: filters.request_id || undefined,
      endpoint_id: numberOrUndefined(filters.endpoint_id),
    })
    items.value = res.data.items
    total.value = res.data.total
  } finally {
    loading.value = false
  }
}

function reset() {
  const current = new Date()
  Object.assign(filters, {
    start: toLocalInput(new Date(current.getTime() - 60 * 60 * 1000)),
    end: toLocalInput(current),
    protocol: '',
    status_code: null,
    model_name: '',
    user_id: null,
    virtual_key_id: null,
    request_id: '',
    endpoint_id: null,
  })
  page.value = 1
  load()
}

// ---------- 详情 ----------
const drawer = ref(false)
const detail = ref<GatewayRequestLogRecord | null>(null)

async function openDetail(row: GatewayRequestLogRecord) {
  const res = await logApi.detail(row.request_id)
  detail.value = res.data
  drawer.value = true
}

async function copyRequestId(requestId: string) {
  await navigator.clipboard.writeText(requestId)
  ElMessage.success('请求 ID 已复制')
}

function fmtCost(value: unknown) {
  return `$${Number(value || 0).toFixed(6)}`
}

function fmtTime(value: string) {
  return new Date(value).toLocaleString()
}

function statusType(code: number) {
  if (code < 300) return 'success'
  if (code === 429 || code < 500) return 'warning'
  return 'danger'
}

onMounted(load)
</script>

<template>
  <div class="page-container">
    <h2 class="page-title">请求日志</h2>
    <el-card shadow="never">
      <div class="filter-grid">
        <label>开始时间<el-input v-model="filters.start" type="datetime-local" /></label>
        <label>结束时间<el-input v-model="filters.end" type="datetime-local" /></label>
        <label>
          入口协议
          <el-select v-model="filters.protocol" clearable placeholder="全部协议">
            <el-option
              v-for="item in PROTOCOL_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </label>
        <label>状态码<el-input v-model.number="filters.status_code" type="number" placeholder="如 429" /></label>
        <label>逻辑模型<el-input v-model="filters.model_name" placeholder="如 gpt-4o" /></label>
        <label>用户 ID<el-input v-model.number="filters.user_id" type="number" /></label>
        <label>虚拟密钥 ID<el-input v-model.number="filters.virtual_key_id" type="number" /></label>
        <label>请求 ID<el-input v-model="filters.request_id" placeholder="req_..." /></label>
        <label>协议端点 ID<el-input v-model.number="filters.endpoint_id" type="number" /></label>
        <div class="filter-actions">
          <el-button type="primary" @click="page = 1; load()">查询</el-button>
          <el-button @click="reset">重置</el-button>
        </div>
      </div>

      <el-table v-loading="loading" :data="items" row-key="id" @row-click="openDetail">
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="请求 ID" min-width="180">
          <template #default="{ row }">
            <span class="mono">{{ row.request_id }}</span>
            <el-button
              link
              size="small"
              :data-copy="row.request_id"
              @click.stop="copyRequestId(row.request_id)"
            >
              复制
            </el-button>
          </template>
        </el-table-column>
        <el-table-column label="协议" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.protocol === 'openai' ? 'primary' : 'warning'">
              {{ protocolLabel(row.protocol) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="模型" min-width="150">
          <template #default="{ row }">
            <div>{{ row.model_name || '—' }}</div>
            <div class="cell-sub">{{ row.request_path }}</div>
          </template>
        </el-table-column>
        <el-table-column label="用户 / 密钥" min-width="150">
          <template #default="{ row }">
            <div>{{ row.username || '—' }}</div>
            <div class="cell-sub mono">
              {{ row.key_prefix ? `${row.key_prefix}…${row.key_last4}` : '—' }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="端点" min-width="150">
          <template #default="{ row }">
            <div class="mono">{{ row.endpoint_label || '—' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status_code)">{{ row.status_code }}</el-tag>
            <div v-if="row.error_code" class="cell-sub danger">{{ row.error_code }}</div>
          </template>
        </el-table-column>
        <el-table-column label="延迟" width="110">
          <template #default="{ row }">
            {{ row.latency_ms }} ms
            <div v-if="row.first_token_ms !== null" class="cell-sub">
              首 {{ row.first_token_ms }} ms
            </div>
          </template>
        </el-table-column>
        <el-table-column label="Token" width="110">
          <template #default="{ row }">
            <div>{{ row.total_tokens }}</div>
            <div v-if="row.total_tokens" class="cell-sub">
              入 {{ row.input_tokens }} · 出 {{ row.output_tokens }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="成本" width="120">
          <template #default="{ row }">{{ fmtCost(row.cost_usd) }}</template>
        </el-table-column>
        <el-table-column prop="retry_count" label="重试" width="70" />
        <el-table-column label="缓存" width="90">
          <template #default>
            <el-tag size="small" type="info">未命中</el-tag>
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
        @size-change="page = 1; load()"
      />
    </el-card>

    <el-drawer v-model="drawer" title="请求日志详情" size="760px">
      <template v-if="detail">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="请求 ID">
            <span class="mono">{{ detail.request_id }}</span>
            <el-button link size="small" :data-copy="detail.request_id" @click="copyRequestId(detail.request_id)">
              复制
            </el-button>
          </el-descriptions-item>
          <el-descriptions-item label="时间">{{ fmtTime(detail.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="请求路径">{{ detail.request_path }}</el-descriptions-item>
          <el-descriptions-item label="入口协议">
            {{ protocolLabel(detail.protocol) }}
          </el-descriptions-item>
          <el-descriptions-item label="用户">
            {{ detail.username || '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="虚拟密钥">
            {{ detail.key_prefix ? `${detail.key_prefix}…${detail.key_last4}` : '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="模型">{{ detail.model_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="端点">{{ detail.endpoint_label || '—' }}</el-descriptions-item>
          <el-descriptions-item label="状态码">{{ detail.status_code }}</el-descriptions-item>
          <el-descriptions-item label="上游状态码">
            {{ detail.upstream_status_code ?? '未调用上游' }}
          </el-descriptions-item>
          <el-descriptions-item label="总延迟">{{ detail.latency_ms }} ms</el-descriptions-item>
          <el-descriptions-item label="首 Token 延迟">
            {{ detail.first_token_ms ?? '—' }}
          </el-descriptions-item>
        </el-descriptions>

        <h3>Token 用量</h3>
        <div class="token-grid">
          <div><span>输入</span><b>{{ detail.input_tokens }}</b></div>
          <div><span>输出</span><b>{{ detail.output_tokens }}</b></div>
          <div><span>缓存读</span><b>{{ detail.cache_read_tokens }}</b></div>
          <div><span>缓存写</span><b>{{ detail.cache_write_tokens }}</b></div>
          <div><span>推理</span><b>{{ detail.reasoning_tokens }}</b></div>
          <div><span>总计</span><b>{{ detail.total_tokens }}</b></div>
        </div>

        <h3>成本</h3>
        <p>{{ fmtCost(detail.cost_usd) }} USD</p>
        <p v-if="detail.usage_missing" class="warn">上游未返回 usage，成本记为 0。</p>
        <p v-if="detail.price_missing" class="warn">绑定价格缺失，成本记为 0。</p>

        <h3>路由决策</h3>
        <p>候选端点：{{ detail.route_decision?.candidates?.join('、') || '—' }}</p>
        <p>选择原因：{{ detail.route_decision?.reason || '—' }}</p>
        <h4>尝试明细</h4>
        <el-table :data="detail.route_decision?.attempts || []" size="small">
          <el-table-column prop="endpoint_id" label="端点" width="100" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column prop="error" label="错误" min-width="140" />
          <el-table-column prop="latency_ms" label="耗时(ms)" width="100" />
          <el-table-column prop="result" label="结果" min-width="150" />
        </el-table>

        <h3>错误详情</h3>
        <p v-if="detail.error_code || detail.error_message">
          错误码：{{ detail.error_code || '—' }}；信息：{{ detail.error_message || '—' }}
        </p>
        <p v-else class="cell-sub">本次请求没有错误。</p>

        <h3>请求体和响应体</h3>
        <el-alert
          type="info"
          :closable="false"
          title="P0 不记录请求体和响应体。P1 开启正文记录后展示脱敏内容。"
        />
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.filter-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-bottom: 12px;
}
.filter-grid label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  min-width: 150px;
}
.filter-actions {
  display: flex;
  gap: 8px;
}
.mono {
  font-family: ui-monospace, Menlo, monospace;
  font-size: 12px;
}
.cell-sub {
  color: var(--el-text-color-secondary);
  font-size: 11px;
}
.cell-sub.danger {
  color: var(--el-color-danger);
}
.token-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.token-grid > div {
  display: flex;
  justify-content: space-between;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 8px 10px;
}
.warn {
  color: var(--el-color-warning);
}
</style>
