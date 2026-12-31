// Phase 8.3.1 visual QA + sanitized screenshots (DEMO synthetic + FORWARD_PAPER read-only copy).
// Expects: DEMO server on 8792 (temp dirs, mock streaming delay), FORWARD_PAPER copy server on 8793
// (production data-dir read-only, temp artifacts copy), both serving web/dist.
import { chromium } from '@playwright/test';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const DEMO = process.env.QL_DEMO_URL || 'http://127.0.0.1:8792';
const REAL = process.env.QL_REAL_URL || 'http://127.0.0.1:8793';
const outDir = process.argv[3] || path.join(process.cwd(), '..', 'docs', 'screenshots', 'phase8_3_1');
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

async function shot(page, name, { fullPage = false, wait = 300, locator = null } = {}) {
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
  console.log(`${errors.length ? 'ERR ' : 'OK  '} ${name.padEnd(46)} overflowX=${overflow} sha=${sha.slice(0, 12)} ${errors.slice(0, 2).join(' | ')}`);
  results.push({ name, overflow, errors, sha256: sha });
  return { overflow, errors };
}

async function clippedValues(page, selector) {
  return await page.evaluate((sel) => [...document.querySelectorAll(sel)]
    .filter((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
    .map((el) => ({ text: (el.textContent || '').trim().slice(0, 80), cw: el.clientWidth, sw: el.scrollWidth, ch: el.clientHeight, sh: el.scrollHeight })), selector);
}

// ================= DEMO synthetic (1440 zh light)
{
  const { ctx, page } = await newPage({ width: 1440, height: 900 });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('benchmark-strip').waitFor({ state: 'visible', timeout: 10000 });
  check((await page.getByTestId('benchmark-strip').textContent()).includes('SYNTHETIC_DEMO'), 'DEMO overview benchmark/accounting strip clearly labelled synthetic');
  check((await clippedValues(page, '.kpi-value')).length === 0, 'DEMO overview KPI values not truncated at 1440');
  await shot(page, '01-overview-1440.png');

  await page.goto(`${DEMO}/paper?tab=accounts&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('paper-benchmark-strip').waitFor({ state: 'visible', timeout: 10000 });
  check((await page.getByTestId('paper-benchmark-strip').textContent()).includes('SYNTHETIC_DEMO'), 'Paper accounts strip labelled synthetic');
  check((await clippedValues(page, '.kpi-value')).length === 0, 'Paper accounts KPI values not truncated at 1440');
  check((await page.locator('table').textContent()).includes('D001'), 'Paper accounts list renders');
  await shot(page, '02-paper-accounts-1440.png');

  await page.goto(`${DEMO}/paper?tab=trades&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('execution-audit-strip').waitFor({ state: 'visible', timeout: 10000 });
  check((await page.getByTestId('execution-audit-strip').textContent()).includes('DEMO') || (await page.getByTestId('execution-audit-strip').textContent()).includes('SYNTHETIC_DEMO'), 'Trades execution audit strip visible in DEMO');
  const firstRow = page.locator('table tbody tr').first();
  await firstRow.click();
  await page.getByTestId('trade-execution-detail').waitFor({ state: 'visible', timeout: 10000 });
  const detailText = await page.getByTestId('trade-execution-detail').textContent();
  check(/THEORETICAL_OPEN_V2|V2/.test(detailText) && /DEMO/.test(detailText), 'Trade execution detail expands with V2 fields (DEMO synthetic)');
  await shot(page, '03-trades-audit-detail-1440.png');

  await page.goto(`${DEMO}/paper?tab=attribution&account=D001&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByText('成本拆分').first().waitFor({ state: 'visible', timeout: 10000 });
  const attrText = await page.locator('body').textContent();
  check(attrText.includes('日内市场价格变动') && attrText.includes('基准相对表现') && attrText.includes('总执行成本'), 'Attribution shows granular v2 components and benchmark-relative view');
  await shot(page, '04-attribution-granular-1440.png');

  await page.goto(`${DEMO}/paper/accounts/D001?tab=recon&mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('independent-recon').waitFor({ state: 'visible', timeout: 10000 });
  await page.getByTestId('independent-recon').click();
  check((await page.getByTestId('independent-recon').textContent()).includes('SYNTHETIC_DEMO'), 'Account detail shows independent reconciliation (DEMO synthetic)');
  await shot(page, '05-account-recon-1440.png');

  // Assistant: streaming elapsed timer, provenance strip, completed steps, stop control
  await page.goto(`${DEMO}/assistant?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('assistant-input').fill('2026年12月30日为什么亏了？请分析每个策略和交易费用。');
  await page.getByTestId('assistant-input').press('Enter');
  await page.getByTestId('assistant-streaming').waitFor({ state: 'visible', timeout: 8000 });
  await page.getByTestId('assistant-elapsed').waitFor({ state: 'visible', timeout: 5000 });
  await page.waitForTimeout(450);
  check((await page.getByTestId('assistant-streaming').textContent()).includes('已耗时'), 'Assistant streaming shows elapsed timer');
  check(!(await page.getByTestId('assistant-streaming').textContent()).includes('agent_message_started'), 'Assistant streaming has no raw progress codes');
  check(await page.getByTestId('assistant-data-provenance').isVisible(), 'Assistant data provenance strip visible');
  await shot(page, '06-assistant-streaming-1440.png');
  await page.getByTestId('assistant-send').waitFor({ state: 'visible', timeout: 25000 });
  await page.waitForTimeout(600);
  await shot(page, '07-assistant-answer-1440.png');
  check((await clippedValues(page, '.kpi-value')).length === 0, 'No KPI truncation after assistant panel (1440)');
  await ctx.close();
}

// ================= DEMO dark / English / viewports
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('benchmark-strip').waitFor({ state: 'visible' });
  await shot(page, '08-overview-dark-1440.png');
  await ctx.close();
}
{
  const { ctx, page } = await newPage({ width: 1440, height: 900, lang: 'en' });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('benchmark-strip').waitFor({ state: 'visible' });
  const strip = await page.getByTestId('benchmark-strip').textContent();
  check(strip.includes('Benchmark & accounting checks') && strip.includes('SYNTHETIC_DEMO'), 'English overview benchmark strip translated');
  await shot(page, '09-overview-en-1440.png');
  await ctx.close();
}
for (const [w, h, name] of [[1920, 1080, '10-overview-1920.png'], [1280, 800, '11-overview-1280.png'], [390, 844, '12-overview-390.png']]) {
  const { ctx, page } = await newPage({ width: w, height: h });
  await page.goto(`${DEMO}/?mode=DEMO`, { waitUntil: 'networkidle' });
  await page.getByTestId('benchmark-strip').waitFor({ state: 'visible' });
  check((await clippedValues(page, '.kpi-value')).length === 0, `KPI values fit at ${w}px (DEMO)`);
  await shot(page, name);
  if (w === 390) {
    await page.goto(`${DEMO}/paper?tab=trades&mode=DEMO`, { waitUntil: 'networkidle' });
    await page.locator('table tbody tr').first().waitFor({ state: 'visible' });
    await shot(page, '13-trades-390.png');
    await page.goto(`${DEMO}/paper?tab=attribution&account=D001&mode=DEMO`, { waitUntil: 'networkidle' });
    await page.getByText('成本拆分').first().waitFor({ state: 'visible' });
    await shot(page, '14-attribution-390.png');
  }
  await ctx.close();
}

// ================= FORWARD_PAPER real read-only copy (no raw holdings in shots)
{
  const { ctx, page } = await newPage({ width: 1440, height: 900 });
  const t0 = Date.now();
  await page.goto(`${REAL}/?mode=FORWARD_PAPER`, { waitUntil: 'networkidle', timeout: 60000 });
  const loadMs = Date.now() - t0;
  await page.getByTestId('benchmark-strip').waitFor({ state: 'visible', timeout: 30000 });
  const strip = await page.getByTestId('benchmark-strip').textContent();
  check(strip.includes('READY'), 'FORWARD_PAPER benchmark status READY');
  check(strip.includes('open_to_close'), 'FORWARD_PAPER first-day matched interval open_to_close');
  check(/PASS/.test(strip), 'FORWARD_PAPER accounting status PASS');
  check(!strip.includes('SYNTHETIC_DEMO') && !strip.includes('DEMO'), 'FORWARD_PAPER strip clearly distinct from DEMO');
  check((await clippedValues(page, '.kpi-value')).length === 0, 'FORWARD_PAPER Overview KPI not truncated 1440');
  const bodyText = await page.locator('body').textContent();
  check(bodyText.includes('¥6,961,765.79'), 'FORWARD_PAPER total assets displayed in full');
  check(/0\.42%|0\.4216%/.test(strip), 'FORWARD_PAPER CSI500 matched return displayed');
  await shot(page, '15-overview-forward-paper-1440.png');

  await page.goto(`${REAL}/paper/accounts/P005?mode=FORWARD_PAPER`, { waitUntil: 'networkidle', timeout: 60000 });
  await page.getByTestId('account-benchmark-strip').waitFor({ state: 'visible', timeout: 30000 });
  const accStrip = await page.getByTestId('account-benchmark-strip').textContent();
  check(accStrip.includes('READY') && accStrip.includes('PASS'), 'P005 account benchmark READY + accounting PASS');
  const accBody = await page.locator('body').textContent();
  check(accBody.includes('1,005,581.59'), 'P005 total equity shows exact ledger value 1,005,581.59');
  check(!accBody.includes('1,005,581.18'), 'P005 old inconsistent value 1,005,581.18 not shown');
  await shot(page, '16-account-p005-forward-paper-1440.png');

  await page.goto(`${REAL}/paper?tab=attribution&account=P005&date=2026-12-30&mode=FORWARD_PAPER`, { waitUntil: 'networkidle', timeout: 60000 });
  await page.getByText('成本拆分').first().waitFor({ state: 'visible', timeout: 30000 });
  const attrBody = await page.locator('body').textContent();
  check(attrBody.includes('FIRST_DAY_OPEN_BUILD') || attrBody.includes('首日开盘建仓'), 'P005 first-day attribution status visible');
  check(attrBody.includes('5,581.59') && attrBody.includes('6,375.50') && attrBody.includes('489.85'), 'P005 attribution components match ledger (intraday 6,375.50, slippage -489.85)');
  check(attrBody.includes('0.42%') || attrBody.includes('0.4216%'), 'Attribution benchmark-relative return shown');
  // element crop of the attribution breakdown panel (avoids per-symbol table rows)
  const breakdownPanel = page.locator('section.panel').first();
  await breakdownPanel.scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  const file = path.join(outDir, '17-attribution-p005-forward-panel.png');
  await breakdownPanel.screenshot({ path: file });
  const sha = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  check(!hashes.has(sha), 'attribution panel screenshot unique');
  hashes.set(sha, '17-attribution-p005-forward-panel.png');
  console.log(`OK  ${'17-attribution-p005-forward-panel.png'.padEnd(46)} element-screenshot`);
  results.push({ name: '17-attribution-p005-forward-panel.png', overflow: 0, errors: [], sha256: sha });

  // real overview at 390/1280/1920 + dark/en (no extra committed screenshots needed; assertions only)
  for (const [w, h, lang, theme] of [[390, 844, 'zh', 'light'], [1280, 800, 'zh', 'light'], [1920, 1080, 'zh', 'light'], [1440, 900, 'en', 'light'], [1440, 900, 'zh', 'dark']]) {
    if (w === 1440 && lang === 'zh' && theme === 'light') continue;
    const { ctx: cx, page: px } = await newPage({ width: w, height: h, lang, theme });
    await px.goto(`${REAL}/?mode=FORWARD_PAPER`, { waitUntil: 'networkidle', timeout: 60000 });
    await px.getByTestId('benchmark-strip').waitFor({ state: 'visible', timeout: 30000 });
    const clipped = await clippedValues(px, '.kpi-value');
    check(clipped.length === 0, `FORWARD_PAPER KPI not truncated ${w}px ${lang} ${theme}`);
    const ov = await px.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    check(ov <= 1, `FORWARD_PAPER no overflow ${w}px ${lang} ${theme}`);
    const txt = await px.getByTestId('benchmark-strip').textContent();
    check(txt.includes('READY') && !txt.includes('SYNTHETIC_DEMO'), `FORWARD_PAPER strip READY distinct from DEMO ${w}px ${lang} ${theme}`);
    await cx.close();
  }
  results.push({ name: 'forward-paper-http-load', overflow: 0, errors: [], sha256: '', load_ms: loadMs });
  console.log(`INFO FORWARD_PAPER overview load_ms=${loadMs}`);
  await ctx.close();
}

await browser.close();
const problems = results.filter((r) => r.errors.length > 0 || r.overflow > 1);
const failedChecks = checks.filter((c) => !c.ok);
const report = { base: 'DEMO+FORWARD_PAPER(read-only copy)', shots: results.filter((r) => r.sha256).length, uniqueShots: hashes.size, issues: problems, checks, failedChecks, results };
fs.writeFileSync(path.join(outDir, '_capture_report.json'), JSON.stringify(report, null, 2));
console.log(`DONE ${report.shots} screenshots (${hashes.size} unique); issues=${problems.length}; failedChecks=${failedChecks.length}`);
if (problems.length || failedChecks.length) process.exitCode = 1;
