# Web Visual Review — Two Rounds (Real Browser)

Tooling: real headless Google Chrome via Playwright (channel `chrome`,
`--no-proxy-server`), against the running FastAPI production-mode server
(`127.0.0.1:8787`, real read-only production artifacts + HISTORICAL_REPLAY 60d/250d
+ DEMO isolated dataset). No visual PASS is claimed from code reading; every claim
below was verified from captured screenshots (temporary QA sets in `/tmp/qa1`,
`/tmp/qa2`, `/tmp/qa3` and committed sanitized set in `docs/screenshots/phase8/`).

## Coverage matrix

| Dimension | Coverage |
|---|---|
| Pages | 13 core pages: 01-overview, 02-paper-trading, 03-account-detail, 04-positions, 05-orders, 06-forward, 07-operations, 08-alpha-library, 09-factor-detail, 10-research, 11-experiments, 12-papers, 13-data-center; plus factor compare, experiment compare/detail, paper detail, settings, health, research studies, operations pipeline/scheduler/logs/health/backups/parity, data center coverage/failures/market, demo pages |
| Viewports | 1440×900 (primary), 1920×1080, 1280×800, 390×844 mobile |
| Themes | light, dark (CSS variables, charts re-themed), system preference |
| Languages | 中文 (default) and English (complete dictionaries; key-set parity unit test) |
| Data states | real FORWARD_PAPER empty/pending state; HISTORICAL_REPLAY 60d & 250d rich data; DEMO synthetic; delayed data (waiting for 2026-12-30 provider bars); failed task (demo pipeline); negative returns; many positions (211 replay positions); long names (paper titles, industry names); search empty; API error + retry |
| Data modes | FORWARD_PAPER / HISTORICAL_REPLAY (60d, 250d) / DEMO |
| Accessibility basics | semantic headings/labels, keyboard command palette, ESC closing drawers/dialogs, glyph+text status, colour convention switch, tab order, focus-visible outline, no colour-only meaning, responsive no horizontal overflow at tested widths |

Overflow scan results after fixes: global horizontal overflow = 0 for every page at
1440, 1920, 1280, 1440 dark, 1440 English, and 390 mobile (before fixes: 1280
account/factor/paper detail overflowed 42–96 px from topbar controls; 390 mobile
overflowed 88–142 px; research ledger overflowed 274 px).

## Round 1 — function, layout and data integrity

Screenshots captured across all 13 pages (1440) + demo mode + replay. Console errors
and failed HTTP responses were collected: **0 console/page errors, 0 HTTP ≥400**
across 55 route/mode combinations in round 1.

Findings and fixes:

1. **Topbar crowding at 1440** — under the fixed sidebar, an extra offset spacer
   pushed the breadcrumb and squeezed context info into wrapping ("2026-12-\n29").
   Removed spacer; made context strip responsive (full latest-day + data-update
   info at ≥1420 px, compact date only at 1280–1419, hidden <1280); breadcrumb
   truncated safely; search width responsive.
2. **Missing i18n keys rendered raw** (`overview.benchmarkAccountCount`,
   `overview.relative_equal_weight_return`, `overview.worst_account_max_drawdown`,
   `overview.excess`) on Overview KPI strip/ranking. Added keys in zh + en; parity
   test prevents key-set drift.
3. **DEMO total-assets sublabel wrongly said "7 × ¥1,000,000"** (demo has 2 tradable
   accounts). Overview now renders the backend `aggregation_method` string
   (real: 7 tradable accounts; demo: 2 tradable accounts), keeping the benchmark-
   exclusion statement accurate.
4. **Operations overview health cards showed `[object Object]`** — `/operations/
   overview` returned full health section objects while the UI expected state
   strings. Backend now maps section → state for the overview card (full details
   remain on the Health tab).
5. **Legacy backup sorted first and displayed as 无效** — legacy manifest
   `created_at` format `20261229T232731Z` sorted above ISO timestamps. Normalized
   legacy timestamp to ISO; latest now correctly shows the real Phase 7.1 backup
   (`backup_20261230T032316Z_phase7_1_pre_real_run`, integrity valid, 23 files
   1.51 MB).
6. **Paper formula mis-rendered by KaTeX** — real `understanding` formulas mix prose
   and math (`Formation return R_i(t-J,t) = ...; signal at month t ...`), producing
   squashed italic text. Added LaTeX detection: KaTeX renders only formula strings
   containing LaTeX commands (demo formula verified with `.katex`); prose formulas
   render as exact readable text blocks.
7. **Alpha Library table too wide / families lower-case** — combined factor ID +
   Chinese display name into one cell, narrowed expression/metric columns; mapped
   research families to the proper names (Liquidity, Momentum, Reversal, Volatility,
   Size, Volume, Price-Volume, Technical, Share Structure, Price, Risk Filter) from
   real screening metrics instead of raw registry categories.
8. **Positions table industry columns wrapped into 4–5 vertical lines** — rows were
   ~100 px tall. Constrained name/industry widths with ellipsis + title tooltip;
   rows now ~37 px, showing 15 positions per viewport.
9. **Data Center KPI date range overflowed into the next KPI** — date range now two
   lines at 11.5 px; data version wraps; dataset date columns `whitespace-nowrap`
   with fixed widths; labels wrap instead of clipping.
10. **Experiments table rows too tall / key columns off-screen** — set fixed widths
    and nowrap for window/strategy/data-version columns, row height ~31 px; removed
    less-critical costs/created columns from the default table to keep core metrics
    and artifacts visible (detail page shows all fields; horizontal scroll remains
    available).
11. **Research ledger horizontal overflow (274 px)** — wrapped trial-family table in
    `overflow-auto`.
12. **Pipeline step detail empty on first load** — default selection now follows the
    current step (failed/blocked/running/last success), so step detail shows
    immediately on the 17-step timeline/DAG.
13. **Attribution defaulted to benchmark B001** — backend now defaults to the first
    tradable PAPER account (P001), where real forward state is `NO_PRIOR_DAY`
    (honest first-day note) and replay state shows full per-symbol/industry data;
    benchmarks remain selectable.
14. **Account detail preview tables clipped at 1280** — root cause was the topbar
    overflow above; after topbar responsive fix all overflow = 0 at 1280.
15. **Command palette did not close on Escape** — added Escape handling on the
    palette container and a window listener; E2E verifies Escape hides dialog.
16. **Demo 250d/other modes console clean** — verified 0 console errors; rendered
    N/A panels for forward cross-section charts with explicit reasons, and empty
    states for pending paper accounts.

## Round 2 — independent product-designer perspective

Fresh captures after fixes: pages × {1440, 1920, 1280} + dark + en + mobile.
Reviewed density, whitespace, typography hierarchy, chart readability, alignment,
controls, navigation clarity, overflow, dark contrast and i18n.

Findings and fixes:

1. **Topbar at 1280 and 390 still overflowed** (42–96 px desktop, 88–142 px mobile)
   after round-1 tweaks because full context info + search + buttons did not fit.
   Final responsive rules: breadcrumb hidden < 640 px (page title carries context);
   full context info shown ≥ 1420 px only; compact date at 1280–1419; mode select
   max-width 150 px; language/theme/refresh icons compact on mobile; `⌘K` badge
   hidden < 1420. Re-scan: overflow = 0 everywhere.
2. **Mobile overview** — KPI grid collapses to 2 columns with the 7th KPI alone
   (acceptable; keeps full labels readable); mode strip shows full mode + replay
   window; chart controls wrap without clipping; legend scrolls with pager.
3. **Demo forward page charts** — verified charts render (daily new predictions,
   cumulative valid observations, forward return curve, return distribution, rolling
   IC, IC decay, hit rate, stability) in DEMO mode while real FORWARD_PAPER honestly
   shows N/A with reasons. Sample-size warning remains visible in both.
4. **Dark mode contrast** — checked Overview, Paper positions, Alpha Library,
   Operations parity, forward empty overview: text, muted labels, borders, chart
   grids/tooltips and up/down colours (red-up convention preserved in dark via
   lighter tones) meet readable contrast; no white flashes (theme applied pre-paint
   by external `theme-init.js` under CSP).
5. **English layout** — checked all 13 pages at 1440 en: no overflow except 7–11 px
   on account detail / paper detail caused by topbar (fixed in point 1); long
   English labels truncate with titles or wrap; settings language switch updates
   headings immediately.
6. **Explicit data-mode labelling** — every screenshot carries either the blue
   `FORWARD_PAPER` strip, amber `HISTORICAL_REPLAY` strip with `60 个交易日`, or
   violet `DEMO` strip with `合成测试数据` badge; there is no ambiguous "mixed" view.
7. **Summary numbers on later-arriving metrics** — no null/NaN shown as 0: forward
   valid evaluations = 0 (real recorded zero), pending returns = `—`; Overview
   forward today PnL/cumulative = `—` with "尚未生成（未开始交易）"; replay values
   formatted with sign glyph + text.
8. **Pipeline page density** — run list + header metadata + timeline + step detail
   all visible at 1440 with no nested scroll traps (timeline max-height 520 px,
   step detail updates on click); current step selected by default.
9. **Data Center dataset rows** — dataset labels wrap to two lines (bilingual
   labels) making rows 53 px; acceptable for 19 datasets; all readiness/coverage
   columns aligned right with tabular numerals.
10. **Residual polish (not blocking)** — factor table lifecycle column requires
    horizontal scroll at 1440 (visible via table scroll; all key metrics fit);
    attribution chart legend may wrap with many series; Operations health cold load
    ~3 s shows skeleton spinner. These are documented rather than hidden.

## Round 3 — independent visual review of 5278b22 + technical review UI alignment

Independent visual review reported P0=0, P1=9, P2=19 (all fixed; see
`PHASE8_REVIEW.md` §1b). Actions and verification after fixes:

1. **CSV export** — Playwright downloads the file in DEMO and asserts UTF-8 BOM +
   allowlisted header; backend adds cap headers and inline status/error feedback.
2. **Pending honesty** — FORWARD_PAPER risk/attribution rendered `—` everywhere
   (screenshots `paper-risk-forward`, `paper-attribution-forward`,
   `account-detail-forward`); NO_PRIOR_DAY components/reconciliation null; unsigned
   drawdowns; `-0.00` normalized; account-detail risk badge shows 待启动 and defaults
   to paper P001 (not benchmark B001).
3. **KPI/typography** — Chinese + English 1440/1280/1920 scans report no KPI
   overlap or truncation; 8-cell strips collapse to 4×2 below 1321 px; long data
   version / backup ID values wrap; topbar compact mode includes 最新交易日 label;
   English 1440 topbar tightens gaps to overflow 0.
4. **Tables** — Papers shows all columns incl. replication/comparison at 1440
   (rows ≤76 px, no partial row); Research Studies ~31 px rows with updated
   column visible; Parity regressions are cards (no narrow Note column, compact
   `L1–L10`); Trades rows ~44 px with 总费用 and date visible; Accounts shows
   现金比例/cash columns without clipping; Experiments IDs middle-truncated.
5. **Factor detail/compare** — quantile chart renders 10 bars Q1..Q10 with 5/10
   toggle and table matches; raw metrics collapsed; duplicate fields consolidated;
   compare heatmap labels numeric (no NaN) with contrast-aware label colour,
   colorbar separated, N/A cards compact, distinct NAV/IC series colours.
6. **Localization** — zh UI now localizes Risk/Attribution/Scheduler/Parity/
   Backups/Data Center/Health/Forward/Factor notes/statuses/reasons; remaining
   long English strings in scan are source data titles/text or one demo synthetic
   note; canonical codes kept in monospace/tooltip. Vitest covers key parity, used
   keys and dead branches.
7. **Mobile/overflow** — fixed 390 px overflow on `/operations` (scheduler table
   wrapper) and Data Center quality/failures tables; final responsive scan
   (51 routes × 1280/1920/390) reports no global overflow, no KPI issues.
8. **Regenerated screenshots** — all **39** PNGs recaptured from the fixed build
   against the running read-only server: capture log 39×`OK`, `overflowX=0`, no
   console/page errors. `PHASE8_GALLERY.md` embeds all 39.
9. **Re-scan matrix** — final Chrome scans: zh 51 routes (no overflow/KPI issues,
   no console errors; `experiments-compare-demo` scan-URL 400 is an intentionally
   invalid test id pair, real E2E compare passes); en 51 routes + dark 51 routes
   (no overflow/KPI issues); responsive 51 routes × 1280/1920/390 (no overflow/KPI
   issues).
10. **Remaining non-blocking notes** — source-language research/paper titles and
    factor registry descriptions, raw scheduler log lines (monospace scroll,
    sanitised), and some tables' inner horizontal scroll at 1280 px; Chrome-only
    E2E; 69 lint warnings (0 errors).

## Round 4 — final polish batch (round-2 review P2-R1..R9, 2026-12-30)

Round-2 independent review returned PASS (P0=0, remaining P1=0, 9/9 prior P1
fixed) with 13 residual P2 nits. Final polish batch implemented:

1. **Experiments table fit at 1440 and 1280 (R1):** compact headers/columns with
   combined window+data-version cell, short layered badges (`历史探索`/`Exploratory`,
   full label in title), middle-ellipsis run IDs; `table-fixed` layout. Measured
   inner scroll 0 at 1440/1280 in zh and en; last column 产物/成交数 visible.
2. **Data Center › Datasets fit (R2):** combined rows/files and date-range cells,
   localized short headers (`行 / 文件`, `日期范围`, `状态`, `覆盖`), localized group
   badges and Chinese dataset names in zh; 更新时间 visible at 1440/1280 zh/en,
   inner scroll 0.
3. **Research Trial Ledger + EN Papers fit (R3):** family table reduced to 2
   columns with trials/hypotheses/used/limit in a description subline and readable
   middle-ellipsis family IDs; Papers headers shortened in EN/zh with `table-fixed`
   so all 9 columns fit at 1440 and 1280 in both locales.
4. **Papers readability (R4):** middle-ellipsis paper IDs preserving prefixes and
   suffixes (`ang_hodrick_xi…ang_2006`, `jegadeesh_1990`), compact sample period
   `1963-07→2000-12` (no end-year loss), 2-line journal, localized short extraction
   badges (`已提取`/`无文件`/`需 OCR`) with raw enum in title.
5. **Research KPI sublabels (R5):** zh sublabels restored to `已支持` / `已证伪` /
   `证据不足`; EN keeps canonical codes.
6. **Experiment compare (R6):** localized normalization subtitle; backend returns
   `parameter_all` with `differs` flags; UI defaults to `仅显示差异 (N)` and offers
   `显示全部 (M)` toggle (e.g. similar run pair: 1 vs 100 params; baseline vs
   variant: 46 vs 100).
7. **Paper detail capability gaps (R7):** structured rendering `缺失能力: … / 说明: …`
   with localized field labels and flattened values — no raw Python dict/JSON.
8. **Risk replay industry exposure (R8):** % scale moved to top axis with 3 ticks
   (no bottom tick overlap), truncated industry labels, compact self-start cards
   (no ~450 px blank stretch), alert scroll fade/relative wrapper; pending accounts
   show DASH in liquidity/cards.
9. **Pending account cash ratio semantics (R9):** `list_accounts`/`get_account`
   return `cash_ratio`, `turnover`, `max_drawdown`, `daily_return`,
   `cumulative_return` as null with `metrics_pending=true` for `PENDING_START` (or
   no-NAV) accounts; Accounts and Risk now agree on `—`; factual initial cash/equity
   (real amounts) and 0 holdings remain real numbers; pending hint updated; unit
   and real-integration tests assert this.
10. **Extra quick fixes:** mobile panel header min-width lets chart titles stay on
    one line and actions wrap; Factor detail rolling-IC N/A compacted (`!py-4`);
    Data Quality validation badges localized with raw enum title; dataset logical
    group filter chips localized.
11. **Not changed (disclosed remaining P2s):** Backups page whitespace below its
    2-row table (P2-R10); Accounts table at 1280 still uses inner horizontal scroll
    for its 13 columns (fits 1440); source-language research/paper/factor data text,
    raw vendor gap messages and raw scheduler log lines; Chrome-only E2E; 70
    non-blocking lint warnings (0 errors).
12. **Verification:** targeted DOM measurements show 0 inner scroll for
    Experiments/Datasets/Papers/Research-ledger at 1440 and 1280 zh+en; final scans
    no global overflow; E2E 13/13; Vitest 31; pytest full suite and ruff re-run;
    screenshots regenerated after the final code commit (code_version in
    `operations.png`/`system-health.png` matches that commit).

## Sanitised committed screenshots

All screenshots in `docs/screenshots/phase8/` are either:

* **HISTORICAL_REPLAY** (labelled amber on every screenshot): simulated historical
  replay only, never forward evidence;
* **DEMO** (labelled violet + `合成测试数据`): synthetic data;
* **real FORWARD_PAPER / research / warehouse metadata**: real read-only state with
  no unpublished prediction tickers, no target weights, no raw market bars and no
  holdings (forward pages show pending/empty state; Data Center shows metadata
  counts only; market K-line screenshot uses DEMO synthetic bars).

See `docs/PHASE8_GALLERY.md` for the embedded gallery with provenance per image.

## Phase 8.3 addendum — assistant & Job Center visual QA (2026-12-31)

Independent visual/UX review of the Phase 8.3 UI at `d5f59f0` returned FIX REQUIRED
(0 P0, 11 P1, 11 P2). Fixes were verified in real Chrome on an isolated DEMO server:

* **Fixed P1s:** notification/deep-link navigation to target workspace session/plan and
  back-to-chat; resolved notification state after plan decisions; untruncated AI Briefing
  facts; nowrap scrollable PnL/Markdown tables; no false context-change banner; Papers
  quick prompts; localized strategy business names; DSML/XML stripping with hidden-output
  notice; real DAG rendering; accurate non-duplicate screenshots; mobile notification
  popover within 390 px.
* **Fixed actionable P2s:** compact toolbar; mobile workspace chat-first with composer
  reachable; KPI auto-fit grid; single localized streaming status row; localized job
  steps/events/states; running-state detail; panel collapse rail; localized error
  details; clickable `tc_` citations; narrow topbar select; English Mock answer/table.
* **Round-2 fixes (post-7fb4f4e):** standalone/unpaired DSML closing tags (full-width
  bars) stripped in backend+frontend rendering with exact legacy payload tests; DAG
  object stages formatted without `[object Object]`; KPI grids container-responsive so
  1920 Overview panel-open and Paper 1440 panel-open values never truncate; legacy
  EXECUTED-plan notifications rendered resolved with neutral badges and reworded body
  without DB writes (legacy message header shows decided badge); 390px topbar keeps
  language toggle visible/clickable and `FORWARD_PAPER` fits with 0 overflow; workspace
  shows a 238px history rail at ≥1360px (right status rail ≥1536px); 10-job-detail is
  full-page, 08 shows the 1440 history rail+chat, 19 has untruncated KPIs; scenario doc
  corrected to 5 FAILED rows.
* **Capture:** `web/e2e/capture_phase83.mjs` + `scripts/seed_phase83_capture_demo.py`
  (synthetic DEMO fixtures only) captured **26 screenshots (26 unique SHA-256),
  issues=0, failedChecks=0, 28/28 assertions**, across 1440×900 zh light/dark/en,
  1920×1080, 1280×800 and 390×844; every page shot `overflowX=0`. Gallery:
  `docs/PHASE8_3_GALLERY.md`; raw report `docs/screenshots/phase8_3/_capture_report.json`.
* **Tests:** Vitest 50 passed (11 files), Playwright 28 passed (14 existing + 14
  assistant flows), frontend typecheck pass, lint 0 errors / 84 warnings, build pass.
