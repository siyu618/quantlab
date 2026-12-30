// Visual QA + documentation screenshot capture using real Chrome (Playwright).
// Usage:
//   QL_BASE_URL=http://127.0.0.1:8787 node e2e/capture.mjs qa /tmp/qa2
//   QL_BASE_URL=http://127.0.0.1:8787 node e2e/capture.mjs docs docs/screenshots/phase8
import { chromium } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.QL_BASE_URL || 'http://127.0.0.1:8787';
const mode = process.argv[2] || 'qa';
const outDir = process.argv[3] || '/tmp/qa2';
fs.mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--no-proxy-server'] });

async function newPage({ width = 1440, height = 900, lang = 'zh', theme = 'light', convention = 'red_up' } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
  await ctx.addInitScript(({ lang, theme, convention }) => {
    localStorage.setItem('ql_lang', lang);
    localStorage.setItem('ql_theme', theme);
    localStorage.setItem('ql_color_convention', convention);
  }, { lang, theme, convention });
  const page = await ctx.newPage();
  page._errors = [];
  page.on('console', (m) => { if (m.type() === 'error') page._errors.push(m.text()); });
  page.on('pageerror', (e) => page._errors.push('PAGEERR ' + e.message));
  return { ctx, page };
}

async function shot(page, url, name, { wait = 500, fullPage = false } = {}) {
  const errors = [];
  page._errors.length = 0;
  await page.goto(BASE + url, { waitUntil: 'networkidle', timeout: 40000 });
  await page.waitForTimeout(wait);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  const h1 = await page.locator('h1').first().textContent().catch(() => '');
  await page.screenshot({ path: path.join(outDir, name), fullPage });
  console.log(`${page._errors.length ? 'ERR ' : 'OK  '} ${name.padEnd(42)} overflowX=${overflow} ${page._errors.slice(0, 2).join(' | ')}`);
  return { overflow, errors: [...page._errors], h1 };
}

if (mode === 'docs') {
  // Sanitized committed screenshots: HISTORICAL_REPLAY (labelled) for rich paper pages,
  // DEMO (labelled) for demo-only pages, real FORWARD_PAPER empty states / read-only research.
  const { ctx: c1, page: p1 } = await newPage({ width: 1440, height: 900 });
  await shot(p1, '/?mode=HISTORICAL_REPLAY&range=3M', 'overview-light.png');
  await shot(p1, '/paper?tab=accounts&mode=HISTORICAL_REPLAY', 'paper-trading.png');
  await shot(p1, '/paper?tab=positions&mode=HISTORICAL_REPLAY', 'paper-positions.png');
  await shot(p1, '/paper?tab=orders&mode=HISTORICAL_REPLAY', 'paper-orders.png');
  await shot(p1, '/paper?tab=attribution&mode=HISTORICAL_REPLAY', 'paper-attribution.png');
  await shot(p1, '/paper/accounts/P001?mode=HISTORICAL_REPLAY', 'account-detail.png');
  await shot(p1, '/?range=3M', 'overview-forward-empty.png');
  await shot(p1, '/forward', 'forward-validation.png');
  await shot(p1, '/operations?tab=parity', 'operations-parity.png');
  await shot(p1, '/operations?tab=pipeline', 'operations-pipeline.png');
  await shot(p1, '/operations?tab=scheduler', 'operations-scheduler.png');
  await shot(p1, '/operations', 'operations.png');
  await shot(p1, '/alpha-library', 'alpha-library.png');
  await shot(p1, '/alpha-library/factors/reversal_20', 'factor-detail.png');
  await shot(p1, '/alpha-library/compare?ids=reversal_20,momentum_20', 'factor-compare.png');
  await shot(p1, '/research?tab=hypotheses', 'research.png');
  await shot(p1, '/research?tab=studies', 'research-studies.png');
  await shot(p1, '/experiments', 'experiments.png');
  await shot(p1, '/experiments/compare?ids=p3_rev20_baseline,pf_reversal_20_20261229T120246Z_e862fe', 'experiment-compare.png');
  await shot(p1, '/papers', 'papers.png');
  await shot(p1, '/papers/jegadeesh_titman_1993', 'paper-detail.png');
  await shot(p1, '/data-center', 'data-center.png');
  await shot(p1, '/settings', 'settings.png');
  await shot(p1, '/health', 'system-health.png');
  await c1.close();

  const { ctx: c2, page: p2 } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  await shot(p2, '/?mode=HISTORICAL_REPLAY&range=3M', 'overview-dark.png');
  await shot(p2, '/paper?tab=positions&mode=HISTORICAL_REPLAY', 'paper-positions-dark.png');
  await shot(p2, '/alpha-library', 'alpha-library-dark.png');
  await shot(p2, '/operations?tab=parity', 'operations-parity-dark.png');
  await shot(p2, '/?range=3M', 'overview-forward-empty-dark.png');
  await c2.close();

  const { ctx: c3, page: p3 } = await newPage({ width: 1440, height: 900, lang: 'en' });
  await shot(p3, '/?mode=HISTORICAL_REPLAY&range=3M', 'overview-en.png');
  await shot(p3, '/paper?tab=positions&mode=HISTORICAL_REPLAY', 'paper-positions-en.png');
  await shot(p3, '/forward', 'forward-validation-en.png');
  await c3.close();

  const { ctx: c4, page: p4 } = await newPage({ width: 1440, height: 900 });
  await shot(p4, '/?mode=DEMO', 'demo-overview.png');
  await shot(p4, '/forward?mode=DEMO', 'demo-forward-validation.png');
  await shot(p4, '/data-center?tab=market&stock=000001&mode=DEMO', 'demo-data-market.png');
  await shot(p4, '/paper/accounts/D001?mode=DEMO', 'demo-account-detail.png');
  await c4.close();

  const { ctx: c5, page: p5 } = await newPage({ width: 1920, height: 1080 });
  await shot(p5, '/?mode=HISTORICAL_REPLAY&range=3M', 'overview-1920.png');
  await c5.close();

  const { ctx: c6, page: p6 } = await newPage({ width: 390, height: 844 });
  await shot(p6, '/?mode=HISTORICAL_REPLAY&range=3M', 'mobile-overview.png');
  await shot(p6, '/paper?tab=positions&mode=HISTORICAL_REPLAY', 'mobile-positions.png');
  await c6.close();
} else {
  // QA matrix: 13 pages x 3 viewports, plus dark/en/state variations
  const pages = [
    ['01-overview', '/?mode=HISTORICAL_REPLAY&range=3M'],
    ['02-paper-trading', '/paper?tab=positions&mode=HISTORICAL_REPLAY'],
    ['03-account-detail', '/paper/accounts/P001?mode=HISTORICAL_REPLAY'],
    ['04-positions', '/paper?tab=positions&mode=HISTORICAL_REPLAY&industry=货币金融服务'],
    ['05-orders', '/paper?tab=orders&mode=HISTORICAL_REPLAY'],
    ['06-forward', '/forward'],
    ['07-operations', '/operations?tab=parity'],
    ['08-alpha-library', '/alpha-library'],
    ['09-factor-detail', '/alpha-library/factors/reversal_20'],
    ['10-research', '/research?tab=hypotheses'],
    ['11-experiments', '/experiments'],
    ['12-papers', '/papers/jegadeesh_titman_1993'],
    ['13-data-center', '/data-center'],
  ];
  for (const [w, h] of [[1440, 900], [1920, 1080], [1280, 800]]) {
    const { ctx, page } = await newPage({ width: w, height: h });
    for (const [name, url] of pages) {
      const res = await shot(page, url, `${name}-${w}x${h}.png`);
      if (res.overflow > 1 && name !== '07-operations') console.log(`  !! global overflow ${name} ${w}: ${res.overflow}`);
    }
    await ctx.close();
  }
  const { ctx: cd, page: pd } = await newPage({ width: 1440, height: 900, theme: 'dark' });
  for (const [name, url] of pages) await shot(pd, url, `${name}-dark.png`);
  await cd.close();
  const { ctx: ce, page: pe } = await newPage({ width: 1440, height: 900, lang: 'en' });
  for (const [name, url] of pages) await shot(pe, url, `${name}-en.png`);
  await ce.close();
  const { ctx: cm, page: pm } = await newPage({ width: 390, height: 844 });
  for (const [name, url] of [pages[0], pages[1], pages[5], pages[7], pages[12]]) await shot(pm, url, `${name}-mobile.png`);
  await cm.close();
}
await browser.close();
