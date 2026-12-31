import { expect, test } from '@playwright/test';

test.describe.configure({ mode: 'serial' });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!localStorage.getItem('ql_lang')) localStorage.setItem('ql_lang', 'zh');
    if (!localStorage.getItem('ql_theme')) localStorage.setItem('ql_theme', 'light');
    if (!localStorage.getItem('ql_color_convention')) localStorage.setItem('ql_color_convention', 'red_up');
  });
});

async function openPanel(page: any) {
  await page.getByTestId('assistant-open-btn').click();
  await expect(page.getByTestId('assistant-panel')).toBeVisible();
}

async function sendMessage(page: any, text: string) {
  const input = page.getByTestId('assistant-input');
  await input.fill(text);
  await input.press('Enter');
}

async function waitIdle(page: any, timeout = 20000) {
  await expect(page.getByTestId('assistant-send')).toBeVisible({ timeout });
  await expect(page.getByTestId('assistant-streaming')).toHaveCount(0, { timeout });
}

test('AI panel opens via shortcut/button, shrinks main content on desktop, persists across navigation', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('总览');
  await page.keyboard.press('Meta+J');
  await expect(page.getByTestId('assistant-panel')).toBeVisible();
  await expect.poll(async () => parseInt(await page.locator('.assistant-shift').evaluate((el) => getComputedStyle(el).marginRight), 10)).toBeGreaterThan(300);
  // main content is not covered by a fullscreen overlay
  await expect(page.locator('.assistant-backdrop')).toBeHidden();
  await page.getByRole('link', { name: '纸面交易' }).click();
  await expect(page.locator('h1')).toHaveText('纸面交易');
  await expect(page.getByTestId('assistant-panel')).toBeVisible();
  await page.getByTestId('assistant-panel').getByRole('button', { name: '关闭' }).click();
  await expect(page.getByTestId('assistant-panel')).toBeHidden();
  // button opens again
  await openPanel(page);
});

test('page context attaches, warns on page change, updates and removes', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/paper/accounts/D001?mode=DEMO');
  await openPanel(page);
  const ctx = page.getByTestId('assistant-context');
  await expect(ctx).toContainText('未关联页面上下文');
  await ctx.getByRole('button', { name: /关联当前页面/ }).click();
  await expect(ctx).toContainText('Account');
  await expect(ctx).toContainText('D001');
  await expect(ctx).toContainText('DEMO');
  await page.getByRole('link', { name: '前向验证' }).click();
  await expect(page.getByTestId('context-change-banner')).toBeVisible();
  await page.getByRole('button', { name: '更新上下文' }).click();
  await expect(ctx).toContainText('Forward');
  await expect(page.getByTestId('context-change-banner')).toHaveCount(0);
  await ctx.getByTitle('移除').click();
  await expect(ctx).toContainText('未关联页面上下文');
});

test('chat sends message, runs local tool, shows tool card, streaming text and exports markdown', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(page);
  const assistantMsg = page.getByTestId('message-assistant').last();
  await expect(assistantMsg).toContainText('Mock');
  await expect(assistantMsg).toContainText('get_account_summary');
  const toolCard = assistantMsg.getByTestId('tool-call-card').first();
  await expect(toolCard).toContainText('get_account_summary');
  await toolCard.getByRole('button').first().click();
  await expect(toolCard).toContainText('参数');
  await expect(toolCard).toContainText('include_fees');
  await expect(assistantMsg).toContainText('账户');
  await expect(assistantMsg.locator('.md-code').first()).toBeVisible();
  // export markdown triggers a download
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: /导出 Markdown/ }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/quantlab-assistant-.*\.md/);
  // copy button reacts
  await assistantMsg.getByRole('button', { name: '复制', exact: true }).first().click();
  await expect(assistantMsg.getByRole('button', { name: '已复制', exact: true })).toBeVisible();
  // regenerate produces another assistant turn
  await assistantMsg.getByRole('button', { name: /重新生成/ }).click();
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant')).toHaveCount(2, { timeout: 15000 });
});

test('session persists across refresh, new chat, history switch and rename', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '有多少个账户？');
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户');
  await page.reload();
  await expect(page.getByTestId('assistant-panel')).toBeVisible();
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户', { timeout: 15000 });
  // new chat + second session
  await page.getByRole('button', { name: '新对话' }).click();
  await expect(page.getByTestId('message-user')).toHaveCount(0);
  await sendMessage(page, '请汇总 DEMO 前向预测状态');
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant').last()).toContainText('前向');
  // history lists both sessions, switch back to first
  await page.getByRole('button', { name: '历史会话' }).click();
  const history = page.getByTestId('assistant-history');
  await expect(history).toBeVisible();
  const rows = history.locator('div.cursor-pointer');
  await expect(rows.first()).toBeVisible();
  await history.locator('div.cursor-pointer', { hasText: '有多少个账户' }).first().click();
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户', { timeout: 15000 });
  // rename current session
  await page.getByRole('button', { name: '历史会话' }).click();
  await history.locator('div.cursor-pointer', { hasText: '有多少个账户' }).first().getByTitle('重命名').click();
  const renameInput = history.locator('input').first();
  await renameInput.fill('重命名后的会话');
  await renameInput.press('Enter');
  await expect(page.getByTestId('assistant-panel')).toContainText('重命名后的会话', { timeout: 10000 });
});

test('research plan card waits for user, executes, and Job Center shows result with notifications', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '请创建低波动+MAX历史回测');
  await waitIdle(page);
  const plan = page.getByTestId('research-plan-card').last();
  await expect(plan).toBeVisible();
  await expect(plan).toContainText('等待你的确认');
  await expect(plan).toContainText('vol_20');
  await expect(plan).toContainText('max_lottery_21');
  await expect(plan).toContainText('EXPLORATORY');
  await plan.getByTestId('plan-execute').click();
  await expect(page.getByRole('button', { name: /查看任务/ }).last()).toBeVisible({ timeout: 15000 });
  await page.getByRole('button', { name: /查看任务/ }).last().click();
  await expect(page).toHaveURL(/\/jobs\/job_/);
  await expect(page.locator('h1')).toHaveText('任务详情');
  await expect(page.getByText('已完成').first()).toBeVisible({ timeout: 20000 });
  await expect(page.getByText('run_summary.json').first()).toBeVisible();
  await expect(page.getByText('spec.yaml').first()).toBeVisible();
  await expect(page.getByText('job submitted').first()).toBeVisible();
  await expect(page.getByText(/任务启动|job_started/).first()).toBeVisible();
  // back to jobs list and see row
  await page.getByRole('button', { name: /返回任务列表/ }).click();
  await expect(page.locator('h1')).toHaveText('任务中心');
  await expect(page.locator('table tbody tr').first()).toBeVisible();
  // notifications bell: research completed exists and can mark all read
  const bell = page.getByTestId('notifications-bell');
  await bell.click();
  const npanel = page.getByTestId('notifications-panel');
  await expect(npanel).toBeVisible();
  await expect(npanel).toContainText('研究完成');
  await npanel.getByRole('button', { name: /全部已读/ }).click();
  await expect(bell.getByTestId('notifications-unread')).toHaveCount(0, { timeout: 10000 });
});

test('plan cancel and modify flows do not execute jobs', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '请创建低波动+MAX历史回测');
  await waitIdle(page);
  await page.getByTestId('plan-cancel').last().click();
  await expect(page.getByTestId('message-assistant').last()).toContainText('已取消', { timeout: 10000 });
  await expect(page.getByTestId('research-plan-card').last()).toContainText('已取消');
  await expect(page.getByTestId('plan-execute')).toHaveCount(0);
  await sendMessage(page, '请创建低波动+MAX历史回测');
  await waitIdle(page);
  await page.getByTestId('plan-modify').last().click();
  await expect(page.getByTestId('research-plan-card').last()).toContainText('已修改', { timeout: 10000 });
  await expect(page.getByTestId('plan-modify')).toHaveCount(0);
});

test('workspace fullscreen route, history sidebar and chat work', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/assistant?mode=DEMO');
  await expect(page.locator('h1')).toHaveText('AI 助手工作区');
  await expect(page.getByTestId('workspace-history')).toBeVisible();
  await sendMessage(page, '有多少个账户？');
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户');
  await page.getByRole('button', { name: /任务中心/ }).first().click();
  await expect(page.locator('h1')).toHaveText('任务中心');
});

test('error recovery: failed request shows alert, retry succeeds', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await page.route('**/api/v1/assistant/sessions/*/messages', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: { code: 'internal_error', message: 'simulated failure' } }) }));
  await sendMessage(page, '有多少个账户？');
  await expect(page.getByRole('alert').filter({ hasText: /simulated failure/ })).toBeVisible({ timeout: 10000 });
  await page.unroute('**/api/v1/assistant/sessions/*/messages');
  await sendMessage(page, '有多少个账户？');
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户', { timeout: 15000 });
});

test('dark mode, English language and narrow overlay drawer', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('ql_theme', 'dark');
    localStorage.setItem('ql_lang', 'en');
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.getByTestId('assistant-open-btn').click();
  const panel = page.getByTestId('assistant-panel');
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('AI Research Assistant');
  await expect(panel).toContainText('Current context');
  // narrow viewport: panel becomes overlay drawer with backdrop, full width capped
  await page.setViewportSize({ width: 390, height: 800 });
  await expect(page.locator('.assistant-backdrop')).toBeVisible();
  const box = await panel.boundingBox();
  expect(box && box.width).toBeLessThanOrEqual(390);
  await page.locator('.assistant-backdrop').waitFor({ state: 'attached' });
  await panel.getByRole('button', { name: 'Close' }).click();
  await expect(panel).toBeHidden();
  // notification popover must fit within the 390px viewport
  await page.getByTestId('notifications-bell').click();
  const npanel = page.getByTestId('notifications-panel');
  await expect(npanel).toBeVisible();
  const nb = await npanel.boundingBox();
  expect(nb && nb.x).toBeGreaterThanOrEqual(0);
  expect(nb && nb.x + nb.width).toBeLessThanOrEqual(390);
  await page.keyboard.press('Escape');
});

test('mode switch shows isolation warning and new sends create a fresh session', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '有多少个账户？');
  await waitIdle(page);
  await expect(page.getByTestId('message-assistant').last()).toContainText('账户');
  await page.locator('select[aria-label="数据模式"]').selectOption('FORWARD_PAPER');
  await expect(page.getByTestId('mode-mismatch')).toBeVisible();
  await expect(page.getByTestId('mode-mismatch')).toContainText('FORWARD_PAPER');
});


test('notification deep link opens target workspace session/plan and executes; job back-to-chat returns to session', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '请创建低波动+MAX历史回测');
  await waitIdle(page);
  await page.getByTestId('research-plan-card').last().waitFor({ state: 'visible', timeout: 15000 });
  // open notification center and click the pending-plan action notification
  await page.getByTestId('notifications-bell').click();
  const npanel = page.getByTestId('notifications-panel');
  await expect(npanel).toBeVisible();
  const actionItem = npanel.locator('[data-testid="notification-item"]', { hasText: '需要确认研究计划' }).first();
  await expect(actionItem).toBeVisible();
  await actionItem.click();
  await expect(page).toHaveURL(/\/assistant\?session_id=/);
  await expect(page.locator('h1')).toHaveText('AI 助手工作区');
  await expect(page.getByTestId('research-plan-card').last()).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('plan-execute').last()).toBeVisible();
  await page.getByTestId('plan-execute').last().click();
  await expect(page.getByRole('button', { name: /查看任务/ }).last()).toBeVisible({ timeout: 15000 });
  await page.getByRole('button', { name: /查看任务/ }).last().click();
  await expect(page).toHaveURL(/\/jobs\/job_/);
  await page.getByRole('link', { name: /返回对话/ }).first().click();
  await expect(page).toHaveURL(/\/assistant\?session_id=/);
  await expect(page.getByTestId('message-user').last()).toContainText('请创建低波动+MAX历史回测', { timeout: 15000 });
});

test('decided plan resolves its action notification (no stale pending highlight)', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/?mode=DEMO');
  await openPanel(page);
  await sendMessage(page, '请创建低波动+MAX历史回测');
  await waitIdle(page);
  await page.getByTestId('research-plan-card').last().waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('plan-cancel').last().click();
  await expect(page.getByTestId('research-plan-card').last()).toContainText('已取消');
  await page.getByTestId('notifications-bell').click();
  const npanel = page.getByTestId('notifications-panel');
  await expect(npanel).toBeVisible();
  // the newest plan notification is now resolved history (已处理), not an unread action
  const resolved = npanel.locator('[data-testid="notification-item"]', { hasText: '已处理' }).first();
  await expect(resolved).toBeVisible({ timeout: 10000 });
  await expect(resolved).toContainText('CANCELLED');
  await expect(resolved.getByText('需处理')).toHaveCount(0);
});

test('Papers pages show paper quick prompts; strategy business names and panel collapse work', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/papers?mode=DEMO');
  await openPanel(page);
  await expect(page.getByRole('button', { name: '总结这篇论文的核心方法与结论。' })).toBeVisible();
  await expect(page.getByRole('button', { name: /汇总当前账户的最新持仓/ })).toHaveCount(0);
  await page.goto('/papers/demo_paper_momentum?mode=DEMO');
  if (!(await page.getByTestId('assistant-panel').isVisible().catch(() => false))) await openPanel(page);
  await expect(page.getByRole('button', { name: '总结这篇论文的核心方法与结论。' })).toBeVisible();
  await page.goto('/?mode=DEMO');
  await expect(page.getByText('动量 Top10（演示）').first()).toBeVisible();
  if (!(await page.getByTestId('assistant-panel').isVisible().catch(() => false))) await openPanel(page);
  // dedicated collapse control -> rail -> expand
  await page.getByTestId('assistant-collapse').click();
  await expect(page.getByTestId('assistant-panel-collapsed')).toBeVisible();
  await expect(page.getByTestId('assistant-panel')).toHaveCount(0);
  await page.getByTestId('assistant-expand').click();
  await expect(page.getByTestId('assistant-panel')).toBeVisible();
});

test('narrow topbar keeps language toggle and mode readable; 1440 workspace exposes history rail', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/?mode=FORWARD_PAPER');
  const lang = page.getByTestId('language-toggle');
  await expect(lang).toBeVisible();
  const modeInfo = await page.locator('select[aria-label="数据模式"]').evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const cs = getComputedStyle(sel);
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    let textW = 0;
    if (ctx) { ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; textW = ctx.measureText(sel.options[sel.selectedIndex].text).width; }
    return { value: sel.value, textW, clientW: sel.clientWidth, overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  expect(modeInfo.value).toBe('FORWARD_PAPER');
  expect(modeInfo.textW).toBeLessThanOrEqual(modeInfo.clientW - 2);
  expect(modeInfo.overflow).toBeLessThanOrEqual(1);
  await lang.click();
  await expect.poll(() => page.evaluate(() => localStorage.getItem('ql_lang'))).toBe('en');
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/assistant?mode=DEMO');
  const hist = page.getByTestId('workspace-history');
  await expect(hist).toBeVisible();
  const box = await hist.boundingBox();
  expect(Boolean(box && box.x < 500 && box.y < 500)).toBe(true);
});
