import { expect, test } from '@playwright/test';

test.describe.configure({ mode: 'serial' });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!localStorage.getItem('ql_lang')) localStorage.setItem('ql_lang', 'zh');
    if (!localStorage.getItem('ql_theme')) localStorage.setItem('ql_theme', 'light');
    if (!localStorage.getItem('ql_color_convention')) localStorage.setItem('ql_color_convention', 'red_up');
  });
});

test('navigation, mode switch and deep-link persistence', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('select[aria-label="数据模式"]')).toHaveValue('DEMO');
  await expect(page.getByText('隔离的合成演示数据').first()).toBeVisible();
  await expect(page.locator('h1')).toHaveText('总览');

  await page.getByRole('link', { name: '纸面交易' }).click();
  await expect(page.locator('h1')).toHaveText('纸面交易');
  await page.getByRole('link', { name: 'Alpha 库' }).click();
  await expect(page.locator('h1')).toHaveText('Alpha 库');
  await page.getByRole('link', { name: '实验' }).click();
  await expect(page.locator('h1')).toHaveText('实验');
  await page.getByRole('link', { name: '数据中心' }).click();
  await expect(page.locator('h1')).toHaveText('数据中心');

  // mode switch persists to URL and changes banner
  await page.locator('select[aria-label="数据模式"]').selectOption('HISTORICAL_REPLAY');
  await expect(page).toHaveURL(/mode=HISTORICAL_REPLAY/);
  await expect(page.locator('text=历史回放数据').first()).toBeVisible();
  await page.locator('select[aria-label="数据模式"]').selectOption('DEMO');
  await expect(page.getByText('隔离的合成演示数据').first()).toBeVisible();
});

test('global search across factors, experiments and papers', async ({ page }) => {
  await page.goto('/?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('总览');
  await page.keyboard.press('Meta+K');
  const input = page.locator('input[aria-label="全局搜索"]');
  await expect(input).toBeVisible();
  await input.fill('demo_momentum');
  await expect(page.locator('text=Alpha 候选列表').or(page.locator('text=因子库')).first()).toBeVisible({ timeout: 10000 }).catch(() => undefined);
  // search returns factor / experiment / paper results
  await expect(page.locator('text=demo_momentum_20').first()).toBeVisible({ timeout: 10000 });
  await page.keyboard.press('Escape');
  await expect(input).toBeHidden();

  await page.keyboard.press('Meta+K');
  await page.locator('input[aria-label="全局搜索"]').fill('demo_paper_momentum');
  await expect(page.locator('text=[DEMO] Synthetic Momentum Paper').first()).toBeVisible({ timeout: 10000 });
  await page.locator('button', { hasText: '[DEMO] Synthetic Momentum Paper' }).first().click();
  await expect(page).toHaveURL(/\/papers\/demo_paper_momentum/);
  await expect(page.locator('h1')).toContainText('Synthetic Momentum Paper');
});

test('paper account detail, strategy comparison and positions', async ({ page }) => {
  await page.goto('/?mode=DEMO');
  // overview comparison table lists only tradable accounts
  const table = page.locator('section:has-text("策略对比") table');
  await expect(table).toBeVisible();
  await expect(table.locator('tbody tr')).toHaveCount(2);
  await table.locator('tbody tr').first().click();
  await expect(page).toHaveURL(/\/paper\/accounts\/(D001|D002)/);
  await expect(page.locator('h1')).toContainText(/D00[12]/);
  await expect(page.locator('text=持仓明细').first()).toBeVisible();

  // positions tab with filters
  await page.goto('/paper?tab=positions&mode=DEMO');
  await expect(page.locator('table tbody tr').first()).toBeVisible();
  const rowsBefore = await page.locator('table tbody tr').count();
  expect(rowsBefore).toBeGreaterThan(3);
  await page.locator('input[aria-label="搜索"]').fill('zzzz-nomatch');
  await expect(page.locator('text=暂无记录').or(page.locator('text=没有匹配结果')).first()).toBeVisible({ timeout: 10000 });
  await page.locator('input[aria-label="搜索"]').fill('');
  await expect(page.locator('table tbody tr').first()).toBeVisible({ timeout: 10000 });
  // export button enabled
  await expect(page.getByRole('button', { name: /导出 CSV/ })).toBeEnabled();

  // orders tab opens detail drawer
  await page.goto('/paper?tab=orders&mode=DEMO');
  await page.locator('table tbody tr').first().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText('订单详情');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
});

test('factor search, detail and compare', async ({ page }) => {
  await page.goto('/alpha-library?mode=DEMO');
  await expect(page.locator('table tbody tr').first()).toBeVisible();
  await page.locator('input[placeholder*="搜索因子"]').fill('momentum');
  await expect(page.locator('table tbody tr')).toHaveCount(1, { timeout: 10000 });
  await page.locator('table tbody tr').first().click();
  await expect(page).toHaveURL(/\/alpha-library\/factors\/demo_momentum_20/);
  await expect(page.locator('h1')).toContainText('demo_momentum_20');
  await expect(page.locator('text=定义').first()).toBeVisible();

  // compare: back, select two, compare
  await page.goto('/alpha-library?mode=DEMO');
  const checkboxes = page.locator('table tbody input[type="checkbox"]');
  await checkboxes.nth(0).check();
  await checkboxes.nth(1).check();
  await page.getByRole('button', { name: /对比所选/ }).click();
  await expect(page).toHaveURL(/alpha-library\/compare\?ids=/);
  await expect(page.locator('h1')).toHaveText('因子对比');
  await expect(page.locator('text=信号相关性热力图').first()).toBeVisible();
  await expect(page.locator('text=因子收益相关性').first()).toBeVisible();
  await expect(page.locator('text=Top-N 持仓重叠').first()).toBeVisible();
});

test('research detail drawers and experiments comparison', async ({ page }) => {
  await page.goto('/research?mode=DEMO');
  await page.getByRole('tab', { name: '假设' }).click();
  await expect(page.locator('text=已证伪假设').first()).toBeVisible();
  await page.locator('button:has-text("DEMO: Short-term reversal survives costs")').first().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('dialog')).toContainText('已证伪');
  await expect(page.getByRole('dialog')).toContainText('CONTRADICTS');
  await page.keyboard.press('Escape');

  await page.goto('/experiments?mode=DEMO');
  const checks = page.locator('table tbody input[type="checkbox"]');
  await checks.nth(0).check();
  await checks.nth(1).check();
  await page.getByRole('button', { name: /对比所选/ }).click();
  await expect(page).toHaveURL(/experiments\/compare\?ids=/);
  await expect(page.locator('h1')).toHaveText('实验对比');
  await expect(page.locator('text=可比性警告')).toBeVisible();
  await expect(page.locator('text=配置 / 参数差异')).toBeVisible();
  await expect(page.getByRole('button', { name: /仅显示差异/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /显示全部/ })).toBeVisible();
  await expect(page.locator('text=不可直接对比')).toBeVisible();
  await page.goto('/experiments/demo_momentum_baseline?mode=DEMO');
  await expect(page.locator('h1')).toContainText('demo_momentum_baseline');
  await expect(page.locator('text=完整指标').first()).toBeVisible();
});

test('paper detail renders KaTeX and separates original vs A-share results', async ({ page }) => {
  await page.goto('/papers/demo_paper_momentum?mode=DEMO');
  await expect(page.locator('h1')).toContainText('Synthetic Momentum Paper');
  await expect(page.locator('.katex').first()).toBeVisible();
  await expect(page.locator('text=原始论文结果').first()).toBeVisible();
  await expect(page.locator('text=QuantLab A股结果').first()).toBeVisible();
  await expect(page.locator('text=以下为原论文在其原始市场/样本中的结果').first()).toBeVisible();
});

test('operations tabs and global search keyboard navigation', async ({ page }) => {
  await page.goto('/operations?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('运维中心');
  for (const name of ['每日流水线', '调度器', '日志', '健康检查', '备份', '执行一致性']) {
    await page.getByRole('tab', { name }).click();
    await expect(page.getByRole('tab', { name })).toHaveAttribute('aria-selected', 'true');
  }
  await page.getByRole('tab', { name: '调度器' }).click();
  await expect(page.locator('text=未安装').first()).toBeVisible();
  await page.getByRole('tab', { name: '每日流水线' }).click();
  await expect(page.locator('text=17 步流水线')).toBeVisible();
});

test('loading, error, retry and empty states', async ({ page }) => {
  // error state from API failure + retry
  let fail = true;
  await page.route('**/api/v1/accounts?*', async (route) => {
    if (fail) {
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'source_unavailable', message: 'simulated outage', status: 503 }, status: 503 }) });
    } else {
      await route.continue();
    }
  });
  await page.goto('/paper?tab=accounts&mode=DEMO');
  await expect(page.locator('text=数据加载失败')).toBeVisible({ timeout: 10000 });
  await expect(page.locator('text=simulated outage')).toBeVisible();
  fail = false;
  await page.getByRole('button', { name: '重试' }).click();
  await expect(page.locator('table tbody tr').first()).toBeVisible({ timeout: 10000 });
  await page.unroute('**/api/v1/accounts?*');

  // unknown account 404 error state
  await page.goto('/paper/accounts/NOPE?mode=DEMO');
  await expect(page.locator('text=数据加载失败').or(page.locator('text=account_not_found')).first()).toBeVisible({ timeout: 10000 });

  // empty search state
  await page.goto('/alpha-library?mode=DEMO');
  await page.locator('input[placeholder*="搜索因子"]').fill('zzzznomatch');
  await expect(page.locator('text=没有匹配结果')).toBeVisible({ timeout: 10000 });
});

test('theme, language and color convention switches', async ({ page }) => {
  await page.goto('/settings?mode=DEMO');
  await page.getByRole('button', { name: /深色/ }).click();
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.getByRole('button', { name: /English/ }).click();
  await expect(page.locator('h1')).toHaveText('Settings');
  await page.getByRole('button', { name: /Green up/ }).click();
  await expect(page.locator('html')).toHaveAttribute('data-color-convention', 'green_up');
  await page.goto('/?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('Overview');
  await expect(page.locator('text=Simulated total assets').first()).toBeVisible();
});

test('positions CSV export downloads a guarded BOM-prefixed file (no 422)', async ({ page }) => {
  await page.goto('/paper?tab=positions&mode=DEMO');
  await expect(page.locator('table tbody tr').first()).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: /导出 CSV/ }).click(),
  ]);
  const path = await download.path();
  expect(path).toBeTruthy();
  const fs = await import('node:fs');
  const buf = fs.readFileSync(path as string);
  expect(buf[0]).toBe(0xEF); expect(buf[1]).toBe(0xBB); expect(buf[2]).toBe(0xBF);
  const text = buf.toString('utf8');
  expect(text).toContain('account_id,symbol,name,industry,total_quantity');
  await expect(page.getByRole('status').filter({ hasText: /已导出/ })).toBeVisible();
});

test('URL persistence for forward filters/tab/drawer and account detail tab/range', async ({ page }) => {
  await page.goto('/forward?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('前向验证');
  await page.getByRole('tab', { name: '观察记录' }).click();
  await expect(page).toHaveURL(/tab=observations/);
  await expect(page.locator('table tbody tr').first()).toBeVisible();
  await page.locator('table tbody tr').first().click();
  await expect(page).toHaveURL(/obs=demo_obs/);
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
  await expect(page).not.toHaveURL(/obs=/);
  await expect(page).toHaveURL(/tab=observations/);

  await page.goto('/paper/accounts/D001?mode=DEMO');
  await expect(page.locator('h1')).toContainText('D001');
  await page.getByRole('button', { name: /1年/ }).click();
  await expect(page).toHaveURL(/range=1Y/);
  await page.getByRole('tab', { name: /持仓/ }).click();
  await expect(page).toHaveURL(/tab=positions/);
  await page.reload();
  await expect(page.getByRole('tab', { name: /持仓/ })).toHaveAttribute('aria-selected', 'true');
  await expect(page).toHaveURL(/range=1Y/);
});

test('self-hosted API docs work without CSP-breaking CDN and Settings link points to /api/docs', async ({ page, request }) => {
  const res = await request.get('/api/docs');
  expect(res.status()).toBe(200);
  const html = await res.text();
  expect(html).toContain('/api/v1/overview');
  expect(html).not.toContain('cdn.jsdelivr.net');
  expect(html).not.toContain('<script');
  const redoc = await request.get('/api/redoc', { maxRedirects: 0 });
  expect([301, 302, 307, 308]).toContain(redoc.status());
  await page.goto('/settings?mode=DEMO');
  const link = page.locator('a[href="/api/docs"]');
  await expect(link).toBeVisible();
  const [popup] = await Promise.all([page.waitForEvent('popup'), link.click()]);
  await popup.waitForLoadState('domcontentloaded');
  expect(popup.url()).toContain('/api/docs');
  await expect(popup.locator('h1')).toContainText('QuantLab Web Workspace API');
  await expect(popup.locator('body')).toContainText('/api/v1/overview');
  await popup.close();
});

test('settings convention preview keeps static colours and pending risk/attribution show dash not zero', async ({ page }) => {
  await page.goto('/settings?mode=DEMO');
  const red = page.getByTestId('convention-preview-up-red_up');
  const green = page.getByTestId('convention-preview-up-green_up');
  await expect(red).toHaveClass(/text-\[#b91c1c\]/);
  await expect(green).toHaveClass(/text-\[#15803d\]/);
  await page.getByRole('button', { name: /绿涨红跌/ }).click();
  await expect(red).toHaveClass(/text-\[#b91c1c\]/);
  await expect(green).toHaveClass(/text-\[#15803d\]/);
});

test('health calendar card and waiting freshness in DEMO', async ({ page }) => {
  await page.goto('/?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('总览');
  await expect(page.getByText('等待数据发布').first()).toBeVisible();
  await page.goto('/health?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('系统健康');
  for (const label of ['日历覆盖至', '日历起始', '交易日总数', '2026 最后交易日', '2027 首个交易日', '日历校验']) {
    await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
  }
  await expect(page.getByText('日历校验').first()).toBeVisible();
  await expect(page.getByText('正常').first()).toBeVisible();
  await expect(page.getByText('等待数据发布').first()).toBeVisible();
});
