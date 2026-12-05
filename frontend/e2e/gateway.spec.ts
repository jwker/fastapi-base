/**
 * E2E：网关管理菜单、六个页面、渠道端点展开、模型详情和请求日志详情。
 *
 * 前置：后端已迁移并执行 init_db 与 seed_gateway_demo.py；前端已启动。
 * 用例只读，不新增或修改数据。
 */
import { test, expect } from '@playwright/test'

async function loginAdmin(page: import('@playwright/test').Page) {
  await page.goto('/login')
  await page.getByPlaceholder('用户名').fill('admin')
  await page.getByPlaceholder('密码').fill('admin123')
  await page.getByRole('button', { name: '登 录' }).click()
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 10_000 })
}

async function openPage(page: import('@playwright/test').Page, path: string, title: string) {
  await page.goto(path)
  await expect(page.getByRole('heading', { name: title })).toBeVisible({ timeout: 10_000 })
}

test.describe('网关管理', () => {
  test('侧边栏显示网关管理和运营监控菜单', async ({ page }) => {
    await loginAdmin(page)

    await expect(page.getByText('网关管理', { exact: true }).first()).toBeVisible()
    await page.getByText('网关管理', { exact: true }).first().click()
    for (const name of ['渠道与端点', '模型与绑定', '虚拟密钥', '网关设置']) {
      await expect(page.getByText(name, { exact: true }).first()).toBeVisible()
    }

    await expect(page.getByText('运营监控', { exact: true }).first()).toBeVisible()
    await page.getByText('运营监控', { exact: true }).first().click()
    for (const name of ['用量与成本', '请求日志']) {
      await expect(page.getByText(name, { exact: true }).first()).toBeVisible()
    }
  })

  test('六个页面均能渲染', async ({ page }) => {
    await loginAdmin(page)

    await openPage(page, '/gateway/channels', '渠道与端点')
    await openPage(page, '/gateway/models', '模型与绑定')
    await openPage(page, '/gateway/keys', '虚拟密钥')
    await openPage(page, '/gateway/settings', '网关设置')
    await openPage(page, '/ops/usage', '用量与成本')
    await openPage(page, '/ops/logs', '请求日志')
  })

  test('渠道行展开显示协议端点', async ({ page }) => {
    await loginAdmin(page)
    await openPage(page, '/gateway/channels', '渠道与端点')

    const row = page.locator('.el-table__row').first()
    await expect(row).toBeVisible({ timeout: 10_000 })
    await row.click()

    await expect(page.getByText('协议端点').first()).toBeVisible()
    await expect(page.getByText('https://e2e-openai.test/v1')).toBeVisible()
  })

  test('模型行打开详情并展示绑定', async ({ page }) => {
    await loginAdmin(page)
    await openPage(page, '/gateway/models', '模型与绑定')

    const row = page.locator('.el-table__row').first()
    await expect(row).toBeVisible({ timeout: 10_000 })
    await row.click()

    await expect(page.getByText('模型绑定').first()).toBeVisible()
    await expect(page.getByText('e2e-upstream-model').first()).toBeVisible()
  })

  test('虚拟密钥列表展示演示密钥', async ({ page }) => {
    await loginAdmin(page)
    await openPage(page, '/gateway/keys', '虚拟密钥')
    await expect(page.getByText('E2E 演示密钥', { exact: true }).first()).toBeVisible()
  })

  test('请求日志行打开详情并展示路由决策', async ({ page }) => {
    await loginAdmin(page)
    await openPage(page, '/ops/logs', '请求日志')

    const row = page.locator('.el-table__row').first()
    await expect(row).toBeVisible({ timeout: 10_000 })
    await row.click()

    await expect(page.getByText('路由决策').first()).toBeVisible()
    await expect(page.getByText('尝试明细').first()).toBeVisible()
  })

  test('用量页展示汇总与归集表', async ({ page }) => {
    await loginAdmin(page)
    await openPage(page, '/ops/usage', '用量与成本')

    await expect(page.getByText('按用户归集').first()).toBeVisible()
    await expect(page.getByText('按模型归集').first()).toBeVisible()
    await expect(page.getByText('按渠道归集').first()).toBeVisible()
    await expect(page.getByText('按密钥归集').first()).toBeVisible()
  })
})
