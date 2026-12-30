# Web Performance — Measured Results

All numbers below are real measurements against the running read-only server
(`uv run quantlab --data-dir /Users/zhiyutian/quantlab/data --artifacts-dir
/Users/zhiyutian/quantlab/artifacts web --port 8787`) on 2026-12-30, using real
production read-only artifacts and real headless Google Chrome (Playwright). No
numbers are estimated or synthetic.

Environment: macOS local, Python 3.11.5 (FastAPI 0.170.4, uvicorn 0.58.0, single
worker), Node 22.22.3 / Chrome (Playwright channel `chrome`, headless), loopback
`127.0.0.1` (local proxy bypassed with `NO_PROXY=127.0.0.1,localhost`). Machine CPU
and load were not controlled; numbers are indicative for this local workstation.

## Targets

| Target | Measured result | Verdict |
|---|---|---|
| Homepage interactive time < 2 s | **1.41 s** cold server / **1.33 s** replay 60d / **1.62 s** replay 250d ALL / **~0.60 s** warm (browser ready incl. network-idle settle) | PASS |
| Hot-cache API P95 < 300 ms | max warm P95 across 49 endpoints = **90.72 ms** (`search_reversal`); P50 max 83.68 ms | PASS |
| Complex aggregates < 2 s | max complex P95 = **48.58 ms** (`research_summary`); max complex warm P95 across 10 aggregate endpoints < 50 ms except research summary 48.58; cold complex max 1.04 s (`data_overview`) | PASS (warm); cold notes below |
| Cold (first-hit) paths | `operations_overview` **3.28 s** cold (real `collect_health` scan), `data_overview` **1.04 s** cold (metadata + storage walk), overview 0.73–0.79 s cold | disclosed slow cold paths; cached afterwards |

## API latency (`scripts/benchmark_phase8_web.py --runs 20`)

Method: fresh server started → for each of 49 endpoints the **first** HTTP GET is the
`cold_ms` measurement; the next 20 GETs are warm-cache samples (`warm_p50_ms`,
`warm_p95_ms`, `warm_max_ms`). 0 errors across all requests. Raw JSON was saved to
`/tmp/phase8_api_perf.json` during the run (not committed).

Summary: warm P50 max **83.68 ms**, warm P95 max **90.72 ms**, cold max **3278.01 ms**
(`operations_overview`), complex-aggregate warm P95 max **48.58 ms**.
In-process cache stats after the run: `{"hits": 8275, "misses": 29, "evictions": 0, "entries": 29}`.

### Complex aggregates

| Endpoint | cold ms | warm P50 ms | warm P95 ms | warm max ms |
|---|---:|---:|---:|---:|
| `data_overview` | 1035.07 | 4.23 | 4.85 | 5.05 |
| `datasets_quality` | 1.28 | 0.97 | 1.01 | 1.02 |
| `experiments_list_200` | 31.66 | 24.82 | 26.34 | 29.18 |
| `factors_list_200` | 54.55 | 2.48 | 2.68 | 3.11 |
| `health_all` | 3.58 | 1.58 | 1.77 | 2.02 |
| `logs_300` | 11.32 | 9.91 | 10.34 | 10.54 |
| `market_stock_bars_500` | 9.14 | 5.03 | 5.49 | 5.62 |
| `overview_replay_250d_ALL` | 789.59 | 1.69 | 2.20 | 2.36 |
| `research_ledger` | 2.40 | 1.72 | 2.05 | 2.50 |
| `research_summary` | 45.40 | 46.02 | 48.58 | 61.76 |

### All 49 measured endpoints

| Endpoint | Path | cold ms | warm P50 ms | warm P95 ms | warm max ms |
|---|---|---:|---:|---:|---:|
| `account_detail_replay` | `/api/v1/accounts/P001` | 6.95 | 6.82 | 7.59 | 7.71 |
| `accounts_replay_60d` | `/api/v1/accounts` | 6.94 | 5.24 | 5.73 | 7.13 |
| `alphas_list` | `/api/v1/alphas?limit=100` | 3.55 | 2.56 | 3.03 | 3.33 |
| `attribution_replay_60d` | `/api/v1/attribution?account_id=P001` | 7.28 | 5.30 | 6.89 | 8.33 |
| `backups` | `/api/v1/backups` | 1.34 | 1.01 | 1.08 | 1.10 |
| `daily_run_detail` | `/api/v1/operations/daily-runs/day_forward_paper_20261229` | 2.52 | 1.92 | 2.09 | 2.40 |
| `daily_runs` | `/api/v1/operations/daily-runs` | 3.97 | 2.43 | 2.68 | 2.81 |
| `data_overview` | `/api/v1/data/overview` | 1035.07 | 4.23 | 4.85 | 5.05 |
| `datasets_failures` | `/api/v1/datasets/failures` | 1.26 | 1.02 | 1.08 | 1.09 |
| `datasets_gaps` | `/api/v1/datasets/gaps?limit=200` | 1.83 | 1.13 | 1.27 | 1.30 |
| `datasets_list` | `/api/v1/datasets` | 2.12 | 1.09 | 1.31 | 1.61 |
| `datasets_quality` | `/api/v1/datasets/quality` | 1.28 | 0.97 | 1.01 | 1.02 |
| `datasets_versions` | `/api/v1/datasets/versions` | 1.51 | 1.01 | 1.04 | 1.06 |
| `experiment_compare_2` | `/api/v1/experiments/compare?ids=p3_rev20_baseline,pf_reversal_20_20261229T120246Z_e862fe` | 56.35 | 49.72 | 54.15 | 56.10 |
| `experiments_list_200` | `/api/v1/experiments?limit=200` | 31.66 | 24.82 | 26.34 | 29.18 |
| `factor_detail_reversal_20` | `/api/v1/factors/reversal_20` | 3.38 | 2.61 | 3.14 | 3.68 |
| `factors_compare_2` | `/api/v1/factors/compare?ids=reversal_20,momentum_20` | 1.76 | 1.05 | 1.14 | 1.14 |
| `factors_list_200` | `/api/v1/factors?limit=200` | 54.55 | 2.48 | 2.68 | 3.11 |
| `forward_observations` | `/api/v1/forward/observations?limit=50` | 3.84 | 1.50 | 2.35 | 3.70 |
| `forward_performance` | `/api/v1/forward/performance` | 1.86 | 1.29 | 1.64 | 1.92 |
| `forward_summary` | `/api/v1/forward` | 3.33 | 2.42 | 3.70 | 6.21 |
| `health_all` | `/api/v1/health` | 3.58 | 1.58 | 1.77 | 2.02 |
| `ledger_replay_60d` | `/api/v1/ledger?limit=50` | 47.83 | 46.20 | 61.21 | 63.58 |
| `logs_300` | `/api/v1/operations/logs?limit=300` | 11.32 | 9.91 | 10.34 | 10.54 |
| `market_stock_bars_500` | `/api/v1/market/stocks/000001/bars?limit=500` | 9.14 | 5.03 | 5.49 | 5.62 |
| `market_stocks_search` | `/api/v1/market/stocks?q=平安` | 3.74 | 2.26 | 2.43 | 2.46 |
| `meta_context` | `/api/v1/meta/context` | 36.17 | 1.97 | 2.27 | 2.90 |
| `operations_overview` | `/api/v1/operations/overview` | 3278.01 | 9.20 | 11.59 | 30.26 |
| `orders_replay_60d` | `/api/v1/orders?limit=50` | 8.79 | 6.23 | 7.11 | 7.42 |
| `overview_forward_3M` | `/api/v1/overview?range=3M` | 726.01 | 1.12 | 1.55 | 1.64 |
| `overview_replay_250d_ALL` | `/api/v1/overview?range=ALL` | 789.59 | 1.69 | 2.20 | 2.36 |
| `overview_replay_60d_3M` | `/api/v1/overview?range=3M` | 757.23 | 1.24 | 1.43 | 1.73 |
| `paper_detail` | `/api/v1/papers/jegadeesh_titman_1993` | 3.21 | 2.38 | 2.52 | 2.61 |
| `papers_list` | `/api/v1/papers` | 6.84 | 2.56 | 3.00 | 3.07 |
| `parity` | `/api/v1/parity` | 1.48 | 1.11 | 1.22 | 1.29 |
| `positions_replay_60d` | `/api/v1/positions?limit=50` | 51.02 | 4.25 | 4.58 | 4.59 |
| `provider_latency` | `/api/v1/datasets/provider-latency` | 1.23 | 0.95 | 1.00 | 1.00 |
| `research_gaps` | `/api/v1/research/gaps?limit=100` | 13.47 | 11.47 | 13.19 | 13.48 |
| `research_hypotheses` | `/api/v1/research/hypotheses?limit=100` | 42.52 | 42.69 | 45.25 | 63.79 |
| `research_ledger` | `/api/v1/research/ledger?limit=100` | 2.40 | 1.72 | 2.05 | 2.50 |
| `research_memory` | `/api/v1/research/memory?limit=100` | 8.45 | 7.23 | 7.73 | 8.00 |
| `research_studies` | `/api/v1/research/studies?limit=100` | 8.70 | 7.19 | 8.06 | 8.44 |
| `research_summary` | `/api/v1/research` | 45.40 | 46.02 | 48.58 | 61.76 |
| `risk_replay_60d` | `/api/v1/risk?latest_only=true` | 6.99 | 6.16 | 7.82 | 8.57 |
| `scheduler` | `/api/v1/operations/scheduler` | 1.73 | 1.36 | 1.51 | 1.56 |
| `search_bank` | `/api/v1/search?q=银行` | 83.09 | 82.82 | 83.48 | 102.44 |
| `search_reversal` | `/api/v1/search?q=reversal` | 84.95 | 83.68 | 90.72 | 102.77 |
| `suspension_classification` | `/api/v1/datasets/suspension-classification` | 1.91 | 1.35 | 1.45 | 1.47 |
| `trades_replay_60d` | `/api/v1/trades?limit=50` | 5.72 | 4.53 | 4.73 | 5.28 |

### Honest notes on slow paths

* **`operations_overview` cold 3.28 s** — runs the existing `collect_health` scan
  (data readiness, warehouse, forward DB, paper DB reconciliation, scheduler,
  backups) on first call. It is cached for 20 s; warm P95 is 11.59 ms. The header
  uses a lightweight `quick_system_state` (no full health scan), so homepage load
  is not blocked by this.
* **`data_overview` cold 1.04 s** — reads `meta.sqlite` aggregates (provenance,
  validation, gaps, jobs) and walks the filesystem for storage sizes (2.47 GB data,
  17.29 GB artifacts). Storage walk is cached 300 s; warm P95 is 4.85 ms.
* **`overview_*` cold 0.73–0.79 s** — first read of paper DB + readiness + gaps
  metadata; warm P95 1.4–2.2 ms.
* **Warm search 83–91 ms** — global search fans out across 11 domains on each
  uncached query; still well under the 300 ms target.
* **`ledger_replay_60d` warm 46–61 ms** — 50-row page + reconciliation computation
  over 16k ledger rows.

## Browser / user-perceived performance (`web/e2e/perf.mjs`)

Method: Playwright real Chrome, 1440×900. `cold ready` = fresh browser context
against a freshly restarted server (single run), time from `page.goto` start until
`h1` visible, no skeleton/spinner (`[aria-busy="true"], .skeleton, .animate-spin`
count 0) and `networkidle` observed. `warm` = 3 runs in a reused context after a
priming load (median reported). `warm h1` is time to heading visible (first paint of
the page shell); `ready` additionally waits for data hydration and the 500 ms
network-idle settle window.

| Page | URL | cold ready ms | warm h1 ms | warm ready ms | cold h1 ms |
|---|---|---:|---:|---:|---:|
| `overview_forward` | `/?range=3M` | 1408 | 67 | 597 | 81 |
| `overview_replay_60d` | `/?mode=HISTORICAL_REPLAY&range=3M` | 1330 | 69 | 600 | 69 |
| `overview_replay_250d` | `/?mode=HISTORICAL_REPLAY&replay_window=250d&range=ALL` | 1623 | 71 | 600 | 71 |
| `paper_accounts_replay` | `/paper?tab=accounts&mode=HISTORICAL_REPLAY` | 598 | 86 | 600 | 81 |
| `paper_positions_replay` | `/paper?tab=positions&mode=HISTORICAL_REPLAY` | 625 | 80 | 612 | 80 |
| `account_detail_replay` | `/paper/accounts/P001?mode=HISTORICAL_REPLAY` | 656 | 170 | 635 | 152 |
| `forward` | `/forward` | 601 | 72 | 595 | 67 |
| `operations_overview` | `/operations` | 4157 | 73 | 574 | 66 |
| `operations_parity` | `/operations?tab=parity` | 575 | 72 | 572 | 73 |
| `alpha_library` | `/alpha-library` | 667 | 81 | 607 | 75 |
| `factor_detail` | `/alpha-library/factors/reversal_20` | 595 | 101 | 592 | 91 |
| `research` | `/research?tab=hypotheses` | 678 | 73 | 669 | 76 |
| `experiments` | `/experiments` | 610 | 79 | 614 | 73 |
| `papers` | `/papers` | 594 | 83 | 598 | 78 |
| `paper_detail` | `/papers/jegadeesh_titman_1993` | 568 | 95 | 573 | 91 |
| `data_center` | `/data-center` | 1857 | 78 | 600 | 76 |
| `health` | `/health` | 574 | 77 | 598 | 73 |

Interpretation: first meaningful paint (h1) is ~70–170 ms warm in all pages. The
"ready" column includes Playwright's 500 ms network-idle settle, so actual data
hydration completes appreciably earlier; even including that settle, every page is
≈0.6 s warm, and the home/replay overviews are 1.33–1.62 s on a cold server,
meeting the < 2 s target. Cold `operations_overview` (4.16 s) and `data_center`
(1.86 s) browser-ready reflect the cold server paths above.

## Cache design and invalidation

* `TTLCache` (512 entries, default TTL 15 s; health 20 s; metadata 20–60 s; storage
  300 s; factor/research/papers artifacts 120 s).
* Key = `sha256(namespace, query_params, ModeContext.fingerprint())`.
  Fingerprint covers: data mode, replay window, SHA-256 over size+mtime_ns of
  `data/meta.sqlite`, active paper DB, forward DB, factor metrics/screening files,
  phase6/phase4/phase4_1/research/papers SQLite, `logs/operations.jsonl`, and all
  matching `-wal` / `-shm` sidecars.
* Invalidated by: switching mode; switching replay window; time-range/filter/
  pagination changes (distinct keys); data version / source DB / WAL / artifact
  mtime or size change. Verified by `test_cache_keys_invalidation_and_stats` in
  `tests/unit/test_phase8_web.py` (hit on repeated request, miss on range change,
  miss on mode change, miss after source log file mtime change).
* `GET /api/v1/meta/cache` exposes live counters (after benchmark: 8,275 hits /
  29 misses / 0 evictions / 29 entries; hits are high because each request performs
  multiple cached lookups such as readiness/meta).

## Reads do not block daily settlement

* Every request opens a short-lived read-only SQLite connection; multi-statement
  reads use a deferred read transaction (WAL snapshot). No write locks, no
  `BEGIN IMMEDIATE`, no long-lived connections.
* Read-only URI: `immutable=1` only when `-wal` is absent/empty (no sidecar
  creation, no locks); when an unmerged WAL is non-empty, plain `mode=ro` is used so
  committed WAL frames are read correctly.
* Synthetic concurrency test `test_concurrent_reader_writer_snapshot`: a snapshot
  reader holds its view while a writer commits a new row in < 2 s (not blocked);
  the reader keeps its consistent snapshot; a new reader sees the committed row.
* Production DB byte hashes were verified unchanged before/after all web/API/benchmark
  activity (see `docs/PHASE8_RESULTS.md`).

## Reproduce

```bash
# 1. fresh server
uv run quantlab --data-dir /Users/zhiyutian/quantlab/data \
  --artifacts-dir /Users/zhiyutian/quantlab/artifacts web --port 8787 &

# 2. API benchmark (fresh server state = cold first call)
NO_PROXY=127.0.0.1,localhost uv run python scripts/benchmark_phase8_web.py \
  --base-url http://127.0.0.1:8787 --runs 20 --json /tmp/phase8_api_perf.json

# 3. Browser benchmark (cold server needs a restart first; warm repeats after)
cd web
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost QL_PERF_REPEATS=3 \
  node e2e/perf.mjs --json /tmp/phase8_browser_perf_warm.json
```
