<script setup lang="ts">
defineOptions({ name: 'GatewaySettings' })
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { settingsApi } from '@/api'
import { SETTING_LABELS } from '@/constants/gateway'
import type { GatewaySettingGroup, GatewaySettingItem } from '@/types'

const loading = ref(false)
const saving = ref(false)
const groups = ref<GatewaySettingGroup[]>([])
const values = reactive<Record<string, any>>({})

const RETRY_CODES = [429, 500, 502, 503, 504, 529]

function isNumeric(item: GatewaySettingItem) {
  return item.value_type === 'int' && item.key !== 'retry_status_codes'
}

function isRetryCodes(item: GatewaySettingItem) {
  return item.key === 'retry_status_codes'
}

function applyGroups(next: GatewaySettingGroup[]) {
  groups.value = next
  for (const group of next) {
    for (const item of group.items) {
      values[item.key] = item.value
    }
  }
}

async function load() {
  loading.value = true
  try {
    const res = await settingsApi.get()
    applyGroups(res.data.groups)
  } finally {
    loading.value = false
  }
}

const editableValues = computed(() => {
  const payload: Record<string, unknown> = {}
  for (const group of groups.value) {
    for (const item of group.items) {
      if (!item.readonly) payload[item.key] = values[item.key]
    }
  }
  return payload
})

async function save() {
  saving.value = true
  try {
    const res = await settingsApi.update(editableValues.value)
    applyGroups(res.data.groups)
    ElMessage.success('设置已保存，将在 30 秒内生效')
  } finally {
    saving.value = false
  }
}

function formatValue(item: GatewaySettingItem): string {
  const value = values[item.key]
  if (item.key === 'log_sample_rate') return `${value}%`
  if (item.value_type === 'bool') return value ? '开启' : '关闭'
  if (Array.isArray(value)) return value.join('、')
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page-container settings-page">
    <div class="settings-head">
      <div>
        <h2>网关设置</h2>
        <p class="sub">设置保存在独立的 gateway_settings 表，30 秒内生效，不需要重启服务。</p>
      </div>
      <el-button type="primary" :loading="saving" @click="save">保存设置</el-button>
    </div>

    <el-card v-for="group in groups" :key="group.name" shadow="never" class="settings-group">
      <template #header>
        <div class="group-title">{{ group.title }}</div>
      </template>
      <div v-for="item in group.items" :key="item.key" class="setting-row">
        <div class="setting-label">
          <div>{{ SETTING_LABELS[item.key] || item.description || item.key }}</div>
          <div class="mono">{{ item.description || item.key }}</div>
        </div>
        <div class="setting-control" :data-setting="item.key">
          <template v-if="item.readonly">
            <span class="readonly-value">{{ formatValue(item) }}</span>
            <el-tag size="small" type="info">只读</el-tag>
          </template>
          <el-checkbox-group v-else-if="isRetryCodes(item)" v-model="values[item.key]">
            <el-checkbox v-for="code in RETRY_CODES" :key="code" :value="code">
              {{ code }}
            </el-checkbox>
          </el-checkbox-group>
          <el-input-number
            v-else-if="isNumeric(item)"
            v-model="values[item.key]"
            :min="0"
            controls-position="right"
          />
          <el-input v-else v-model="values[item.key]" style="max-width: 320px" />
        </div>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.settings-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.settings-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}
.settings-head h2 {
  margin: 0 0 4px;
}
.sub {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.settings-group {
  width: 100%;
}
.group-title {
  font-weight: 600;
}
.setting-row {
  display: grid;
  grid-template-columns: minmax(280px, 1fr) minmax(320px, 1fr);
  gap: 16px;
  padding: 10px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.setting-row:last-child {
  border-bottom: none;
}
.setting-label {
  font-size: 13px;
}
.setting-control {
  display: flex;
  align-items: center;
  gap: 8px;
}
.mono {
  margin-top: 2px;
  font-family: ui-monospace, Menlo, monospace;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
.readonly-value {
  font-family: ui-monospace, Menlo, monospace;
  font-size: 13px;
}
</style>
