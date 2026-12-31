// Phase 8.3 visual QA + sanitized screenshot capture (DEMO synthetic data only, real Chrome).
// Requires an isolated DEMO server, e.g.:
//   QUANTLAB_DATA_DIR=/tmp/ql_capture83_data QUANTLAB_ARTIFACTS_DIR=/tmp/ql_capture83_art \
//     QUANTLAB_MOCK_STREAM_DELAY_S=0.14 uv run quantlab web --demo --port 8792
// Run the DEMO job fixture seed before capture (clearly labelled synthetic):
//   uv run python scripts/seed_phase83_capture_demo.py --artifacts-dir /tmp/ql_capture83_art
// Then: QL_BASE_URL=http://127.0.0.1:8792 node e2e/capture_phase83.mjs docs ../docs/screenshots/phase8_3
import { chromium } from '@playwright/test';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.QL_BASE_URL || 'http://127.0.0.1:8792';
const outDir = process.argv[3] || path.join(process.cwd(), '..', 'docs', 'screenshots', 'phase8_3');
fs.mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--no-proxy-server'] });
const results = [];
const checks = [];
const hashes = new Map();

function check(cond, label) {
  checks.push({ label, ok: Boolean(cond) });
  if (!cond) console.log(`CHECK-FAIL ${label}`);
  return Boolean(cond);
}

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

async function shot(page, name, { fullPage = false, wait = 250, locator = null } = {}) {
  await page.waitForTimeout(wait);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  const errors = [...page._errors];
  page._errors.length = 0;
  const file = path.join(outDir, name);
  if (locator) await locator.screenshot({ path: file });
  else await page.screenshot({ path: file, fullPage });
  const sha = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  if (hashes.has(sha)) check(false, `duplicate screenshot ${name} == ${hashes.get(sha)}`);
  else hashes.set(sha, name);
  console.log(`${errors.length ? 'ERR ' : 'OK  '} ${name.padEnd(40)} overflowX=${overflow} sha=${sha.slice(0, 12)} ${errors.slice(0, 2).join(' | ')}`);
  results.push({ name, overflow, errors, sha256: sha });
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
  await page.waitForTimeout(350);
}

// ================================================================ 1440 x 900 zh light
const { ctx, page } = await newPage({ width: 1440, height: 900 });
await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
await shot(page, '01-assistant-overview.png');
check(!(await page.getByText(/2026-1…|¥6,961,…|Late…|Simu…/).first().isVisible().catch(() => false)), 'briefing facts not truncated at 1440');
await openPanel(page);
check(!(await page.getByTestId('context-change-banner').isVisible().catch(() => false)), 'no false context-change banner on same Overview page');
await shot(page, '02-assistant-panel-open.png');

// streaming state (buffered mock streaming delay 0.14s)
await send(page, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
await page.getByTestId('assistant-streaming').waitFor({ state: 'visible', timeout: 8000 }).catch(() => undefined);
await page.waitForTimeout(450);
const streamingVisible = await page.getByTestId('assistant-streaming').isVisible().catch(() => false);
check(streamingVisible, 'streaming block captured while running');
check(!(await page.getByTestId('assistant-streaming').textContent().catch(() => '')).includes('agent_message_started'), 'no raw progress code in streaming block');
await shot(page, '03-assistant-streaming.png');
await waitIdle(page);

// tool calling + PnL answer (collapse tool card so the answer/table is actually visible)
const lastAsst = page.getByTestId('message-assistant').last();
const toolCard = lastAsst.getByTestId('tool-call-card').first();
await toolCard.getByRole('button').first().click();
await page.waitForTimeout(200);
check((await toolCard.textContent()).includes('参数'), 'tool card expanded shows parameters');
await shot(page, '04-assistant-tool-calling.png');
await toolCard.getByRole('button').first().click(); // collapse again
await page.getByTestId('assistant-messages').evaluate((el) => { el.scrollTop = el.scrollHeight; });
await page.waitForTimeout(250);
const answerText = await lastAsst.textContent();
check(answerText.includes('Mock') && answerText.includes('get_account_summary') && answerText.includes('指标'), 'PnL answer (summary + table) visible');
await shot(page, '05-assistant-pnl-analysis.png');

// research plan card: 06 shows plan summary top; 12 shows actions Execute/Modify/Cancel
await page.getByRole('button', { name: '新对话' }).click();
await page.waitForFunction(() => document.querySelectorAll('[data-testid="message-user"]').length === 0, null, { timeout: 10000 }).catch(() => undefined);
await page.waitForTimeout(300);
await send(page, '请创建低波动+MAX历史回测');
await page.getByTestId('research-plan-card').last().waitFor({ state: 'visible', timeout: 15000 });
await waitIdle(page);
const planCard = page.getByTestId('research-plan-card').last();
await planCard.evaluate((el) => el.scrollIntoView({ block: 'start' }));
await page.waitForTimeout(250);
check((await planCard.textContent()).includes('假设'), 'plan card summary visible');
await shot(page, '06-assistant-research-plan.png');
await page.getByTestId('plan-execute').last().scrollIntoViewIfNeeded();
await page.waitForTimeout(250);
check(await page.getByTestId('plan-execute').last().isVisible(), 'plan Execute button visible');
check(await page.getByTestId('plan-modify').last().isVisible(), 'plan Modify button visible');
check(await page.getByTestId('plan-cancel').last().isVisible(), 'plan Cancel button visible');
await shot(page, '12-waiting-for-user-plan.png');

// approve plan -> job submitted; create a waiting job via API for waiting-state capture
await page.getByTestId('plan-execute').last().click();
await page.getByRole('button', { name: /查看任务/ }).last().waitFor({ state: 'visible', timeout: 15000 });
const ids = await page.evaluate(async () => {
  const auth = await (await fetch('/api/v1/auth/bootstrap')).json();
  const headers = { 'Content-Type': 'application/json', 'X-QuantLab-CSRF': auth.csrf_token, 'X-QuantLab-Mode': 'DEMO' };
  const r = await fetch('/api/v1/jobs', { method: 'POST', headers, body: JSON.stringify({ job_type: 'REPORT_GENERATION', title: 'DEMO 合成示例：研究预算确认（等待用户）', mode: 'DEMO', params: { demo_waiting_for_user: 'DEMO 合成任务：等待用户确认预算后才能继续', topic: '等待确认' } }) });
  const j = await r.json();
  return { waiting: j.job?.job_id };
});
await page.waitForTimeout(1200);
// close panel for clean Job Center full-width captures
await page.getByTestId('assistant-panel').getByRole('button', { name: '关闭' }).click().catch(() => undefined);
await page.getByRole('link', { name: '任务中心' }).click();
await page.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 15000 });
check((await page.locator('table').textContent()).includes('DEMO 合成示例：低波动+MAX'), 'seeded rich DEMO job listed');
check((await page.locator('table').textContent()).includes('运行中的受控研究任务'), 'DEMO running job listed');
await shot(page, '09-job-center.png');
await page.locator('table tbody tr', { hasText: 'DEMO 合成示例：低波动+MAX' }).first().click();
await page.waitForURL(/\/jobs\//);
await page.getByText('validate_research_spec').first().waitFor({ state: 'visible', timeout: 10000 });
check((await page.locator('body').textContent()).includes('feature.vol_20'), 'DAG node pills rendered from real plan.json shape');
check((await page.locator('body').textContent()).includes('个节点'), 'DAG node count rendered');
await page.waitForTimeout(300);
check(!(await page.locator('body').textContent()).includes('[object Object]'), 'no [object Object] in real-shape DAG stages');
await shot(page, '10-job-detail.png', { fullPage: true, wait: 400 });
const timelinePanel = page.locator('section.panel').filter({ hasText: '时间线' }).first();
await timelinePanel.scrollIntoViewIfNeeded();
await timelinePanel.screenshot({ path: path.join(outDir, '11-job-timeline.png') });
const tlSha = crypto.createHash('sha256').update(fs.readFileSync(path.join(outDir, '11-job-timeline.png'))).digest('hex');
check(!hashes.has(tlSha), 'timeline panel screenshot differs from job detail');
hashes.set(tlSha, '11-job-timeline.png');
console.log(`OK  ${'11-job-timeline.png'.padEnd(40)} element-screenshot (timeline panel)`);
results.push({ name: '11-job-timeline.png', overflow: 0, errors: [], sha256: tlSha });
if (ids.waiting) {
  await page.goto(`${BASE}/jobs/${ids.waiting}?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('job-waiting-banner').waitFor({ state: 'visible', timeout: 10000 });
  check(await page.getByTestId('job-waiting-banner').isVisible(), 'waiting-for-user banner visible');
  await shot(page, '13-job-waiting-for-user.png');
}
await page.goto(`${BASE}/jobs/job_demo_running_state?mode=DEMO`, { waitUntil: 'networkidle' });
await page.getByText(/运行中/).first().waitFor({ state: 'visible', timeout: 10000 });
await shot(page, '26-job-running-detail.png');

// notification center
await page.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
await page.getByTestId('notifications-bell').click();
await page.getByTestId('notifications-panel').waitFor({ state: 'visible' });
await shot(page, '14-notification-center.png');
await page.keyboard.press('Escape');

// fullscreen workspace
await page.goto(`${BASE}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
await page.getByTestId('workspace-history').waitFor({ state: 'visible' });
const histBox = await page.getByTestId('workspace-history').boundingBox();
check(Boolean(histBox && histBox.x < 500 && histBox.y < 500), 'workspace history rail visible above fold at 1440');
await shot(page, '08-assistant-fullscreen.png');

// context screenshots on fresh clean sessions
await page.goto(`${BASE}/paper/accounts/D001?mode=DEMO`, { waitUntil: 'networkidle' });
await openPanel(page);
await page.getByRole('button', { name: '新对话' }).click();
await page.waitForFunction(() => document.querySelectorAll('[data-testid="message-user"]').length === 0, null, { timeout: 10000 }).catch(() => undefined);
await attachContext(page);
await page.getByTestId('assistant-context').getByText('D001').first().waitFor({ state: 'visible', timeout: 10000 });
check(!(await page.getByTestId('context-change-banner').isVisible().catch(() => false)), 'no banner after attaching matching account context');
await shot(page, '15-assistant-account-context.png');

await page.goto(`${BASE}/alpha-library/factors/demo_momentum_20?mode=DEMO`, { waitUntil: 'networkidle' });
await openPanel(page);
await page.getByRole('button', { name: '新对话' }).click();
await page.waitForFunction(() => document.querySelectorAll('[data-testid="message-user"]').length === 0, null, { timeout: 10000 }).catch(() => undefined);
await attachContext(page);
await page.getByTestId('assistant-context').getByText('demo_momentum_20').first().waitFor({ state: 'visible', timeout: 10000 });
await shot(page, '16-assistant-factor-context.png');
await ctx.close();

// ================================================================ dark / english / resolutions
{
  const { ctx: c2, page: p2 } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  await p2.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(p2);
  await send(p2, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(p2);
  await shot(p2, '17-assistant-dark.png');
  await c2.close();
}
{
  const { ctx: c3, page: p3 } = await newPage({ width: 1440, height: 900, lang: 'en' });
  await p3.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(p3);
  await send(p3, 'Why did the portfolio lose on 2026-12-30? Analyze every strategy and trading cost.');
  await waitIdle(p3);
  check((await p3.getByTestId('message-assistant').last().textContent()).includes('Mock runtime'), 'English Mock response in English');
  await shot(p3, '18-assistant-english.png');
  await c3.close();
}
{
  const { ctx: c4, page: p4 } = await newPage({ width: 1920, height: 1080 });
  await p4.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(p4);
  await send(p4, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(p4);
  const kpiClipped = await p4.evaluate(() => [...document.querySelectorAll('.kpi-value')]
    .filter((el) => el.scrollWidth > el.clientWidth + 1)
    .map((el) => (el.textContent || '').trim()));
  check(kpiClipped.length === 0, 'no KPI value truncation at 1920 with panel open');
  await shot(p4, '19-assistant-1920x1080.png');
  if (!(await p4.getByTestId('assistant-panel').isVisible().catch(() => false))) await openPanel(p4);
  await p4.getByTestId('assistant-panel').getByRole('button', { name: '关闭' }).click().catch(() => undefined);
  await p4.goto(`${BASE}/jobs?mode=DEMO`, { waitUntil: 'networkidle' });
  await p4.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 10000 });
  check(!(await p4.getByTestId('assistant-panel').isVisible().catch(() => false)), 'panel closed for 1920 job center screenshot');
  await shot(p4, '20-job-center-1920x1080.png');
  await c4.close();
}
{
  const { ctx: c5, page: p5 } = await newPage({ width: 1280, height: 800 });
  await p5.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(p5);
  await send(p5, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(p5);
  await shot(p5, '21-assistant-1280x800.png');
  await p5.goto(`${BASE}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
  await p5.getByTestId('workspace-history').waitFor({ state: 'visible' });
  await shot(p5, '27-workspace-1280x800.png');
  await c5.close();
}
{
  const { ctx: c6, page: p6 } = await newPage({ width: 390, height: 844 });
  await p6.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await openPanel(p6);
  await send(p6, '2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await waitIdle(p6);
  await shot(p6, '22-assistant-narrow-390x844.png');
  // notification popover must fit in the 390px viewport
  await p6.getByTestId('notifications-bell').click({ force: true }).catch(() => undefined);
  const nPanel = p6.getByTestId('notifications-panel');
  if (await nPanel.isVisible().catch(() => false)) {
    const box = await nPanel.boundingBox();
    check(Boolean(box && box.x >= 0 && box.x + box.width <= 390), 'notification popover fits 390px viewport');
    await shot(p6, '28-notification-390x844.png');
    await p6.keyboard.press('Escape');
  }
  // mobile workspace: chat first, composer reachable on load
  await p6.goto(`${BASE}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
  await p6.getByTestId('assistant-input').waitFor({ state: 'visible', timeout: 10000 });
  const inputBox = await p6.getByTestId('assistant-input').boundingBox();
  check(Boolean(inputBox && inputBox.y < 844 && inputBox.y + inputBox.height <= 860), 'mobile workspace input visible near viewport');
  await shot(p6, '24-workspace-390x844.png');
  // ensure the assistant panel is closed before capturing Job Center full width on mobile
  await p6.goto(`${BASE}/?mode=DEMO`, { waitUntil: 'networkidle' });
  if (await p6.getByTestId('assistant-panel').isVisible().catch(() => false)) {
    await p6.getByTestId('assistant-panel').getByTitle('关闭').click().catch(() => undefined);
  }
  await p6.goto(`${BASE}/jobs?mode=DEMO`, { waitUntil: 'networkidle' });
  await p6.locator('table tbody tr').first().waitFor({ state: 'visible', timeout: 10000 });
  await shot(p6, '25-jobs-390x844.png');
  await c6.close();
}
{
  // narrow topbar: language toggle must stay visible and FORWARD_PAPER mode must fit/read cleanly
  const { ctx: c7, page: p7 } = await newPage({ width: 390, height: 844 });
  await p7.goto(`${BASE}/?mode=FORWARD_PAPER`, { waitUntil: 'networkidle' });
  const topbar = await p7.evaluate(() => {
    const sel = document.querySelector('select[aria-label="数据模式"]');
    const lang = document.querySelector('[data-testid="language-toggle"]');
    if (!sel || !lang) return null;
    const cs = getComputedStyle(sel);
    const canvas = document.createElement('canvas');
    const c = canvas.getContext('2d');
    let textW = 0;
    if (c) { c.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; textW = c.measureText(sel.options[sel.selectedIndex].text).width; }
    const lr = lang.getBoundingClientRect();
    return {
      value: sel.value, textW, clientW: sel.clientWidth, langVisible: getComputedStyle(lang).display !== 'none',
      langInView: lr.x >= 0 && lr.right <= 390, overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  });
  check(Boolean(topbar && topbar.langVisible && topbar.langInView), '390 language toggle visible inside viewport');
  check(Boolean(topbar && topbar.value === 'FORWARD_PAPER' && topbar.textW <= topbar.clientW - 2), '390 FORWARD_PAPER mode label fits without clipping');
  check(Boolean(topbar && topbar.overflow <= 1), '390 topbar zero horizontal overflow');
  await p7.getByTestId('language-toggle').click();
  check((await p7.evaluate(() => localStorage.getItem('ql_lang'))) === 'en', '390 language toggle switches language');
  await c7.close();
}

await browser.close();
const problems = results.filter((r) => r.errors.length > 0 || r.overflow > 1);
const failedChecks = checks.filter((c) => !c.ok);
const report = { base: BASE, shots: results.length, uniqueShots: hashes.size, issues: problems, checks, failedChecks };
fs.writeFileSync(path.join(outDir, '_capture_report.json'), JSON.stringify(report, null, 2));
console.log(`DONE ${results.length} screenshots (${hashes.size} unique); issues=${problems.length}; failedChecks=${failedChecks.length}`);
if (problems.length || failedChecks.length) process.exitCode = 1;
