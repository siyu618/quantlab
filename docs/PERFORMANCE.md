# Query performance validation (Phase 1.5)

Measured on the real full-market warehouse at `/Users/zhiyutian/quantlab/data`
on 2026-12-24, using `scripts/benchmark_queries.py`. Each case runs in a fresh
child Python process so wall time and peak RSS are measured without
contamination from other cases; the DuckDB view layer is refreshed first (as
`quantlab data query` does) and its refresh time is reported separately from
the query time. Disk usage is measured for the whole data directory.

Commands:

```bash
QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data \
QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts \
  uv run python scripts/benchmark_queries.py
```

Cases:
1. `one_stock_10y` — one stock's (600519) 10-year daily bars.
2. `one_day_full_market` — one trading day's bars for the entire market.
3. `full_market_last_20d` — full-market bars for the last 20 trading days.
4. `full_market_20d_return` — full-market 20-trading-day return per symbol.
5. `full_market_20d_volatility` — full-market 20-day rolling volatility
   (annualized sample std of daily returns).

<!-- BENCH_RESULTS -->

## Partitioning decision

See the measured results above and the decision paragraph recorded with them.
