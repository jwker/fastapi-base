<script setup lang="ts">
defineOptions({ name: 'ModelList' })
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ProForm, { type ProFormField } from '@/components/ProForm.vue'
import { channelApi, modelApi } from '@/api'
import {
  CAPABILITY_LABELS,
  CAPABILITY_OPTIONS,
  MODALITY_LABELS,
  MODALITY_OPTIONS,
  PROTOCOL_LABELS,
} from '@/constants/gateway'
import type {
  GatewayBindingRecord,
  GatewayEndpointRecord,
  GatewayModelDetail,
  GatewayModelRecord,
} from '@/types'

function protocolLabel(value: string) {
  return PROTOCOL_LABELS[value as keyof typeof PROTOCOL_LABELS] ?? value
}
function modalityLabel(value: string) {
  return MODALITY_LABELS[value as keyof typeof MODALITY_LABELS] ?? value
}
function capabilityLabel(value: string) {
  return CAPABILITY_LABELS[value as keyof typeof CAPABILITY_LABELS] ?? value
}

const loading = ref(false)
const items = ref<GatewayModelRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const keyword = ref('')

async function load() {
  loading.value = true
  try {
    const res = await modelApi.list({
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

function money(value: unknown): string {
  return `$${Number(value).toFixed(2)}`
}

function priceRangeText(model: GatewayModelRecord): string {
  const range = model.price_range
  if (!range) return '—'
  const format = (min: unknown, max: unknown) =>
    Number(min) === Number(max) ? money(min) : `${money(min)}–${money(max)}`
  return `入 ${format(range.input_min, range.input_max)} / 出 ${format(
    range.output_min,
    range.output_max,
  )}`
}

// ---------- 端点选项 ----------
const endpointOptions = ref<Array<GatewayEndpointRecord & { channel_name: string }>>([])
async function loadEndpointOptions() {
  const channels = await channelApi.list({ page: 1, page_size: 100 })
  const options: Array<GatewayEndpointRecord & { channel_name: string }> = []
  for (const channel of channels.data.items) {
    const endpoints = await channelApi.endpoints(channel.id)
    for (const endpoint of endpoints.data) {
      options.push({ ...endpoint, channel_name: channel.name })
    }
  }
  endpointOptions.value = options
}

// ---------- 模型表单 ----------
const modelDrawer = ref(false)
const editingModelId = ref<number | null>(null)
const savingModel = ref(false)
const modelForm = reactive({
  name: '',
  display_name: '',
  context_window: 128000,
  modality: ['text'] as string[],
  capabilities: ['stream'] as string[],
  default_input_price: null as number | null,
  default_output_price: null as number | null,
  description: '',
  status: 1,
})

const modelFields = computed<ProFormField[]>(() => [
  { prop: 'name', label: '对外模型名', required: true, placeholder: '请输入对外模型名' },
  { prop: 'display_name', label: '展示名称', placeholder: '请输入展示名称' },
  { prop: 'context_window', label: '上下文长度', required: true, placeholder: '请输入上下文长度' },
  { prop: 'modality', label: '模态', type: 'slot', slot: 'modality' },
  { prop: 'capabilities', label: '能力', type: 'slot', slot: 'capabilities' },
  { prop: 'default_input_price', label: '默认输入价格', placeholder: '请输入默认输入价格' },
  { prop: 'default_output_price', label: '默认输出价格', placeholder: '请输入默认输出价格' },
  { prop: 'description', label: '描述', type: 'textarea', rows: 2 },
  {
    prop: 'status',
    label: '状态',
    type: 'switch',
    activeValue: 1,
    inactiveValue: 0,
    activeText: '启用',
    inactiveText: '停用',
  },
])

function openModel(row?: GatewayModelRecord) {
  editingModelId.value = row?.id ?? null
  Object.assign(modelForm, {
    name: row?.name ?? '',
    display_name: row?.display_name ?? '',
    context_window: row?.context_window ?? 128000,
    modality: [...(row?.modality ?? ['text'])],
    capabilities: [...(row?.capabilities ?? ['stream'])],
    default_input_price: row?.default_input_price != null ? Number(row.default_input_price) : null,
    default_output_price:
      row?.default_output_price != null ? Number(row.default_output_price) : null,
    description: row?.description ?? '',
    status: row?.status ?? 1,
  })
  modelDrawer.value = true
}

function nullableNumber(value: unknown): number | null {
  if (value === '' || value === null || value === undefined) return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

async function submitModel() {
  savingModel.value = true
  try {
    const payload = {
      name: modelForm.name,
      display_name: modelForm.display_name || null,
      context_window: Number(modelForm.context_window),
      modality: modelForm.modality,
      capabilities: modelForm.capabilities,
      default_input_price: nullableNumber(modelForm.default_input_price),
      default_output_price: nullableNumber(modelForm.default_output_price),
      description: modelForm.description || null,
      status: modelForm.status,
    }
    if (editingModelId.value) {
      await modelApi.update(editingModelId.value, payload as any)
      ElMessage.success('模型已保存')
    } else {
      await modelApi.create(payload as any)
      ElMessage.success('模型已创建')
    }
    modelDrawer.value = false
    await load()
  } finally {
    savingModel.value = false
  }
}

// ---------- 模型详情与绑定 ----------
const detailDrawer = ref(false)
const detail = ref<GatewayModelDetail | null>(null)

async function openDetail(row: GatewayModelRecord) {
  const res = await modelApi.detail(row.id)
  detail.value = res.data
  detailDrawer.value = true
}

const bindingDrawer = ref(false)
const editingBindingId = ref<number | null>(null)
const savingBinding = ref(false)
const bindingForm = reactive({
  endpoint_id: null as number | null,
  upstream_model_id: '',
  input_price: null as number | null,
  output_price: null as number | null,
  cache_read_price: null as number | null,
  cache_write_price: null as number | null,
  reasoning_price: null as number | null,
  weight: 100,
  priority: 100,
  status: 1,
})

const currentModelBindings = computed<GatewayBindingRecord[]>(() => detail.value?.bindings ?? [])

const availableEndpoints = computed(() => {
  const current = editingBindingId.value
    ? currentModelBindings.value.find((binding) => binding.id === editingBindingId.value)
    : null
  return endpointOptions.value.filter(
    (endpoint) => endpoint.enabled || endpoint.id === current?.endpoint_id,
  )
})

const bindingFields = computed<ProFormField[]>(() => [
  {
    prop: 'endpoint_id',
    label: '协议端点',
    type: 'select',
    required: true,
    placeholder: '请选择启用的端点',
    options: availableEndpoints.value.map((endpoint) => ({
      label: `${endpoint.channel_name} · ${endpoint.id} · ${protocolLabel(endpoint.protocol)}${
        endpoint.enabled ? '' : '（已停用）'
      }`,
      value: endpoint.id,
    })),
  },
  { prop: 'upstream_model_id', label: '上游模型 ID', required: true, placeholder: '请输入上游模型 ID' },
  { prop: 'input_price', label: '输入价格', required: true, placeholder: '请输入输入价格' },
  { prop: 'output_price', label: '输出价格', required: true, placeholder: '请输入输出价格' },
  { prop: 'cache_read_price', label: '缓存读价格', placeholder: '请输入缓存读价格' },
  { prop: 'cache_write_price', label: '缓存写价格', placeholder: '请输入缓存写价格' },
  { prop: 'reasoning_price', label: '推理价格', placeholder: '请输入推理价格' },
  { prop: 'weight', label: '权重', required: true, placeholder: '请输入权重' },
  { prop: 'priority', label: '端点优先级', required: true, placeholder: '请输入端点优先级' },
  {
    prop: 'status',
    label: '状态',
    type: 'switch',
    activeValue: 1,
    inactiveValue: 0,
    activeText: '启用',
    inactiveText: '停用',
  },
])

function openBinding(binding?: GatewayBindingRecord) {
  editingBindingId.value = binding?.id ?? null
  Object.assign(bindingForm, {
    endpoint_id: binding?.endpoint_id ?? availableEndpoints.value[0]?.id ?? null,
    upstream_model_id: binding?.upstream_model_id ?? '',
    input_price: binding?.input_price != null ? Number(binding.input_price) : null,
    output_price: binding?.output_price != null ? Number(binding.output_price) : null,
    cache_read_price:
      binding?.cache_read_price != null ? Number(binding.cache_read_price) : null,
    cache_write_price:
      binding?.cache_write_price != null ? Number(binding.cache_write_price) : null,
    reasoning_price: binding?.reasoning_price != null ? Number(binding.reasoning_price) : null,
    weight: binding?.weight ?? 100,
    priority: binding?.priority ?? 100,
    status: binding?.status ?? 1,
  })
  bindingDrawer.value = true
}

async function submitBinding() {
  if (!detail.value) return
  savingBinding.value = true
  try {
    const payload = {
      endpoint_id: bindingForm.endpoint_id,
      upstream_model_id: bindingForm.upstream_model_id,
      input_price: Number(bindingForm.input_price),
      output_price: Number(bindingForm.output_price),
      cache_read_price: nullableNumber(bindingForm.cache_read_price),
      cache_write_price: nullableNumber(bindingForm.cache_write_price),
      reasoning_price: nullableNumber(bindingForm.reasoning_price),
      weight: Number(bindingForm.weight),
      priority: Number(bindingForm.priority),
      status: bindingForm.status,
    }
    if (editingBindingId.value) {
      await modelApi.updateBinding(editingBindingId.value, payload as any)
      ElMessage.success('绑定已保存')
    } else {
      await modelApi.createBinding(detail.value.id, payload as any)
      ElMessage.success('绑定已添加')
    }
    bindingDrawer.value = false
    await openDetail({ id: detail.value.id } as GatewayModelRecord)
    await load()
  } finally {
    savingBinding.value = false
  }
}

async function removeBinding(binding: GatewayBindingRecord) {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm('确定删除该模型绑定？', '删除绑定', { type: 'warning' })
  } catch {
    return
  }
  await modelApi.removeBinding(binding.id)
  ElMessage.success('绑定已删除')
  await openDetail({ id: detail.value.id } as GatewayModelRecord)
  await load()
}

async function removeModel(row: GatewayModelRecord) {
  try {
    await ElMessageBox.confirm(
      `确定删除模型「${row.name}」？该操作会级联删除它的全部绑定。`,
      '删除模型',
      { type: 'warning' },
    )
  } catch {
    return
  }
  await modelApi.remove(row.id)
  ElMessage.success('模型已删除')
  detailDrawer.value = false
  await load()
}

onMounted(() => {
  load()
  loadEndpointOptions()
})
</script>

<template>
  <div class="page-container">
    <h2 class="page-title">模型与绑定</h2>
    <el-card shadow="never">
      <div class="toolbar">
        <div class="toolbar-left">
          <el-input
            v-model="keyword"
            placeholder="搜索模型名"
            clearable
            style="width: 260px"
            @keyup.enter="load"
            @clear="load"
          />
          <el-button type="primary" @click="load">查询</el-button>
          <el-button @click="keyword = ''; load()">重置</el-button>
        </div>
        <el-button type="primary" @click="openModel()">新建模型</el-button>
      </div>

      <el-table v-loading="loading" :data="items" row-key="id" @row-click="openDetail">
        <el-table-column label="对外模型名" min-width="180">
          <template #default="{ row }">
            <div class="cell-main">{{ row.name }}</div>
            <div class="cell-sub">{{ row.display_name || '未设置展示名称' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="协议" width="160">
          <template #default="{ row }">
            <el-tag
              v-for="p in row.protocols"
              :key="p"
              size="small"
              :type="p === 'openai' ? 'primary' : 'warning'"
              class="cap-tag"
            >
              {{ protocolLabel(p) }}
            </el-tag>
            <span v-if="!row.protocols.length" class="cell-sub">—</span>
          </template>
        </el-table-column>
        <el-table-column label="上下文 / 模态" width="160">
          <template #default="{ row }">
            <div>{{ row.context_window }} tokens</div>
            <div class="cell-sub">
              {{ row.modality.map((m: string) => modalityLabel(m)).join('、') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="能力" min-width="180">
          <template #default="{ row }">
            <el-tag v-for="cap in row.capabilities" :key="cap" size="small" class="cap-tag">
              {{ capabilityLabel(cap) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="绑定端点" min-width="260">
          <template #default="{ row }">
            <div v-for="binding in row.bindings" :key="binding.id" class="binding-line">
              {{ binding.endpoint_label }} → {{ binding.upstream_model_id }}
            </div>
            <span v-if="!row.bindings.length" class="cell-sub">未配置绑定</span>
          </template>
        </el-table-column>
        <el-table-column label="价格区间" width="180">
          <template #default="{ row }">
            <span class="mono">{{ priceRangeText(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag :type="row.status ? 'success' : 'info'">{{ row.status ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" align="right">
          <template #default="{ row }">
            <el-button link size="small" @click.stop="openModel(row)">编辑</el-button>
            <el-button link size="small" type="danger" @click.stop="removeModel(row)">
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

    <el-drawer v-model="modelDrawer" :title="editingModelId ? '编辑模型' : '新建模型'" size="560px">
      <ProForm
        v-model="modelForm"
        :fields="modelFields"
        :mode="editingModelId ? 'edit' : 'create'"
        :submit-loading="savingModel"
        @submit="submitModel"
        @cancel="modelDrawer = false"
      >
        <template #modality>
          <el-checkbox-group v-model="modelForm.modality">
            <el-checkbox v-for="item in MODALITY_OPTIONS" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-checkbox>
          </el-checkbox-group>
        </template>
        <template #capabilities>
          <el-checkbox-group v-model="modelForm.capabilities">
            <el-checkbox v-for="item in CAPABILITY_OPTIONS" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-checkbox>
          </el-checkbox-group>
        </template>
      </ProForm>
    </el-drawer>

    <el-drawer v-model="detailDrawer" :title="`模型详情 · ${detail?.name ?? ''}`" size="820px">
      <template v-if="detail">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="对外模型名">{{ detail.name }}</el-descriptions-item>
          <el-descriptions-item label="展示名称">{{ detail.display_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="上下文长度">
            {{ detail.context_window }} tokens
          </el-descriptions-item>
          <el-descriptions-item label="状态">{{ detail.status ? '启用' : '停用' }}</el-descriptions-item>
        </el-descriptions>

        <div class="detail-head">
          <span class="panel-title">模型绑定</span>
          <el-button type="primary" size="small" @click="openBinding()">新增绑定</el-button>
        </div>
        <el-table :data="detail.bindings" size="small">
          <el-table-column label="端点" min-width="220">
            <template #default="{ row }">
              <div class="mono">{{ row.endpoint_label }}</div>
              <div class="cell-sub">{{ protocolLabel(row.protocol) }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="upstream_model_id" label="上游模型 ID" min-width="160" />
          <el-table-column label="输入" width="90">
            <template #default="{ row }">{{ money(row.input_price) }}</template>
          </el-table-column>
          <el-table-column label="输出" width="90">
            <template #default="{ row }">{{ money(row.output_price) }}</template>
          </el-table-column>
          <el-table-column prop="weight" label="权重" width="70" />
          <el-table-column prop="priority" label="优先级" width="80" />
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status ? 'success' : 'info'">
                {{ row.status ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" align="right">
            <template #default="{ row }">
              <el-button link size="small" @click="openBinding(row)">编辑</el-button>
              <el-button link size="small" type="danger" @click="removeBinding(row)">
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </el-drawer>

    <el-drawer
      v-model="bindingDrawer"
      :title="editingBindingId ? '编辑模型绑定' : '新增模型绑定'"
      size="620px"
    >
      <div v-if="!availableEndpoints.length" class="hint">
        没有启用的协议端点，请先在“渠道与端点”页面启用端点。
      </div>
      <ProForm
        v-model="bindingForm"
        :fields="bindingFields"
        :mode="editingBindingId ? 'edit' : 'create'"
        :submit-loading="savingBinding"
        @submit="submitBinding"
        @cancel="bindingDrawer = false"
      />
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
}
.cap-tag {
  margin-right: 4px;
  margin-bottom: 2px;
}
.binding-line {
  font-size: 12px;
  line-height: 1.6;
  font-family: ui-monospace, Menlo, monospace;
}
.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 18px 0 10px;
}
.panel-title {
  font-weight: 600;
}
.hint {
  margin-bottom: 12px;
  color: var(--el-color-warning);
}
</style>
