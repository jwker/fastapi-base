<template>
  <div class="error-page">
    <h1>403</h1>
    <p>抱歉，您没有权限访问该页面</p>
    <el-button type="primary" @click="$router.push('/')">返回首页</el-button>
  </div>
</template>

<style scoped lang="scss">
.error-page {
  height: 100%;
  padding: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 18px;
  background: var(--fb-bg);
  color: var(--fb-text);

  h1 {
    color: var(--fb-primary);
    font-size: clamp(72px, 12vw, 120px);
    font-weight: 800;
    line-height: 0.9;
    letter-spacing: -0.06em;
    font-variant-numeric: tabular-nums;
  }

  p {
    color: var(--fb-text-secondary);
    font-size: 14px;
  }
}
</style>
