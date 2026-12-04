<script setup lang="ts">
import { computed, provide, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { useAppStore } from '@/stores/app'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permission'
import { useTagsStore } from '@/stores/tags'
import SidebarMenu from './SidebarMenu.vue'
import TagsView from '@/components/TagsView.vue'

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const userStore = useUserStore()
const permissionStore = usePermissionStore()
const tagsStore = useTagsStore()

// 刷新当前页：key 变化重建当前组件（keep-alive 缓存按 route.name+reloadKey 隔离）
const reloadKey = ref(0)
function reloadPage() {
  reloadKey.value += 1
}
provide('reload', reloadPage)

// 固定标签（首个菜单/仪表盘）——菜单已在路由守卫加载完，setup 同步初始化
// （保证 TagsView 挂载 addView 前 affix 已就位，避免重复标签）
tagsStore.initAffixTags(permissionStore.menus)

const sidebarWidth = computed(() => (appStore.sidebarCollapsed ? '64px' : '248px'))
const currentTitle = computed(() => (route.meta.title as string) || '')
const nickname = computed(() => userStore.userInfo?.nickname || userStore.userInfo?.username || '')
const isSuper = computed(() => userStore.isSuperuser)
const appTitle = import.meta.env.VITE_APP_TITLE

function handleCommand(cmd: string) {
  if (cmd === 'logout') handleLogout()
  else if (cmd === 'profile') router.push('/profile')
}

async function handleLogout() {
  try {
    await ElMessageBox.confirm('确定退出登录吗？', '提示', { type: 'warning' })
  } catch {
    return
  }
  await userStore.logout()
  permissionStore.reset()
  router.push('/login')
}
</script>

<template>
  <el-container class="layout">
    <el-aside :width="sidebarWidth" class="layout-aside">
      <div
        class="logo"
        :class="{ collapsed: appStore.sidebarCollapsed }"
        @click="router.push('/')"
      >
        <div class="logo-mark">L</div>
        <span v-show="!appStore.sidebarCollapsed" class="logo-title">{{ appTitle }}</span>
      </div>
      <el-scrollbar class="sidebar-scroll">
        <SidebarMenu :menus="permissionStore.menus" :collapsed="appStore.sidebarCollapsed" />
      </el-scrollbar>
      <div v-show="!appStore.sidebarCollapsed" class="sidebar-footer">
        <div class="footer-label">当前账号</div>
        <div class="footer-row">
          <span>角色</span>
          <span class="footer-role">
            <span class="footer-dot"></span>
            {{ isSuper ? '超级管理员' : '普通用户' }}
          </span>
        </div>
        <div class="footer-row">
          <span>版本</span>
          <span>v0.1.0</span>
        </div>
      </div>
    </el-aside>

    <el-container>
      <el-header class="layout-header">
        <div class="header-left">
          <el-icon class="collapse-btn" :size="18" @click="appStore.toggleSidebar()">
            <Expand v-if="appStore.sidebarCollapsed" />
            <Fold v-else />
          </el-icon>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item>{{ currentTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="header-right">
          <el-tooltip :content="appStore.theme === 'dark' ? '切换到亮色' : '切换到暗色'">
            <el-icon class="header-icon" :size="18" @click="appStore.toggleTheme()">
              <Moon v-if="appStore.theme === 'light'" />
              <Sunny v-else />
            </el-icon>
          </el-tooltip>
          <el-dropdown @command="handleCommand">
            <span class="user-info">
              <el-avatar :size="28" class="user-avatar" :src="userStore.userInfo?.avatar || ''">{{
                nickname.charAt(0).toUpperCase()
              }}</el-avatar>
              <span class="user-name">{{ nickname }}</span>
              <el-tag v-if="isSuper" size="small" type="danger" style="margin-left: 6px"
                >超管</el-tag
              >
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人中心</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="layout-main">
        <TagsView />
        <div class="layout-content">
          <router-view v-slot="{ Component }">
            <keep-alive :include="tagsStore.cachedViews">
              <component :is="Component" :key="String(route.name) + '-' + reloadKey" />
            </keep-alive>
          </router-view>
        </div>
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped lang="scss">
.layout {
  height: 100%;
}

.layout-aside {
  display: flex;
  flex-direction: column;
  background: var(--fb-sidebar);
  border-right: 1px solid #1f261c;
  transition: width 0.25s;
  overflow: hidden;
}

.sidebar-scroll {
  flex: 1;
  min-height: 0;
}

.logo {
  height: var(--fb-header-height);
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 10px;
  padding: 0 18px;
  cursor: pointer;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  white-space: nowrap;
}

.logo.collapsed {
  justify-content: center;
  padding: 0;
}

.logo-mark {
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: var(--fb-accent);
  color: var(--fb-accent-ink);
  font-size: 17px;
  font-weight: 850;
}

.logo-title {
  overflow: hidden;
  color: #e7eee0;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  text-overflow: ellipsis;
}

.sidebar-footer {
  margin: 10px 10px 14px;
  padding: 12px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.03);
}

.footer-label {
  margin-bottom: 9px;
  color: #8d9a87;
  font-size: 10px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.footer-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 6px;
  color: #b9c4b3;
  font-size: 11px;
}

.footer-role {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.footer-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--fb-accent);
  box-shadow: 0 0 0 3px rgba(132, 204, 22, 0.12);
}

.layout-header {
  height: var(--fb-header-height);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 0 24px;
  border-bottom: 1px solid var(--fb-border);
  background: var(--fb-header-bg);
  backdrop-filter: blur(10px);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.collapse-btn {
  cursor: pointer;
  color: var(--fb-text-secondary);
  transition: color 0.15s;
}

.collapse-btn:hover,
.header-icon:hover {
  color: var(--fb-primary);
}

.header-right {
  display: flex;
  align-items: center;
  gap: 16px;
}

.header-icon {
  cursor: pointer;
  color: var(--fb-text-secondary);
  transition: color 0.15s;
}

.user-info {
  display: flex;
  align-items: center;
  cursor: pointer;
  outline: none;
}

.user-avatar {
  background: var(--fb-accent);
  color: var(--fb-accent-ink);
  font-weight: 700;
}

.user-name {
  margin-left: 8px;
  color: var(--fb-text);
  font-size: 14px;
}

.layout-main {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
  background: var(--fb-bg);
}

.layout-content {
  flex: 1;
  width: 100%;
  max-width: 1500px;
  margin: 0 auto;
  padding: 24px 28px;
  overflow: auto;
}

@media (max-width: 1180px) {
  .layout-content {
    padding: 18px 20px;
  }
}

@media (max-width: 900px) {
  .layout-content {
    padding: 14px 16px;
  }

  .sidebar-footer {
    display: none !important;
  }
}
</style>
