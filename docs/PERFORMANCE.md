# Query performance validation (Phase 1.5)

Measured on the real full-market warehouse at `/Users/zhiyutian/quantlab/data`
on 2026-12-24 (final data version `dv_aa0f5ec7e4e8`; 12,037,296 stock bar rows in
5,842 per-symbol Parquet files, 18,491 ETF bar rows, 14,550 index bar rows).
Environment: macOS 14.2.1 arm64, Python 3.11.5, Polars 2.2.0, DuckDB 2.0.1.

`scripts/benchmark_queries.py` runs each case in a fresh child process so wall
time and peak RSS are measured cleanly. Each case refreshes the DuckDB views
first (as `quantlab data query` does) and reports refresh time separately from
query time. Disk usage is measured for the data directory.

```bash
QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data \
QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts \
  uv run python scripts/benchmark_queries.py
```

Output JSON: `artifacts/performance/benchmark_latest.json` (plus a timestamped
copy). Raw observed output:

```text
[OK] one_stock_10y                rows=     2910 query=0.735s refresh=0.796s wall=1.68s rss=329.3MB
[OK] one_day_full_market          rows=     5575 query=0.963s refresh=0.793s wall=2.53s rss=990.8MB
[OK] full_market_last_20d         rows=   111543 query=0.995s refresh=0.751s wall=2.41s rss=763.7MB
[OK] full_market_20d_return       rows=     5564 query=0.671s refresh=0.833s wall=2.28s rss=321.8MB
[OK] full_market_20d_volatility   rows=     5547 query=0.699s refresh=0.752s wall=2.14s rss=363.9MB
```

| Case | Query | Rows | Query s | View refresh s | Process wall s | Peak RSS | Notes |
|---|---|---:|---:|---:|---:|---:|---|
| One stock 10-year daily bars (`600519`, 2015-01-01..2026-12-23) | `SELECT * FROM stock_bars WHERE symbol='600519' AND date BETWEEN ...` | 2,910 | 0.735 | 0.796 | 1.68 | 329.3 MB | one file read after view refresh |
| One trading day, full market (`2026-12-23`) | `SELECT symbol, open, high, low, close, volume, amount FROM stock_bars WHERE date = DATE '2026-12-23'` | 5,575 | 0.963 | 0.793 | 2.53 | 990.8 MB | scans all symbol files' date column; peak RSS from DuckDB |
| Full market last 20 trading days (`2026-11-26..2026-12-23`) | date-range select over `stock_bars` | 111,543 | 0.995 | 0.751 | 2.41 | 763.7 MB | 5,575 symbols × 20 days |
| Full-market 20-trading-day return | `arg_max(close,date)/arg_min(close,date)-1` per symbol over 2026-11-25..2026-12-23 | 5,564 | 0.671 | 0.833 | 2.28 | 321.8 MB | symbols with both endpoint bars |
| Full-market 20-day rolling volatility | `stddev_samp(daily_ret)*sqrt(252)` per symbol, 20 returns | 5,547 | 0.699 | 0.752 | 2.14 | 363.9 MB | annualized sample std |

Disk usage reported by the benchmark:

| Path | Bytes |
|---|---:|
| `data/` total | 1,252,542,644 (~1.25 GB) |
| `standardized/` | 388,086,051 |
| `raw/` | 376,525,505 |
| `objects/` (content-addressed archive) | 388,090,620 |
| `meta.sqlite` | 55,279,616 |
| `quantlab.duckdb` | 274,432 |

## Partitioning decision

**No year-based partitioning was implemented.** At 12M stock bar rows across
5,842 per-symbol files, every measured full-market cross-section query completes
in **≤1.0 s** (view refresh ≤0.85 s, total process wall ≤2.6 s, peak RSS ≤1.0 GB
on this machine). The per-symbol layout also keeps incremental writes,
primary-key dedup, per-partition revisions and version restore simple and
atomic. Adding a second year-partitioned copy of `stock_bars` would roughly
double standardized/object storage (~0.4 GB each) and require a dual-write
consistency and version-restore mechanism for no meaningful latency gain at
this scale. If row counts grow by an order of magnitude (e.g. minute data or
decades of additional history) where cross-section queries exceed a few
seconds, a derived yearly-partitioned Parquet table (built from the canonical
per-symbol files, without changing them) would be the first optimization to
re-evaluate.

---

## Phase 2 — portfolio backtest engine performance

Environment: Apple M3 Max, 36 GB RAM, macOS, Python 3.11.5, Polars 2.2.0,
NumPy 2.4.6, DuckDB 2.0.1; warehouse `/Users/zhiyutian/quantlab/data`
(`dv_aa0f5ec7e4e8`, ~12.0M stock bar rows, 5,925 reference symbols). Measured
with `/usr/bin/time -l uv run quantlab backtest run ...` on committed code
(`f546007`), one run at a time (`--no-report` unless noted; the headline run
generated the report).

### Measured wall time, internal timings and peak RSS

| Run | Symbols × window | Trading days | Wall s (incl. uv) | Internal total s | Peak RSS GB |
|---|---|---:|---:|---:|---:|
| Staged 10 stocks, 1 year (`pf_stage10_1y`) | 10 × 2024 | 242 | 1.90 | 0.60 | 0.40 |
| Staged 100 stocks, 3 years (`pf_stage100_3y`) | 100 × 2021–2023 | 726 | 1.70 | 0.61 | 0.50 |
| Full market, 1 year (`pf_full_1y`) | 5,433 × 2024 | 242 | 4.56 | 3.31 | 4.20 |
| **Full market, 10 years headline (`pf_rev20_10y`)** | **5,696 × 2016–2025** | **2,430** | **11.36** | **9.83** | **5.41** |
| Full market 10y replay (`backtest replay`) | same | 2,430 | 10.93 | — | 5.67 |
| 10y cost sensitivity runs (0x / 2x / haircut / strict) | 5,696 × 2016–2025 | 2,430 | 9.6–9.9 | 8.5–8.7 | 6.2–6.7 |

Headline `pf_rev20_10y` internal timing breakdown (seconds):

| Stage | Seconds |
|---|---:|
| DataPortal: load bars / adj_factors / stock_dividends / status / reference / calendar / index | 0.83 / 0.33 / 0.32 / 0.006 / 0.004 / 0.003 / 0.002 |
| `prepare_bars` (hygiene, signal factors, adj_close) | 2.55 |
| `input_hash` (sha256 over loaded frames) | 0.58 |
| factor panel + signal-date snapshots | 1.72 |
| dense matrices (open/close/volume/valid/tradable) | 0.94 |
| selection (511 rebalances × PIT filter + ranking) | 0.31 |
| simulation (2,430 days × 16,602 orders) | 0.70 |
| metrics (strategy + 2 benchmarks + samples) | 0.19 |
| report generation (self-contained Plotly HTML, 5.6 MB) | 0.40 |
| artifact writes (Parquet + CSV) | 0.06 |
| **total (engine + load + write + report)** | **9.83** |

### Against the targets

- Full-market 10-year single-factor backtest: **~10 s internal / ~11 s wall**
  (target ≤ 60 s) — ~6× headroom.
- Peak RSS: **~5.4 GB** headline (target ≤ 12 GB); 0x/2x and strict variants
  reach ~6.7 GB because more names remain investable / more trades retained.
- No history was shortened, no symbols deleted, no trading constraints skipped
  to hit these numbers.

### Why it is fast / where memory goes

- `DataPortal` loads all inputs once per run (batch Parquet/DuckDB reads,
  cached frames); no database queries or AKShare calls inside the daily loop.
- Factor panels and signal snapshots use Polars window expressions; the engine
  converts the window into dense NumPy matrices (`n_days × n_symbols`) once
  (≈ 2430 × 5696 × 8 bytes ≈ 111 MB per float64 matrix; five matrices ≈ 0.55 GB).
- The Python day loop is O(holdings + selected) per rebalance day and O(n_symbols)
  array ops per day; 10 years = 2,430 iterations, 511 rebalances.
- Remaining bottlenecks (in order): `prepare_bars` (Polars join/hygiene over
  ~10.3M bars), factor computation over ~10.3M observations, dense matrix
  construction, input hashing (sha256 over all loaded frames), and report HTML
  serialization (Plotly JS embedded once, ~4.7 MB of the file).
- Further optimisations deliberately not applied: streaming/partitioned bar
  loading (would complicate versioned input hashing and warm-up semantics) and
  float32 matrices (memory is already well below target; float64 preserves
  cent-level NAV identity). Re-evaluate if the universe or history grows by an
  order of magnitude, e.g. minute bars.

## Phase 3 — Factor Research Platform performance

Environment: Apple M3 Max, 36 GB RAM; warehouse 12,037,296 stock daily bars
(5,842 symbols), ~5,900 reference symbols; data version `dv_aa0f5ec7e4e8`.
Sequential execution only (no unbounded concurrency).

| Workload | Command / run | Wall / internal time | Peak RSS |
|---|---|---:|---:|
| Warehouse panel load (full 2015–2026, SH+SZ, warmup + label buffer) | `load_research_panel` | ~4.6 s (includes `prepare_bars` ~2.3 s) | part of run (~5–7 GB) |
| Single factor compute (reversal_20, 10y, cold) | `compute_factor_panel_ex` over 12M bars | ~2–3 s | — |
| Single factor full research (2016–2025, SH/SZ/BJ; daily IC 8 horizons, quantile 1/5/20 & 5/10 groups, extreme 1/5/10/20 with characteristics, decay, turnover compare, stability, bootstrap 500) | `res_reversal_20_baseline` | 146.5 s internal / 148.6 s wall (latest deterministic-aggregation rerun; earlier runs 108–131 s) | 7.86 GB (latest rerun; earlier 5.25–5.54 GB) |
| Same for `trading_days` window mode | `res_reversal_20_trading_days` | 138.6 s internal / 141.0 s wall (latest rerun) | 7.66 GB (earlier 6.22 GB) |
| Single factor quick/batch analysis (10 horizons decay + 5/10 groups at h=5, turnover; no extreme/stability/sample comparison) | per factor in `res_factor_library_2016_2025` | 20–30 s per factor (checkpoint sum 945.7 s / 15.8 min for 39 factors; cache-hit raw panel) | ~4–9 GB depending on stage |
| 39-factor batch evaluation + correlation + overview | `configs/research/factor_library.yaml` → `res_factor_library_2016_2025` | 895.3 s internal / 897.6 s wall in the final run (23 valid checkpoints reused; 16 factors recomputed 393 s + correlation 502.5 s + reports); cold-run estimate ~24.2 min (factor stage 945.7 s + correlation 502.5 s + reports) | 9.05 GB (8.43 GiB) |
| Portfolio 10y full-market backtest (unchanged Phase 2) | `p3_rev20_baseline` | ~10–12 s | ~5.4 GB |
| Phase 2 independent reference check (real artifacts) | `scripts/verify_phase2_reference.py` | 20.4 s (observed) | small |

Caching:

- Raw factor panels are cached by `FactorStore`; a cache hit reuses the parsed
  window frame and skips factor computation (~2–3 s per factor saved; in the
  batch rerun cache hits were ~20–21 s total per factor vs ~30 s cold analysis
  path before optimisations; most remaining time is exact daily Rank IC across
  8 horizons, 2430 × ~5,500 cross-sections).
- Correlation stage (39 factors, 741 pairs × 2,430 window dates, 502.5 s for
  pairwise Pearson/Spearman + clustering + incremental/rolling/style) loads
  all 39 cached factor panels once into dense float32 matrices
  (2,430 × 5,565 × 4 bytes ≈ 54 MB each, ≈ 2.1 GB) and holds full-cross-section
  float64 average ranks for all factors (≈ 108 MB each, ≈ 4.2 GB); pairwise
  correlations then reuse the ranks and advance pair by pair without retaining
  per-pair histories except the rolling top-10 series. Peak RSS during the
  batch/clustering stage was 9.05 GB (8.43 GiB), below the 12 GB target.
- Research interruptions are resumable per factor via checkpoints; completed
  factors are skipped on rerun.

Measured cache demonstration (CLI `factor compute reversal_20 --start 2016-01-01
--end 2025-12-31 --warmup-days 420`, SH+SZ, 9,833,278 factor rows; includes
panel load ~4.6 s):

| Run | cache_hit | elapsed |
|---|---:|---:|
| Cold (no cached panel) | False | 9.62 s (and 8.01 s repeat cold) |
| Cache hit (covering raw panel reused) | True | 5.93 s |

## Phase 3.1 — Selection benchmark & BatchExperimentRunner (real data)

Environment: Apple M3 Max / 36 GB; shared warehouse `dv_aa0f5ec7e4e8`; thread
caps (`POLARS_MAX_THREADS`, `OPENBLAS_NUM_THREADS`, etc.) used per process to
avoid oversubscription; the host enforced roughly 4–5 effective CPU cores during
the long multi-job runs.

| Workload | Observed time | Notes |
|---|---:|---|
| Single Phase 2 portfolio run (unchanged, loads via DataPortal) | 7.1 s valid_observations / 9.1 s trading_days | load 2.6 s; prepare 2.6 s; factor+snapshot 1.7–4.1 s; simulation 0.7–0.9 s |
| Warm BatchContext random weekly run (shared prepared/snapshot/dense caches) | ≈1.3–2.0 s/run | first task includes context load ≈2.0 s + prepare ≈2.6 s; no factor for random |
| Monte Carlo 1000 random_selection runs | shard status elapsed 472 / 498 / 540 / 519 s (4 parallel contiguous shards, incl. restarts/summary); steady state ≈2.3–2.6 s/run | 1000-run CPU ≈40 min; compact NAV `.npy` + JSONL records; 1 checklist smoke 10, basic 100, formal 1000 |
| Group 1 strategies (120 runs, both modes; factor panels cached per mode) | ≈521 s wall single process under shared CPU | 19-seed bands etc; full artifacts for key runs saved separately |
| Rank research (research layer, both modes, 1,560 rows) | 211.8 s | panel load + factor compute + 10/20/50/100 groups & Top-N bands × horizons |
| Rank engine (388 runs, both modes, groups + bands) | ≈13.6 min CPU (td) / ≈12.4 min CPU (vo), two parallel mode jobs | 3–10 s/run (group of 10–100 names; larger groups slower due position loops; 1M capitals) |
| Filters (322 runs incl. valid subset + combos) | ≈11 min CPU per mode, two parallel jobs | presence matrix built once; reversal/vol panels cached; ~3–5 s/run |
| Sensitivity grid (280 runs, both modes) | ≈10 min CPU (td) / ≈9 min CPU (vo), two parallel jobs | daily/large-N slowest (up to ~20–50 s/run), weekly/monthly/quarterly ~2–4 s |
| Capital sweep (35 runs) | ≈3–4 min | prior-day-volume cap; liquidity checks |
| Attribution (10 steps + theoretical) / gap reconciliation | 124.1 s / 115.2 s | includes research layer & frictionless settle supplement |
| Regimes (yearly/monthly/regimes/style) | 8.5 s | uses saved NAV matrices & bars |
| Independent reference script on frozen run | ~20 s | 11/11 checks pass |

Memory / disk: batch/context processes 1.5–3.0 GB RSS; rank research/rank
engine and the gap reconciliation 2.5–5.5 GB; four MC shards together ≈6–8 GB;
peak observed RSS of a standalone full-artifact run ≈4.8 GB. Per 1000 MC runs:
`results.jsonl` ≈5 MB + NAV arrays ≈19 MB (float64 2,430 days) + summary
parquet/JSON; full order/position/trade artifacts are written only for key runs
and the 5 MC representative/extreme seeds (~20–30 MB each). Batch results are
verified identical to a single `run_portfolio_backtest` run (unit test), and
caches only reuse read-only prepared inputs; each run still builds independent
account state.

## Phase 3.3 — Float-market-cap validation (observed 2026-12-26, Apple M3 Max 36 GB)

Environment: same warehouse `dv_2718f96460ed`; concurrent background jobs
(2–4 processes) sharing read-only Parquet; single process RSS ranges from
~1.5–2 GB (batch groups) to ~5–10 GB (research panel/pipeline and independent
replay). Observed wall-clock times (include panel/bar loading and artifact writes):

| Workload | Tasks / scope | Observed time | Notes |
|---|---:|---:|---|
| exp0 reproduction (3 full runs + sidecars) | 3 runs | 44.1 s | full artifact save; reuse via sidecar |
| audit group (P0 audit + 8 PIT delay runs + truncation + perturbation) | 1 group | 128–135 s | Tencent cache reused; perturbation panel checks dominate |
| exp2 engine + research (float ratio IC/double sorts) | 6 runs + panel | 140–209 s | engine ~35 s, research layer ~150 s |
| exp3 age buckets (60 runs, 4 shards) | 60 runs | 4 shards × ~60–77 s (parallel) | first task ~25–30 s cold panel, then ~2–3 s/run |
| exp4 event study | 1 group | 13–19 s | reads cached unlock/slow event tables + panel |
| exp5 attribution + 5 exclusion reruns | 5 runs | ~82 s | per-symbol attribution + exclusion reruns |
| exp6 yearly/extreme/stress | 4 stress runs | ~70–100 s | includes 2024 daily lookup + panel |
| exp7 risk filters | 17 runs | ~60–90 s | mostly ~1.5–3 s/run after cold load |
| exp8 execution realism | 33 runs | 98 s | ~2.5–3.5 s/run warm |
| exp9 capacity grid | 117 runs | 511 s | ~2.5–12 s/run (large capitals slower) |
| exp10 frequency/position/offset grid | 64 runs | 205 s | ~1–16 s/run; daily/large-N slowest |
| exp11 neutralisation (per-date loop + 10 engine runs) | 2,430 dates × 10 variants × 3 methods + 10 runs | 443–451 s | panel/loop dominates; engine adds ~40 s |
| exp13 multi-factor preliminary | 8 full runs + style | 135–176 s | full artifact runs + char/correlation analysis |
| exp14 shadow generation | 30 predictions | ~60 s | 2026 panel + write-once JSON |
| exp12 matched random (1900 runs, 3 shards) | 1900 runs | ~41.5 min per shard (2,491–2,494 s; 3 shards in parallel; wall ~42 min) | ~2–4 s/run warm; JSONL records + NAV .npy; summary ~1–2 s |
| independent reference recalculation (selection + replay) | 511 dates, 1,545 bars symbols | ~100–150 s | DuckDB read_parquet ASOF joins over standardized Parquet; excluded core modules |
| report generation | 30+ sections | ~3–5 s | deterministic Plotly div ids |

Memory/disk: research panel loads ~8–10 GB peak when two panels coexist
(exp1 divergence + delisted-gap add-on); batch runner shards ~1.5–2 GB each;
exp11 peak ~5–6 GB; independent script ~2–3 GB. exp12 outputs: 1,900 rows in
JSONL/parquet + NAV arrays (~0.3 MB each) — compact; full artifacts only for
key runs (exp0, exp13, residual overrides). No raw market data is committed.

## Phase 3.5 performance / caching notes (2026-12-28)

- Weekly factor matrices cached as float32 `.npy` per factor under `artifacts/research/phase3_5/factor_cache/` (64 factors, 511 weekly signal dates × 5,565 symbols); weekly IC recomputation cached (`weekly_ic_h5.json`).
- Risk exposures/industry arrays cached under `artifacts/research/phase3_5/risk_cache/` (weekly dates, 10 styles + PIT CSRC sectors), factor return history cached (`factor_history.npz`), market-state features cached (`mkt_state.npz`).
- Engine runs reuse `BatchContext` shared prepared bars/factor caches; Walk-Forward factor selection computed once per window and reused across models; Group E target weight panels checkpointed per method (`matrix/targets_e/*.parquet`).
- Observed elapsed times recorded in JSON artifacts: cd_runtime.json={'elapsed_seconds': 294.48, 'groups': ['C', 'D']}, e_runtime.json={'elapsed_seconds': 36.39}, robustness_elapsed=52.04s, screening_elapsed=836.75s.
- Report generation from artifacts is deterministic and byte-identical; full factor dense recomputation is the dominant cost in screening/audit.
