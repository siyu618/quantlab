# Phase 1.5 — full-market data build and validation results

All numbers below are observed from real AKShare 1.20.94 responses and the real
warehouse at `/Users/zhiyutian/quantlab/data` on 2026-12-24 (UTC). Commands and
data version are recorded with each result. See
[`AUDIT_PHASE1.md`](AUDIT_PHASE1.md) for audit defects/fixes,
[`AKSHARE_PROBE.md`](AKSHARE_PROBE.md) for live endpoint evidence,
[`DATA_COVERAGE.md`](DATA_COVERAGE.md) for dataset/gap details,
[`PERFORMANCE.md`](PERFORMANCE.md) for query benchmarks.

Environment: macOS 14.2.1 arm64 (local proxy at 127.0.0.1:1087), Python 3.11.5,
uv 0.10.7, AKShare 1.20.94, Polars 2.2.0, DuckDB 2.0.1. Data/artifact
directories were set via `QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data` and
`QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts`.

## 1. Reference warehouse (clean start)

```bash
uv run quantlab data init
uv run quantlab data sync --datasets reference
```

* `data init`: 12 static known gaps recorded (11 from Phase 1 + new CSI 2000
  `932000` unavailability gap).
* `reference` sync: `trade_calendar` 8,797 days (1990-12-19..2026-12-31),
  `stock_list` 5,584 symbols, `delistings` 341 symbols; data version
  `dv_c79e32424c73` (identical to the Phase 1 recorded value).
* Composition: SH main 1,700, SH STAR 618, SZ main 1,493, SZ ChiNext 1,413, BJ
  360; delistings SH 150 / SZ 191. Current + delisted union = **5,925 symbols**
  (341 delisted-only, disjoint from the current list).

## 2. Staged validation before the full run

Staging used the real warehouse and real providers with the
`quantlab data sync-all --datasets stocks` engine (bars + adjustment factors +
stock dividends per symbol).

### Stage 1 — 10 stocks (mixed boards + 2 delisted)

Symbols: `601318,688981,688111,000001,000002,300750,920001,920002,002717,688496`
(SH main, STAR ×2, SZ main ×2, ChiNext, BJ ×2, recent delisted ×2).

```bash
/usr/bin/time -l .venv/bin/python -m quantlab --data-dir "$QUANTLAB_DATA_DIR" \
  --artifacts-dir "$QUANTLAB_ARTIFACTS_DIR" --min-interval 0.5 --max-attempts 3 \
  data sync-all --datasets stocks \
  --stock-symbols 601318,688981,688111,000001,000002,300750,920001,920002,002717,688496 \
  --start 2015-01-01 --end 2026-12-23 --concurrency 4 --job-id stage10 --json
```

Observed: `succeeded`, 30/30 tasks `done`, **23.8 s** job elapsed (24.12 s
wall), **373,817,344 B** max RSS, 0 failures/retries. Data version
`dv_3291b71f830a`; report `data/reports/sync_all_stage10.json`.

### Stage 2 — 100 stocks (stratified across boards + delisted)

Symbols: 18 each from SH main / SH STAR / SZ main / SZ ChiNext / BJ + 10
delisted-only (deterministic stride sampling from the reference snapshots;
100 unique symbols).

Command: same as above with the stratified symbol list, `--concurrency 4`,
`--min-interval 0.35`, `--job-id stage100`.

Observed: **partial**, 300 tasks = 289 `done`, 6 `up_to_date` (already synced
in staging), 5 `partial`; **253.49 s** wall (253.2 s job elapsed), 22.50 s user
+ 9.99 s sys, **426,491,904 B** max RSS; data version `dv_5dc675a15872`.

The 5 partial tasks were all `stock_bars` for ranges with no bars (e.g.
`2015-01-01..2015-01-04` before the first trading day, or old delisted symbols
`000003`/`000578` with no history since 2015) where Sina/Tencent returned empty
and the Eastmoney fallback errored with SSLError. This exposed audit defect 1.6;
after fixing empty-source handling, `--failed-only` completed the 5 tasks in
**9.6 s** (`done: 5, skipped_failed_only: 301`, succeeded, data version unchanged
`dv_5dc675a15872`). Report `data/reports/sync_all_stage100_failed_rerun.json`.

## 3. Full-market background sync (actual run log)

Jobs are recorded in SQLite `jobs` and logs under `artifacts/jobs/`; the CLI
supports detached `--background`, `--status [--job-id]`, and `--resume`.

| Job | Command / dataset | Start (UTC) | End (UTC) | Elapsed | Result counts |
|---|---|---|---|---:|---|
| `stage10` | sync-all stocks (10 symbols) | 06:27:43 | 06:28:07 | 23.8 s | done 30 |
| `stage100` | sync-all stocks (100 symbols) | 06:28:16 | 06:32:29 | 253.2 s | done 289, partial 5, up_to_date 6 |
| `stage100_failed_rerun` | sync-all stocks `--failed-only` | 06:33:05 | 06:33:14 | 9.6 s | done 5, skipped_failed_only 301 |
| `fullmarket_v1` | sync-all all, c=8, min-int 0.3 | 06:33:29 | interrupted 06:35 | 144.3 s | done 93 (reference 5 + 88 market) |
| `fullmarket_v2` | sync-all all `--resume`, c=16 | 06:35:59 | crashed (V8) | 7.0 s | skipped_resume 7 |
| `fullmarket_v3` | sync-all all `--resume`, c=16, min-int 0.25 | 06:38:08 | interrupted 06:46 | 514.8 s | done 524, partial 48, skipped_resume 13 |
| `fullmarket_v4` | sync-all all `--resume`, c=8, min-int 0.3 | 06:48:42 | interrupted 06:54 | 347.7 s | done 600, skipped_resume 94 |
| `fullmarket_bars` | sync-all `--datasets stock_bars` `--resume`, c=6, min-int 0.3 | 06:54:33 | 08:07:20 | 4,367.0 s | done 5,322, partial 38, skipped_resume 631 |
| `fullmarket_factors_divs` | sync-all `--datasets adj_factors,stock_dividends` `--resume`, c=6 | 06:54:33 | 08:16:56 | 4,942.9 s | done 11,575, partial 51, skipped_resume 21, up_to_date 203 |
| `bars_retry1` | sync-all stock_bars `--failed-only` | 08:11:04 | 08:11:50 | 45.9 s | done 38, skipped_failed_only 11,691 |
| `factors_retry1` | sync-all adj_factors,stock_dividends `--failed-only` | 08:17:05 | 08:17:58 | 53.2 s | done 51, skipped_failed_only 11,799 |
| `limit_backfill` | sync-all `--datasets limits` `--resume` 2026-11-24..12-23 | 08:18:11 | 08:18:52 | 41.3 s | done 17, skipped_resume 5 |
| `update_smoke` | `data update --end 2026-12-23` (2 stocks, 1 ETF, 1 index, bars+factors) | 08:19:23 | 08:19:31 | 8.7 s | done 9 |

Operational observations:
* `--status` on `fullmarket_v1`/`v3`/`v4` correctly detected
  `derived_status=interrupted` (pid not alive); `--resume` skipped completed
  checkpoints (e.g. 5 reference tasks in 0.3 s; 631 already-done bar tasks).
* `fullmarket_v2` aborted in `libmini_racer` (V8 not thread-safe); fixed with a
  shared lock-guarded Sina decoder (commit `6e429ab`, verified on 16 concurrent
  symbols), after which bar syncing stayed stable.
* At concurrency 16 (v3) 16 simultaneous connections caused 48 ReadTimeouts via
  the local proxy/Sina; concurrency 6-8 with 0.3 s global interval was stable.
  Sporadic 10 s timeouts still produced 38 bar + 51 factor/dividend partials;
  `--failed-only` completed all of them in 45.9 s + 53.2 s.
* The bars and factors/dividends datasets were split into two concurrent
  background jobs (each 6 workers, 0.3 s global interval) to avoid running the
  full sequence serially; both finished in ~82.4 min wall while the full build
  (including reference, interruptions, retries, limit backfill and update smoke)
  spanned 06:33:29..08:19:31 UTC (~106 min).
* `data update` smoke refreshed a 5-day trailing bar overlap and factor/dividend
  snapshots for the subset in 8.7 s with no data-version change.

Final warehouse data version: **`dv_aa0f5ec7e4e8`**. `data validate` (run at
08:26:53 UTC): `passed_with_warnings`, **0 errors, 80 warnings**
(`val_20261224T082653Z_2b54ec`), 5,949 infos.

## 4. Data quality audit results

Generated with `quantlab data audit` and `quantlab data coverage --report`
(18-22 s each); reports under `artifacts/data_reports/`
(`data_audit_latest.md/.html/.json`, `data_coverage_latest.md/.html/.json`):

* **Reference**: 5,584 current stocks; 341 delisted (5,925 universe).
* **Bars**: `stock_bars` 12,037,296 rows / 5,842 files (2015-01-05..2026-12-23);
  `etf_bars` 18,491 / 7; `index_bars` 14,550 / 5. Rows by year are tabulated in
  `DATA_COVERAGE.md` (2015: 571,398 -> 2025: 1,313,494 stock bar rows).
* **Coverage**: 5,842 of 5,925 universe symbols have bars (all 5,584 current
  stocks + 258 of 341 delisted = 75.66% of delisted; 83 old delisted symbols
  have no history since 2015). Not-yet-listed days 4,464,068; already-delisted
  days 237,101; expected listed-window days 12,299,051; present 12,014,885;
  **completeness 97.6895%**; missing 284,166 (48 suspension-recorded, 284,118
  unclassified). ETF completeness 99.9784% (4 missing days); index completeness
  100% (for the 5 available indices).
* **Quality**: 0 duplicate rows in every dataset; 0 OHLC invariant violations
  excluding flagged placeholder rows; 0 non-positive prices excluding
  placeholders; 200 zero-OHL placeholder rows (NEEQ/BJ legacy + suspended
  carried-close STAR rows), 7 non-calendar bar dates, 44 zero-volume stock rows,
  6,810 extreme raw close-to-close moves >25% (0.057%; max +9,900% for NEEQ-era
  `920682` 2016-01-15), and 2 ETF raw-price discontinuities (`510500`
  2015-04-15 +248.55%, `512100` 2022-09-05 +176.27% — unresolved, see gaps).
* **Adjustments/dividends**: `adj_factors` 72,693 events / 5,924 files (99.98%
  of bar symbols; `689009` unavailable gap); `stock_dividends` 57,694 events /
  5,606 files (94.54% of bar symbols have ≥1 event; 319 have none); 12 symbols
  have small non-monotonic historical factors (warning).
* **Status datasets**: ST 893 intervals / 643 SZ symbols only; suspensions 14
  records (snapshot); limit_status 971 rows / 566 symbols over 14 dates
  (2026-12-04..2026-12-23; up 716 / down 255) including preserved anomaly
  `603360` 2026-12-22 up/-100.0.
* **Revisions / gaps**: 5 `etf_dividends` rows removed (zero placeholders) in
  `data_revisions`; 14 recorded gap rows (12 static + dynamic
  `adj_factor_unavailable@symbol=689009` and
  `source_fallback@symbol=932000`); 91 audit issues (66 validation warnings, 13
  gap rows at audit time, 8 provider-error summaries, 2 quality, 1 anomaly).
* **Storage & timing**: standardized 388,086,051 B, raw 376,525,505 B, objects
  388,090,620 B, meta.sqlite 57,511,936 B, duckdb 274,432 B (total data dir
  1.25 GB); 19,089 upstream calls recorded (431 errors, 962 empty; 68,633 s
  cumulative call latency across retries/parallel workers); 24 `data sync` runs
  succeeded 19 / partial 5, wall sum 10,237 s (includes repeated retries and
  interrupted runs; the clean bars+factors jobs took 82.4 min wall in parallel).

## 5. Query performance (summary — details in `PERFORMANCE.md`)

`scripts/benchmark_queries.py` on the final warehouse (child process per case):

| Case | Rows | Query s | Refresh s | Wall s | Peak RSS |
|---|---:|---:|---:|---:|---:|
| One stock 10y bars (600519) | 2,910 | 0.735 | 0.796 | 1.68 | 329.3 MB |
| One day full-market bars (2026-12-23) | 5,575 | 0.963 | 0.793 | 2.53 | 990.8 MB |
| Full market last 20 trading days | 111,543 | 0.995 | 0.751 | 2.41 | 763.7 MB |
| Full-market 20-day return | 5,564 | 0.671 | 0.833 | 2.28 | 321.8 MB |
| Full-market 20-day volatility | 5,547 | 0.699 | 0.752 | 2.14 | 363.9 MB |

Decision: **no year partitioning** — all cases <1 s query / <2.6 s wall at 12M
rows; per-symbol files keep incremental sync, revisions and version restore
simple. Re-evaluate if row counts grow by an order of magnitude.

## 6. Remaining data gaps / unresolved issues

* Historical ST for SH/BJ unavailable; SZ name-change proxy only.
* Suspension history is a loose live snapshot; missing bars inside listing
  windows are mostly unclassified (284,118 days).
* Limit pools only recent dates (14 dates with rows; earlier missing = unknown).
* CSI 2000 `932000` unavailable; 83 old delisted symbols have no bars since 2015.
* ETF share splits/consolidations (`510500` 2015-04-15, `512100` 2022-09-05) are
  not modeled; ETF multiplicative factors unavailable (cash-dividend events only).
* Stock cash dividends/bonus shares are stored in `stock_dividends` but not yet
  wired into the backtest engine.
* Raw-price anomalies preserved and flagged (zero-OHL placeholders, 7
  non-calendar dates, NEEQ-era extreme returns, 12 non-monotonic historical
  factors, limit-pool `-100%` row).
* No point-in-time index constituents, no intraday/tick data, no live trading.

## 7. Recommendations for next-phase multi-stock portfolio backtesting

1. **Pin the data version** (`dv_aa0f5ec7e4e8` or the latest recorded version)
   and keep `config_hash` / `input_hash` reproducibility; regenerate audit after
   any `data update`.
2. **Universe / survivorship**: combine `stock_list` with `delistings` (bars
   cover 258/341 delisted names) to reduce survivorship bias; treat the 83
   pre-2015 delisted names without bars as excluded and document it.
3. **Corporate actions**: before portfolio backtests, wire `stock_dividends`
   into the engine — cash dividend cash flows on ex-date and bonus/transfer
   share adjustments (position share count), using raw prices for execution/NAV
   and `adj_factors` only for signals. Keep the no-double-counting invariant.
4. **ETF handling**: resolve the two raw-price discontinuities (share
   split/consolidation) or derive multiplicative factors for ETFs before
   long-horizon ETF strategies; 510300 remains the clean validated baseline.
5. **Execution constraints**: extend the engine to consult `suspensions` /
   missing bars (already blocks trading), and where historically reliable
   `st_status` (SZ only) and `limit_status` (recent days only) — do **not**
   apply current ST/limit pools to 2015-2024 history (look-ahead / unknown).
   Use per-asset stamp duty (0.05% sell-side for stocks, 0 for ETFs) and keep
   commission min + adverse slippage + 100-share lots + non-negative cash.
6. **Portfolio layer & performance**: read cross-sections via DuckDB views
   (measured <1 s for a full-market day and 20-day panels); keep per-symbol
   partitioning, or load a date-materialized panel in memory (~12M rows). Use
   vectorized signal computation per symbol with strictly backward-looking
   windows; tests must truncate future bars and verify past signals/trades
   unchanged. Store portfolio artifacts per run with version/hash metadata.
7. **Operations**: use `data update` daily after close (UTC+8 15:05 cutoff);
   keep concurrency 6-8 and `--min-interval` 0.3-0.5 s; expect sporadic
   ReadTimeouts and finish with `--failed-only`; use `--resume` after any
   interruption; query job status with `data sync-all --status --job-id ...`.
8. **Known data caveats to carry into research**: zero-OHL placeholder rows
   (exclude from price checks/returns), NEEQ-era extreme returns for BJ codes,
   ST/suspension/limit coverage limits, and the audit/validation warnings (0
   errors, 80 warnings) that must be cited in research notes.

## 8. Reproducibility artifacts

* Validation report: `data/reports/validation_val_20261224T082653Z_2b54ec.json`
  (data version `dv_aa0f5ec7e4e8`).
* Audit: `artifacts/data_reports/data_audit_latest.{md,html,json}`
  (`data_audit_20261224T082734Z.*`).
* Coverage: `artifacts/data_reports/data_coverage_*.{md,html,json}`.
* Performance: `artifacts/performance/benchmark_latest.json`.
* Sync-all reports: `data/reports/sync_all_<job_id>.json` and per-phase
  `data/reports/sync_<run_id>.json`; job state/logs in `meta.sqlite` `jobs` and
  `artifacts/jobs/<job_id>.log`.
* Live AKShare probe: `docs/AKSHARE_PROBE.md` + `artifacts/probe/akshare_probe.json`.
