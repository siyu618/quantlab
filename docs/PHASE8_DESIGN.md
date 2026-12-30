# Phase 8 Design — QuantLab Web Workspace

**Product:** QuantLab — "AI Quant Research Workspace" (中文：AI 量化研究工作台).
Read-only local web product over the real QuantLab data warehouse, paper-trading
state, forward observation ledger, research artifacts and operations records.

Status: implemented and verified on the Phase 8 branch (`siyu618/phase8-web-workspace`).
All Phase 8 numbers in this document are either (a) synthetic TEST DATA, (b) clearly
labelled HISTORICAL_REPLAY, (c) real read-only state, or (d) DEMO synthetic data — each
is labelled where it appears.

## 1. Goals and non-goals

**Goals**

1. One local, read-only web workspace spanning the full QuantLab stack: paper
   trading, forward validation, research, alpha library, experiments, papers, data
   center and operations.
2. Honest data semantics: `null`/N-A is never displayed as `0`; a real zero return
   is shown as a real zero (with convention colour + sign symbol); pending/not-yet-
   generated metrics are `—`; forward signal observations are strictly separated
   from continuous paper accounts and from historical replay.
3. A professional finance-research UI: dense tables, tabular numerals, restrained
   blue brand, light/dark themes, complete zh/en localisation, China red-up/green-
   down default with a switch, risk/failure colours independent from return colours.
4. Production safety: production DBs/artifacts never modified. Reads use SQLite
   read-only URIs (`immutable=1` only when WAL is absent/empty) and DuckDB/Polars
   read-only; no write endpoints, no SQL execution endpoint, no arbitrary path access.
5. Reproducible build/test/visual verification: FastAPI + Pydantic backend, React +
   TypeScript + Vite frontend, Vitest/RTL unit tests, Playwright E2E + real-browser
   visual QA rounds and measured performance.

**Non-goals (by design)**

* No broker, no live orders, no real money, no timers/system services installed.
* No writing/mutating production state, no advancing trading days, no manual
  prediction/order creation.
* No arbitrary SQL, file paths or PDF paths from clients.
* No promotion of exploratory research to "forward validated" anything.

## 2. Brand and design system

* **Brand:** QuantLab wordmark + compact monogram; subtitle "AI 量化研究工作台".
* **Palette (CSS variables, light / dark):**
  * Backgrounds: light slate-gray `#f6f8fb` page, white panels; dark `#080d18` page,
    `#0f172a` panels; low-contrast borders `slate-200` / `#222e44`.
  * Brand: restrained blue (`#2563eb` light / `#60a5fa` dark) used only for
    links, active nav, primary buttons and the aggregate NAV line.
  * Text: slate-900 / slate-200 primary, slate-500 / slate-400 muted.
  * Return convention: `red_up` default (up = red, down = green) for A-share
    habit; `green_up` switch in Settings; applied via CSS variables `--c-up` /
    `--c-down` so charts and tables follow it consistently.
  * Risk/failure colours (`warn` amber, `danger` red) are independent variables and
    are never swapped by the return-colour convention. Every status uses a glyph +
    text label (never colour-only meaning).
* **Typography:** Inter → PingFang SC → Hiragino Sans GB → Microsoft YaHei →
  system-ui; monospace stack (JetBrains Mono/SFMono/Menlo/Consolas) for hashes,
  IDs and numerals. All numeric cells use `font-variant-numeric: tabular-nums`
  and right alignment (`.num`).
* **Layout:** fixed left sidebar (216 px, collapsible to 56 px; mobile overlay),
  sticky top context toolbar (52 px) + prominent data-mode strip (30 px), dense
  content area. No gradients, glassmorphism, decorative shapes, emoji icons,
  giant titles or card-on-everything; panels are restrained bordered surfaces.
* **Density:** 12.5–13 px table text, 7 px vertical cell padding, sticky headers,
  compact KPI strip (7–8 metrics in one row at desktop), inline metadata rows.

## 3. Information architecture

Sidebar sections:

* **WORKSPACE:** Overview, Paper Trading, Forward Validation
* **RESEARCH:** Research Center, Alpha Library, Experiments, Papers
* **INFRASTRUCTURE:** Data Center, Operations
* **Bottom:** Settings, System Health, version + read-only badge

Top toolbar: breadcrumb, freshness indicator (data ready / waiting / degraded via
glyph + text), latest trading day, data update time (≥1440 px), data-mode switcher
(FORWARD_PAPER / HISTORICAL_REPLAY with 60d|250d / DEMO), global search (⌘/Ctrl+K
palette), zh/EN toggle, theme cycle (light/dark/system), refresh (invalidate all
queries).

URL conventions: mode in `?mode=` (also kept in `sessionStorage` for tab session
continuity); replay window `?replay_window=`; page tabs/filters/detail IDs in query
params (`?tab=`, `?id=`, `?account=`, `?range=`, `?dataset=`, `?stock=`, …) so
refresh and deep links preserve view state.

### Page summary

| Page | Core content |
|---|---|
| **Overview** | KPI strip (7 tradable paper accounts only: total assets ¥7,000,000.00, today PnL, cumulative return, excess vs CSI500/EW, max drawdown, active strategies, benchmark count); ~70% multi-strategy NAV chart (single/multi, NAV/return, CSI500 + theoretical EW benchmarks, legend click hide, zoom, range 1M..ALL) + ~30% ranking with sparklines; daily PnL bars, drawdown curve, capital utilisation; strategy comparison table; clickable recent tasks, research findings, data issues, risk alerts. |
| **Paper Trading** | Tabs Accounts / Positions / Orders / Trades / Ledger / Attribution / Risk; account detail with NAV chart, positions/orders/trades previews, attribution, risk, reconciliation checks and config metadata; positions filters + CSV export; order detail drawer with original signal, fill data and event timeline. |
| **Forward Validation** | True-prediction / valid-realised-return / independent-day / pending / missed / insufficient / waiting / failed KPI strip; separation cards SIGNAL OBSERVATION vs CONTINUOUS PAPER ACCOUNT and V1/V2/V3 proof grades; 8 chart panels (daily new predictions, cumulative valid observations, forward return curve, rolling Rank IC, IC decay, hit rate, signal stability, prediction return distribution); observation table + detail drawer with timeline Data Available → Signal Computed → Prediction Persisted → Target Open → Evaluation Matured → Evaluated. |
| **Operations** | Tabs Overview / Daily Pipeline / Scheduler / Logs / Health / Backups / Execution Parity. 17-step pipeline timeline + DAG view with step detail (inputs/outputs JSON, times, duration, retries, blocked reason); scheduler configured vs actually installed state; structured log search + trace timeline; health areas; backup integrity/restore drill; parity L1–L10 matrix, 60d/250d scope, before/after tables and disclosures. |
| **Alpha Library** | 64 registered factors with family chips (Liquidity, Momentum, Reversal, Volatility, Size, Volume, Price-Volume, Technical, Share Structure, Price, Risk Filter), search/filter, select up to 5 → compare; factor detail with 16 sections; Phase 6 alpha candidates tab with PENDING_CONFIRMATION for missing explicit primary signal. |
| **Research Center** | KPIs (completed studies, gaps, hypotheses, passed/refuted/inconclusive, pending forward validation, budget usage); tabs Studies / Hypotheses / Gaps / Memory / Review / Trial Ledger; refuted hypotheses prominent; detail drawers with relations SUPPORTS / CONTRADICTS / EXTENDS / SUPERSEDES / DERIVED_FROM and cross-links. |
| **Experiments** | Layer cards (historical exploratory / historical validation / real forward link / simulated accounts link), MLflow-like table, multi-select compare (2–6) with comparability warnings, config/parameter diff, metric diff, window/definition diff, artifacts matrix, normalised NAV overlay; detail page with full metrics/config/summary/artifacts. |
| **Papers** | Registry table; detail with core question, economic rationale, KaTeX math (when formula is LaTeX) or exact prose fallback, original method, local expression, data gaps, original results (original market) vs QuantLab A-share results (cross-market exploratory), difference analysis, evidence pages, limitations, linked studies/entities; controlled PDF via `/papers/{document_id}/document` only. |
| **Data Center** | Warehouse KPIs (5,584 stocks, 12,059,594 stock bars, 2.31 GB data / 17.29 GB artifacts, `dv_e724ee24c92f`, readiness WAITING_FOR_PROVIDER on 2026-12-30); datasets (19 actual datasets) + logical concept map; coverage/readiness; update history + version diff; gaps; quality; failure reasons + provider latency; suspension/missing classification; read-only stock query with backend-filtered paginated bars, K-line + MAs + volume, adjustment (none/qfq/hfq) and source. |
| **Settings / Health / Search** | Theme, language, return-colour convention, read-only statement, shortcuts, about; health areas and metrics; command palette across accounts/factors/alphas/studies/hypotheses/gaps/experiments/papers/datasets/stocks/daily tasks. |

## 4. Data modes (strict isolation)

| Mode | Source | Label | Notes |
|---|---|---|---|
| `FORWARD_PAPER` (default) | `artifacts/paper/paper.sqlite`, `artifacts/forward/forward.sqlite`, shared warehouse/research artifacts | Blue banner + `FORWARD_PAPER` | Real read-only state. Today: 7 tradable accounts PENDING_START (total assets ¥7,000,000.00, 0 orders/trades, returns `—`), forward ledger 18 observations (9 TRUE_PROSPECTIVE PENDING, 9 BACKFILLED INSUFFICIENT_DATA; 0 valid realised returns). |
| `HISTORICAL_REPLAY` | `artifacts/paper/replay/phase7_60d/paper.sqlite` or `phase7_250d/paper.sqlite` | Amber banner + `HISTORICAL_REPLAY` + window | Simulated historical replay accounts; NEVER forward evidence. Missing window returns honest `available:false` (no fallback). |
| `DEMO` | In-memory deterministic synthetic dataset (`src/quantlab/web/services/demo.py`) | Violet banner + `DEMO` + `合成测试数据` badge + `synthetic_demo:true` | Isolated: never reads production DBs. All values synthetic. |

Mode is carried on every request (`X-QuantLab-Mode` header, `X-QuantLab-Replay-Window`
for replay) and is part of every response envelope, query key and cache key. Switching
mode affects every module; there is no silent fallback to another mode's data.

## 5. Backend architecture (summary — details in `WEB_ARCHITECTURE.md`)

* `src/quantlab/web/` — `app.py` factory (FastAPI + Pydantic v2), `config.py`
  (`WebConfig`, `ModeContext`), `dependencies.py` (mode resolution), `sqlite_ro.py`
  (`read_only_uri`, `connect_ro`, `ro_connection`), `cache.py` (`TTLCache` keyed by
  fingerprint), `doctor.py`, `schemas/models.py`, `serializers/common.py`
  (envelope, error, pagination, sanitisation, CSV), 9 routers, 11 services.
* Reuses existing domain helpers (`quantlab.factors.registry.list_all_factors`,
  `quantlab.operations.health.collect_health`, `quantlab.operations.webapi`
  schemas, `quantlab.operations.runtime_export.count_forward_outcomes`,
  `quantlab.phase6.alpha_library` conventions) rather than reimplementing quant math.
* Error envelope: `{"error":{"code","message","detail","status"},"status",
  "data_mode","query_time",...}` for 400/404/405/422/500.
* Read-only by construction: only GET/HEAD/OPTIONS; middleware returns HTTP 405
  `read_only_violation` for writes; no write/SQL/path endpoints; paper/forward/papers
  SQLite opened through `read_only_uri` / `mode=ro&immutable=1` (immutable only when
  WAL absent/empty, plain `mode=ro` when non-empty WAL exists); DuckDB opened read-only
  by existing store code; backups verified by manifest file hashing only (backup
  SQLite is not opened).
* Security headers: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`,
  CSP on HTML (`default-src 'self'`, self-hosted JS/CSS/fonts); no CORS in production
  (dev-only explicit loopback origins); binds `127.0.0.1` only.
* Untrusted text (logs, markdown, report/paper text) sanitised server-side (control
  chars, active HTML blocks, `javascript:` URLs, absolute local paths) and rendered
  as text client-side; only backend-computed KaTeX HTML is injected for validated
  LaTeX formula strings.

## 6. Frontend architecture (summary — details in `WEB_ARCHITECTURE.md`)

* React 18 + TypeScript + Vite 6 + Tailwind CSS 3 + TanStack Query 5 + TanStack
  Table 8 + React Router 6 + Apache ECharts 5 (tree-shaken, lazy-loaded per chart
  via `React.lazy`) + KaTeX (local fonts) + Lucide icons.
* State: `AppStateProvider` (mode/replay window synced to URL + sessionStorage;
  theme/light-dark-system; language; colour convention; sidebar collapsed);
  server state via TanStack Query with keys containing mode, replay window and
  filters.
* Shared UI primitives (Button, Badge/StatusBadge with glyph+text, Panel, Tabs,
  Segmented, Select, Input, Kpi, EmptyState, ErrorState, LoadingPanel/Skeleton,
  Drawer, Modal, InfoNote, JsonBlock, Pagination) + `DataTable` (TanStack Table
  sorting, sticky header, skeleton, empty) + `Sparkline` + `HealthView`.
* Formatting utility: `¥1,000,000.00`, `100.00万`, `+12.35%`/`-4.82%`,
  `1.123456`, `21.35x`, `—` for missing (never `0`), `0.00%` for a real zero,
  Asia/Shanghai datetime formatting, bytes, seconds, hash shortening, sign arrows.
* Command palette (⌘/Ctrl+K) with debounced global search, keyboard navigation,
  grouped results and honest empty/error states.
* Build served by FastAPI from `web/dist` with SPA fallback; dev proxy to
  `127.0.0.1:8787` via Vite.

## 7. Forward-validation counting fix (Phase 7.1 bug)

`src/quantlab/operations/runtime_export.py` previously exposed
`forward_evaluations = COUNT(evaluations)` (9 in production), which counted legacy
`INSUFFICIENT_DATA` rows and could be misread as valid realised returns. Now
`count_forward_outcomes` splits:

| Metric | Production value (2026-12-30) |
|---|---|
| `forward_predictions_total` | 18 |
| `forward_true_prospective` | 9 |
| `forward_backfilled` | 9 |
| `forward_invalid` | 0 |
| `forward_evaluation_records` | 9 |
| `forward_valid_realized_returns` | **0** |
| `forward_pending` | 9 |
| `forward_waiting_for_data` | 0 |
| `forward_failed` | 0 |
| (headline extras) `insufficient_data` / `legacy_insufficient_data_evaluations` | 9 / 9 |

A valid realised return requires a `TRUE_PROSPECTIVE` observation + latest evaluation
state `EVALUATED` + finite plausible return (−100% ≤ r ≤ 1000%) + no duplicate
conflicting evaluations. `INSUFFICIENT_DATA`, `BACKFILLED` and `INVALID` records never
count. The same function powers `/api/v1/forward` and the Forward Validation page.
Runtime export docs (`docs/runtime/*`) were regenerated; `quantlab runtime verify`
passes (`ok: true`).

## 8. Phase 6 primary-factor fix

Phase 6 alpha records without an explicit `primary_signal_id` / `primary_factor_id` /
resolved `primary_metric_selection` are returned as
`primary_metric_status = "PENDING_CONFIRMATION"` with `primary_metric = null`
(no default to the first Rank IC metric). Production: all 18 unique alpha records
are `PENDING_CONFIRMATION`; the Alpha Library UI shows a warning banner and badge.

## 9. Testing and QA strategy

* Backend: `tests/unit/test_phase8_web.py` (contract across all endpoints, mode
  isolation, read-only hash invariance, WAL semantics, concurrent reader/writer
  snapshot, forward counting, pagination/filter/sort, CSV, path traversal, error
  envelopes, cache invalidation, doctor/CLI), `tests/integration/test_phase8_web_cli.py`,
  and `tests/integration/test_phase8_web_real.py` (optional real production
  read-only verification gated by `QUANTLAB_PHASE8_REAL_ROOT`, with before/after
  SHA-256 checks).
* Frontend: Vitest + React Testing Library (`format`, `csv`, `i18n`, API client
  headers/errors, AppState mode/theme/language/convention, UI primitives,
  DataTable, CSV injection guard).
* E2E: Playwright (`web/e2e/app.spec.ts`) with real Chrome covering navigation,
  mode switch, command palette search, account/strategy detail, factor
  search/detail/compare, research drawers, paper KaTeX separation, experiments
  compare, error/retry/empty states, theme/language/convention.
* Visual QA: three rounds (plus independent technical + visual review fixes) with real browser screenshots at 1440×900 / 1920×1080 /
  1280×800 plus dark, en, replay 250d, demo and 390×844 mobile; issues fixed and
  re-captured (`docs/WEB_VISUAL_REVIEW.md`, `docs/screenshots/phase8/`).
* Performance: real HTTP benchmark script + real-browser measurement
  (`docs/WEB_PERFORMANCE.md`).
