<script setup lang="ts">
defineOptions({ name: 'VirtualKeyList' })
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ProForm, { type ProFormField } from '@/components/ProForm.vue'
import { keyApi, userApi } from '@/api'
import {
  EFFECTIVE_KEY_STATUS_LABELS,
  PROTOCOL_LABELS,
  PROTOCOL_OPTIONS,
} from '@/constants/gateway'
import type { GatewayVirtualKeyRecord, UserRecord } from '@/types'

function protocolLabel(value: string) {
  return PROTOCOL_LABELS[value as keyof typeof PROTOCOL_LABELS] ?? value
}
function keyStatusLabel(value: string) {
  return EFFECTIVE_KEY_STATUS_LABELS[value as keyof typeof EFFECTIVE_KEY_STATUS_LABELS] ?? value
}

const loading = ref(false)
const items = ref<GatewayVirtualKeyRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const keyword = ref('')
const users = ref<UserRecord[]>([])

async function load() {
  loading.value = true
  try {
    const res = await keyApi.list({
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

async function loadUsers() {
  const res = await userApi.list({ page: 1, page_size: 100 })
  users.value = res.data.items
}

const enabledUsers = computed(() => users.value.filter((user) => user.status === 1))

function statusType(status: GatewayVirtualKeyRecord['effective_status']) {
  if (status === 'enabled') return 'success'
  if (status === 'expired') return 'warning'
  if (status === 'revoked') return 'danger'
  return 'info'
}

function expiryText(value: string | null) {
  if (!value) return '不过期'
  const time = new Date(value)
  return time.getTime() < Date.now() ? `${time.toLocaleString()}（已过期）` : time.toLocaleString()
}

// ---------- 抽屉 ----------
const drawer = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = reactive({
  name: '',
  owner_user_id: null as number | null,
  protocol_scope: ['openai'] as string[],
  model_scope: '*',
  expires_at: null as string | null,
  rpm_limit: 60 as number | null,
  status: 1,
})

const fields = computed<ProFormField[]>(() => [
  { prop: 'name', label: '名称', required: true, placeholder: '请输入密钥名称' },
  {
    prop: 'owner_user_id',
    label: '归属用户',
    type: 'select',
    required: (m) => m === 'create',
    placeholder: '请选择启用用户',
    options: enabledUsers.value.map((user) => ({
      label: `${user.nickname || user.username}（${user.username}）`,
      value: user.id,
    })),
    disabled: () => !!editingId.value,
  },
  { prop: 'protocol_scope', label: '入口协议范围', type: 'slot', slot: 'protocol_scope' },
  {
    prop: 'model_scope',
    label: '模型范围',
    placeholder: '请输入模型范围（逗号分隔，* 表示全部）',
  },
  { prop: 'expires_at', label: '过期时间', type: 'slot', slot: 'expires_at' },
  { prop: 'rpm_limit', label: 'RPM', placeholder: '请输入 RPM（留空不限）' },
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

function openDrawer(row?: GatewayVirtualKeyRecord) {
  editingId.value = row?.id ?? null
  Object.assign(form, {
    name: row?.name ?? '',
    owner_user_id: row?.owner_user_id ?? enabledUsers.value[0]?.id ?? null,
    protocol_scope: [...(row?.protocol_scope ?? ['openai'])],
    model_scope: (row?.model_scope ?? ['*']).join(', ') || '*',
    expires_at: row?.expires_at ?? null,
    rpm_limit: row?.rpm_limit ?? 60,
    status: row?.status ?? 1,
  })
  drawer.value = true
}

function parseModelScope(raw: string): string[] {
  const list = raw
    .split(/[,，\s]+/)
    .map((item) => item.trim())
    .filter(Boolean)
  return list.length ? list : ['*']
}

async function submit() {
  saving.value = true
  try {
    const payload = {
      name: form.name,
      protocol_scope: form.protocol_scope,
      model_scope: parseModelScope(form.model_scope),
      expires_at: form.expires_at || null,
      rpm_limit: form.rpm_limit === null || form.rpm_limit === undefined ? null : Number(form.rpm_limit),
      status: form.status,
    }
    if (editingId.value) {
      await keyApi.update(editingId.value, payload as any)
      ElMessage.success('虚拟密钥已保存')
    } else {
      const res = await keyApi.create({
        ...payload,
        owner_user_id: form.owner_user_id as number,
      } as any)
      ElMessage.success('虚拟密钥已创建')
      oneTimeKey.value = res.data
      oneTimeVisible.value = true
    }
    drawer.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function revoke(row: GatewayVirtualKeyRecord) {
  try {
    await ElMessageBox.confirm(
      '吊销后立即生效，该密钥无法再调用数据面；记录保留，不可恢复。',
      '吊销虚拟密钥',
      { type: 'warning' },
    )
  } catch {
    return
  }
  await keyApi.revoke(row.id)
  ElMessage.success('虚拟密钥已吊销')
  await load()
}

// ---------- 一次性密钥 ----------
const oneTimeVisible = ref(false)
const oneTimeKey = ref<(GatewayVirtualKeyRecord & { full_key?: string }) | null>(null)

function closeOneTime() {
  oneTimeVisible.value = false
  oneTimeKey.value = null
}

async function copyFullKey() {
  if (!oneTimeKey.value?.full_key) return
  await navigator.clipboard.writeText(oneTimeKey.value.full_key)
  ElMessage.success('完整密钥已复制')
}

onMounted(() => {
  load()
  loadUsers()
})
</script>

<template>
  <div class="page-container">
    <h2 class="page-title">虚拟密钥</h2>
    <el-card shadow="never">
      <div class="toolbar">
        <div class="toolbar-left">
          <el-input
            v-model="keyword"
            placeholder="搜索密钥名称 / 前缀"
            clearable
            style="width: 260px"
            @keyup.enter="load"
            @clear="load"
          />
          <el-button type="primary" @click="load">查询</el-button>
          <el-button @click="keyword = ''; load()">重置</el-button>
        </div>
        <el-button type="primary" @click="openDrawer()">新建虚拟密钥</el-button>
      </div>

      <el-table v-loading="loading" :data="items" row-key="id">
        <el-table-column label="密钥前缀" min-width="150">
          <template #default="{ row }">
            <div class="mono">{{ row.key_prefix }}</div>
            <div class="cell-sub">末四位 {{ row.key_last4 }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column label="归属用户" min-width="150">
          <template #default="{ row }">
            <div>{{ row.owner_nickname || row.owner_username }}</div>
            <div v-if="!row.owner_enabled" class="cell-sub warn">归属用户停用</div>
          </template>
        </el-table-column>
        <el-table-column label="协议范围" min-width="150">
          <template #default="{ row }">
            <el-tag
              v-for="p in row.protocol_scope"
              :key="p"
              size="small"
              :type="p === 'openai' ? 'primary' : 'warning'"
              class="cap-tag"
            >
              {{ protocolLabel(p) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="模型范围" min-width="160">
          <template #default="{ row }">
            <span class="mono">{{ row.model_scope.join(', ') }}</span>
          </template>
        </el-table-column>
        <el-table-column label="RPM" width="90">
          <template #default="{ row }">
            {{ row.rpm_limit ? `${row.rpm_limit} / 分钟` : '不限制' }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusType(row.effective_status)">
              {{ keyStatusLabel(row.effective_status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="过期时间" min-width="170">
          <template #default="{ row }">{{ expiryText(row.expires_at) }}</template>
        </el-table-column>
        <el-table-column label="最近使用" min-width="160">
          <template #default="{ row }">
            {{ row.last_used_at ? new Date(row.last_used_at).toLocaleString() : '从未使用' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" align="right">
          <template #default="{ row }">
            <template v-if="row.effective_status !== 'revoked'">
              <el-button link size="small" @click="openDrawer(row)">编辑</el-button>
              <el-button link size="small" type="danger" @click="revoke(row)">吊销</el-button>
            </template>
            <span v-else class="cell-sub">记录保留</span>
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
      v-model="drawer"
      :title="editingId ? '编辑虚拟密钥' : '新建虚拟密钥'"
      size="560px"
    >
      <ProForm
        v-model="form"
        :fields="fields"
        :mode="editingId ? 'edit' : 'create'"
        :submit-loading="saving"
        @submit="submit"
        @cancel="drawer = false"
      >
        <template #protocol_scope>
          <el-checkbox-group v-model="form.protocol_scope">
            <el-checkbox v-for="item in PROTOCOL_OPTIONS" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-checkbox>
          </el-checkbox-group>
        </template>
        <template #expires_at>
          <el-date-picker
            v-model="form.expires_at"
            type="datetime"
            placeholder="留空表示不过期"
            value-format="YYYY-MM-DDTHH:mm:ssZ"
            style="width: 100%"
          />
        </template>
      </ProForm>
    </el-drawer>

    <el-dialog
      v-model="oneTimeVisible"
      title="虚拟密钥创建成功"
      width="560px"
      @closed="closeOneTime"
    >
      <div v-if="oneTimeKey">
        <el-alert
          type="warning"
          :closable="false"
          title="请立即复制并妥善保存完整密钥。关闭对话框后无法再次查看。"
          style="margin-bottom: 14px"
        />
        <div class="secret-box">
          <code>{{ oneTimeKey.full_key }}</code>
          <el-button size="small" @click="copyFullKey">复制</el-button>
        </div>
      </div>
    </el-dialog>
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
.mono {
  font-family: ui-monospace, Menlo, monospace;
  font-size: 12px;
}
.cell-sub {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.cell-sub.warn {
  color: var(--el-color-warning);
}
.cap-tag {
  margin-right: 4px;
}
.secret-box {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  word-break: break-all;
}
.secret-box code {
  flex: 1;
  font-family: ui-monospace, Menlo, monospace;
  font-size: 13px;
}
</style>
