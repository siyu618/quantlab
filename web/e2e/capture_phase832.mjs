// Phase 8.3.2 visual QA + sanitized screenshots (DEMO synthetic + FORWARD_PAPER read-only isolated copy).
// Expects: DEMO server on 8792 (temp dirs) and isolated FORWARD_PAPER copy server on 8790
// (production data-dir read-only, temp artifacts copy). No holdings/tickers are captured.
import { chromium } from '@playwright/test';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const DEMO = process.env.QL_DEMO_URL || 'http://127.0.0.1:8792';
const REAL = process.env.QL_REAL_URL || 'http://127.0.0.1:8790';
const outDir = process.argv[3] || path.join(process.cwd(), '..', 'docs', 'screenshots', 'phase8_3_2');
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

async function shot(page, name, { fullPage = false, wait = 350, locator = null } = {}) {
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
  console.log(`${errors.length ? 'ERR ' : 'OK  '} ${name.padEnd(44)} overflowX=${overflow} sha=${sha.slice(0, 12)} ${errors.slice(0, 2).join(' | ')}`);
  results.push({ name, overflow, errors, sha256: sha });
  return { overflow, errors };
}

async function checkPopoversFit(page, label) {
  const badges = page.getByTestId('status-badge-clickable');
  const n = Math.min(await badges.count(), 10);
  let tested = 0;
  for (let i = 0; i < n; i++) {
    const trigger = badges.nth(i).locator('[role="button"]').first();
    if (!(await trigger.count())) continue;
    await trigger.scrollIntoViewIfNeeded().catch(() => undefined);
    await trigger.click({ timeout: 2000 }).catch(() => undefined);
    await page.waitForTimeout(80);
    const fit = await page.evaluate(() => {
      const el = document.querySelector('[data-testid="status-reason-popover"]');
      const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      if (!el) return { open: false, overflow };
      const r = el.getBoundingClientRect();
      return { open: true, left: r.left, right: r.right, top: r.top, bottom: r.bottom, vw: window.innerWidth, vh: window.innerHeight, overflow };
    });
    if (fit.open) {
      tested += 1;
      check(fit.left >= -1 && fit.right <= fit.vw + 1 && fit.top >= -1 && fit.bottom <= fit.vh + 1 && fit.overflow <= 1,
        `${label} popover #${i} inside viewport (left=${Math.round(fit.left)} right=${Math.round(fit.right)} vw=${fit.vw} overflow=${fit.overflow})`);
    }
    await page.keyboard.press('Escape');
    await page.waitForTimeout(30);
  }
  return tested;
}

async function clippedValues(page, selector) {
  return await page.evaluate((sel) => [...document.querySelectorAll(sel)]
    .filter((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
    .map((el) => ({ text: (el.textContent || '').trim().slice(0, 80), cw: el.clientWidth, sw: el.scrollWidth, ch: el.clientHeight, sh: el.scrollHeight })), selector);
}

// ================= DEMO synthetic — core pages (1440 zh light)
{
  const { ctx, page } = await newPage({ width: 1440, height: 900 });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('forward-tracks-strip').waitFor({ state: 'visible', timeout: 12000 });
  check((await page.getByTestId('forward-tracks-strip').textContent()).includes('V3') || (await page.getByTestId('forward-tracks-strip').textContent()).includes('每日'), 'DEMO overview forward tracks strip visible');
  check((await clippedValues(page, '.kpi-value')).length === 0, 'DEMO overview KPI not truncated at 1440');
  await shot(page, '01-overview-1440-demo.png');

  await page.goto(`${DEMO}/paper?tab=accounts&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('paper-benchmark-strip').waitFor({ state: 'visible', timeout: 12000 });
  check((await page.getByTestId('paper-benchmark-strip').textContent()).includes('SYNTHETIC_DEMO'), 'DEMO paper benchmark strip labelled synthetic');
  await shot(page, '02-paper-accounts-1440-demo.png');

  await page.goto(`${DEMO}/forward?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('CONTINUOUS_PAPER_ACCOUNT_FORWARD').first().waitFor({ state: 'visible', timeout: 12000 });
  check((await page.locator('body').textContent()).includes('DAILY_FACTOR_OBSERVATION_V3'), 'DEMO forward page renders both independent tracks');
  await shot(page, '03-forward-1440-demo.png');

  await page.goto(`${DEMO}/operations?tab=runtime&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('Cpu').first().waitFor({ state: 'visible', timeout: 3000 }).catch(() => undefined);
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
  check((await page.locator('body').textContent()).includes('DEMO') || (await page.locator('body').textContent()).includes('合成'), 'DEMO operations runtime page labelled');
  await shot(page, '04-operations-runtime-1440-demo.png', { fullPage: true });

  await page.goto(`${DEMO}/operations?tab=forward&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('CONTINUOUS_PAPER_ACCOUNT_FORWARD').first().waitFor({ state: 'visible', timeout: 12000 });
  await shot(page, '05-operations-forward-1440-demo.png');

  await page.goto(`${DEMO}/health?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
  await shot(page, '06-health-1440-demo.png', { fullPage: true });

  await page.goto(`${DEMO}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('assistant-input').waitFor({ state: 'visible', timeout: 12000 });
  await shot(page, '07-assistant-1440-demo.png');

  await page.getByTestId('notifications-bell').click();
  await page.getByTestId('notifications-panel').waitFor({ state: 'visible', timeout: 8000 });
  await shot(page, '08-notifications-1440-demo.png');
  await ctx.close();
}

// ================= REAL isolated FORWARD_PAPER server (no holdings/tickers captured)
{
  const { ctx, page } = await newPage({ width: 1440, height: 900 });
  await page.goto(`${REAL}/`, { waitUntil: 'networkidle' });
  await page.getByTestId('forward-tracks-strip').waitFor({ state: 'visible', timeout: 20000 });
  const ovText = await page.locator('body').textContent();
  check(ovText.includes('RESTATED_DERIVED_BENCHMARK_VIEW'), 'real overview shows derived benchmark v2 restated view label');
  check(ovText.includes('18') && ovText.includes('9'), 'real overview forward tracks strip shows both tracks');
  check(!/持仓明细|持仓列表|Positions \/ Holdings/i.test(ovText), 'real overview page does not render holdings/positions tables');
  await shot(page, '09-overview-1440-real.png');

  await page.goto(`${REAL}/forward`, { waitUntil: 'networkidle' });
  await page.getByText('DAILY_FACTOR_OBSERVATION_V3').first().waitFor({ state: 'visible', timeout: 15000 });
  const fwdText = await page.locator('body').textContent();
  check(fwdText.includes('CONTINUOUS_PAPER_ACCOUNT_FORWARD') && fwdText.includes('DAILY_FACTOR_OBSERVATION_V3'), 'real forward page shows legacy + V3 tracks separately');
  check(fwdText.includes('2027-01-04'), 'real forward page shows V3 pending target date 2027-01-04');
  check(fwdText.includes('PERSISTENCE_CONFIRMED_V3'), 'real forward page shows V3 proof grade');
  await shot(page, '10-forward-1440-real.png', { fullPage: true });

  await page.goto(`${REAL}/operations?tab=runtime`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 15000 });
  const rtText = await page.locator('body').textContent();
  check(rtText.includes('CONSISTENT') || rtText.includes('一致'), 'real operations runtime shows consistency state');
  check(rtText.includes('NOT_INSTALLED') || rtText.includes('未安装'), 'real operations shows scheduler NOT_INSTALLED (not configured=installed)');
  check(rtText.includes('RESTATED_DERIVED_BENCHMARK_VIEW'), 'real operations integrity shows derived benchmark view');
  check(!rtText.includes('/Users/'), 'real operations page exposes no absolute local paths');
  check(!rtText.includes('[object Object]'), 'real operations page has no [object Object] rendering');
  await shot(page, '11-operations-runtime-1440-real.png', { fullPage: true });
  await checkPopoversFit(page, 'real operations runtime 1440');

  await page.goto(`${REAL}/operations?tab=overview`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => undefined);
  await page.waitForTimeout(600);
  await shot(page, '12-operations-overview-1440-real.png', { fullPage: true });

  await page.goto(`${REAL}/health`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 15000 });
  check(!(await page.locator('body').textContent()).includes('/Users/'), 'real health page exposes no absolute local paths');
  await shot(page, '13-health-1440-real.png', { fullPage: true });

  await page.getByTestId('notifications-bell').click();
  await page.getByTestId('notifications-panel').waitFor({ state: 'visible', timeout: 8000 });
  await page.waitForTimeout(500);
  const notifText = await page.getByTestId('notifications-panel').textContent();
  check(notifText.includes('placeholder') || notifText.includes('占位') || notifText.includes('V3') || notifText.includes('Runtime') || notifText.includes('运行时'), 'real notification center shows derived system notices');
  await shot(page, '14-notifications-1440-real.png');
  await ctx.close();
}

// ================= responsive viewports (390 / 1280 / 1440 / 1920) on DEMO
for (const width of [390, 1280, 1920]) {
  const { ctx, page } = await newPage({ width, height: width === 390 ? 844 : 960 });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('forward-tracks-strip').waitFor({ state: 'visible', timeout: 12000 });
  const res = await shot(page, `15-overview-${width}-demo.png`);
  check(res.overflow <= 1, `overview no horizontal overflow at ${width} (overflowX=${res.overflow})`);
  await page.goto(`${DEMO}/operations?tab=runtime&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
  const res2 = await shot(page, `16-operations-runtime-${width}-demo.png`);
  check(res2.overflow <= 1, `operations runtime no horizontal overflow at ${width} (overflowX=${res2.overflow})`);
  if (width === 390) await checkPopoversFit(page, 'DEMO operations runtime 390');
  await page.goto(`${DEMO}/forward?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('CONTINUOUS_PAPER_ACCOUNT_FORWARD').first().waitFor({ state: 'visible', timeout: 12000 });
  const res3 = await shot(page, `17-forward-${width}-demo.png`);
  check(res3.overflow <= 1, `forward no horizontal overflow at ${width} (overflowX=${res3.overflow})`);
  if (width === 390) {
    // default Operations tab + all remaining Operations tabs must not overflow at 390
    await page.goto(`${DEMO}/operations?mode=DEMO`, { waitUntil: 'networkidle' });
    await page.getByText(/运维中心|Operations/).first().waitFor({ state: 'visible', timeout: 12000 });
    const ovBody = await page.locator('body').textContent();
    check(!ovBody.includes('[object Object]'), 'DEMO operations overview renders health sections without [object Object]');
    const resOv = await shot(page, '23-operations-overview-390-demo.png', { fullPage: true });
    check(resOv.overflow <= 1, `operations overview no horizontal overflow at 390 (overflowX=${resOv.overflow})`);
    await checkPopoversFit(page, 'DEMO operations overview 390');
    for (const tab of ['overview', 'pipeline', 'scheduler', 'logs', 'health', 'backups', 'parity']) {
      await page.goto(`${DEMO}/operations?tab=${tab}&mode=DEMO`, { waitUntil: 'networkidle' });
      await page.waitForTimeout(350);
      const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      check(ov <= 1, `operations tab ${tab} no horizontal overflow at 390 (overflowX=${ov})`);
      const errs = [...page._errors];
      page._errors.length = 0;
      check(errs.length === 0, `operations tab ${tab} no console errors (${errs.slice(0, 2).join(' | ')})`);
    }
  }
  if (width === 390 || width === 1920) {
    await page.goto(`${DEMO}/health?mode=DEMO`, { waitUntil: 'networkidle' });
    await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
    const res4 = await shot(page, `18-health-${width}-demo.png`, { fullPage: true });
    check(res4.overflow <= 1, `health no horizontal overflow at ${width} (overflowX=${res4.overflow})`);
    await page.goto(`${DEMO}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
    await page.getByTestId('assistant-input').waitFor({ state: 'visible', timeout: 12000 });
    const res5 = await shot(page, `19-assistant-${width}-demo.png`);
    check(res5.overflow <= 1, `assistant no horizontal overflow at ${width} (overflowX=${res5.overflow})`);
  }
  await ctx.close();
}

// ================= dark mode + English (1440)
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  await page.goto(`${DEMO}/operations?tab=runtime&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText(/运行时版本与一致性|Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
  await shot(page, '20-operations-runtime-1440-demo-dark.png', { fullPage: true });
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, lang: 'en' });
  await page.goto(`${DEMO}/forward?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('CONTINUOUS_PAPER_ACCOUNT_FORWARD').first().waitFor({ state: 'visible', timeout: 12000 });
  const txt = await page.locator('body').textContent();
  check(txt.includes('Continuous Paper Account Forward') && txt.includes('Daily Factor Observation V3'), 'English forward labels complete');
  await shot(page, '21-forward-1440-demo-en.png');
  await page.goto(`${DEMO}/operations?tab=runtime&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText(/Runtime Version & Consistency/).first().waitFor({ state: 'visible', timeout: 12000 });
  await shot(page, '22-operations-runtime-1440-demo-en.png', { fullPage: true });
  await ctx.close();
}

await browser.close();
const report = {
  schema: 'quantlab.phase8_3_2_capture.v1',
  captured_at: new Date().toISOString(),
  demo_url: DEMO,
  real_url: REAL,
  n_screenshots: results.length,
  unique_screenshots: hashes.size,
  checks_total: checks.length,
  checks_failed: checks.filter((c) => !c.ok).map((c) => c.label),
  checks,
  results,
  note: 'DEMO screenshots are synthetic; REAL screenshots are from an isolated read-only copy and contain no holdings/tickers/local paths/credentials.',
};
fs.writeFileSync(path.join(outDir, '_capture_report.json'), JSON.stringify(report, null, 2) + '\n');
console.log(`CAPTURE DONE screenshots=${results.length} unique=${hashes.size} checks=${checks.length} failed=${report.checks_failed.length}`);
if (report.checks_failed.length) {
  console.log(report.checks_failed.join('\n'));
  process.exit(1);
}
