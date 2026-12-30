# Phase 8 Results — QuantLab Web Workspace

Date: 2026-12-30 (Asia/Shanghai). Branch: `siyu618/phase8-web-workspace`, base
`main` d0f9ebd. All results below are either **real read-only production state**,
**HISTORICAL_REPLAY** (simulated history, labelled), **DEMO** (synthetic, labelled)
or **synthetic TEST DATA** tests — each labelled in place.

## 1. Delivered artifacts

| Area | Location |
|---|---|
| Backend (FastAPI + Pydantic v2, read-only) | `src/quantlab/web/` (app, config, dependencies, cache, sqlite_ro, doctor, schemas, serializers, 9 routers, 11 services) |
| Runtime-export forward counting fix | `src/quantlab/operations/runtime_export.py` (`count_forward_outcomes` + 9 split metrics), `docs/runtime/*` regenerated, `quantlab runtime verify` ok |
| CLI | `quantlab web [--port 8787] [--dev] [--demo] [--mode] [--replay-window]`; `quantlab web doctor [--json]` |
| Frontend (React 18 + TS + Vite 6 + Tailwind + TanStack Query/Table + ECharts + KaTeX + Lucide) | `web/` (source + `package.json` + `package-lock.json`; `node_modules`/`dist` git-ignored) |
| Frontend tests | `web/src/**/*.test.ts(x)` (Vitest + RTL, 24 tests) |
| E2E + visual/performance tooling | `web/e2e/app.spec.ts` (9 Playwright tests), `web/e2e/capture.mjs`, `web/e2e/perf.mjs` |
| Backend tests | `tests/unit/test_phase8_web.py` (17 tests), `tests/integration/test_phase8_web_cli.py` (3), `tests/integration/test_phase8_web_real.py` (1, gated by `QUANTLAB_PHASE8_REAL_ROOT`), `tests/phase8_helpers.py`; runtime export tests updated (+1 new counting test) |
| Performance script | `scripts/benchmark_phase8_web.py` |
| Docs | `PHASE8_DESIGN.md`, `PHASE8_PROGRESS.md`, `PHASE8_RESULTS.md`, `PHASE8_REVIEW.md`, `PHASE8_DATA_MAPPING.md`, `WEB_WORKSPACE.md`, `WEB_ARCHITECTURE.md`, `WEB_API.md`, `WEB_USER_GUIDE.md`, `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`; README/AGENTS/CLAUDE + skills updated |
| Screenshots | `docs/screenshots/phase8/` (39 sanitized PNGs, regenerated after round-3 fixes; all 39 embedded in `PHASE8_GALLERY.md`) |
| Parity reference | `configs/web/parity_reference.json` (transcribed from `docs/EXECUTION_PARITY.md`) |

## 2. Real production read-only verification (FORWARD_PAPER, 2026-12-30 ~14:20 CST)

Read-only API against production (`--data-dir $HOME/quantlab/data
--artifacts-dir $HOME/quantlab/artifacts`):

* **Latest stock/index date:** 2026-12-29; 2026-12-30 bars not yet published
  (readiness `WAITING_FOR_PROVIDER`, header "等待数据发布").
* **Data version:** `dv_e724ee24c92f`; 19 datasets; stock_bars 12,059,594 rows,
  5,584 stocks, 6 indices; storage 2.31 GB data / 17.29 GB artifacts.
* **Paper accounts:** 9 total = 7 tradable PAPER (`PENDING_START`, 0 holdings,
  0 orders, 0 trades) + 2 theoretical benchmarks (`B001` EW market, `B002` CSI500).
  Total simulated assets (tradable only) = **¥7,000,000.00** = 7 × ¥1,000,000
  initial capital; today PnL = `—` (not generated); cumulative return = `—`;
  active strategies 0 / 7 registered.
* **Forward observation ledger:** 18 observations = 9 `TRUE_PROSPECTIVE` +
  9 `BACKFILLED`; 9 evaluation records (all legacy `INSUFFICIENT_DATA` on the
  backfilled rows); **0 valid realised returns**; 9 pending; 0 waiting-for-data;
  0 failed; 0 invalid; 1 independent observation day (signal date 2026-12-29;
  target 2026-12-30). All 18 observations are `LEGACY_V1`/`LEGACY_V2` (no
  publication confirmations; 0 V3). No realised forward returns exist yet.
* **Alpha Library:** 64 registered factors, 64 with research metrics (2016–2025
  exploratory); 18 unique Phase 6 alpha candidates, all 18
  `PENDING_CONFIRMATION` (no explicit primary signal recorded).
* **Research:** 49 completed studies (V2 engine + V1), 91 gaps (open), 19
  hypotheses (3 supported, 7 refuted, 2 inconclusive, 7 draft), 63 memory items,
  33 critic reviews + 2 V1 reviews, budget round2 5/5 hypotheses, 30/60
  experiments, 30/60 configs; pending forward validation = 9.
* **Experiments:** 88 backtest runs (84 historical exploratory + 4 historical
  validation).
* **Papers:** 6 registered papers (5 with local PDFs, 1 `NO_FILE` access blocked),
  90 evidence rows.
* **Operations:** latest daily run `day_forward_paper_20261230` `WAITING_FOR_DATA`
  (17 steps, 1/17 completed, blocked at step 2 Data Availability); previous run
  `day_forward_paper_20261229` **`COMPLETED`** (17/17 steps; verified via API/DB in the real integration test). Scheduler **NOT
  installed** (`launchd_plist_installed=false`), no timer installed. Latest backup
  `backup_20261230T032316Z_phase7_1_pre_real_run` valid (23 files, 1.51 MB,
  integrity ok); legacy pre-7.1 backup retained. Parity overall `PARTIAL`
  (`all_passed=false`): 60d after-fix L1–L10 PASS; 250d independent L1–L5 only;
  legacy engine NOT full parity.
* **Production DB byte identity:** SHA-256 of `paper.sqlite`, `forward.sqlite`,
  `registry.sqlite`, `knowledge.sqlite`, `meta.sqlite`, `quantlab.duckdb` recorded
  before all activity and re-checked after the round-3 API/browser/scan/test
  activity (at final verification): **identical** (diff empty):
  `paper 1e36db0e…61c6e`, `forward ef7ab041…b391d`, `registry e28e55eb…cf60`,
  `knowledge 44c8491b…9b03`, `meta f3f3872d…ece50`, `duckdb 7598b1d4…5e1`.
  Production `-wal` stayed 0 bytes; no production DB/artifact was modified.
  Backup files/sidecars are verified hash-only and the real integration test
  asserts `artifacts/backups` file sizes/mtimes/SHA-256 unchanged across
  `/health`, `/operations/overview`, `/operations/backups`. **Honest caveat:** an
  earlier pre-fix build's `/health` call had touched a production backup `-shm`
  mtime (found by the technical review); after switching to hash-only manifest
  verification, backup sidecars are not opened/touched (regression + real test).

## 3. Forward counting fix (before vs after)

| Metric | Before (buggy) | After (fixed) |
|---|---|---|
| `forward_evaluations` | 9 (counted all evaluation rows incl. 9 legacy `INSUFFICIENT_DATA`) | removed / replaced by split metrics |
| `forward_predictions_total` | — | 18 |
| `forward_true_prospective` | 9 | 9 |
| `forward_backfilled` | 9 | 9 |
| `forward_invalid` | — | 0 |
| `forward_evaluation_records` | — | 9 |
| `forward_valid_realized_returns` | — (implied 9) | **0** |
| `forward_pending` | — | 9 |
| `forward_waiting_for_data` | — | 0 |
| `forward_failed` | — | 0 |
| headless headline extras | — | `insufficient_data: 9`, `missed: 0`, `legacy_insufficient_data_evaluations: 9` |

Runtime export: summary now has 26 allowlisted items (`REQUIRED_ITEMS`);
`docs/runtime/*` regenerated; `uv run quantlab runtime verify --json` → `ok: true,
issues: []`. New unit test `test_count_forward_outcomes_split_metrics_and_valid_return_rules`
covers valid return, legacy INSUFFICIENT_DATA exclusion, backfilled/invalid
exclusion, duplicate conflicts, same-value duplicates counted once, NaN/absurd
returns rejected. Non-test real production files: no changes to code outside
runtime_export fix + web package.

## 4. Tests executed

| Suite | Command | Result |
|---|---|---|
| Python lint | `uv run ruff check .` | **All checks passed** |
| Full Python tests (without real env) | `uv run pytest -q` | **564 collected → 562 passed, 2 skipped, 0 failed** (baseline 541 passed + 1 skipped) |
| Real production read-only integration | `QUANTLAB_PHASE8_REAL_ROOT=$HOME/quantlab uv run pytest tests/integration/test_phase8_web_real.py -q` | **1 passed** (real production read-only API assertions + SHA-256 invariance) |
| Frontend typecheck | `cd web && npm run typecheck` | passed (tsc --noEmit) |
| Frontend lint | `cd web && npm run lint` | 0 errors (69 unused-var/hook warnings remaining, non-blocking) |
| Frontend unit tests | `cd web && npm test` | **31 passed** (7 files; includes used-key parity, quantile helpers, localize, settings preview) |
| Frontend production build | `cd web && npm run build` | passed (Vite 6, dist served by FastAPI) |
| Playwright E2E | `cd web && NO_PROXY=127.0.0.1,localhost npx playwright test` | **13 passed** (real Chrome, DEMO server auto-started; adds CSV download, URL persistence, local docs, settings preview) |
| Browser smoke matrix | capture script over 55 route/mode combos | 0 console errors, 0 HTTP errors |

Test coverage highlights (synthetic TEST DATA): endpoint contract across all
routes/modes, pagination/filter/sort, CSV export + BOM + formula injection guard + HTTP CSV cap headers,
read-only hash invariance, WAL read semantics (empty vs unmerged WAL), concurrent
reader/writer snapshot non-blocking, mode isolation + missing-source empty states,
path traversal / invalid symbol / dataset / factor / document handling, write
methods 405, validation error envelopes, cache hit/miss + source-signature
invalidation, forward counting rules, `web doctor`, OpenAPI contains only GET
methods.

Frontend tests: formatting (money/percent/NAV/turnover/null vs zero/dates/tone+arrow),
CSV escaping/injection guard, zh/en key-set parity, API mode headers (replay
window only in replay) + error envelopes + no write helpers, AppState deep-link
mode/window + URL/session sync + theme + colour convention, StatusBadge glyph+text,
ToneValue null, ErrorState retry, DataTable sort/empty.

## 5. Performance (detailed in `WEB_PERFORMANCE.md`)

* API: 49 endpoints × 20 warm runs → **warm P50 max 83.68 ms, warm P95 max
  90.72 ms**, complex-aggregate warm P95 max 48.58 ms; cold first-hit max
  3.28 s (`operations_overview` full health scan), `data_overview` cold 1.04 s;
  warm copies 4.85 ms / 11.59 ms.
* Browser (real Chrome, 1440×900): homepage ready **1.41 s** cold server
  (1.33 s replay 60d, 1.62 s replay 250d ALL), **~0.60 s** warm; warm h1
  67–170 ms; all pages ~0.57–0.68 s warm ready. Targets (<2 s home, <300 ms hot
  P95, <2 s complex) met; slow cold paths disclosed.
* Cache: keyed by mode/window/fingerprint (source DB/artifact sizes+mtimes incl.
  WAL/SHM) + params; invalidation tested; stats endpoint `/api/v1/meta/cache`.

## 6. Visual QA (detailed in `WEB_VISUAL_REVIEW.md`)

Two real-browser rounds; 16 + 10 findings fixed (topbar responsive overflow,
missing i18n keys, `[object Object]` health sections, legacy backup ordering,
prose formula KaTeX mis-render, factor family names/widths, positions row height,
data center KPI overflow, research ledger overflow, experiments density, pipeline
default step, attribution default account, Escape palette close, mobile/1280
overflow). Final overflow scan = 0 across 1440/1920/1280/dark/en/390.
39 sanitized screenshots committed under `docs/screenshots/phase8/`.

## 7. Final acceptance — 22 questions and answers

Legend for every answer: **[Implemented]** code/feature exists; **[Synthetic test]**
verified with TEST DATA; **[Historical replay]** verified with labelled replay DB;
**[Real read]** verified against production read-only; **[Real forward]** verified
from real forward ledger (currently no matured outcomes); **[Real fills]** none
(production has 0 trades; replay fills are simulated, never real fills).

1. **Is the complete read-only web product delivered (design + FastAPI backend + React
   frontend + CLI + tests + docs)?**
   **Yes — [Implemented]**. `src/quantlab/web/` (9 routers, 11 services, Pydantic
   schemas, OpenAPI at `/api/openapi.json`), `web/` production build served by
   FastAPI, `quantlab web` / `web doctor`, docs set and screenshots. Verified by
   full pytest (562 passed, 2 skipped), frontend tests/build, Playwright E2E, real
   browser captures. *[Synthetic test]* [Real read] for production endpoints.
2. **Are all required pages implemented and functional with real data or honest
   empty/error states?**
   **Yes — [Implemented]**. Overview, Paper Trading (7 tabs), Forward Validation,
   Research Center (6 tabs), Alpha Library (+detail/compare), Experiments
   (+detail/compare), Papers (+detail), Data Center (8 tabs), Operations (7 tabs),
   Settings, Health, global search. All 55 route/mode checks loaded with 0 console
   errors; real forward empty/pending state is honest (`—`, N/A panels with reasons);
   replay/demo pages show real replay / labelled synthetic data. *[Real read]*
   [Historical replay] [Synthetic test].
3. **Is production strictly read-only (no DB writes, no advanced trading days, no
   orders/predictions/timers/brokers) and byte-unchanged?**
   **Yes — [Implemented] [Real read]**. GET/HEAD/OPTIONS only (writes → 405
   `read_only_violation`); read-only SQLite URIs; no write/SQL/path endpoints; no
   broker/timers. SHA-256 of 6 production DBs identical before/after; `-wal` stayed
   0 bytes; [Synthetic test] asserts hash-tree invariance after API calls.
4. **Is SQLite read-only handling correct for WAL cases and concurrent writers?**
   **Yes — [Implemented] [Synthetic test]**. `read_only_uri` uses `immutable=1` only
   when `-wal` is absent/empty, plain `mode=ro` for a non-empty unmerged WAL; tests
   prove committed WAL rows visible, uncommitted hidden, no sidecar creation in
   immutable case, and a concurrent writer commits without being blocked while a
   snapshot reader keeps a consistent view. [Real read]: production `paper.sqlite`
   has empty WAL → immutable URI; hash unchanged.
5. **Is the Phase 7.1 forward-counting bug fixed with split metrics and strict
   valid-return rules? What are the real numbers?**
   **Yes — [Implemented] [Synthetic test] [Real read]**. 9 split metrics replace
   `forward_evaluations`; valid realised return requires TRUE_PROSPECTIVE source +
   EVALUATED + finite plausible return + no duplicate conflicts; legacy
   INSUFFICIENT_DATA/BACKFILLED/INVALID excluded. Production: predictions 18,
   true prospective 9, backfilled 9, invalid 0, evaluation records 9, **valid
   realised returns 0**, pending 9, waiting 0, failed 0, insufficient 9. Runtime
   export regenerated and verified.
6. **Are SIGNAL OBSERVATION vs CONTINUOUS PAPER ACCOUNT and V1/V2/V3 separated with
   no misleading annualized metrics?**
   **Yes — [Implemented] [Real read] [Synthetic test]**. Forward page shows
   separate source cards (`forward.sqlite` vs `paper.sqlite`), proof-grade counts
   (production LEGACY_V1 9 / LEGACY_V2 9 / V3 0), no annualized Sharpe/return/
   significance (explicit insufficient-sample warning), cross-section charts N/A
   until matured. Observation drawer timeline and hashes; no target tickers or
   `payload_path` returned. [Real forward]: 9 pending, 0 realised returns; no
   realised forward returns are claimed.
7. **Are the three data modes isolated and prominently labelled with URL deep links?**
   **Yes — [Implemented] [Real read] [Historical replay] [Synthetic test]**. Mode
   header/query + URL `?mode=` + sessionStorage; banner strip (blue/amber/violet)
   plus select; 60d/250d replay selector; DEMO never touches production paths and
   adds `synthetic_demo: true`; missing replay window returns `available:false`
   with no fallback; tests isolate DEMO with nonexistent production dirs and
   verify replay vs forward layers.
8. **Is Overview aggregation correct (7 tradable accounts only, 2 benchmarks
   excluded, null vs zero distinguished) with complete chart/ranking/table?**
   **Yes — [Implemented] [Real read] [Synthetic test]**. Production ¥7,000,000.00,
   initial ¥7,000,000.00, today PnL/cumulative `—`, active 0/7, benchmarks B001/B002
   only in chart legends; synthetic test proves benchmark exclusion and pending
   account null returns vs recorded zero. [Historical replay] 60d: 7 accounts, NAV
   curves, CSI500/EW benchmarks, daily PnL/drawdown/utilization charts, ranking
   with sparklines, comparison table.
9. **Is Paper Trading complete (accounts/detail/positions/orders/trades/ledger/
   attribution/risk) incl. filters, CSV and order detail?**
   **Yes — [Implemented] [Real read] [Historical replay] [Synthetic test]**.
   Production accounts/empty positions/orders/trades; replay backs all tabs with
   real simulated data; positions filters (account/search/industry/profit/
   valuation/frozen) + backend CSV (UTF-8 BOM, formula-injection guarded, 10k cap
   with visible feedback; Playwright-verified download); pending accounts show `—`
   for risk/attribution (no placeholder zeros); order detail drawer
   with signal, quantities, fill price, fees, events, trades; ledger reconciliation
   checks; attribution components + non-additive separation + per-symbol/industry;
   risk metrics with explicit N/A (annualized <20 obs, industry exposure if absent).
   [Real fills]: none exist; all fills are local simulated replay/test data.
10. **Is Operations complete (17-step pipeline, scheduler installed vs configured,
    logs, health, backups, parity with partial disclosure)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. Real pipeline 17 steps
    (`WAITING_FOR_DATA` at step 2, with timeline/DAG/detail); scheduler configured
    but **NOT installed** explicitly shown (config never implies installed);
    heartbeat/lock/next plan; sanitized structured logs + trace; health areas;
    backups hash-only manifest verification (backup SQLite never opened; latest
    real backup valid, legacy flagged; file/sidecar mtimes unchanged);
    parity L1–L10 with `PARTIAL` / `all_passed=false`, 60d PASS vs 250d L1–L5 only
    vs legacy engine NOT full parity, before/after tables and disclosures.
    [Historical replay] completed pipeline runs with 17 steps.
11. **Is Alpha Library complete (64 real factors, families, 16-section detail,
    compare, Phase 6 pending-confirmation fix)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. 64 built-in factors with
    real 2016–2025 metrics merged (rank IC, ICIR, HAC t, coverage, turnover,
    correlation, quality/bias, lifecycle, metadata), 11 family chips, search/
    filters, 2–5 compare (signal correlation heatmap/pairwise similarity/yearly IC
    overlay; honest N/A for return correlation & Top-N overlap), 16 detail sections
    with unavailable reasons; 18 Phase 6 alphas all `PENDING_CONFIRMATION` with
    `primary_metric = null` (never defaults to first Rank IC metric); state
    forward validation explicitly NOT_VALIDATED.
12. **Is Research Center complete (KPIs, 6 tabs, refuted prominent, relations and
    cross-links)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. Real KPIs (49 studies, 91
    gaps, 19 hypotheses: 3 supported / 7 refuted / 2 inconclusive / 7 draft, 9
    pending forward, budget 5/5 & 30/60); tabs Studies/Hypotheses/Gaps/Memory/
    Review/Trial Ledger; refuted hypotheses banner + red cards; drawers include
    acceptance criteria, budgets, critic reviews, events and relations
    (SUPPORTS/CONTRADICTS/EXTENDS/SUPERSEDES/DERIVED_FROM) with links to studies,
    factors, alphas and papers. All labelled EXPLORATORY.
13. **Are Experiments complete (MLflow-like list, compare with diffs and
    comparability warnings, layer split)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. 88 runs with metrics/
    config/hashes/data version/artifacts; layer cards separate historical
    exploratory (84), historical validation (4), real forward (link), simulated
    accounts (link); 2–6 compare shows config/parameter diff, metric diff,
    window/definition diff, artifacts matrix, normalized NAV overlay and explicit
    not-comparable warnings (tests/E2E verify); detail page full metrics/config/
    data quality/summary/artifacts. Historical only, never forward evidence.
14. **Are Papers complete (registry, KaTeX formulas, original vs A-share separation,
    difference analysis, evidence pages, controlled PDF only)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. 6 real papers, 90
    evidence rows; detail sections as specified; KaTeX renders LaTeX formulas
    (E2E `.katex` check on demo; real prose-mixed formula renders exact text, never
    mis-rendered); original-market results and QuantLab A-share cross-market results
    displayed in separate labelled panels; difference table with claim vs local
    value/status/reason; evidence page numbers + excerpts; controlled PDF only by
    registry `paper_id` resolving inside `artifacts/papers/files` (traversal/blocked
    → 404; `amihud_2002` PDF honestly unavailable).
15. **Is Data Center complete (KPIs, 19 datasets, coverage/readiness/gaps/quality/
    versions/failures/latency/suspension, read-only market query backend-paginated)?**
    **Yes — [Implemented] [Real read] [Synthetic test]**. Real KPIs (5,584 stocks,
    12,059,594 rows, 2015-01-05→2026-12-29, 6 indices, 19 datasets, dv_e724ee24c92f,
    2.31 GB/17.29 GB, last update); coverage/readiness for 2026-12-30
    (WAITING_FOR_PROVIDER / corporate actions PARTIAL); 374 gaps; validation
    reports; version diff; partial/failed jobs; provider latency; suspension/
    classification; read-only stock query with backend filter/pagination (≤500
    rows/request; never loads 12M rows), K-line + MA5/10/20/60 + volume +
    amount + adjustment (none/qfq/hfq with real adj_factors) + source.
16. **Are Settings, Health, global search, theme, i18n and colour convention
    implemented as specified?**
    **Yes — [Implemented] [Synthetic test]**. Complete zh (default) + en
    dictionaries (key parity test); theme light/dark/system persisted pre-paint;
    red-up/green-down default with green-up switch; risk/failure colours separate
    from return colours and every status has glyph + text; ⌘/Ctrl+K global search
    across 11 entity types with keyboard navigation, grouped results, empty/error
    states; Health page areas/metrics; Settings page.
17. **Are backend security and input validation requirements met?**
    **Yes — [Implemented] [Synthetic test]**. No write endpoints; 405
    `read_only_violation`; consistent error envelope; Pydantic/regex validation
    (mode, window, dates, symbols, datasets, limits); no arbitrary paths/SQL;
    controlled PDF; path-traversal rejection; logs/markdown/report/paper text
    sanitized server-side; demo/paper content untrusted; loopback bind
    `127.0.0.1`; no wildcard CORS (dev-only explicit loopback origins);
    CSP + nosniff/DENY/referrer headers; `Cache-Control: no-store` for API;
   self-hosted CSP-safe `/api/docs` (no external CDN; `/api/redoc` redirects);
   metadata-derived IDs containment-checked in paper/backtest paths; unknown
   `/api/*` returns mode-aware 404 envelope; dev CORS only via explicit env/loopback
   origins.
18. **Are formatting and null/zero honesty rules honoured?**
    **Yes — [Implemented] [Synthetic test]**. `¥1,000,000.00` + `100.00万`;
    `+12.35%`/`-4.82%`; NAV 6 decimals; turnover `21.35x`; `—` for null/NaN/missing
    in all formatters (unit-tested across every formatter); zero return `0.00%`
    and `0 valid realised returns` shown as real recorded zero; pending forward
    returns `—`; PENDING_START account returns `—` (not 0); tabular right-aligned
    numerals; Asia/Shanghai timestamps.
19. **Are backend/frontend tests complete and passing?**
    **Yes — [Synthetic test] [Real read for optional test]**. `ruff check .` clean;
    pytest 562 passed / 2 skipped (564 collected; real-gated test passes separately with env:
    1 passed); frontend typecheck clean; ESLint 0 errors (70 warnings); Vitest 31
    passed; Vite production build ok; Playwright 13/13 passed. Existing tests not
    weakened; runtime export tests updated for 26 items and new counting test added;
    round-3 added unit tests for pending risk/attribution, quantile mapping,
    Chinese factor search ranking, backup sidecar invariance, local docs, env CORS,
    log mode filtering, available_range, containment, Settings preview.
20. **Was real-browser visual QA performed in at least two rounds (three + external reviews) across viewports/
    themes/languages/states, issues fixed, and sanitized screenshots committed?**
    **Yes — [Implemented]**. Three rounds with real Chrome (details in
    `WEB_VISUAL_REVIEW.md`): 13 pages × 1440/1920/1280 + dark + en + mobile 390 +
    replay 60d/250d + demo + empty/error/retry/no-match states, plus an independent
    visual review of 5278b22 (P0=0, P1=9, P2=19 — all fixed). Round 1 fixed 16
    issues; round 2 fixed 10 more; round 3 implemented all technical (P1=2/P2=14)
    and visual review fixes. Final scans: zh 51 routes, en/dark 51×2, responsive
    51×3 viewports → global overflow 0, no KPI overlap/truncation, no console
    errors on functional pages. All 39 sanitized screenshots regenerated
    (overflowX=0, no errors) in `docs/screenshots/phase8/` and all 39 embedded in
    `PHASE8_GALLERY.md`; no unpublished holdings/predictions/raw bars committed.
21. **Are performance targets met and measured with honest disclosure?**
    **Yes — [Implemented]**. 49 endpoints measured over real HTTP: warm P95 max
    90.72 ms (<300 ms), complex aggregate P95 max 48.58 ms (<2 s); real-Chrome
    homepage ready 1.41 s cold / ~0.60 s warm (<2 s). Cold slow paths disclosed
    (`operations_overview` 3.28 s cold full health scan, `data_overview` 1.04 s
    cold storage walk). Cache keyed by mode/window/data_version/DB+artifact
    mtime/WAL/query params with tested invalidation; reader/writer concurrency test
    proves reads do not block writers. Details in `WEB_PERFORMANCE.md`.
22. **Is documentation complete and are limitations/verification commands stated?**
    **Yes — [Implemented]**. All required docs written (design, progress, results,
    review, data mapping, workspace, architecture, API, user guide, visual review,
    performance, gallery) plus README/AGENTS/CLAUDE/skill updates; every claim
    distinguishes implemented / synthetic tests / historical replay / real data
    read / real forward / real fills / realised returns. Limitations are listed in
    §8 and `PHASE8_REVIEW.md`; performance/cold paths disclosed; 250d after-fix
    parity not re-run; no realised forward returns exist yet.

## 8. Limitations and honest caveats

* **Production forward state is empty by design today:** accounts
  `PENDING_START`, 0 orders/trades; forward predictions pending until target-day
  data and evaluation mature (no realised forward returns). The UI shows this
  honestly rather than inventing values.
* **2026-12-30 data not yet published** at measurement time; readiness shows
  `WAITING_FOR_PROVIDER` and the header shows waiting.
* **Cold paths:** `operations_overview` 3.28 s cold `collect_health`; `data_overview`
  1.04 s cold (metadata + storage walk). Both cached; homepage unaffected.
* **Reviews:** independent technical review and independent visual review of
  5278b22 both returned FIX REQUIRED with P0=0 (technical P1=2/P2=14; visual
  P1=9/P2=19). All findings were fixed and re-verified as recorded in
  `PHASE8_REVIEW.md`; remaining limitations are listed there and here.
* **Historical research caveats:** 2016–2025 history is exploratory (already
  viewed); forward per-factor validation absent; neutralisation exposures
  unavailable; factor return correlation/Top-N overlap N/A; forward cross-section
  analytics N/A until matured; ST coverage SZ-only; limit prices/auction
  volume/calibrated impact unavailable.
* **Parity scope:** 60d after-fix L1–L10 PASS; 250d independent L1–L5 only and
  after-fix 250d full replay NOT re-run; legacy engine NOT full L1–L10 parity;
  raw parity JSONs not committed (transcribed summary from `docs/EXECUTION_PARITY.md`);
  restore drill not re-executed by web server.
* **Factor table:** lifecycle column may require horizontal scroll at 1440.
* **ESLint warnings:** 70 non-blocking unused-variable/hook-dependency warnings
  remain in frontend; 0 errors.
* **Localized data prose:** study/paper titles and evidence text, factor registry
  English descriptions and raw scheduler log lines remain source-language data;
  UI chrome/labels/explanations/statuses are localized (zh default + complete en).
* **Review scope:** fixes were verified with Chrome (Playwright) only; Safari/
  Firefox not tested.

## 9. Verification commands (copy-paste)

```bash
# Python checks
uv run ruff check .
uv run pytest -q                                      # 564 collected → 562 passed, 2 skipped
QUANTLAB_PHASE8_REAL_ROOT=$HOME/quantlab \
  uv run pytest tests/integration/test_phase8_web_real.py -q   # 1 passed

# Runtime export fix verification
uv run quantlab runtime verify --json                  # ok: true

# Frontend checks
cd web
npm run typecheck && npm run lint && npm test && npm run build
NO_PROXY=127.0.0.1,localhost npx playwright test      # 13 passed

# Server + doctor (real read-only)
cd ..
uv run quantlab --data-dir $HOME/quantlab/data \
  --artifacts-dir $HOME/quantlab/artifacts web doctor --json
uv run quantlab --data-dir $HOME/quantlab/data \
  --artifacts-dir $HOME/quantlab/artifacts web --port 8787

# Performance & screenshots
NO_PROXY=127.0.0.1,localhost uv run python scripts/benchmark_phase8_web.py --runs 20
cd web && NO_PROXY=127.0.0.1,localhost QL_PERF_REPEATS=3 node e2e/perf.mjs
QL_BASE_URL=http://127.0.0.1:8787 node e2e/capture.mjs docs ../docs/screenshots/phase8
```
