# Data coverage and gaps (Phase 1.5 full market)

This document records what was **actually fetched and stored** in the real
warehouse at `/Users/zhiyutian/quantlab/data` on **2026-12-24 (UTC)** with
**AKShare 1.20.94**, Python 3.11.5, Polars 2.2.0, DuckDB 2.0.1. Results come
from the generated audit report (`artifacts/data_reports/data_audit_latest.md`
/ `.html` / `.json`, produced by `quantlab data audit`) and validation report
`val_20261224T082653Z_2b54ec`. Raw interface evidence is in
[`AKSHARE_PROBE.md`](AKSHARE_PROBE.md); run logs/timing are in
[`PHASE1_5_RESULTS.md`](PHASE1_5_RESULTS.md); query benchmarks are in
[`PERFORMANCE.md`](PERFORMANCE.md).

Nothing here is fabricated. Where AKShare cannot supply a dataset or historical
slice, the gap is recorded in `src/quantlab/gaps.py`, in SQLite `gaps`, in
`data status` / `data validate` / `data audit`, and repeated in reports.
Missing ST/suspension/limit rows always mean **unknown**, never "false / clean".

## Warehouse snapshot (final full-market build)

| Item | Value |
|---|---|
| Data version | `dv_aa0f5ec7e4e8` |
| Standardized Parquet | 388,086,051 B (~388 MB), 17,408 partition files |
| Raw provider payloads | 376,525,505 B (~377 MB) |
| Content-addressed object archive (`data/objects/`) | 388,090,620 B (~388 MB) |
| `meta.sqlite` | 57,511,936 B |
| `quantlab.duckdb` | 274,432 B |
| Validation | `passed_with_warnings`: **0 errors, 80 warnings** (12 static gaps + dynamic gaps + real anomalies/coverage warnings) |
| Upstream calls recorded | 19,089 (431 error, 962 empty, 0 skipped; 68,633 s sum of call latency across retried/parallel calls) |
| Recorded gaps | 14 rows (12 static + `adj_factor_unavailable@symbol=689009`, `source_fallback@symbol=932000`) |
| Upstream revisions | 5 rows removed in `etf_dividends` (zero-cumulative placeholders, snapshot policy) |

## Dataset coverage

| Dataset | Rows | Partitions | Date range | Parquet bytes | Source function(s) |
|---|---:|---:|---|---:|---|
| `trade_calendar` | 8,797 | 1 | 1990-12-19 .. 2026-12-31 (includes published future days) | 21,469 | `calendar_trade_date_hist_sina` |
| `stock_list` | 5,584 | 1 | snapshot as of 2026-12-24 | 63,174 | `stock_info_sh_name_code`, `stock_info_sz_name_code`, `stock_info_bj_name_code` |
| `delistings` | 341 | 1 | delist 1999-07-12 .. 2026-12-14 | 7,609 | `stock_info_sh_delist`, `stock_info_sz_delist` |
| `stock_bars` | **12,037,296** | **5,842** | 2015-01-05 .. 2026-12-23 | 353,843,690 | `stock_zh_a_hist_sina` (+ `stock_zh_a_hist_tx` fallback) |
| `etf_bars` | 18,491 | 7 | 2015-01-05 .. 2026-12-23 | 432,641 | `fund_etf_hist_sina` |
| `index_bars` | 14,550 | 5 | 2015-01-05 .. 2026-12-23 | 385,570 | `index_zh_daily_sina` |
| `adj_factors` | 72,693 | 5,924 | effective 1900-01-01 .. 2026-12-24 | 12,021,939 | `stock_zh_a_hist_sina(adjust="hfq-factor")` |
| `etf_dividends` | 58 | 5 | ex-date 2006-05-19 .. 2026-12-02 | 12,158 | `fund_etf_dividend_sina` |
| `stock_dividends` | **57,694** | **5,606** | ex-date 1991-04-03 .. 2026-12-30 (includes announced future ex-dates) | 21,193,086 | `stock_history_dividend_detail` (+ `stock_fhps_detail_em` fallback) |
| `st_status` | 893 | 1 | starts 1998-04-28 .. 2026-12-04 | 13,703 | `stock_info_sz_change_name` |
| `suspensions` | 14 | 1 | 2026-12-04 .. 2026-12-28 | 5,279 | `stock_tfp_em` |
| `limit_status` | 971 | 14 | 2026-12-04 .. 2026-12-23 | 85,733 | `stock_zt_pool_em`, `stock_zt_pool_dtgc_em` |

Note: `stock_dividends` and `etf_dividends` files exist only for symbols with at
least one positive implemented event; an empty fetch is a valid empty result
(recorded in provenance), not a failed fetch.

### Reference universe (snapshot)

* Current `stock_list`: **5,584** — SH main 1,700, SH STAR 618, SZ main 1,493,
  SZ ChiNext 1,413, BJ 360 (exchange split SH 2,318 / SZ 2,906 / BJ 360; listing
  dates 1990-12-19 .. 2026-12-23).
* `delistings`: **341** — SH 150, SZ 191; delist dates 1999-07-12 .. 2026-12-14.
  No BSE delisting list exists in AKShare 1.20.94; B-share rows filtered out.
* Universe synced = current + delisted = **5,925** symbols (341 delisted-only).

### Chosen ETFs and indices (verified live)

* Major broad-based ETFs (7): `510300` 沪深300ETF, `510050` 上证50ETF, `510500`
  中证500ETF, `512100` 中证1000ETF, `159915` 创业板ETF, `588000` 科创50ETF,
  `510880` 红利ETF. Names/liquidity checked via `fund_etf_category_sina` (Sina
  ETF list, 1,761 rows) and full history verified via `fund_etf_hist_sina`.
  `510880` and `510050` have dividend events; `159915` and `588000` have none.
* Indices (6 requested): `000001` 上证指数, `000300` 沪深300, `000905` 中证500,
  `000852` 中证1000, `399006` 创业板指 all fetched via `index_zh_daily_sina`
  (5 files, 14,550 rows, 100% calendar coverage between first/last bar).
  **`932000` 中证2000 is unavailable** in this environment (Sina KeyError
  `'date'`, Tencent empty, Eastmoney SSLError/rate limit) — no rows stored,
  static gap `csi2000_932000_unavailable`; not substituted.

## Full-market stock bar coverage

### Rows by year (all stocks)

| Year | `stock_bars` rows | `etf_bars` | `index_bars` |
|---|---:|---:|---:|
| 2015 | 571,398 | 1,218 | 1,220 |
| 2016 | 645,807 | 1,261 | 1,220 |
| 2017 | 747,070 | 1,464 | 1,220 |
| 2018 | 819,983 | 1,458 | 1,215 |
| 2019 | 888,999 | 1,464 | 1,220 |
| 2020 | 954,050 | 1,492 | 1,215 |
| 2021 | 1,072,134 | 1,700 | 1,215 |
| 2022 | 1,170,555 | 1,693 | 1,210 |
| 2023 | 1,258,018 | 1,694 | 1,210 |
| 2024 | 1,293,170 | 1,694 | 1,210 |
| 2025 | 1,313,494 | 1,701 | 1,215 |
| 2026 (to 12-23) | 1,302,618 | 1,652 | 1,180 |

Date ranges: `stock_bars`, `etf_bars`, `index_bars` all start `2015-01-05` and
end `2026-12-23` (last closed trading day when the sync started; report generated
after 2026-12-24 close, see note below).

### Completeness and missing-day classification (stocks, 2015-01-01..2026-12-23)

| Category | Trading days |
|---|---:|
| Expected listed-window trading days (5,842 symbols with bars) | 12,299,051 |
| Bar days present in listed window | 12,014,885 |
| **Completeness rate** | **97.6895%** |
| Missing listed-window days | 284,166 |
| — matched to a recorded suspension record | 48 |
| — missing unclassified (suspension or source gap) | 284,118 |
| Days before listing (not yet listed; excluded from denominator) | 4,464,068 |
| Days after delisting (already delisted; excluded from denominator) | 237,101 |
| Bar rows before the symbol's `stock_list` listing date (preserved; mostly BJ/NEEQ legacy) | 22,404 |

* Definition: expected days are trading-calendar days in
  `[max(2015-01-01, list_date), min(delist_date or last synced day)]` for every
  symbol with at least one bar. "Not yet listed" and "already delisted" are
  reported separately and excluded from the denominator.
* Historical suspension history is unavailable (see gaps), so missing days
  inside the listed window are mostly suspensions or source gaps and cannot be
  split reliably: only 48 days match the tiny live suspension snapshot.
* Delisted symbols often stop trading before `delist_date` (delisting /
  termination period); those days appear as `missing_unclassified`.
* Largest missing-day examples: `600145` 1,235 missing of 1,781 expected (last
  bar 2022-04-21, delisted 2022-04-28), `002260` 1,105 of 1,813 (last bar
  2022-06-16, delisted 2022-06-17), `000029` 1,006 of 2,910, `600485` 974 of
  1,560 (delisted 2021-06-01), `001872` 972 of 2,910.
* ETFs: 18,491 / 18,495 days between first and last bar (**99.9784%**; 4 missing
  days: `510500` 2015-04-13 and 2015-04-14, `512100` 2022-09-02, `159915`
  2021-02-08). Indices: 14,550 / 14,550 (**100%**).
* 83 universe symbols (all delisted, e.g. `000003` PT金田A, `000013`, `000015`)
  have no stock bar rows at all: they were delisted before/around 2015 and
  Sina/Tencent report no history since 2015-01-01 (`symbol_not_available` gap).
  All 5,584 current stocks have bars (5,842 = 5,584 + 258 delisted).

## Data quality checks (from `data audit`)

| Check | `stock_bars` | `etf_bars` | `index_bars` |
|---|---:|---:|---:|
| Duplicate primary keys | 0 | 0 | 0 |
| Non-calendar bar dates | 7 | 0 | 0 |
| Null OHLC | 0 | 0 | 0 |
| OHLC invariant violations (excluding zero-OHL placeholders) | 0 | 0 | 0 |
| Non-positive prices (excluding zero-OHL placeholders) | 0 | 0 | 0 |
| Zero-OHL placeholder rows (`open=high=low=0`) | 200 | 0 | 0 |
| Negative volume/amount | 0 | 0 | 0 |
| Zero-volume rows | 44 | 4 | 0 |
| Adjusted-source rows in raw bar tables | 0 | 0 | 0 |
| Extreme close-to-close moves (>25%, raw unadjusted) | 6,810 | 2 | 0 |
| Max abs close-to-close return | 99.0 | 2.48551 | 0.172494 |

Duplicates are also 0 for every other dataset. All stock/ETF/index rows are
preserved as returned by the source; nothing was silently "fixed".

Observed anomalies and policy:
* **Zero-OHL placeholder rows (200)**: Sina emits rows with
  `open=high=low=0` on suspended/no-trade days, either all-zero (BJ/NEEQ legacy,
  e.g. `920000` 2019-05-23 and 2019-07-12) or carrying the previous close (e.g.
  STAR `688089`/`688143`/`688173` on 2024-11-06). Preserved raw, flagged as
  `zero_price_rows` warning, excluded from OHLC/price errors and return stats.
* **Non-calendar dates (7)**: bar dates absent from `trade_calendar` (e.g.
  delisted `300104` on Sunday 2021-06-27). Preserved and flagged
  (`non_calendar_dates`).
* **Extreme returns (6,810 stock rows = 0.057%)**: dominated by BJ/NEEQ legacy
  history and raw-price ex-rights/splits; largest `920682` 2016-01-15
  (+9,900%), `920415` 2016-01-22 (+2,900%), `920799` 2015-03-19 (+1,901%).
  These are unadjusted raw prices; use `adj_factors` for stock total-return
  research and treat pre-BSE NEEQ history with care.
* **ETF raw price discontinuities (2)**: `510500` 2015-04-15 (+248.55%) and
  `512100` 2022-09-05 (+176.27%) — share-split/scale changes or source
  discontinuities. AKShare provides no multiplicative ETF factor and
  `etf_dividends` only covers cash dividends, so **long-horizon ETF backtests
  must handle these discontinuities** (unresolved data issue; see gaps).
* **Non-monotonic historical `hfq_factor` (12 symbols, warning)**: small
  decreases in old factor events, e.g. `000568` 2002-11-11 and `000789`
  1999-12-29 (<0.5%). Preserved as-is; flagged `factor_monotonic`.
* **Limit-pool anomaly**: `603360` on 2026-12-22 has `limit_type=up`,
  `pct_chg_pct=-100.0`; row preserved and flagged (`limit_sign`).

## Adjustment / dividend coverage

* `adj_factors`: 5,924 files, 72,693 event rows. Coverage 99.98% of the 5,842
  `stock_bars` symbols; only `689009` (CDR) has no factor table (Sina reports
  "sina hfq factor not available"; gap `adj_factor_unavailable@symbol=689009`).
  83 adj factor files exist for symbols without stock bars.
* `stock_dividends`: 5,606 files with 57,694 events across 5,606 symbols
  (attempted for all 5,925 universe symbols). 319 of the 5,842 bar symbols have
  no implemented dividend event on record (valid empty, e.g. growth stocks that
  never paid a dividend); 94.54% of bar symbols have ≥1 event. Includes cash
  dividend, bonus shares (送股) and transfer shares (转增) per share (converted
  from Sina's per-10-share units, pre-tax), ex-date, record date, pay date and
  plan progress; only implemented plans with a valid ex-date and non-zero action
  are stored. Ex-dates extend to 2026-12-30 for announced implemented plans.
* `etf_dividends`: 5 symbols / 58 events (510300: 14, 510500: 4, 512100: 2,
  510050: 19, 510880: 19); 159915 and 588000 have no events. Zero-cumulative
  placeholder rows from Sina (510500 2015-04-15 / 2022-08-26 / 2022-08-29,
  512100 2022-08-04 / 2022-09-05) were dropped as non-events (audit revisions
  record 5 removed rows). Cumulative→per-event derivation and ex-date
  convention unchanged from Phase 1.

## Delisted-stock coverage

* 341 delisted symbols in `delistings`; **258 have stock bars** (**75.66%**),
  **438,289 rows** total (dates up to each delist date, e.g. `000005` 2,131
  rows through 2024-03-05, `600290` 2,111 through 2023-12-25, `002717`
  2,692 through 2026-10-12, `688496`/`688111` STAR names included).
* 83 delisted symbols have no bars since 2015 (old delistings; sample `000003`
  PT金田A, `000013`, `000015`, `000047`, `000405`); attempted and recorded as
  `symbol_not_available` gaps where both Sina and Tencent explicitly report no
  history. `delistings` does not cover BSE (recorded gap).

## ST / suspension / limit status coverage (honest limitations)

* `st_status`: 893 ST/*ST intervals across 643 Shenzhen symbols, starts
  1998-04-28 .. 2026-12-04 (name-change proxy). **Shenzhen only**; 0 SH/BJ
  symbols. SH/BJ historical ST is unavailable in AKShare 1.20.94
  (`stock_zh_a_st_em` is a current snapshot only and failed live with SSLError;
  `stock_info_change_name` returns an undated former-name list) — recorded gap.
* `suspensions`: 14 records / 14 symbols, `suspend_start` 2026-12-04 .. 2026-12-28
  (active/upcoming snapshot). `stock_tfp_em` returns one record per security
  over a loose trailing window, not point-in-time history
  (`stock_calendar_suspend_baidu` was flaky/failed in the probe with
  `TypeError: 'NoneType' object is not iterable`). Missing dates mean unknown.
* `limit_status`: 971 rows / 566 symbols over **14 trade dates**
  (2026-12-04 .. 2026-12-23; up 716 / down 255). The retention window was
  backfilled for 2026-11-24..2026-12-23; dates before 2026-12-04 returned empty
  pools (Eastmoney retention). Older history is unavailable; missing dates mean
  unknown, not "no limit event". Anomaly `603360` 2026-12-22 preserved/flagged.

## Known gaps (code registry `src/quantlab/gaps.py`, 12 static)

1. `st_status` — SH/BJ historical ST unavailable; SZ intervals are name-based.
2. `suspensions` — incomplete history / loose trailing window; Baidu calendar flaky.
3. `limit_status` — recent trading days only.
4. `adj_factors` — no multiplicative ETF factor; ETF uses dividend events.
5. `etf_dividends` — cumulative source, derived per-event amount, ex-date
   convention, zero-cumulative placeholder rows dropped.
6. `stock_list` — snapshot, not point-in-time membership.
7. `delistings` — SSE+SZSE only, no BSE; SSE field semantics noted.
8. `index_bars` — Sina lacks amount/pct_chg for index rows (Tencent fallback has
   amount/turnover).
9. `index_bars` — **NEW**: CSI 2000 `932000` unavailable (Sina KeyError,
   Tencent empty, Eastmoney SSLError/rate limit).
10. `stock_bars` — Eastmoney source rate-limited/SSL-blocked; Sina primary with
    Tencent/Eastmoney fallbacks; empty answers from a working source are valid
    empty results.
11. `etf_bars` — Sina ignores date range (rows filtered); EM qfq failed.
Dynamic gaps stored per partition at runtime (scoped `@<partition_key>`):
`symbol_not_available@...`, `adj_factor_unavailable@symbol=689009`,
`source_fallback@symbol=932000`, and transient `all_sources_failed@...` /
`fetch_incomplete@...` / `task_exception@...` while a partition is failing.

Unresolved / next-phase relevant:
* ETF share splits/consolidations (510500 2015-04-15, 512100 2022-09-05) are
  not modeled by any adjustment dataset — resolve before historical ETF
  backtests.
* Stock cash dividends are stored in `stock_dividends` but not yet wired into
  the backtest engine (stock `hfq_factor` signals + raw-price accounting only;
  no stock cash-dividend cash flows in the engine yet).
* No point-in-time index constituents, no intraday/order-book data, no live
  trading; ST/suspension/limit datasets are stored/validated but not yet wired
  into execution constraints.
* Historical suspension classification is limited to the live snapshot, so
  missing-bar attribution remains mostly `missing_unclassified`.

## Reproducing / operating the full-market warehouse

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts

uv run quantlab data init
uv run quantlab data sync-all --start 2015-01-01 --concurrency 8 --background
uv run quantlab data sync-all --status --job-id <job_id>
uv run quantlab data sync-all --resume          # after interruption
uv run quantlab data sync-all --failed-only     # retry failed/partial tasks only
uv run quantlab data update                     # daily incremental to latest closed day
uv run quantlab data validate
uv run quantlab data audit                      # Markdown + HTML + JSON under artifacts/data_reports
uv run quantlab data coverage --report
uv run quantlab data versions
uv run quantlab data restore --version <dv_id>  # rollback/roll-forward
uv run python scripts/benchmark_queries.py
```

Operational notes:
* Keep `--min-interval` conservative (0.3-0.5 s) and concurrency 6-8; 16
  concurrent connections caused proxy/Sina ReadTimeouts, and py_mini_racer (V8)
  is not thread-safe (fixed in the provider with a shared lock-guarded decoder).
* A long full run can hit sporadic 10 s ReadTimeouts; the affected tasks are
  marked `partial` and completed by `--failed-only` (e.g. 38 bars in 45.9 s and
  51 factors/dividends in 53.2 s after the main run).
* `stock_bars` per-symbol files keep incremental head/tail sync, revisions and
  version restore atomic; see `PERFORMANCE.md` for why year partitioning was not
  needed at 12M rows.

## Appendix — Phase 1 small-scale snapshot (2026-12-24, historical)

The Phase 1 validation snapshot (`dv_52627bede143`: 17 standardized files,
179,840 B; 26 raw payloads; 11 recorded gaps; 484 ETF 510300 bars 2023-2024;
sample stock/index data) is superseded by the full-market build above. Its
backtest result (510300 MA20 2024: +6.49% vs buy-and-hold +16.76%) and hash
checks remain in [`VALIDATION_RESULTS.md`](VALIDATION_RESULTS.md).

---

## Phase 2 data-quality follow-up (audit of 2026-12-24/25, data version `dv_aa0f5ec7e4e8`)

This section records the Phase 1.5 data-quality items addressed while building
the Phase 2 portfolio engine and the residual gaps that affect backtests. All
numbers were produced by `uv run quantlab data audit` (`collect_report`) on the
real warehouse; regenerate with `uv run quantlab data audit`.

### Completeness (denominator = reference master, not downloaded files)

Completeness is now computed against the historical reference master
(`stock_list` + `delistings` listing windows) for every reference symbol,
including the 83 symbols that have **no bar file at all**. Audit output:

- Reference universe: **5,925** symbols (5,584 current + 341 delisted;
  by exchange SH 2,468 / SZ 3,097 / BJ 360; by board main 3,487 / ChiNext 1,455 /
  STAR 623 / BSE 360).
- Expected listed-window trading days: **12,299,159**; bars present:
  **12,014,885**; missing: **284,274**; completeness **97.69%**.
- Missing-day classification:
  - normal recorded suspension (≤20 trading days): **48** days
  - long recorded suspension (>20 trading days): **0** days
  - before listing: **4,464,068** (excluded from denominator)
  - after delisting: **637,151** (excluded from denominator)
  - code-change history / provider source-missing / unidentifiable:
    **284,226 UNKNOWN** (kept UNKNOWN; never assumed clean; code-change history
    is unavailable and provider gaps cannot be separated from unrecorded
    suspensions).
- Symbols: with bars **5,842**; complete **2,561**; partial missing **3,283**;
  no bars **83** (all 83 are old delisted names: 43 SH, 40 SZ).
- Continuous missing-run distribution: 1 day 3,418; 2–5 days 4,223; 6–20 days
  5,259; 21–60 days 3,084; 61+ days 1,182; longest run **133 trading days**.
- Dimensions are reported by year, exchange, board, current/delisted status.
- Suspension bound: `suspend_start <= date < resume_date` (resume day is **not**
  counted as suspended), both in `audit` and in `StatusResolver`.

### Anomalies and explicit backtest handling (raw data preserved)

| Anomaly (observed) | Raw kept | Backtest handling |
|---|---|---|
| 200 zero-OHL placeholder rows (`zero_price_rows=200`) | yes, flagged | excluded from prepared bars → treated as missing bars (no fill, last close carried) |
| 7 rows on non-calendar dates (2021-06-27) | yes | excluded from prepared bars / factor windows |
| 44 zero-volume rows with valid OHLC | yes | kept for valuation, `tradable=false`, no fills; selection excludes when enabled |
| 22,404 pre-listing bar rows | yes | excluded by `list_date` filter |
| 6,810 extreme return rows (max 99.0×, mostly NEEQ/BJ legacy/restructuring) and non-monotonic factors | yes | signals use adj-factor adjusted closes; accounting uses raw prices + reconciled corporate actions; caveated |
| `limit_status` sign anomaly (603360 2026-12-22 `up` with −100%) | yes, flagged | not corrected in place; recorded pool coverage is only recent days |
| ETF price discontinuities (510500 2015-04-15, 512100 2022-09-05) | yes | stock portfolio layer does not include ETFs; unfixed |

### Corporate-action coverage gap found in Phase 2

Comparing `adj_factors` (`hfq_factor` changes) with `stock_dividends` rows
(2015-01-01..analysis end) shows the dividend table is not a complete or always
accurate description of ex-date adjustments:

- adj-factor change events: **40,513**; matched `stock_dividends` rows:
  **39,489**; **1,024** change events have **no** matching dividend row
  (e.g. pure 送转 events omitted: 000661@2016-04-27, 002699@2017-06-08,
  601012@2019-04-17; 769 in 2016–2025).
- 33 share bonus/transfer rows for factor-covered symbols have **no** adj-factor
  change on their ex-date (e.g. 600136@2023-12-21, 600157@2020-12-29: bankruptcy
  restructuring share issuances that do not adjust existing holders' prices;
  plus a few rows with wrong ex-dates such as 000033@2016-04-15).
- In 2016–2025 the engine reports: 32,463 rows used from the dividend table,
  769 derived from the adj-factor ratio, 150 reconciled to the factor ratio
  (row disagreed with the factor jump by >1%), 31 non-adjusting share rows
  ignored, 11 cash-only rows applied without a factor change.

Engine policy (`portfolio/corporate_actions.py`, documented in
`TRADING_RULES.md`): the adj-factor ratio is authoritative for symbols with a
varying factor table; missing/disagreeing rows become value-preserving derived
events `transfer = ratio − 1` (`source=adj_factors_ratio`, `derived=true`);
share rows without a factor change are ignored. This prevents both fake losses
(missing bonus shares on raw-price ex-dates) and fake gains (applying
non-adjusting restructuring ratios). Counts appear in `audit`
(`adjustments.corporate_action_coverage`), `data_quality.json`, `info` and
report notes. `stock_dividends` also had 138 provider call errors recorded as
gaps/warnings during the Phase 1.5 full-market sync, which explains part of the
missing rows.

### Historical status coverage (unchanged gaps, now tri-state)

- **ST**: 643 Shenzhen symbols with recorded ST intervals (short-name-change
  proxy); SH/BJ historical ST unavailable → UNKNOWN, never clean. In the
  10-year backtest 35,570 candidates were excluded by recorded ST (SZ only);
  SH/BJ unknown-ST names remain in the research-mode universe with a caveat.
- **Limit pools**: 971 rows / 566 symbols across 14 recent trading days
  (2026-12-04..2026-12-23); outside these dates limit status is UNKNOWN. The
  headline backtest therefore uses the theoretical price-limit model (not
  historical pool membership).
- **Suspensions**: 14 snapshot rows; absence is UNKNOWN; missing/zero-volume
  bars block trading and carry last close.
- **Delistings**: 341 entries (SH 150, SZ 191; no BSE endpoint). 258 delisted
  symbols have bars; 83 (all delisted before 2015) have none.

### Known limitations carried into Phase 2 results

1. ST coverage only SZ; SH/BJ unknown ST materially affects a loser-picking
   strategy (the `strict` sensitivity excludes all SH/BJ symbols and differs
   substantially — see `PHASE2_RESULTS.md`).
2. Limit-pool history is unavailable in 2016–2025; the theoretical limit model
   is an approximation (unknown ST → board band; open-at-limit rule).
3. Suspension history is unavailable; missing bars are non-tradable but cannot
   be distinguished from data-source gaps.
4. Dividend pay dates are missing for almost all events (ex-date cash credit
   approximation, flagged `pay_date_assumed=true`).
5. Dividend tax by holding period is not modelled (single configurable rate,
   default 0).
6. Corporate action cash/share split for derived events is approximate
   (value-preserving total-return ratio; cash component treated as shares).
7. ETF portfolio universe is not part of Phase 2 (single-asset ETF backtest
   remains in Phase 1).

## Phase 3 research data coverage notes

- Research panel: all SH/SZ/BJ reference symbols (5,925 incl. delistings),
  stock_bars 2015-01-05..2026-12-23, `dv_aa0f5ec7e4e8`. Phase 3 research
  experiments default to SH+SZ (matching the Phase 2 investable universe);
  baseline factor evaluation used SH+SZ+BJ to reproduce Phase 2 full-universe
  diagnostics.
- **Historical free-float / total market cap: unavailable** (current
  `stock_list` snapshot has no market cap). Market-cap neutralisation is
  reported unavailable and never backfilled.
- **Historical industry classification: unavailable** (current snapshot only).
  Industry neutralisation is reported unavailable and never backfilled.
- **ST history**: only Shenzhen (name-change proxy, tri-state TRUE/FALSE for SZ,
  UNKNOWN for SH/BJ). In `reversal_20` extreme tails ~39–43% of observations
  have ST status UNKNOWN; research mode keeps them, strict mode excludes them
  (engine experiment shows large effect).
- **Suspensions**: dataset is a thin recent snapshot (14 rows, 2026-12-04..);
  historical suspension is inferred from missing bars / zero-volume rows, which
  is a tri-state unknown absence rather than a complete history.
- **Limit pools**: only recent dates (2026-12-04..2026-12-23, 971 rows);
  historical execution uses the theoretical limit model (approximation).
- **Corporate actions**: 57,694 dividend rows reconciled against adj-factor
  ratios (769 derived from factor, 150 reconciled, 31 non-adjusting share rows
  ignored — Phase 2 review); research factors/returns use `adj_close`
  (`raw_close × hfq_factor` as-of date; 1 fallback dividend-factor symbol).
- **Label buffer**: research panel loads up to 120 calendar days after the
  analysis end date for forward-return labels; observations whose target date
  lies beyond loaded data are reported as missing by horizon/year.
- **Missing forward returns (reversal_20, 2016–2025, full universe, 5-day,
  metadata-based delisting classification):** complete_case 0.294% missing
  (29,371 suspended/missing at target, 471 known-delisted/terminal, 10,112,847
  valid); delisting_adjusted 0.290% missing (471 settled at last close);
  execution_aware 0.069% missing (4,988 no tradable entry, 1,979 entry
  limit-up, 350 delisted settlements, 24,377 exit bars missing and marked at
  last close).
- **Bars excluded by hygiene in the Phase 2 baseline run**: 10,354,447 rows
  loaded → 10,333,056 used (21,381 before list_date, 7 non-calendar dates,
  3 zero-OHL placeholders, 3 invalid prices, 32 zero-volume rows kept for
  valuation only).
- Stock-level delistings (341 rows, 1999–2026) are included in the reference
  universe; forward returns settle terminal delistings at last close with
  configurable haircut; no future delisting information is used for selection.

## Phase 3.2 — PIT reference data additions (2026-12-26)

New warehouse version **`dv_2718f96460ed`** extends base `dv_aa0f5ec7e4e8`;
all 17,408 legacy partitions are byte-identical (verified in exp0). 15,400 new
partitions were added through the same provider → `FetchResult` → version/audit
pipeline. Full source probes, endpoints/fields, PIT rules and accuracy checks:
`docs/MARKET_CAP_DATA.md`. Build script:
`scripts/build_phase32_reference_data.py` (resumable checkpoints under
`artifacts/research/phase3_2/data_build/`).

| Dataset | Source (observed 2026-12-25/26) | Coverage | PIT / unit notes |
|---|---|---|---|
| `share_capital` | AKShare `stock_share_change_cninfo` (cninfo p_stock2215, 总股本/已流通股份 万股 → shares); Baidu `stock_zh_valuation_baidu('总市值')` implied total shares flagged `is_estimated=true` | 5,842 symbols / 339,064 rows: 5,584 official (251,160 rows, effective 1990-12-19..2026-12-26) + 258 estimated (87,904 rows, mostly delisted) | `available_date = max(effective_date, announcement_date)` when announcement known (5.2% null → effective_date); estimated rows available on the Baidu sample date; official wins on same-date ties; estimated accuracy vs cninfo on 40 active symbols: median abs error 0.0, p90 0.0002, 98.7% within 10% |
| `float_shares_daily` | Extracted from already-stored Sina raw stock-bar payloads (`outstanding_share`, no re-fetch) | 5,572 symbols / 11,575,590 rows, 2015-01-05..2026-12-23 | `effective_date = available_date = trade date`; unit shares (checked 000001 vs cninfo 1.9406e10); preferred for `float_market_cap`, cninfo float shares fallback |
| `trading_status_history` | BaoStock 0.9.40 `query_history_k_data_plus(date,tradestatus,isST)` | 3,930 covered symbols / 13,603 rows: 2,704 with ST/suspension intervals, 1,226 coverage markers; **1,912 symbols failed** | Compressed `event_type=st/suspension` intervals + `coverage` marker rows; failed symbols are **UNKNOWN**, never FALSE; provider IP-blacklisted during concurrent build (gap `baostock_partial_coverage`); BJ unsupported |
| `industry_csrc` | BaoStock `query_stock_industry(date=...)` | 49 quarter-end snapshots, 205,948 rows, 2015-01-30..2026-12-23 | Forward carry only between snapshots; never backward-filled; `industry_code` prefix used for neutralisation/matching |
| `industry_sw` | AKShare `stock_industry_clf_hist_sw()` | 1 partition, 12,950 rows | Change history kept; not the primary neutralisation/matching industry (mapping/coverage not verified) |
| `name_changes` | AKShare SZSE name-change history | 1 partition, 7,524 rows, 1994-01-03..2026-12-25 | Legacy SZ ST proxy (SH/BJ unknown under legacy) |
| `index_bars` | Existing + CSIndex `ak.index_hist_csindex` for CSI 2000 `932000` | 6 partitions (000001/000300/000852/000905/399006/932000), 17,216 rows | CSI 2000 daily bars from 2016-01-01 close the benchmark gap |
| `index_constituents` | BaoStock / CSIndex constituents | 4 partitions, 98,999 rows | **Not fully PIT** (possible current-membership backfill; CSI2000 current only) → not used for selection/benchmark construction |

Remaining gaps (also in `src/quantlab/gaps.py` / `docs/MARKET_CAP_DATA.md`):

- **Historical free-float shares / free-float market cap** (excluding
  restricted/strategic holdings): not available from probed legal public
  sources; `free_float_market_cap` factor registered `unavailable` (empty panel).
- **Historical delisting announcements / effective dates**: only the
  effective delist list exists; no announcement date (gap).
- **Historical limit prices / limit pools**: only recent ~20–30 trading days;
  theoretical limit-price model used.
- **Opening-auction volume / order-book / tick data**: unavailable; conservative
  open model can only proxy capacity with prior-day volume.
- **Full historical suspension announcements**: proxied by missing bars and
  BaoStock `tradestatus` intervals for covered symbols.
- **BJ exchange** status/ST history: unsupported by BaoStock; research universe
  is SH+SZ.
- **Estimated total shares**: 258 symbols (mostly delisted) rely on sparse
  Baidu-implied values, explicitly flagged; intra-period share changes are not
  captured for those symbols.

## Phase 3.3 — Float-share audit additions (2026-12-26)

No warehouse data was modified; Phase 3.3 adds an audit of the existing
`dv_2718f96460ed` datasets and records the following observations (full details:
`docs/FLOAT_SHARES_DATA_AUDIT.md`, `artifacts/research/phase3_3/audit/`):

- **Sina `outstanding_share` semantics (empirical)**: historical A-share
  circulating share count in shares (raw 万股 × 10,000), effective-date series
  forward-filled to trading days; NOT total shares and NOT free-float.
  `float_shares_daily`: 5,212 SH/SZ symbols / 11,262,069 rows
  (2015-01-05..2026-12-23), 0 null / 0 non-positive / 0 duplicate rows;
  89,626 step events; 3 SH/SZ jumps ≥10× (001289, 688271, 688783 — all matching
  cninfo restricted-share listings) and 0 drops ≤−90%.
- **P0 delisted-symbol coverage gap**: all 253 SH/SZ symbols with
  `delist_date >= 2016-01-01` have 437,906 bar rows and Baidu-implied total
  shares (`share_capital`, is_estimated=true), but **zero** `float_shares_daily`
  rows and **zero** cninfo float-share rows. Consequently `float_market_cap`,
  `log_float_market_cap`, `float_ratio`, `restricted_ratio` are unavailable for
  them; total-cap/amount factors still rank them. This is a structural
  survivorship gap for any float-share strategy and is recorded as a gap with a
  Phase 3.5 repair path (Tencent `stock_zh_a_hist_tx` returns daily turnover for
  at least some delisted names; partial live probe only, not merged).
- **Independent cross-validation** (audit sample 793 symbols incl. 40 delisted
  from delistings; random 260 + board 36 + C held 440 + top/bottom P50 + lowest
  float 50 + major share changes 50):
  - cninfo effective-date basis, full universe 2,199,583 weekly obs, 1% match
    92.2%, 10% 94.4%, median abs rel error 0.0%, P95 14.3%, P99 61.2%;
  - cninfo available-date basis: 1% 84.8%, 10% 90.7% (PIT lag);
  - Tencent turnover-implied float: 162 symbols / 328,150 obs, 1% 92.7%,
    5% 97.9%, median error 0.11%, P95 1.48%, P99 14.6%;
  - `stock_bars.turnover_rate_pct` is computed from the same Sina series and is
    not independent evidence.
- **News gaps/restrictions**: full cash-dividend tax progression not modelled
  (rate 0); 2016+ delisted float shares missing; free-float shares unavailable;
  Sina unlock events cached for only 171/436 symbols (265 failed), Eastmoney
  limited; new gap recorded for `delisted_float_shares_missing`.

## Phase 3.5 P0 remediation update (2026-12-28)

- The Phase 3.3 P0 delisted float-share gap is partially remediated by a research-only overlay (raw/standardized warehouse files unchanged): **253/253** SH/SZ symbols delisted on/after 2016-01-01 now have causal daily float-share estimates derived from Tencent `stock_zh_a_hist_tx` (`volume / turnover`, turnover filter 0.1%–100%, causal forward-fill; 437,723 rows). All rows are quality tier `estimated` (never official): high confidence 251, medium 1, low 1; `unknown`/`invalid` 0. Overlay path: `artifacts/research/phase3_5/remediation/float_shares_remediated.parquet`; metadata `remediation_metadata.json`.
- Masking validation on normal stocks (272 symbols, 471,293 observations; 1-day lead): median MAPE 0.17%, P90 1.70%, P95 2.94%, P99 12.06%; cross-sectional rank correlation median 0.9995; Top30 overlap mean 98.7%; bottom-20% float-cap tail P95 2.59% / P99 22.09%; share-change-day P95 error 72%. Error P99 is dominated by share-change effective/announcement timing and turnover rounding.
- Residual gaps remain: estimates ≠ official announcements; Sina dates are effective dates (PIT lead risk); SH/BJ historical ST unknown; free-float shares unavailable; historical limit pools recent-only; opening-auction volume and delisting announcement dates unavailable; CSRC industry snapshots start 2019; Baidu-implied total shares estimated for some delisted names.
- Strategy impact (see `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`): min_float_cap cumulative 756.57% → 115.93%; low-amount 318.73% unchanged (already included delisted stocks; delisting settlement P&L −150,321 CNY).
