# Phase 1 live validation results

Recorded from an actual end-to-end run on **2026-12-24 (UTC)** on macOS
(arm64), Python 3.11.5, uv 0.10.7, AKShare 1.20.94. Everything below is observed
output from real AKShare endpoints and real stored data — none of it is
fabricated. Offline tests use synthetic **TEST DATA** (labelled `synthetic_test:*`
in the `source` column) and are not presented as market results.

Reproduce the sequence from a clean checkout (data/artifacts are git-ignored):

```bash
uv sync
uv run quantlab data init
uv run quantlab data sync --datasets reference
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2024-01-01 --end 2024-12-31
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2023-01-01 --end 2023-12-31
uv run quantlab data sync --datasets stock_bars,adj_factors \
  --stock-symbols 600519,000001 --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets index_bars --index-symbols 000300 \
  --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets st_status,suspensions
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 --limit-days 5
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 --limit-days 5 --resume
uv run quantlab data validate
uv run quantlab data status
uv run quantlab backtest run --symbol 510300 --start 2024-01-01 --end 2024-12-31 --ma-window 20
uv run quantlab report generate --run-id <run_id>
```

## 1. Data sync (real AKShare data)

| Step | Run ID | Status | Result | Data version |
|---|---|---|---|---|
| `data init` | — | ok | dirs + SQLite schema + DuckDB + 11 known gaps recorded | — |
| `sync --datasets reference` | `sync_20261224T034138Z_1f038d` | succeeded (3/3 done) | calendar 8,797; stock_list 5,584; delistings 341 | `dv_c79e32424c73` |
| ETF 2024 | `sync_20261224T034243Z_0b60a5` | succeeded (2/2 done) | etf_bars 242 rows; etf_dividends 14 rows | `dv_5c30338d1953` |
| ETF 2023 (incremental head) | `sync_20261224T034248Z_ea7b93` | succeeded (1 done, 1 up_to_date) | etf_bars +242 → 484 rows; etf_dividends `up_to_date` | `dv_4e47e8c46e5d` |
| Stock sample | `sync_20261224T034256Z_4265c4` | succeeded (4/4 done) | stock_bars 22+22; adj_factors 34 (600519) + 33 (000001) | `dv_f2323f2d4ff0` |
| Index sample | `sync_20261224T034305Z_b8dec2` | succeeded (1/1 done) | index_bars 000300: 22 rows | `dv_0f57264a5f93` |
| Status snapshot | `sync_20261224T034311Z_ca472d` | succeeded (2/2 done) | st_status 893 intervals; suspensions 14 | `dv_7e6d171354ae` |
| Limit pools (first attempt) | `sync_20261224T034327Z_ea99b5` | **partial** (2 done, 3 partial) | 12-18 & 12-23 saved; 12-17, 12-21, 12-22 hit 10 s read timeouts | `dv_3f93bd04cb24` |
| Limit pools (`--resume`) | `sync_20261224T034631Z_423d1d` | succeeded (3 done, 2 skipped_resume) | 12-17, 12-21, 12-22 retried; total 324 rows over 5 dates | `dv_52627bede143` |

### Partial failure → checkpoint resume (observed)

The first limit-pool sync really failed on some Eastmoney calls:

```text
- limit_status trade_date=2026-12-17 partial
  errors=["stock_zt_pool_em({'date': '20261217'}): ReadTimeout: HTTPSConnectionPool(host='push2ex.eastmoney.com', port=443): Read timed out. (read timeout=10)",
          "stock_zt_pool_dtgc_em({'date': '20261217'}): ReadTimeout: ..."]
- limit_status trade_date=2026-12-18 done rows_in=62 rows_after=62 net_new=62
- limit_status trade_date=2026-12-21 partial (stock_zt_pool_dtgc_em ReadTimeout)
- limit_status trade_date=2026-12-22 partial (stock_zt_pool_em ReadTimeout)
- limit_status trade_date=2026-12-23 done rows_in=56 rows_after=56 net_new=56
Sync finished with partial/failed tasks. Re-run with `--resume` to retry unfinished tasks.
```

`--resume` skipped the two completed checkpoints and retried the three partial
partitions:

```text
counts={'done': 3, 'skipped_resume': 2}
- limit_status trade_date=2026-12-17 done rows_in=56 rows_after=56 net_new=56
- limit_status trade_date=2026-12-18 skipped_resume checkpoint done
- limit_status trade_date=2026-12-21 done rows_in=96 rows_after=96 net_new=96
- limit_status trade_date=2026-12-22 done rows_in=54 rows_after=54 net_new=54
- limit_status trade_date=2026-12-23 skipped_resume checkpoint done
```

### Incremental sync evidence

The 2023 ETF request after the 2024 sync fetched only the missing head range and
merged idempotently (`rows_in=242 rows_after=484 net_new=242`; dividends skipped
as `up_to_date`). Re-running the same request produced `up_to_date` tasks and the
same data version (verified offline and in tests).

## 2. Validation (`quantlab data validate`)

```text
quantlab data validate  val_20261224T034737Z_b2b54b
  status=passed_with_warnings  errors=0  warnings=12  infos=28  data_version=dv_52627bede143
```

* 11 warnings are the recorded provider gaps (one per static gap: ST coverage,
  suspension history, limit retention, ETF factor, dividend convention, snapshot
  stock list, delisting coverage, index amount, Eastmoney rate limit, ETF date
  range, suspension window).
* 1 warning is a data anomaly caught by a semantic check:
  `limit_sign — 1 pool rows whose pct_chg sign contradicts limit_type`
  (`603360 百傲化学`, 2026-12-22, `limit_type=up`, `pct_chg_pct=-100.0`). The row
  is kept as returned by Eastmoney and flagged for human review.
* Structural/semantic checks that passed with no errors: schema equality, primary
  key uniqueness and non-nulls, OHLC invariants, positive prices, non-negative
  volume/amount, raw-not-adjusted source check, calendar coverage per symbol,
  extreme-return screening, factor positivity & monotonicity, dividend derivation
  consistency & monotonicity, dividend < previous close, ST interval validity and
  non-overlap, suspension date ordering, and limit-pool sign sanity (above).
* Report saved to `data/reports/validation_val_20261224T034737Z_b2b54b.json`.

Note: missing rows in `st_status`/`suspensions`/`limit_status` are never treated
as "no event"; the gaps above state the exact coverage.

## 3. Warehouse status (`quantlab data status`)

```text
Data version:   dv_52627bede143
Storage:        standardized=179840 B, raw=689520 B

dataset              rows parts symbols range                     source
trade_calendar       8797     1       - 1990-12-19..2026-12-31    calendar_trade_date_hist_sina
stock_list           5584     1    5584 -                         stock_info_bj_name_code,stock_info_sh_name_code,stock_info_sz_name_code
delistings            341     1     341 1999-07-12..2026-12-14    stock_info_sh_delist,stock_info_sz_delist
stock_bars             44     2       2 2024-01-02..2024-01-31    stock_zh_a_hist_sina
etf_bars              484     1       1 2023-01-03..2024-12-31    fund_etf_hist_sina
index_bars             22     1       1 2024-01-02..2024-01-31    index_zh_daily_sina
adj_factors            67     2       2 1900-01-01..2026-12-18    stock_zh_a_hist_sina
etf_dividends          14     1       1 2012-12-18..2026-01-19    fund_etf_dividend_sina
st_status             893     1     643 1998-04-28..2026-12-04    stock_info_sz_change_name
suspensions            14     1      14 2026-12-04..2026-12-28    stock_tfp_em
limit_status          324     5     226 2026-12-17..2026-12-23    stock_zt_pool_dtgc_em,stock_zt_pool_em
```

34 provenance rows and 26 raw Parquet payloads were retained under `data/raw/`;
standardized data lives separately under `data/standardized/`. Eight data
versions were recorded in `data/meta.sqlite` (`data_versions`) and
`data/versions/*.json` for each sync step.

### Query examples (DuckDB views)

```text
$ uv run quantlab data query "SELECT exchange, board, COUNT(*) AS n FROM stock_list GROUP BY exchange, board ORDER BY exchange, board" --format csv
exchange,board,n
BJ,bse,360
SH,main,1700
SH,star,618
SZ,chinext,1413
SZ,main,1493

$ uv run quantlab data query --dataset etf_bars --symbol 510300 --limit 3 --format csv
symbol,date,open,high,low,close,volume,amount,pct_chg_pct,turnover_rate_pct,source
510300,2023-01-03,3.937,3.961,3.89,3.949,656310782.0,2576087718.0,,,akshare:fund_etf_hist_sina
510300,2023-01-04,3.948,3.965,3.931,3.954,980799721.0,3874438389.0,,,akshare:fund_etf_hist_sina
510300,2023-01-05,3.975,4.035,3.972,4.029,774502293.0,3108571448.0,,,akshare:fund_etf_hist_sina
```

## 4. Real backtest — 510300, MA20 timing, 2024

Command:

```bash
uv run quantlab backtest run --symbol 510300 --asset-type etf \
  --start 2024-01-01 --end 2024-12-31 --ma-window 20
```

Run ID `bt_510300_20261224T034746Z_898f17`; config
(`config_hash=c55a90df9b5b5832`, `input_hash=70f69dff854d1d1ef22481dab5f576082ffd3c8b9a0fc5d2a7a7880a67e585b8`,
`data_version=dv_52627bede143`):

* initial capital CNY 1,000,000; lot 100 units; commission 3 bps (min CNY 5);
  stamp duty 0 bps (ETF); slippage 2 bps adverse per side; dividend tax 0%.
* window 2024-01-02 .. 2024-12-31 (242 trading days); 302 bars loaded
  (2023-10-09 .. 2024-12-31, 60 warm-up bars); first valid signal 2023-11-03;
  dividend event in window: 2024-01-18 (0.069 CNY/unit).
* Data sources used: `etf_bars` 484 rows (`fund_etf_hist_sina`, sha256
  `4bd5b9c238cf…`), `etf_dividends` 14 rows (`fund_etf_dividend_sina`, sha256
  `3308a87d4e00…`), `trade_calendar` 8,797 rows (sha256 `dba68e56ce69…`).

| Metric | MA20 timing | Buy & hold (same costs) |
|---|---:|---:|
| Final NAV (CNY) | 1,064,865.25 | 1,167,600.81 |
| Cumulative return | **6.49%** | **16.76%** |
| Annualized return | 6.76% | 17.51% |
| Annualized volatility | 19.68% | 22.14% |
| Sharpe ratio | 0.430 | 0.839 |
| Max drawdown | -12.44% | -12.25% |
| Turnover (traded notional / avg NAV) | 28.863 | 0.951 |
| Trades | 29 | 1 |
| Commission (CNY) | 8,712.12 | 299.90 |
| Slippage cost (CNY) | 5,808.03 | 199.89 |
| Cash dividends received (CNY) | 0.00 | 19,692.60 |
| Exposure (days invested) | 45.45% | 100.00% |

Interpretation for this single year: the 20-day timing strategy underperformed
buy-and-hold after costs (16.76% vs 6.49% cumulative) with slightly deeper max
drawdown and much higher turnover; it was flat on the 2024-01-18 ex-date, so it
received no dividend while buy-and-hold received CNY 19,692.60
(= 285,400 shares × 0.069). This is one ETF over one year — not evidence of a
general effect.

### Execution timing verification (from `trades.parquet`)

Every trade date is the next trading day after its `signal_date`:

```text
date        signal_date side shares  open_price exec_price notional    commission
2024-01-02  2023-12-29  BUY  285,400 3.502      3.502700   999,670.69  299.90
2024-01-05  2024-01-04  SELL 285,400 3.404      3.403319   971,307.30  291.39
2024-01-26  2024-01-25  BUY  291,600 3.328      3.328666   970,638.89  291.19
2024-01-31  2024-01-30  SELL 291,600 3.233      3.232353   942,554.25  282.77
...
2024-12-16  2024-12-13  SELL 267,700 4.018      4.017196
2024-12-19  2024-12-18  BUY  268,600 4.000      4.000800
2024-12-23  2024-12-20  SELL 268,600 4.017      4.016197
2024-12-25  2024-12-24  BUY  264,700 4.072      4.072814
```

The first trade uses the 2023-12-29 close signal (bullish) and executes at the
first 2024 session open (3.502); the last trade executes on 2024-12-25, never on a
signal date itself. Trades on the final signal (2024-12-31 close) are not filled.

### Dividend / NAV reconciliation around the ex-date (from `daily.parquet`)

| Date | Raw close | Benchmark shares | Dividend cash | Benchmark NAV |
|---|---:|---:|---:|---:|
| 2024-01-17 | 3.292 | 285,400 | 0.00 | 939,566.21 |
| 2024-01-18 | 3.268 | 285,400 | 19,692.60 | 952,409.21 |

Check: `939,566.21 + 285,400 × (3.268 − 3.292) + 19,692.60 = 952,409.21`.
The raw price drop (−6,849.60) plus the cash dividend (+19,692.60) gives the
correct total-return NAV change (+12,843.00); adjusted prices are not applied to
cash accounting, so there is no double counting. The strategy was in cash that
day (`shares=0`, `dividend_cash=0`).

### Artifacts and report regeneration

Artifacts under `artifacts/backtests/bt_510300_20261224T034746Z_898f17/`:
`config.json`, `metrics.json` (11,210 B), `daily.parquet`/`daily.csv` (242 rows),
`trades.parquet`/`trades.csv` (29 trades), `benchmark_trades.csv`,
`dividends.parquet`/`dividends.csv` (1 event, benchmark), and `report.html`
(4,807,305 B, Plotly.js embedded for offline viewing).

```text
$ uv run quantlab report generate --run-id bt_510300_20261224T034746Z_898f17 \
    --output artifacts/backtests/<run>/report_regenerated.html
orig  sha256 = a89f55d92d9e052318cc19d5e4999e70ce5540dcdc3eca26bdac910c29530d70
regen sha256 = a89f55d92d9e052318cc19d5e4999e70ce5540dcdc3eca26bdac910c29530d70   (byte-identical)
```

### Reproducibility check (same code + config + data version)

Re-running with the recorded hashes:

```bash
uv run quantlab backtest run --symbol 510300 --start 2024-01-01 --end 2024-12-31 \
  --ma-window 20 --run-id bt_510300_repro_check \
  --expected-data-version dv_52627bede143 \
  --expected-input-hash 70f69dff854d1d1ef22481dab5f576082ffd3c8b9a0fc5d2a7a7880a67e585b8 \
  --no-report --json
```

Observed: `metrics`, `benchmark_metrics`, `comparison`, `config_hash`,
`input_hash` and `data_version` all identical to the first run. Supplying a wrong
version fails cleanly:

```text
$ uv run quantlab backtest run --symbol 510300 --start 2024-01-01 --end 2024-12-31 \
    --expected-data-version dv_000000000000 --no-report
backtest error: expected data version dv_000000000000 but current warehouse is dv_52627bede143
(exit code 1)
```

## 5. Quality gates (actual output)

```text
$ uv run pytest -o addopts="" -q
68 passed, 1 skipped in ~3.5s (timing varies)

$ QUANTLAB_RUN_LIVE=1 uv run pytest tests/integration/test_live_akshare.py -q
.   (1 passed — live AKShare calendar + 510300 bars/dividends + validate + backtest)

$ uv run ruff check .
All checks passed!
```

The skipped-by-default test is the opt-in live test (`QUANTLAB_RUN_LIVE=1`). The
offline suite covers: no look-ahead, next-open execution (same-day close signal not
filled same day), fees/slippage/stamp/lot/cash math, NAV = cash + market value,
dividend adjustment without double counting, buy-and-hold benchmark, missing-bar
handling, provider normalization/fallbacks/retry/rate-limit, storage idempotency
and dedup, incremental head/tail ranges, checkpoint resume, partial snapshot
protection, limit retention window, validation checks and deliberate corruptions,
determinism, report regeneration, and the full CLI pipeline.

## 6. Known issues / observations

1. **Eastmoney push2his** is aggressively rate-limited (`Push2RateLimitError`, then
   SSL errors); `stock_zh_a_hist_em`, `index_zh_hist_em` and `fund_etf_hist_em`
   direct probes failed. The provider treats Sina as primary for bars/factors/
   dividends and keeps Eastmoney as documented fallback.
2. **Eastmoney push2ex** (limit pools) timed out on 3 of 5 dates (10 s read
   timeout) in the first attempt; `--resume` completed them. No client-side
   timeout override exists in AKShare.
3. **Historical ST/SH/BJ and suspension history are unavailable** from AKShare;
   ST is Shenzhen name-based only, suspensions are a 14-row current snapshot.
4. **Limit pools** are limited to recent trading days; 2026-12-01 was empty/error.
5. **Anomalous pool row** `603360` on 2026-12-22 (`up` with `-100.0%`) is kept and
   flagged by validation.
6. **Index amount/pct** are null with the Sina source.
7. **Stock dividends/splits**: only hfq factors are stored; stock cash-dividend
   backtests would need a dividend source in Phase 2.
8. **Backtest execution constraints** do not yet consult `limit_status` /
   `suspensions` (stored + validated only). ETF 510300 had no missing bars in the
   tested window, and execution-blocking behavior on suspended/limit days is only
   exercised by synthetic missing-bar tests.
9. **Metrics annualization** uses 252 trading days; a 242-day year extrapolates
   the 6.49% cumulative return to 6.76% annualized. Sharpe uses daily NAV returns
   with ddof=1 and rf=0.
10. **Report HTML is ~4.8 MB** because Plotly.js is embedded for offline use.

## 7. Suggested next phase

* Point-in-time status datasets (SH/BJ ST, full suspension history, limit status
  history) from a paid/documented source behind the existing `DataProvider`
  interface, plus wiring them into execution constraints.
* Corporate-action calendar for stocks (dividends, splits, rights) and stock
  dividend backtests using the same raw-price + cash-flow accounting.
* Multi-asset/portfolio backtest layer, walk-forward evaluation, benchmark and
  risk-factor attribution; keep the next-open, no-look-ahead invariants.
* Factor research module (iceberg/alphalens-style) consuming the same versioned
  warehouse; research report generation with LLM review skills.
* Evaluation harness for ideas (reproducible experiment manifests with
  `data_version` + `input_hash` + `config_hash`, already recorded in SQLite).
