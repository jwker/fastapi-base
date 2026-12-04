<script setup lang="ts">
defineOptions({ name: 'Dashboard' })
import { computed, onMounted, ref } from 'vue'
import { statsApi } from '@/api'
import { useUserStore } from '@/stores/user'

const userStore = useUserStore()
const nickname = computed(() => userStore.userInfo?.nickname || userStore.userInfo?.username || '')
const isSuper = computed(() => userStore.isSuperuser)
const date = new Date().toLocaleDateString('zh-CN', {
  year: 'numeric',
  month: 'long',
  day: 'numeric',
  weekday: 'long',
})

const stats = ref([
  { label: '用户', value: '-', icon: 'User', tone: 'lime' },
  { label: '角色', value: '-', icon: 'Avatar', tone: 'blue' },
  { label: '权限', value: '-', icon: 'Lock', tone: 'amber' },
  { label: '菜单', value: '-', icon: 'Menu', tone: 'red' },
])

onMounted(async () => {
  // 统计数据仅超管可见，非超管不请求
  if (!userStore.isSuperuser) return
  try {
    const res = await statsApi.overview()
    const d = res.data
    stats.value = [
      { label: '用户', value: String(d.user_count), icon: 'User', tone: 'lime' },
      { label: '角色', value: String(d.role_count), icon: 'Avatar', tone: 'blue' },
      { label: '权限', value: String(d.permission_count), icon: 'Lock', tone: 'amber' },
      { label: '菜单', value: String(d.menu_count), icon: 'Menu', tone: 'red' },
    ]
  } catch {
    /* 统计加载失败保持占位 */
  }
})
</script>

<template>
  <div class="dashboard-page">
    <el-card class="welcome-card" shadow="never">
      <div class="welcome-main">
        <div>
          <div class="eyebrow">DASHBOARD</div>
          <h2>欢迎回来，{{ nickname }}！</h2>
          <p class="date">{{ date }}</p>
        </div>
        <div class="welcome-badge"><span class="pulse"></span> 系统运行正常</div>
      </div>
      <p class="desc">这是 FastAPI + Vue3 全栈脚手架，登录后菜单由后端动态下发。</p>
    </el-card>

    <el-row v-if="isSuper" :gutter="16" class="stats-row">
      <el-col v-for="s in stats" :key="s.label" :span="6">
        <el-card class="stat-card" shadow="never">
          <div class="stat-icon" :class="'stat-icon-' + s.tone">
            <el-icon :size="22"><component :is="s.icon" /></el-icon>
          </div>
          <div>
            <div class="stat-value">{{ s.value }}</div>
            <div class="stat-label">{{ s.label }}</div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped lang="scss">
.dashboard-page {
  max-width: 1200px;
}

.welcome-card {
  margin-bottom: 16px;
  background: linear-gradient(110deg, var(--fb-accent-soft) 0%, var(--fb-bg-card) 55%);
}

.welcome-main {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.eyebrow {
  margin-bottom: 6px;
  color: var(--fb-text-secondary);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.welcome-card h2 {
  margin: 0;
  color: var(--fb-text);
  font-size: 26px;
  letter-spacing: -0.03em;
}

.welcome-card .date {
  margin: 6px 0 0;
  color: var(--fb-text-secondary);
  font-size: 12px;
}

.welcome-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
  padding: 7px 11px;
  border-radius: 999px;
  background: var(--fb-bg-card);
  color: var(--fb-primary);
  font-size: 11px;
  font-weight: 650;
  white-space: nowrap;
  box-shadow: 0 0 0 1px var(--fb-border) inset;
}

.pulse {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 0 4px rgba(132, 204, 22, 0.13);
}

.welcome-card .desc {
  margin: 14px 0 0;
  color: var(--fb-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}

.stat-card {
  display: flex;
  align-items: center;
  gap: 14px;
  transition: border-color 0.2s;

  &:hover {
    border-color: var(--fb-primary);
  }
}

.stat-icon {
  width: 42px;
  height: 42px;
  flex: 0 0 auto;
  border-radius: 11px;
  display: grid;
  place-items: center;
}

.stat-icon-lime {
  background: var(--fb-stat-lime-bg);
  color: var(--fb-stat-lime);
}

.stat-icon-blue {
  background: var(--fb-stat-blue-bg);
  color: var(--fb-stat-blue);
}

.stat-icon-amber {
  background: var(--fb-stat-amber-bg);
  color: var(--fb-stat-amber);
}

.stat-icon-red {
  background: var(--fb-stat-red-bg);
  color: var(--fb-stat-red);
}

.stat-value {
  color: var(--fb-text);
  font-size: 28px;
  font-weight: 750;
  letter-spacing: -0.04em;
  font-variant-numeric: tabular-nums;
}

.stat-label {
  margin-top: 2px;
  color: var(--fb-text-secondary);
  font-size: 12px;
}

@media (max-width: 900px) {
  .welcome-main {
    flex-direction: column;
  }

  .welcome-badge {
    align-self: flex-start;
  }

  .stats-row :deep(.el-col) {
    max-width: 50%;
    flex: 0 0 50%;
    margin-bottom: 12px;
  }
}

@media (max-width: 640px) {
  .stats-row :deep(.el-col) {
    max-width: 100%;
    flex: 0 0 100%;
  }
}
</style>
