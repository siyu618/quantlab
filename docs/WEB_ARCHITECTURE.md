# Web Architecture — QuantLab Web Workspace

## 1. High-level shape

```
Browser (React 18 + TS + Vite build in web/dist)
   │  same-origin fetch, read-only GET, headers X-QuantLab-Mode / X-QuantLab-Replay-Window
   ▼
FastAPI app (src/quantlab/web/app.py, bind 127.0.0.1 only)
   ├─ middleware: loopback security headers, read-only method guard (405 on writes)
   ├─ routers/ (9 routers, /api/v1 prefix, OpenAPI at /api/openapi.json)
   ├─ dependencies.get_ctx(): resolves mode + replay window → WorkspaceContext
   ├─ services/ (domain logic; read-only)
   │    ├─ context.py    warehouse meta, stock registry, fingerprints, envelope
   │    ├─ overview.py   KPI/NAV aggregation over tradable paper accounts only
   │    ├─ paper.py      accounts, positions, orders, trades, ledger, risk, attribution
   │    ├─ forward.py    forward observation ledger + evaluation split
   │    ├─ factors.py    registered factors, research metrics, alpha candidates
   │    ├─ research.py   studies/hypotheses/gaps/memory/review/trial ledger
   │    ├─ experiments.py portfolio_runs + artifacts, compare
   │    ├─ papers.py     registry/knowledge/understanding/formulas/comparisons + controlled PDF
   │    ├─ data_center.py warehouse metadata, quality/gaps/versions, market query
   │    ├─ operations.py  pipeline, scheduler, logs, health, backups, parity
   │    ├─ search.py     global cross-entity search
   │    └─ demo.py       isolated synthetic dataset (never production)
   ├─ serializers/common.py  envelope, errors, pagination, sanitisation, CSV
   ├─ sqlite_ro.py      read-only SQLite URI + connection helpers
   └─ cache.py          in-process TTL cache keyed by fingerprint
   ▼
Read-only sources: data/meta.sqlite, data/standardized/*.parquet (Polars),
artifacts/paper/paper.sqlite, artifacts/paper/replay/phase7_{60d|250d}/paper.sqlite,
artifacts/forward/forward.sqlite, artifacts/research/**/*.sqlite|parquet|json,
artifacts/papers/*.sqlite|json, artifacts/logs, artifacts/backups, artifacts/paper/reports|readiness,
configs/web/parity_reference.json
```

Reuse of existing systems: factor registry (`quantlab.factors.registry`), health
collection (`quantlab.operations.health.collect_health`), runtime forward counting
(`quantlab.operations.runtime_export.count_forward_outcomes`), Phase 7.1 API domain
schemas (`quantlab.operations.webapi`), time utilities (`quantlab.paper.util`).
No quant math (NAV, IC, returns, costs) is reimplemented in the web layer; it reads
recorded values or applies only transparent display aggregations (sum/mean/min).

## 2. Read-only guarantees

1. **HTTP surface:** only GET/HEAD/OPTIONS are allowed; middleware rejects any other
   method on `/api/*` with `405 read_only_violation` JSON envelope. No endpoint
   executes SQL, writes files, mutates DB/artifacts, or accepts filesystem paths.
2. **SQLite:** `read_only_uri(path)` returns `file:{path}?mode=ro&immutable=1` when the
   `-wal` sidecar is absent/empty, and `file:{path}?mode=ro` (no immutable) when a
   non-empty unmerged WAL exists. Connections set `PRAGMA query_only=ON` and a busy
   timeout. Each service opens short-lived read-only connections; multi-statement
   reads use a deferred read transaction (WAL snapshot, never blocks writers).
   Tested in `test_wal_readonly_semantics` and `test_concurrent_reader_writer_snapshot`.
3. **DuckDB/Polars:** warehouse Parquet is read via Polars single-file scans; health
   checks reuse existing read-only store access.
4. **Backups:** integrity is checked by hashing files listed in `manifest.json` with
   `hashlib`; backup SQLite snapshots are never opened by the web process
   (`verify_backup(..., verify_sqlite=False)` → `verification_mode:
   hash_only_manifest`). `operations/backup.py` uses the WAL-aware
   `read_only_uri` for its own SQLite reads. Regression tests assert backup file
   and `-wal/-shm` mtimes/hashes do not change across `/health`,
   `/operations/overview`, and `/backups`; the real integration test repeats this
   against production backups. (Historical note: an earlier build's health scan
   opened backup snapshots directly and touched a `-shm` mtime; fixed here.)
5. **PDF:** only `GET /api/v1/papers/{document_id}/document`; the ID must match a
   registry `paper_id` and `local_file` must resolve strictly inside
   `artifacts/papers/files` with `.pdf` suffix. No path parameter exists; traversal
   attempts return 404. Metadata-derived paper/run IDs used in filesystem paths
(`including local_file`, comparison/understanding/formula files, backtest
artifact directories) are resolved and required to stay inside their base
directories (containment checks).
6. **Sanitisation:** API-side `sanitize_text`/`sanitize_deep` remove control chars,
   active HTML blocks, `javascript:` URLs and absolute local paths from untrusted
   text (logs, markdown, report/paper text, JSON payloads), truncate long strings and
   drop NaN/Inf to `null`. Frontend renders text as text; only backend-validated
   KaTeX-rendered HTML is injected for LaTeX formulas (KaTeX `trust:false`).
7. **Production file hygiene:** tests hash production DBs before/after real reads and
   confirm identical bytes; the API never creates `-shm/-wal` when WAL is absent or
   empty (`immutable=1` path).

## 3. Data modes and context resolution

`dependencies.resolve_mode(request)`:

1. `X-QuantLab-Mode` header → query `mode` → server default (`--mode` / `--demo`, default `FORWARD_PAPER`).
2. `X-QuantLab-Replay-Window` header (or `X-Replay-Window`) → query `replay_window` → default `60d`.
3. Invalid values raise `ValueError` → HTTP 400 error envelope.

`WorkspaceContext` exposes mode paths, cache, warehouse metadata, stock/industry
lookup, `fingerprint` and `base_envelope()`. Every response includes `data_mode`,
`data_mode_label`, `replay_window` (in replay), `data_version`, `latest_trading_day`,
`as_of`, `query_time` (UTC), `query_time_cst`, `market_timezone`, `read_only`, and
for DEMO `synthetic_demo: true` + `demo_label`.

* `FORWARD_PAPER`: `artifacts/paper/paper.sqlite` + `artifacts/forward/forward.sqlite`.
* `HISTORICAL_REPLAY`: `artifacts/paper/replay/phase7_{window}/paper.sqlite`. Missing
  window → `available:false` (never falls back to another window or to forward DB).
* `DEMO`: `services/demo.py` returns deterministic synthetic rows for every module;
  never touches production paths (verified by tests with non-existent data dirs).

## 4. Caching and invalidation

`TTLCache` (in-process, max 512 entries, default TTL 15 s; some metadata 30–300 s).
Cache key = `sha256(namespace, params, fingerprint)` where `ModeContext.fingerprint()`
includes:

* data mode and replay window;
* SHA-256 over `(size, mtime_ns)` of `data/meta.sqlite`, active paper DB, forward DB,
  factor metrics/screening artifacts, phase6/phase4/phase4_1/research/papers SQLite
  files, and `logs/operations.jsonl`;
* for each of those, `-wal` and `-shm` sidecar size/mtime are included too, so WAL
  commits invalidate cached responses even when the main DB file mtime is unchanged.

Query params (time range, filters, pagination, IDs) are part of the key. Mode or
time-range change produces a distinct key; source DB/artifact writes change the
fingerprint. `GET /api/v1/meta/cache` exposes in-process hit/miss counters and key
dimensions for verification (tests assert hit/miss behaviour and source-signature
invalidation). Web reads do not take SQLite write locks; a synthetic concurrent
reader/writer test verifies a writer can commit while a snapshot reader is open and
the reader keeps a consistent snapshot.

## 5. Backend module reference

| Module | Responsibility |
|---|---|
| `config.py` | `WebConfig`, `ModeContext` (paths, labels, fingerprint), `MODES`, `REPLAY_WINDOWS`, helpers (`clean_number`, `parse_json_obj`) |
| `sqlite_ro.py` | `read_only_uri`, `connect_ro`, `ro_connection(snapshot=)`, `table_exists` |
| `cache.py` | `TTLCache`, `file_signature` |
| `dependencies.py` | `resolve_mode`, `get_ctx` |
| `serializers/common.py` | `envelope`, `page_meta`, `paginate`, `sort_items`, `sanitize_text`, `sanitize_deep`, `to_csv`, `error_payload` |
| `schemas/models.py` | Pydantic v2 response models (OpenAPI) |
| `routers/meta.py` | context, schemas, cache, overview |
| `routers/paper.py` | accounts, account detail/positions/performance/attribution/risk/ledger, positions (+CSV), orders (+detail), trades, ledger, reconciliation, attribution, risk |
| `routers/forward.py` | summary, strategies, observations (+detail), performance |
| `routers/alpha.py` | factors list/detail/compare, alphas list/detail |
| `routers/research.py` | research summary, studies, hypotheses (+aliases), gaps (+alias), memory (+alias), reviews, ledger, experiments list/detail/compare |
| `routers/papers.py` | papers list/detail/evidence/document |
| `routers/data.py` | data overview, datasets, gaps, quality, versions, version diff, failures, provider latency, suspension classification, dataset detail/coverage, market stocks/indexes/bars |
| `routers/operations.py` | operations overview, daily runs (+detail), scheduler, logs (mode-scoped), trace, health, backups (hash-only), parity, global search |
| `app.py` | app factory, exception handlers (400/404/405/422/500 JSON envelopes incl. unknown `/api/*` 404 with data-mode context), security headers, CORS (dev-only explicit env/loopback origins), local `/api/docs` + `/api/redoc` redirect, static frontend mount + SPA fallback, `/healthz` |
| `doctor.py` | `quantlab web doctor` read-only checks |

## 6. Frontend architecture (`web/`)

```
web/src/
  main.tsx            QueryClientProvider + BrowserRouter + AppStateProvider + I18nProvider
  App.tsx             routes (18 pages incl. detail/compare)
  api/client.ts       fetch wrapper (GET/HEAD only), mode headers, ApiError envelope parsing, download
  api/hooks.ts        useApiQuery (key = mode/window + endpoint + params), useDebounced, useMetaContext
  state/AppState.tsx  mode (URL + sessionStorage), replay window, theme/resolvedTheme, lang, colour convention, sidebar
  i18n/{zh,en}.ts     complete dictionaries (key-set parity tested)
  lib/format.ts       money/return/NAV/turnover/date/time/null formatting
  lib/csv.ts          CSV export + formula-injection guard
  lib/chartTheme.ts   CSS-variable-driven ECharts theme (theme + colour convention aware)
  charts/Chart.tsx    tree-shaken ECharts wrapper (Canvas, ResizeObserver, events)
  charts/LazyChart.tsx React.lazy wrapper (heavy charts lazy-loaded per page)
  components/         ui.tsx primitives, DataTable (TanStack Table), Sparkline, Layout (Sidebar/Topbar/CommandPalette/DataModeBar), HealthView, ErrorBoundary
  pages/              Overview, Paper (+Accounts/Positions/Orders/Trades/Ledger/Attribution/Risk tabs), AccountDetail, Forward, Operations (7 tabs), AlphaLibrary (+FactorCompare), FactorDetail, Research (6 tabs), Experiments (+Compare/Detail), Papers (+PaperDetail), DataCenter (8 tabs), Settings, Health, NotFound
web/e2e/
  app.spec.ts         Playwright E2E (9 tests)
  capture.mjs         QA matrix + docs screenshot capture (Chrome)
  perf.mjs            real-browser performance measurement
```

* **State separation:** URL query params hold page tabs/filters/detail IDs and mode/
  replay window; `AppStateProvider` mirrors mode into `sessionStorage` so navigation
  between pages keeps the selected mode; refresh/deep links restore from URL.
* **Theme:** `data-theme` class on `<html>` applied before paint by
  `public/theme-init.js` (CSP-safe external script) from `localStorage`; CSS variables
  drive Tailwind colors and ECharts theme.
* **Return convention:** `data-color-convention` (`red_up` default / `green_up`) flips
  only `--c-up`/`--c-down`; risk colours use separate `--c-warn`/`--c-danger`.
* **Charts:** ECharts line/bar/candlestick/heatmap; built-in tooltips, legend click
  to toggle series, dataZoom zoom/pan; lazy-loaded; charts read theme colours and
  re-render on theme/convention change.
* **Tables:** TanStack Table sorting on loaded/server-filtered rows; backend
  filtering + pagination for large datasets (orders, trades, ledger, positions,
  market bars, gaps, logs, etc.); CSV export for positions (allowlisted columns,
  UTF-8 BOM, server- and client-side formula-injection guard, fixed 10,000-row
  export cap with `X-Export-Row-Cap`/`X-Export-Rows`/`X-Export-Truncated`
  headers; UI surfaces inline success/truncation/error messages).
* **URL persistence:** page tabs, filters, detail IDs and ranges are stored in the
  URL query for Overview, Paper (accounts/positions/orders/trades/ledger/
  attribution/risk), AccountDetail (`tab`, `range`), Forward (`tab`, filters,
  `offset`, `obs` drawer), Operations (pipeline `run_id/step`, logs
  `level/component/q/log_offset`), Research, Alpha Library, Experiments, Papers,
  Data Center and Settings-adjacent deep links.
* **Localization:** complete zh/en dictionaries; a Vitest parity test checks
  identical key sets and that every static `t('...')` key in `src/` exists (no
  dead-branch keys). Known backend-generated explanatory prose is localized by
  `lib/localize.ts` while canonical IDs/codes remain intact.
* **Build:** Vite 6; production bundle `web/dist` served by FastAPI; local KaTeX
  fonts bundled under `/assets`; no external CDNs/fonts/scripts. Interactive API
  docs are locally rendered at `/api/docs` (self-contained HTML index, inline CSS,
  no script/CDN, CSP-safe); `/api/redoc` redirects 307 to `/api/docs`.
* **Dev:** `quantlab web --dev` enables explicit loopback CORS (default
  `http://127.0.0.1:5173`, `http://localhost:5173`, overridable with
  `QUANTLAB_WEB_DEV_ORIGINS` comma list) and backend auto-reload; Vite dev server
  proxies `/api` to `127.0.0.1:8787`. CORS is off in production; no wildcard.

## 7. CLI integration

`src/quantlab/cli.py` adds:

* `quantlab [global options] web [--port 8787] [--dev] [--demo] [--mode MODE] [--replay-window 60d|250d] [--frontend-dir DIR]`
  — binds `127.0.0.1` only; default mode `FORWARD_PAPER`; `--demo` selects `DEMO`.
* `quantlab [global options] web doctor [--json]` — read-only checks for data/artifacts
  dirs, meta/paper/forward SQLite readability (reports WAL presence/bytes and whether
  `ro` or `ro+immutable` URI is used), replay availability, readiness report, parity
  reference file, scheduler installed state, frontend build presence, loopback bind
  and read-only enforcement.

Global `--data-dir` / `--artifacts-dir` / `QUANTLAB_DATA_DIR` / `QUANTLAB_ARTIFACTS_DIR`
work as for all other commands; production mode serves `web/dist` from the repository
(default resolution) or `--frontend-dir`.

## 8. Error handling and limits

* Consistent error envelope for 400 (`invalid_request`/`invalid_*`), 404
  (`*_not_found`/`not_found`), 405 (`read_only_violation`), 422 (`validation_error`
  with field locations) and 500 (`internal_error` with exception type only).
* Pagination bounds: default limits, `limit` caps (≤500 rows for lists, ≤500 for
  market bars), offset ≥0; invalid sort fields → 400; invalid enum/date/pattern
  params → 422.
* Request body is never consumed (no write methods); unknown API routes → 404 JSON.
* Service timeouts: SQLite busy timeout 30 s; HTTP client timeout 30 s; API reads
  use short-lived connections and caches so the daily settlement writer is never
  blocked.

## 9. Dependency additions

`pyproject.toml` / `uv.lock`: `fastapi>=0.115,<1`, `uvicorn>=0.30,<1`, dev
`httpx>=0.27` (TestClient). Frontend packages pinned in `web/package.json` +
`web/package-lock.json` (all open-source compatible: React, TanStack, ECharts,
Lucide, KaTeX, Tailwind, Vite, Vitest, Playwright).

## Phase 8.3 architecture addendum

The Phase 8.3 execution layer is mounted as a separate authenticated router group while
the existing read-only routers and SQLite read-only helpers are unchanged. `assistant/
service.py` orchestrates sessions/turns, local tool execution (47 whitelisted tools),
events/SSE, notifications and research plans; `assistant/jobs.py` + `job_exec.py` run a
single SQLite queue with an embedded worker (heavy concurrency 1, isolated subprocess per
job, process-group cancel, restart recovery). Agent adapters (`runtime.py`) wrap Claude
Code and Codex CLI in restricted structured mode; Mock is allowed only in DEMO or explicit
test env. Runtime state lives under `<artifacts>/web_agent/`; no production DB is written,
no broker/live orders, no timers installed. Frontend state (`state/AssistantState.tsx`)
handles panel persistence, deep links, SSE resume/dedupe (Last-Event-ID) and mode
isolation. See `docs/AGENT_GATEWAY.md`, `docs/AGENT_ADAPTERS.md`, `docs/JOB_CENTER.md`
and `docs/PHASE8_3_RESULTS.md`.
