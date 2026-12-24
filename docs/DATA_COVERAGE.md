# Data coverage and gaps

This document records what was **actually fetched and stored** during the Phase 1
live validation on **2026-12-24 (UTC)** with **AKShare 1.20.94**, Python 3.11.5.
Raw evidence for every interface is in [`docs/AKSHARE_PROBE.md`](AKSHARE_PROBE.md);
the live run log and backtest numbers are in
[`docs/VALIDATION_RESULTS.md`](VALIDATION_RESULTS.md).

Nothing here is fabricated. Where AKShare cannot supply a dataset or a historical
slice, the gap is recorded in code (`src/quantlab/gaps.py`), stored in the
metadata DB table `gaps`, shown by `quantlab data status` / `data validate`, and
repeated in every HTML report. Missing status rows always mean **unknown**, never
"false / clean".

## Warehouse snapshot from the live run

| Item | Value |
|---|---|
| Data version | `dv_52627bede143` |
| Standardized Parquet | 17 files, 179,840 bytes |
| Raw Parquet payloads | 26 files, 689,520 bytes |
| Provenance records | 34 upstream calls (function, params, status, latency, raw path) |
| Metadata DB | `data/meta.sqlite` (runs, provenance, checkpoints, versions, gaps, validation, backtests) |
| Query layer | `data/quantlab.duckdb` views over standardized Parquet |

## Dataset coverage

| Dataset (table) | Provider function(s) | Real coverage in this run | Status / gaps |
|---|---|---|---|
| `trade_calendar` | `calendar_trade_date_hist_sina()` | 8,797 trading days, `1990-12-19` .. `2026-12-31` (includes published future days through year-end) | Available |
| `stock_list` | `stock_info_sh_name_code("主板A股")` 1,700; `stock_info_sh_name_code("科创板")` 618; `stock_info_sz_name_code("A股列表")` 2,906 (main 1,493, ChiNext 1,413); `stock_info_bj_name_code()` 360 | 5,584 symbols; listing dates `1990-12-19` .. `2026-12-23`; `as_of_date=2026-12-24` | Current **snapshot** only, not point-in-time membership; delisted names live in `delistings` |
| `delistings` | `stock_info_sh_delist("全部")` 163 raw → 150 A-shares; `stock_info_sz_delist("终止上市公司")` 214 raw → 191 A-shares; `stock_info_sz_delist("暂停上市公司")` returned empty | 341 rows; SH `2001-04-25` .. `2026-12-11`; SZ `1999-07-12` .. `2026-12-14` | No BSE delisting endpoint exists in AKShare 1.20.94; B-share rows filtered out; SSE field `暂停上市日期` is normalized to `delist_date` (spot-checked: 600290 `*ST华仪` 2024-01-16, 600297 `广汇汽车` 2024-08-28) |
| `stock_bars` | `stock_zh_a_hist_sina(adjust="")` (fallbacks: `stock_zh_a_hist_tx`, `stock_zh_a_hist_em`) | 2 symbols × 22 bars = 44 rows, `2024-01-02` .. `2024-01-31`: 600519 close `1577.0` .. `1694.0`; 000001 close `9.09` .. `9.7` | Unadjusted prices; volume in shares, amount in CNY. `stock_zh_a_hist_em` (Eastmoney push2his) returned `Push2RateLimitError` and SSLError during probing, so Sina is primary and the fallbacks exist for when Sina fails |
| `etf_bars` | `fund_etf_hist_sina(symbol="sh510300")`; fallback `fund_etf_hist_em(adjust="")` | 510300: 484 bars, `2023-01-03` .. `2024-12-31` (242 per year, full trading-day coverage), synced incrementally (2024 first, then 2023 head) | `fund_etf_hist_sina` ignores date parameters and returns full history (raw payload 3,543 rows); standardized rows are filtered. `fund_etf_hist_em(adjust="qfq")` failed with SSLError during probing |
| `index_bars` | `index_zh_daily_sina(symbol="sh000300")`; fallback `index_zh_hist_em` | 000300: 22 bars, `2024-01-02` .. `2024-01-31`, close `3215.352` .. `3386.352` | Sina indices have **no amount / pct_chg / turnover** (stored as null). Eastmoney index fallback was rate-limited during probing |
| `adj_factors` | `stock_zh_a_hist_sina(adjust="hfq-factor")` | 600519: 34 events (`1900-01-01` .. `2026-12-18`, latest factor `9.0354945900`); 000001: 33 events (`1900-01-01` .. `2026-09-24`, latest factor `154.0324234715`) | Multiplicative 后复权 factors for **stocks only**: `hfq_price = raw_price × latest factor with effective_date ≤ date`. Stored separately from raw bars. No multiplicative ETF factor (see ETF dividend treatment below) |
| `etf_dividends` | `fund_etf_dividend_sina("sh510300")` | 14 events `2012-12-18` .. `2026-01-19`; cumulative `0.033` .. `0.880`; e.g. 2023-01-16: 0.064 (cum 0.600), 2024-01-18: 0.069 (cum 0.669), 2025-06-18: 0.088 (cum 0.757), 2026-01-19: 0.123 (cum 0.880) | Cumulative per-share dividends from Sina; per-event amount derived by differencing. Date treated as ex-date; cash credited to shares held at the previous close; no dividend tax modeled for ETFs (configurable) |
| `st_status` | `stock_info_sz_change_name("简称变更")` (7,523 name-change rows, 1994-01-03 .. 2026-12-24) | 893 ST intervals across 643 Shenzhen symbols; interval starts `1998-04-28` .. `2026-12-04` (e.g. 000877 `ST天山` from 2026-12-04, ongoing) | **Shenzhen listings only** and based on short-name prefixes (`ST`, `*ST`, `S*ST`, `SST`); PT and other labels are not classified as ST. No dated ST history exists in AKShare for SH/BJ → unavailable (no rows), never substituted with the current name list |
| `suspensions` | `stock_tfp_em(date=YYYYMMDD)` (today's date); optional `stock_calendar_suspend_baidu(date)` per explicit date | 14 records / 14 symbols; `suspend_start` `2026-12-04` .. `2026-12-28` (active/upcoming suspensions snapshot) | **Not a complete point-in-time history.** The endpoint returns one record per security over a loose trailing window: observed `date=20261224` → 14 rows, `20261201` → 31, `20260105` → 484, `20240102` → 977 (from 2023-12-21). Baidu per-date calendar is cookie-dependent/flaky and was therefore not used in the live run |
| `limit_status` | `stock_zt_pool_em(date)` (涨停股池) + `stock_zt_pool_dtgc_em(date)` (跌停股池) | 5 trade dates `2026-12-17` .. `2026-12-23`: 324 rows, 226 symbols (12-17: 56 = 48 up/8 down; 12-18: 62 = 50/12; 12-21: 96 = 86/10; 12-22: 54 = 32/22; 12-23: 56 = 32/24) | **Recent trading days only.** 2026-12-01 returned empty pools (dtgc raised `ValueError("跌停股池只能获取最近 30 个交易日的数据")`); older dates are unavailable and recorded as a gap. Five date partitions were first `partial` because of 10 s read timeouts on `push2ex.eastmoney.com`, then completed with `--resume` (2 done checkpoints skipped, 3 retried) |

### Data anomaly preserved and flagged

On 2026-12-22 the Eastmoney 涨停股池 returned symbol `603360 百傲化学` with
`pct_chg_pct = -100.0` (limit-up pool row with a negative change, likely an
ex-rights/data glitch at the source). The pipeline keeps the raw observation and
`quantlab data validate` reports it as warning `limit_sign` — it is not silently
dropped or "corrected".

## Adjustment / dividend policy (no double counting)

* **Bars are always unadjusted raw prices** (`open/high/low/close`); the schema
  validator rejects any bar row whose `source` mentions `hfq`/`qfq`.
* **Stocks**: multiplicative 后复权 factor table in `adj_factors`
  (`stock_zh_a_hist_sina(adjust="hfq-factor")`). Verified live: 600519 2024-06-19
  `raw close 1501.0 × 8.239032264371 = 12,366.79` matches Sina's hfq close.
* **ETF 510300**: Sina exposes only cumulative cash dividends. Eastmoney's
  `fund_etf_hist_em(adjust="hfq")` was observed to be **additive**, not
  multiplicative (`raw 3.453 + cum 0.600 = 4.053` on 2024-01-02 and
  `raw 4.022 + cum 0.669 = 4.691` on 2024-12-31), so it is not stored as an
  adjustment factor. Instead `etf_dividends` stores dividend events.
* **Backtest**: valuation/execution use raw prices; cash dividends are credited
  as cash on the ex-date to shares held at the previous close; the moving-average
  signal uses a total-return back-adjusted close built from the same dividend
  events (`factor *= prev_close / (prev_close - dividend)`). Adjusted prices are
  never used for cash accounting, so returns are not double counted. With no
  dividend data supplied, signals run on raw close and the report records a note.

## Reproducing / expanding coverage

```bash
# Full reference snapshot (calendar + stock list + delistings)
uv run quantlab data sync --datasets reference

# ETF 510300 2024, then 2023 backfill (incremental head fetch)
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2024-01-01 --end 2024-12-31
uv run quantlab data sync --datasets etf_bars,etf_dividends --etf-symbols 510300 \
  --start 2023-01-01 --end 2023-12-31

# Stock and index samples
uv run quantlab data sync --datasets stock_bars,adj_factors \
  --stock-symbols 600519,000001 --start 2024-01-01 --end 2024-01-31
uv run quantlab data sync --datasets index_bars --index-symbols 000300 \
  --start 2024-01-01 --end 2024-01-31

# Status datasets
uv run quantlab data sync --datasets st_status,suspensions
uv run quantlab data sync --datasets limit_status --start 2026-12-10 --end 2026-12-23 \
  --limit-days 5        # retry unfinished partitions with --resume
```

Scale-up is the same command with more symbols / longer ranges. Notes for larger
runs:

* `--min-interval` (default 1.0 s) and `--max-attempts` / `--rate-limit-delay`
  control pacing and backoff. Eastmoney push2his rate limits aggressively (the
  `Push2RateLimitError` message asks for a ~5 minute cooldown); avoid hammering it.
* Stock bars have per-symbol files under `standardized/stock_bars/symbol=<code>.parquet`;
  incremental sync only fetches missing head/tail ranges (`--refresh-days N` adds a
  trailing overlap).
* `limit_status` only fetches dates inside the recent retention window (30 calendar
  days before today, capped by `--limit-days`), and records an
  `outside_retention_window` gap otherwise.

## Known gaps (code registry)

The authoritative list lives in `src/quantlab/gaps.py` and is written into every
warehouse at `data init`:

1. `st_status` — SH/BJ historical ST unavailable; SZ intervals are name-based.
2. `suspensions` — incomplete history / loose trailing window.
3. `limit_status` — recent trading days only.
4. `adj_factors` — no multiplicative ETF factor; ETF uses dividend events.
5. `etf_dividends` — cumulative source, derived per-event amount, ex-date convention.
6. `stock_list` — snapshot, not point-in-time.
7. `delistings` — SSE+SZSE only, no BSE; SSE field semantics noted.
8. `index_bars` — Sina lacks amount/pct_chg.
9. `stock_bars` — Eastmoney source rate-limited; Sina primary with fallbacks.
10. `etf_bars` — Sina ignores date range (standardized rows filtered); EM qfq failed.

Additional Phase 1 scope notes: no point-in-time index constituents, no intraday
data, no order book, no live trading, no corporate-action calendar for stocks
(dividends/splits beyond the hfq factor), and no suspension/limit execution
blocking inside the backtest (the status datasets are stored and validated but
not yet wired into execution constraints).
