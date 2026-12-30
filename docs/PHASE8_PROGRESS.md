# Phase 8 Progress — QuantLab Web Workspace

Status: **COMPLETE** (2026-12-30). Latest entry at top.

## Post-merge — Health page fixes (2026-12-31)

- **DONE** Fixed Health 交易日历 card: backend `operations.health()` now includes readiness `calendar` in `trade_calendar` area; HealthView shows 日历覆盖至/起始/交易日总数/2026 最后交易日/2027 首个交易日/日历校验 (+horizon note) instead of duplicate 最新/最晚 labels.
- **DONE** Fixed topbar freshness mapping (`lib/freshness.ts`): only HEALTHY+data HEALTHY shows 数据已就绪; WAITING/WAITING_FOR_DATA/WAITING_FOR_PROVIDER → 等待数据发布; DEGRADED/PARTIAL/STALE → 部分降级; FAILED/BLOCKED/UNKNOWN explicit; no date-equality inference.
- **DONE** Added `WorkspaceContext.latest_complete_trading_day()` = min(stock_bars, index_bars); used in base envelope/meta context/topbar/Health data card/metrics; actual per-dataset dates remain visible (`latest_stock_date`/`latest_index_date`; Health `actual_latest_date` + readiness latest when different). Partial stock update no longer jumps topbar to 2026-12-30.
- **DONE** `fmtDateTime` normalizes naive timestamps as UTC before Asia/Shanghai conversion; tests for Z/naive/offset; Health generated_at and topbar data_updated_at verified CST on live server.
- **VERIFIED** Vitest 34 passed (incl. freshness + timestamp tests); Playwright 14/14 (adds Health calendar + waiting topbar test); targeted live Playwright checks all true (calendar 6 values, topbar 等待数据发布 + 2026-12-29, data card complete/actual split, CST timestamps); backend unit tests 19 passed; ruff clean; full pytest 566 collected → 564 passed, 2 skipped. `system-health.png` refreshed.

## Round 4 — final polish batch after round-2 PASS (2026-12-30)

- **DONE** Fixed residual P2-R1..R9 from the round-2 visual re-review (PASS, P0=0, P1=0):
  Experiments table fit at 1440/1280 zh+en (compact combined window/version column,
  short layer badges, middle-ellipsis run IDs, `table-fixed`); Data Center Datasets
  fit with combined rows/files + dates and localized groups/headers; Research
  ledger compact 2-column family table with readable IDs; Papers EN/zh fit at 1440
  and 1280 with readable middle-ellipsis IDs, compact sample periods, 2-line
  journal and localized short extraction badges; Research KPI sublabels zh
  (`已支持/已证伪/证据不足`); experiment compare localized normalization subtitle +
  `parameter_all`/`differs` backend with default `仅显示差异` and `显示全部` toggle;
  paper detail capability gaps rendered as localized `缺失能力/说明` fields (no raw
  dict); Risk industry exposure top-axis ticks/compact self-start cards/alert fade;
  pending account cash ratio semantics unified to `—` (backend `metrics_pending`,
  null cash_ratio/turnover/max_drawdown/returns for PENDING_START/no-NAV; factual
  cash/equity/holdings kept; unit + real tests). Quick extras: mobile panel headers,
  compact rolling-IC N/A, localized validation badges and dataset group chips.
- **VERIFIED** Target table DOM measurements: inner scroll 0 for Experiments,
  Datasets, Papers, Research ledger at 1440 and 1280 zh+en; page overflow 0.
  Frontend typecheck clean, lint 0 errors (70 warnings), Vitest 31 passed, build OK;
  Playwright 13/13; ruff clean; pytest 562 passed / 2 skipped (564 collected); real
  production integration passes (incl. pending account null metrics and compare
  parameter_all). Screenshots regenerated after final code commit (matching
  code_version) and all 39 embedded in `PHASE8_GALLERY.md`. Remaining disclosed
  P2s are in `docs/PHASE8_REVIEW.md` §1c.

## Round 3 — independent technical + visual review fixes (2026-12-30)

- **DONE** Independent technical review of `5278b22` (P0=0, P1=2, P2=14) — all fixed:
  backup verification is hash-only from web health/overviews/backups
  (`verify_backup(verify_sqlite=False)`, `verification_mode=hash_only_manifest`;
  WAL-aware `_ro_connect`; file/sidecar mtime invariance tests + real integration);
  positions CSV UTF-8 BOM + formula-injection guard + 10k cap headers; self-hosted
  CSP-safe `/api/docs` + `/api/redoc` redirect; i18n missing keys/dead branches +
  used-key parity test; RUNTIME_EXPORT 26 items; corrected 2026-12-29 daily run
  `COMPLETED`; URL persistence for Forward/AccountDetail/Operations logs;
  `QUANTLAB_WEB_DEV_ORIGINS` env CORS; mode-scoped logs; eval-state lifecycle
  fallback; bars `available_range` vs `filtered_range`; mode-aware 404 unknown API;
  absolute path sanitization; paper/backtest path containment; Settings preview
  colours; gallery all 39 embedded; quantile `quantile` field → `Q1..Q10` mapping
  (10 bars, toggle), Chinese factor-search ranking; pending risk/attribution null
  semantics with tests.
- **DONE** Independent visual review of `5278b22` (P0=0, P1=9, P2=19) — all fixed:
  CSV export real download (no 422, BOM verified in Playwright) + inline
  errors/truncation; pending accounts show `—` (risk/attribution, no placeholder
  zeros, unsigned drawdowns, `-¥0.00` normalized); KPI typography/responsive
  collapse (no overlap/truncation at 1440/1280/1920); Papers/Research Studies/
  Parity regression/Trades/Accounts/Experiments table density and clipping fixes;
  Factor quantile 10 bars/Q1..Q10; pervasive zh localization (Risk/Attribution/
  Scheduler/Parity/Backups/Data Center/Health/Forward/Factor notes, canonical codes
  kept) via i18n + `lib/localize.ts`; 19 P2 polish items incl. heatmap NaN fix,
  compare colors/formatting, command-palette zh ranking, replay range hint, mobile
  overflow fixes, papers detail layout.
- **VERIFIED** Round-3 screenshots: all **39** regenerated (`overflowX=0`, no errors)
  and all 39 embedded in `PHASE8_GALLERY.md`; final scans zh 51 routes / en+dark
  51×2 / responsive 51×3 viewports show no global overflow, no KPI overlap/
  truncation, no console errors on functional pages (remaining long English strings
  are source data titles/text or one demo synthetic note).
- **VERIFIED** Frontend: typecheck clean, lint 0 errors (70 warnings), Vitest
  **31 passed** (7 files), build OK, Playwright **13/13 passed** (adds CSV download,
  URL persistence, local docs, Settings preview).
- **VERIFIED** Backend: ruff clean; full pytest **564 collected → 562 passed, 2
  skipped**; real production integration passes with `QUANTLAB_PHASE8_REAL_ROOT`
  (run statuses, forward eval fallback, mode-filtered logs, backup dir invariants);
  production DB SHA-256 unchanged; production backup files/sidecars unchanged by
  post-fix health/backup calls.
- **NOTE** Pre-fix build had touched a production backup `-shm` mtime via `/health`
  (technical review finding); fixed to hash-only verification and covered by
  regression + real tests. No production data/artifacts were modified by this task.

## Final status

- **DONE** Runtime-export forward counting fix (`src/quantlab/operations/runtime_export.py`):
  `count_forward_outcomes` splits predictions/evaluations/valid returns/pending/
  waiting/failed; valid realised return requires TRUE_PROSPECTIVE + EVALUATED +
  finite plausible return + no duplicate conflicts; legacy INSUFFICIENT_DATA &
  BACKFILLED excluded. 9 split metrics in export (26 items), tests updated (+1
  counting unit test), `docs/runtime/*` regenerated, `runtime verify` ok.
- **DONE** Backend: FastAPI app (`src/quantlab/web/`), 9 routers (~70 endpoints),
  11 services, Pydantic schemas, read-only SQLite URI (immutable only when no
  unmerged WAL), fingerprint TTL cache, security headers, error envelopes,
  read-only method guard, controlled PDF, demo dataset, parity reference.
- **DONE** CLI: `quantlab web [--port 8787] [--dev] [--demo] [--mode] [--replay-window]`
  and `quantlab web doctor [--json]`; binds 127.0.0.1 only.
- **DONE** Frontend (`web/`): React 18 + TS + Vite 6 + Tailwind 3 + TanStack
  Query/Table + ECharts (lazy) + KaTeX + Lucide; complete zh/en; light/dark/system;
  red-up/green-down switch; 18 routes; command palette; skeleton/empty/error/retry;
  URL-persisted filters/tabs/detail IDs; CSV export; responsive topbar/sidebar.
- **DONE** Frontend tests: Vitest/RTL **31 passed** (7 files); typecheck clean;
  ESLint 0 errors (70 warnings); production build served by FastAPI.
- **DONE** Backend tests: pytest full suite **562 passed / 2 skipped** (564 collected;
  baseline 541 passed + 1 skipped); real-gated integration test passes with
  `QUANTLAB_PHASE8_REAL_ROOT` (1 passed); ruff clean.
- **DONE** Playwright E2E: **13/13 passed** (real Chrome; navigation, mode switch,
  command palette search, account/strategy detail, factor search/detail/compare,
  research drawers, KaTeX paper, experiments compare, loading/error/retry/empty,
  theme/language/convention, CSV download, URL persistence, local docs, Settings
  preview).
- **DONE** Visual QA three rounds (real Chrome; round 3 after independent
  technical/visual reviews): 13+ pages × 1440/1920/1280 + dark + en + mobile 390 +
  replay 60d/250d + demo + empty/error states; final scans 51 routes × viewports
  no overflow/KPI issues; 39 sanitized screenshots regenerated and all embedded
  under `docs/PHASE8_GALLERY.md`.
- **DONE** Performance measured (real HTTP + real Chrome): warm API P95 max
  90.72 ms (<300 ms target), complex aggregate P95 max 48.58 ms (<2 s), homepage
  ready 1.41 s cold / ~0.60 s warm (<2 s target); cold slow paths disclosed
  (`operations_overview` 3.28 s, `data_overview` 1.04 s); cache invalidation and
  reader/writer non-blocking verified.
- **DONE** Production read-only verification: 6 production DB SHA-256 hashes
  identical before/after all activity; `-wal` 0 bytes; production forward state
  honest empty/pending (`7,000,000.00` assets, 0 orders/trades, 0 valid realised
  returns).
- **DONE** Docs: `PHASE8_DESIGN.md`, `PHASE8_PROGRESS.md`, `PHASE8_RESULTS.md`,
  `PHASE8_REVIEW.md`, `PHASE8_DATA_MAPPING.md`, `WEB_WORKSPACE.md`,
  `WEB_ARCHITECTURE.md`, `WEB_API.md`, `WEB_USER_GUIDE.md`,
  `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`;
  README/AGENTS/CLAUDE and skills updated (`skills/quant-web-workspace/`).
- **NOTE** No realised forward returns exist yet (target-day data/evaluation
  pending); 2026-12-30 production bars not yet published at final verification.
  Do not fabricate; the UI shows waiting/pending states.

## Earlier checkpoint

- **DONE** (session 1) backend package, runtime export fix, CLI web command; API
  smoke-tested in all modes; first commit `3f04dc6`; subsequent module commits.
