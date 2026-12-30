// Real browser performance measurement against a running QuantLab web server.
// Usage: QL_BASE_URL=http://127.0.0.1:8787 node e2e/perf.mjs [--json out.json]
import { chromium } from '@playwright/test';
import fs from 'node:fs';

const BASE = process.env.QL_BASE_URL || 'http://127.0.0.1:8787';
const jsonFlag = process.argv.indexOf('--json');
const outJson = jsonFlag >= 0 ? process.argv[jsonFlag + 1] : null;
const REPEATS = Number(process.env.QL_PERF_REPEATS || 3);

const pages = [
  ['overview_forward', '/?range=3M'],
  ['overview_replay_60d', '/?mode=HISTORICAL_REPLAY&range=3M'],
  ['overview_replay_250d', '/?mode=HISTORICAL_REPLAY&replay_window=250d&range=ALL'],
  ['paper_accounts_replay', '/paper?tab=accounts&mode=HISTORICAL_REPLAY'],
  ['paper_positions_replay', '/paper?tab=positions&mode=HISTORICAL_REPLAY'],
  ['account_detail_replay', '/paper/accounts/P001?mode=HISTORICAL_REPLAY'],
  ['forward', '/forward'],
  ['operations_overview', '/operations'],
  ['operations_parity', '/operations?tab=parity'],
  ['alpha_library', '/alpha-library'],
  ['factor_detail', '/alpha-library/factors/reversal_20'],
  ['research', '/research?tab=hypotheses'],
  ['experiments', '/experiments'],
  ['papers', '/papers'],
  ['paper_detail', '/papers/jegadeesh_titman_1993'],
  ['data_center', '/data-center'],
  ['health', '/health'],
];

const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--no-proxy-server'] });

async function measureOnce(ctx, url, cold) {
  const page = await ctx.newPage();
  const t0 = Date.now();
  await page.goto(BASE + url, { waitUntil: 'domcontentloaded', timeout: 40000 });
  await page.locator('h1').first().waitFor({ state: 'visible', timeout: 30000 });
  const tH1 = Date.now() - t0;
  // ready: no loading spinner/skeleton and at least one h1 + data area settled
  await page.waitForFunction(() => {
    const busy = document.querySelectorAll('[aria-busy="true"], .skeleton, .animate-spin').length;
    return busy === 0;
  }, undefined, { timeout: 30000 }).catch(() => undefined);
  await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => undefined);
  const tReady = Date.now() - t0;
  const nav = await page.evaluate(() => {
    const e = performance.getEntriesByType('navigation')[0];
    return e ? { dcl: Math.round(e.domContentLoadedEventEnd), load: Math.round(e.loadEventEnd), ttfb: Math.round(e.responseStart), transfer: Math.round(e.transferSize || 0) } : null;
  });
  await page.close();
  return { cold, t_h1_ms: tH1, t_ready_ms: tReady, nav };
}

const results = [];
for (const [name, url] of pages) {
  // cold browser context (empty HTTP cache) + server cache state as-is
  const coldCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const coldRuns = [];
  for (let i = 0; i < REPEATS; i++) {
    const c = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    coldRuns.push(await measureOnce(c, url, true));
    await c.close();
  }
  await coldCtx.close();
  // warm: same context reload
  const warmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const warmPage = await warmCtx.newPage();
  await warmPage.goto(BASE + url, { waitUntil: 'networkidle' }).catch(() => undefined);
  await warmPage.close();
  const warmRuns = [];
  for (let i = 0; i < REPEATS; i++) {
    const p = await warmCtx.newPage();
    const t0 = Date.now();
    await p.goto(BASE + url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    await p.locator('h1').first().waitFor({ state: 'visible', timeout: 30000 });
    const tH1 = Date.now() - t0;
    await p.waitForFunction(() => document.querySelectorAll('[aria-busy="true"], .skeleton, .animate-spin').length === 0, undefined, { timeout: 30000 }).catch(() => undefined);
    await p.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => undefined);
    const tReady = Date.now() - t0;
    warmRuns.push({ t_h1_ms: tH1, t_ready_ms: tReady });
    await p.close();
  }
  await warmCtx.close();
  const med = (arr, k) => { const s = arr.map((x) => x[k]).sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
  results.push({
    name, url,
    cold_h1_median_ms: med(coldRuns, 't_h1_ms'), cold_ready_median_ms: med(coldRuns, 't_ready_ms'),
    warm_h1_median_ms: med(warmRuns, 't_h1_ms'), warm_ready_median_ms: med(warmRuns, 't_ready_ms'),
    cold_runs: coldRuns.map((r) => ({ h1: r.t_h1_ms, ready: r.t_ready_ms, nav: r.nav })),
    warm_runs: warmRuns,
  });
  console.log(`${name.padEnd(24)} cold ready=${results[results.length - 1].cold_ready_median_ms}ms  warm ready=${results[results.length - 1].warm_ready_median_ms}ms  warm h1=${results[results.length - 1].warm_h1_median_ms}ms`);
}
await browser.close();
const summary = { base_url: BASE, repeats: REPEATS, pages: results };
if (outJson) fs.writeFileSync(outJson, JSON.stringify(summary, null, 2));
