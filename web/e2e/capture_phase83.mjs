// Phase 8.3 visual QA + sanitized screenshot capture (DEMO synthetic data only, real Chrome).
// Usage: QL_BASE_URL=http://127.0.0.1:8792 node e2e/capture_phase83.mjs docs ../docs/screenshots/phase8_3
import { chromium } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.QL_BASE_URL || 'http://127.0.0.1:8792';
const outDir = process.argv[3] || path.join(process.cwd(), '..', 'docs', 'screenshots', 'phase8_3');
fs.mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--no-proxy-server'] });

async function newPage({ width = 1440, height = 900, lang = 'zh', theme = 'light' } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
  await ctx.addInitScript(({ lang, theme }) => {
    localStorage.setItem('ql_lang', lang);
    localStorage.setItem('ql_theme', theme);
    localStorage.setItem('ql_color_convention', 'red_up');
  }, { lang, theme });
  const page = await ctx.newPage();
  page._errors = [];
  page.on('console', (m) => { if (m.type() === 'error') page._errors.push(m.text()); });
  page.on('pageerror', (e) => page._errors.push('PAGEERR ' + e.message));
  return { ctx, page };
}

async function shot(page, name, { fullPage = false, wait = 250 } = {}) {
  await page.waitForTimeout(wait);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  const errors = [...page._errors];
  page._errors.length = 0;
  await page.screenshot({ path: path.join(outDir, name), fullPage });
  console.log(`${errors.length ? 'ERR ' : 'OK  '} ${name.padEnd(40)} overflowX=${overflow} ${errors.slice(0, 2).join(' | ')}`);
  return { overflow, errors };
}

async function openPanel(page) {
  const visible = await page.getByTestId('assistant-panel').isVisible().catch(() => false);
  if (!visible) await page.getByTestId('assistant-open-btn').click();
  await page.getByTestId('assistant-panel').waitFor({ state: 'visible' });
}

async function attachContext(page) {
  await page.waitForTimeout(400);
  const update = page.getByRole('button', { name: '更新上下文' });
  if (await update.isVisible().catch(() => false)) {
    await update.click();
    return;
  }
  const attach = page.getByTestId('assistant-context').getByRole('button', { name: /关联当前页面/ });
  if (await attach.isVisible().catch(() => false)) await attach.click();
  await page.waitForTimeout(300);
}

async function send(page, text) {
  const input = page.getByTestId('assistant-input');
  const before = await page.getByTestId('message-user').count();
  await input.fill(text);
  await input.press('Enter');
  await page.waitForFunction((n) => document.querySelectorAll('[data-testid="message-user"]').length > n || document.querySelectorAll('[data-testid="message-assistant"]').length > 0, before, { timeout: 10000 }).catch(() => undefined);
}

async function waitIdle(page) {
  await page.waitForTimeout(300);
  await page.getByTestId('assistant-send').waitFor({ state: 'visible', timeout: 25000 });
  await page.getByTestId('assistant-streaming').waitFor({ state: 'detached', timeout: 25000 }).catch(() => undefined);
  await page.waitForTimeout(250);
}

const results = [];

// ---------------------------------------------------------------- 1440 x 900 zh light
{
  const { ctx, page } = await newPage({ width: 1440, height: 900 });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  results.push(await shot(page, '01-assistant-overview.png'));
  await openPanel(page);
  results.push(await shot(page, '02-assistant-panel-open.png'));

  // streaming: send PnL question and capture while streaming
  await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await page.getByTestId('assistant-streaming').waitFor({ state: 'visible', timeout: 8000 }).catch(() => undefined);
  await page.waitForTimeout(350);
  results.push(await shot(page, '03-assistant-streaming.png'));
  await waitIdle(page);
  await page.getByTestId('assistant-panel').getByRole('button', { name: '关闭' }).click();

  // streaming may have finished too quickly if mock delay off; ensure a final tool answer screenshot
  await openPanel(page);
  const input = page.getByTestId('assistant-input');
  if (await page.getByTestId('message-assistant').count() === 0) {
    await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
    await waitIdle(page);
  }
  await page.getByTestId('message-assistant').last().getByTestId('tool-call-card').first().getByRole('button').first().click().catch(() => undefined);
  results.push(await shot(page, '04-assistant-tool-calling.png'));
  results.push(await shot(page, '05-assistant-pnl-analysis.png'));

  // research plan + waiting for user
  await page.getByRole('button', { name: '新对话' }).click();
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="message-user"]').length === 0, null, { timeout: 10000 }).catch(() => undefined);
  await page.waitForTimeout(300);
  await send(page, '请创建低波动+MAX历史回测');
  await page.getByTestId('research-plan-card').last().waitFor({ state: 'visible', timeout: 15000 });
  await waitIdle(page);
  await page.getByTestId('research-plan-card').last().waitFor({ state: 'visible', timeout: 10000 });
  await page.getByTestId('research-plan-card').last().evaluate((el) => el.scrollIntoView({ block: 'start' }));
  await page.waitForTimeout(200);
  results.push(await shot(page, '06-assistant-research-plan.png'));
  results.push(await shot(page, '12-waiting-for-user-plan.png'));

  // approve -> job submitted -> job center
  await page.getByTestId('plan-execute').last().click();
  await page.getByRole('button', { name: /查看任务/ }).last().waitFor({ state: 'visible', timeout: 15000 });
  const jobHref = await page.evaluate(async () => {
    const auth = await (await fetch('/api/v1/auth/bootstrap')).json();
    const headers = { 'Content-Type': 'application/json', 'X-QuantLab-CSRF': auth.csrf_token, 'X-QuantLab-Mode': 'DEMO' };
    const r = await fetch('/api/v1/jobs', { method: 'POST', headers, body: JSON.stringify({ job_type: 'REPORT_GENERATION', title: 'DEMO 研究预算确认（等待用户）', mode: 'DEMO', params: { demo_waiting_for_user: 'DEMO 合成任务：等待用户确认预算后才能继续', topic: '等待确认' } }) });
    const j = await r.json();
    const r2 = await fetch('/api/v1/jobs', { method: 'POST', headers, body: JSON.stringify({ job_type: 'REPORT_GENERATION', title: 'DEMO 首日盈亏简报生成', mode: 'DEMO', params: { topic: '2026-12-30 首日盈亏摘要' } }) });
    const j2 = await r2.json();
    return { waiting: j.job?.job_id, done: j2.job?.job_id };
  });
  await page.waitForTimeout(1600);
  // close the panel to capture Job Center at full width
  await page.getByTestId('assistant-panel').getByRole('button', { name: '关闭' }).click().catch(() => undefined);
  await page.getByRole('link', { name: '任务中心' }).click();
  await page.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 15000 });
  results.push(await shot(page, '09-job-center.png'));
  await page.locator('table tbody tr').first().click();
  await page.waitForURL(/\/jobs\/job_/);
  await page.getByText('已完成').first().waitFor({ state: 'visible', timeout: 20000 });
  results.push(await shot(page, '10-job-detail.png'));
  // timeline element screenshot region / full
  await page.getByText('时间线').first().scrollIntoViewIfNeeded();
  await page.waitForTimeout(200);
  results.push(await shot(page, '11-job-timeline.png'));
  await page.getByRole('button', { name: /返回任务列表/ }).click();
  await page.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 10000 });
  // waiting-for-user job detail
  if (jobHref.waiting) {
    await page.goto(`${BASE}/jobs/${jobHref.waiting}?mode=DEMO`, { waitUntil: 'networkidle' });
    await page.getByTestId('job-waiting-banner').waitFor({ state: 'visible', timeout: 10000 });
    results.push(await shot(page, '13-job-waiting-for-user.png'));
  }
  // notification center
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('notifications-bell').click();
  await page.getByTestId('notifications-panel').waitFor({ state: 'visible' });
  results.push(await shot(page, '14-notification-center.png'));
  await page.keyboard.press('Escape');

  // fullscreen workspace
  await page.goto(`${BASE}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('workspace-history').waitFor({ state: 'visible' });
  results.push(await shot(page, '08-assistant-fullscreen.png'));

  // account context
  await page.goto(`${BASE}/paper/accounts/D001?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await attachContext(page);
  await page.getByTestId('assistant-context').getByText('D001').first().waitFor({ state: 'visible', timeout: 10000 });
  results.push(await shot(page, '15-assistant-account-context.png'));

  // factor context
  await page.goto(`${BASE}/alpha-library/factors/demo_momentum_20?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await attachContext(page);
  await page.getByTestId('assistant-context').getByText('demo_momentum_20').first().waitFor({ state: 'visible', timeout: 10000 });
  results.push(await shot(page, '16-assistant-factor-context.png'));
  await ctx.close();
}

// ---------------------------------------------------------------- dark / english / resolutions
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(page);
  results.push(await shot(page, '17-assistant-dark.png'));
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, lang: 'en' });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await send(page, 'Why did the portfolio lose on 2026-12-30? Analyze every strategy and trading cost.');
  await waitIdle(page);
  results.push(await shot(page, '18-assistant-english.png'));
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 1920, height: 1080 });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(page);
  results.push(await shot(page, '19-assistant-1920x1080.png'));
  await page.goto(`${BASE}/jobs?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 10000 }).catch(() => undefined);
  results.push(await shot(page, '20-job-center-1920x1080.png'));
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 1280, height: 800 });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(page);
  results.push(await shot(page, '21-assistant-1280x800.png'));
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 390, height: 844 });
  await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(page);
  await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(page);
  results.push(await shot(page, '22-assistant-narrow-390x844.png'));
  await ctx.close();
}

await browser.close();
const errs = results.filter((r) => r.errors.length > 0 || r.overflow > 1);
fs.writeFileSync(path.join(outDir, '_capture_report.json'), JSON.stringify({ base: BASE, shots: results.length, issues: errs }, null, 2));
console.log(`DONE ${results.length} screenshots; issues=${errs.length}`);
