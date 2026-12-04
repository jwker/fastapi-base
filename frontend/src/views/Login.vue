<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permission'
import type { FormInstance, FormRules } from 'element-plus'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()
const permissionStore = usePermissionStore()

const formRef = ref<FormInstance>()
const loading = ref(false)
const form = reactive({ username: '', password: '' })
const appTitle = import.meta.env.VITE_APP_TITLE

const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function handleLogin() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    await userStore.login(form.username, form.password)
    permissionStore.reset() // 强制重新拉取菜单
    ElMessage.success('登录成功')
    router.push((route.query.redirect as string) || '/')
  } catch {
    /* 错误已由拦截器提示 */
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-title">
        <div class="login-mark">L</div>
        <h2>{{ appTitle }}</h2>
        <p>全栈脚手架 · 前后端分离</p>
      </div>

      <el-form ref="formRef" :model="form" :rules="rules" size="large" @keyup.enter="handleLogin">
        <el-form-item prop="username">
          <el-input v-model="form.username" placeholder="用户名" clearable>
            <template #prefix
              ><el-icon><User /></el-icon
            ></template>
          </el-input>
        </el-form-item>
        <el-form-item prop="password">
          <el-input v-model="form.password" type="password" placeholder="密码" show-password>
            <template #prefix
              ><el-icon><Lock /></el-icon
            ></template>
          </el-input>
        </el-form-item>
        <el-button
          type="primary"
          size="large"
          style="width: 100%"
          :loading="loading"
          @click="handleLogin"
        >
          登 录
        </el-button>
      </el-form>

      <div class="login-tip">默认超管：admin / admin123</div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.login-page {
  position: relative;
  overflow: hidden;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background:
    radial-gradient(900px 480px at 18% 8%, rgba(132, 204, 22, 0.16), transparent 60%),
    radial-gradient(700px 420px at 85% 90%, rgba(14, 165, 233, 0.08), transparent 65%),
    var(--fb-bg);
}

.login-page::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image:
    linear-gradient(var(--fb-border) 1px, transparent 1px),
    linear-gradient(90deg, var(--fb-border) 1px, transparent 1px);
  background-size: 44px 44px;
  opacity: 0.35;
  mask-image: radial-gradient(600px 420px at 50% 40%, #000 0%, transparent 75%);
}

.login-card {
  position: relative;
  z-index: 1;
  width: 400px;
  max-width: 100%;
  padding: 36px 36px 24px;
  background: var(--fb-bg-card);
  border: 1px solid var(--fb-border);
  border-radius: 18px;
  box-shadow: var(--el-box-shadow);
}

.login-title {
  text-align: center;
  margin-bottom: 28px;

  h2 {
    margin: 12px 0 4px;
    color: var(--fb-text);
    font-size: 20px;
    letter-spacing: -0.02em;
  }

  p {
    color: var(--fb-text-secondary);
    font-size: 13px;
  }
}

.login-mark {
  width: 44px;
  height: 44px;
  margin: 0 auto;
  border-radius: 13px;
  display: grid;
  place-items: center;
  background: var(--fb-accent);
  color: var(--fb-accent-ink);
  font-size: 20px;
  font-weight: 850;
}

.login-tip {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px dashed var(--fb-border);
  text-align: center;
  color: var(--fb-text-secondary);
  font-size: 12px;
}

@media (max-width: 480px) {
  .login-card {
    padding: 28px 22px 20px;
  }
}
</style>
