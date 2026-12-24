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
