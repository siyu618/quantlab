---
name: quant-web-workspace
description: Use when launching, inspecting, extending or troubleshooting the QuantLab Phase 8 read-only web workspace (FastAPI + React) over production paper/forward/research/data artifacts, switching FORWARD_PAPER / HISTORICAL_REPLAY / DEMO modes, verifying read-only guarantees, or answering questions about web pages, APIs, data mapping, visual QA and performance.
---

# quant-web-workspace — QuantLab read-only web workspace

Entry point for the Phase 8 web product. Always read-only: never mutate production
DBs/artifacts, never create orders/predictions, never install timers/brokers.

## Commands

```bash
# production-mode server on 127.0.0.1:8787 (serves web/dist)
uv run quantlab --data-dir $HOME/quantlab/data \
  --artifacts-dir $HOME/quantlab/artifacts web --port 8787

# isolated synthetic DEMO / historical replay default
uv run quantlab web --demo
uv run quantlab web --mode HISTORICAL_REPLAY --replay-window 60d

# pre-flight checks / OpenAPI
uv run quantlab web doctor --json
curl --noproxy '*' http://127.0.0.1:8787/api/openapi.json

# frontend
cd web && npm ci && npm run build
npm run typecheck && npm run lint && npm test
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost npx playwright test
QL_BASE_URL=http://127.0.0.1:8787 node e2e/capture.mjs docs ../docs/screenshots/phase8

# backend tests + performance
uv run pytest tests/unit/test_phase8_web.py tests/integration/test_phase8_web_cli.py -q
QUANTLAB_PHASE8_REAL_ROOT=$HOME/quantlab uv run pytest tests/integration/test_phase8_web_real.py -q
NO_PROXY=127.0.0.1,localhost uv run python scripts/benchmark_phase8_web.py --runs 20
```

Note: if the shell has HTTP/SOCKS proxies set, bypass loopback with `NO_PROXY=127.0.0.1,localhost`
and `curl --noproxy '*'`.

## Data modes

* `FORWARD_PAPER` (default): real read-only `artifacts/paper/paper.sqlite` + `artifacts/forward/forward.sqlite` + shared
  warehouse/research artifacts. On 2026-12-30: 7 tradable accounts PENDING_START (¥7,000,000.00), 0 orders/trades,
  forward 18 observations (9 TRUE_PROSPECTIVE pending, 9 BACKFILLED legacy INSUFFICIENT_DATA), 0 valid realised returns.
* `HISTORICAL_REPLAY`: `artifacts/paper/replay/phase7_{60d|250d}/paper.sqlite`; simulated history, never forward evidence;
  missing window → `available:false` (no fallback).
* `DEMO`: `src/quantlab/web/services/demo.py` in-memory synthetic dataset; never reads production; always labelled
  `DEMO` + `synthetic_demo:true`.

## Important invariants

* Every response includes `data_mode`, `data_version`, `query_time` (`Z`), `query_time_cst`, `read_only`; errors use
  `{"error":{"code","message","detail","status"}}`.
* Read-only: only GET/HEAD/OPTIONS (else 405 `read_only_violation`); SQLite `read_only_uri` uses `immutable=1` only when
  WAL is absent/empty, plain `mode=ro` for unmerged WAL; no SQL/path endpoints; controlled PDF via registry document ID
  inside `artifacts/papers/files`; text sanitized; CSP; binds `127.0.0.1`; no wildcard CORS.
* Forward counting: use `quantlab.operations.runtime_export.count_forward_outcomes`; never count legacy
  `INSUFFICIENT_DATA` / BACKFILLED / INVALID as valid realised returns; pending returns are null (`—`), real zero is 0.
* Phase 6 alphas without explicit primary signal → `PENDING_CONFIRMATION` (`primary_metric: null`).
* Null/missing never displayed as 0; `—` is shown; real zero `0.00%`; return colours: red-up default (switch), risk
  colours independent; every status has glyph + text.
* N/A areas are intentional and documented (`docs/PHASE8_DATA_MAPPING.md`): forward cross-section analytics, per-factor
  rolling IC, factor return correlation / Top-N overlap, neutralisation exposures, insufficient-sample annualized
  metrics, 250d after-fix full parity, legacy engine full parity, restore drill re-run, 2026-12-30 pending data.

## Documentation

`docs/PHASE8_DESIGN.md`, `PHASE8_DATA_MAPPING.md`, `WEB_ARCHITECTURE.md`, `WEB_API.md`,
`WEB_USER_GUIDE.md`, `WEB_VISUAL_REVIEW.md`, `WEB_PERFORMANCE.md`, `PHASE8_GALLERY.md`,
`PHASE8_RESULTS.md` (22 acceptance answers + real numbers), `PHASE8_REVIEW.md`, `PHASE8_PROGRESS.md`.

## Phase 8.3.1 web additions
- Overview/Paper/Account Detail benchmark & accounting strip (`/api/v1/benchmark-check`, derived status READY/`SYNTHETIC_DEMO`, matched interval, absolute/benchmark/arithmetic/geometric excess, standard daily, accounting PASS/warnings; derived label).
- Trades: `/api/v1/execution-audit` strip (model version, above-high effective vs execution, below-low, expandable abnormal fills), V2 columns, click-row execution detail.
- Attribution: granular v2 components/cost breakdown/benchmark-relative/completeness; Account Detail independent reconciliation expandable section.
- AI panel: elapsed timer/current step/completed steps/cache badge/data provenance strip. Visual QA: `web/e2e/capture_phase831.mjs` (DEMO 8792 + FORWARD_PAPER read-only copy 8793) → `docs/screenshots/phase8_3_1/` (17 unique, 46 assertions).



## Phase 8.3.2
- Runtime/deployment checks: `uv run quantlab ops version|doctor|status|verify|deploy [--dry-run|--apply]|rollback`; local deploy never git pull/reset, refuses active jobs/dirty tree, rolls back to preserved release; see `docs/RUNTIME_OPERATIONS.md`.
- Two forward tracks are always reported separately: legacy `forward.sqlite` (weekly account cadence) vs V3 daily observations (daily cadence); never merge counts.
- Benchmark authority: derived benchmark v2 restated fields; original placeholder rows immutable; 2026-12-31 reconciliation ERROR is truthful (stored legacy placeholders).
- Scheduler remains NOT_INSTALLED unless owner-authorized `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`.
