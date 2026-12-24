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
