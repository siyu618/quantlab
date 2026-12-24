# Independent audit of Phase 1 (and Phase 1.5 fixes)

Audit performed on 2026-12-24 against the Phase 1 code base (base commit
`c40364c`) using the offline test suite (initially **68 passed, 1 skipped**,
ruff clean) plus live AKShare 1.20.94 data in the main warehouse
(`/Users/zhiyutian/quantlab/data`). Every defect below was fixed with a
regression test; synthetic test data is labelled `synthetic_test:*` and is never
presented as market data.

## 1. Defects found and fixed

### 1.1 Historical revisions were silently overwritten (no audit trail)

**Finding.** Keyed-merge partitions (`*_bars`, `suspensions`) used
`unique(primary_key, keep="last")`, and snapshot partitions (`stock_list`,
`delistings`, `adj_factors`, `etf_dividends`, `stock_dividends`, `st_status`,
`limit_status`) replaced files wholesale. If an upstream row for an existing
primary key changed on re-fetch (corrected close, revised listing date, etc.)
the old value disappeared without any record. Snapshot deletions were also
invisible.

**Fix.**
* `storage/store.py::detect_revisions` compares existing vs incoming rows on the
  primary key before applying the write policy and records every changed row in
  the new SQLite table `data_revisions` (dataset, partition, primary key,
  `change_type` = `value_changed` / `removed`, changed fields, old/new values,
  old/new file sha256, policy, run id, timestamp).
* Documented policies: `keyed_merge_newest_wins` (bars/suspensions) and
  `snapshot_replace_newest_wins` (snapshots). Newest wins, but never silently.
* Stats (`rows_changed`, `rows_removed`, `revisions_recorded`) appear in sync
  summaries, `data audit`, and Markdown/HTML reports.
* Tests: `tests/unit/test_revisions_restore.py`
  (`test_keyed_merge_revision_detected_and_recorded`,
  `test_snapshot_revision_records_change_and_removal`).

### 1.2 No way to restore / roll back to a historical data version

**Finding.** `data_versions` and `data/versions/<id>.json` recorded manifest
hashes, but partition bytes from older versions were overwritten in place, so a
historical version could be identified but not materialised.

**Fix.**
* Every standardized Parquet write is also archived content-addressed at
  `data/objects/<sha[:2]>/<sha>.parquet` (deduplicated; raw payloads stay under
  `data/raw/`).
* `DataStore.restore_version(version_id)` pre-validates every archived object
  (existence + sha256) before mutating anything, atomically restores exact
  bytes, removes partitions that did not exist in the target manifest, updates
  `dataset_files`, refreshes DuckDB views, and verifies that the recomputed
  data version equals the requested id. The restore is recorded in `runs`.
* CLI: `quantlab data versions` (list, current marker) and
  `quantlab data restore --version dv_...` (rollback and roll-forward).
* Tests: `test_version_restore_rolls_back_and_forward` (rollback removes the
  extra partition / reverts modified bytes, roll-forward restores v2, missing
  object fails safely without mutation) and CLI coverage in
  `tests/integration/test_cli.py`.

### 1.3 Failure gaps clobbered across partitions

**Finding (live).** The `gaps` table has primary key `(dataset, code)`. Dynamic
gaps were dataset-wide, so:
* when `index_bars` synced five OK indices plus failing `932000`, the successful
  tasks called `delete_gaps("index_bars", (... "all_sources_failed" ...))` and
  erased the failing partition's gap;
* two failing symbols shared one `all_sources_failed` row, so only the last
  message survived.

**Fix.** Transient failure/fallback codes (`all_sources_failed`,
`fetch_incomplete`, `incomplete_fetch`, `source_fallback`, `task_exception`) are
stored scoped as `<code>@<partition_key>` and cleared only for the partition
that later succeeds. Test:
`test_partition_scoped_failure_gaps_survive_other_success_and_clear_on_retry`.

### 1.4 ETF cumulative-dividend placeholder rows became zero/negative events

**Finding (live).** `fund_etf_dividend_sina` returns 0.0 cumulative-dividend
placeholder rows for some ETFs (510500 on 2015-04-15, 2022-08-26, 2022-08-29;
512100 on 2022-08-04, 2022-09-05). Consecutive differencing stored
`dividend_per_share = 0.0` rows, which `data validate` rejected
(`dividend_positive`) and which are not dividend events.

**Fix.** Derivation now keeps only positive increments (`dividend_per_share > 0`);
raw payloads are still retained; re-sync of 510500/512100 recorded the removed
rows in `data_revisions` (snapshot policy). Tests:
`test_etf_dividends_filters_zero_cumulative_placeholder_rows`.

### 1.5 Real-data anomalies caused validation errors / non-finite stats

**Finding (live).**
* Beijing/NEEQ legacy history for `920000` contains two all-zero OHLC rows
  (2019-05-23, 2019-07-12) with positive volume — Sina source glitch.
* Delisted `300104` has a bar on 2021-06-27, a Sunday not in the trading
  calendar.
* The audit's extreme-return statistic computed `close / prev_close` including
  zero-price rows, producing `max_abs_return = inf`.

**Fix / policy (no fabrication, no silent drop).**
* All-zero OHLC rows are preserved raw and flagged as a `zero_price_rows`
  warning (not a price error); any other non-positive price remains an error.
* Bars on dates absent from `trade_calendar` are flagged as
  `non_calendar_dates` warnings.
* Audit return statistics exclude non-positive prices (finite max); zero-price
  rows and pre-listing bar rows (e.g. BJ codes with NEEQ history before the BSE
  listing date) are reported separately.
* Tests: `test_all_zero_ohlc_rows_are_flagged_warning_not_error`, plus audit
  reporting covered by CLI tests.

### 1.6 False `partial` status for valid empty ranges

**Finding (live, staged 100-stock run).** 5 of 300 tasks were `partial` only
because Sina and Tencent returned empty for a range without bars (e.g.
2015-01-01..2015-01-04 before the first trading day, or old delisted symbols
with no history since 2015) and the Eastmoney fallback errored with an SSL
error. Valid empty answers were being treated as failures and also caused slow
fallback retries.

**Fix.** `_first_successful_bars` now treats an explicit empty answer from a
working source as a valid complete empty result and stops (recording a
`source_fallback` gap when an earlier source errored). Real failures (all
sources error) remain incomplete with `all_sources_failed`. Tests:
`test_bars_empty_from_primary_is_valid_empty_without_eastmoney_fallback`,
`test_bars_empty_after_failed_primary_records_fallback_gap`.
After the fix, the 5 failed tasks were completed by `--failed-only` in 9.6 s.
A follow-up improvement stops trying further fallbacks once two independent
sources explicitly report "no history" for a symbol/range (records a
`symbol_not_available` gap), avoiding slow Eastmoney retries for very old
delisted codes absent from Sina/Tencent. The same check uncovered two real
non-monotonic historical `hfq_factor` observations (`000568` 2002-11-11,
`000789` 1999-12-29; decreases <0.5%). These are preserved as-is and now flagged
as `factor_monotonic` warnings (with the event rows in details) instead of
validation errors.

### 1.7 py_mini_racer (V8) is not thread-safe

**Finding (live).** Concurrent sync workers calling AKShare's
`stock_zh_a_hist_sina` construct `py_mini_racer.MiniRacer` per call; at
concurrency 16 the background process aborted with a fatal
`address_pool_manager.cc: Check failed: !pool->IsInitialized()`. At the same
time 16 simultaneous connections through the local proxy caused Sina
handshake/read timeouts.

**Fix.** The provider decodes Sina's kline payload with one shared, lock-guarded
`MiniRacer` instance while HTTP requests (history + share table) run
concurrently; the decoded records are parsed into the same raw columns/units as
AKShare (`date/open/high/low/close/volume/amount/outstanding_share/turnover`).
ETF Sina calls run under the same lock. Concurrency was kept conservative
(6-8 workers, global min interval 0.3 s) after a 16-connection throughput test
produced ReadTimeouts. Verified live on SH/SZ/STAR/ChiNext/BJ and delisted
symbols (e.g. 600519 2,910 rows, 000005 2,131 rows, 920000 1,464 rows) with the
same values as the AKShare path.

## 2. Existing invariants verified

* **Incremental sync / checkpoints / resume**: head/tail range planning and
  `--resume` skip/retry behaviour unchanged; re-run produces identical file
  sha256 and data version; partial snapshots never overwrite good data.
* **Idempotency / dedup**: re-saving identical partitions yields the same sha256
  and no duplicate keys; primary-key uniqueness enforced on merge and snapshots.
* **Adjustment factors**: stock `hfq_factor` event table is multiplicative and
  applied only to signal computation; spot check 600519 2024-06-19 raw close
  1501.0 × factor 8.239032264371 = 12,366.79 matches Sina hfq close; monotonicity
  and positivity validated.
* **Dividends (no double counting)**: raw prices for execution/NAV; cash
  dividends credited on ex-date to shares held at previous close; ETF total-return
  factor built from the same events only for MA signals; live 510300 2024-01-18
  reconciliation already recorded in `VALIDATION_RESULTS.md` (NAV change =
  raw price drop + dividend cash).
* **Timing**: close-of-`t` signal fills at `t+1` open; last-day signal unfilled;
  missing bars block trading and carry the last close. Tests unchanged and
  passing.
* **Reproducibility**: `config_hash`, `input_hash`, `data_version` recorded and
  enforced; report regeneration byte-identical.
* **Known gaps & anomaly**: the original 11 static gaps remain recorded (one
  new static gap was added for unavailable CSI 2000 `932000`, total 12); the
  live limit pools 2026-12-17..2026-12-23 contain 324 rows exactly as in Phase 1,
  including `603360` on 2026-12-22 with `limit_type=up`, `pct_chg_pct=-100.0`,
  preserved and flagged by validation (`limit_sign`).

## 3. Scalability and operational fixes

* Validation no longer loads full bar datasets into memory: bar datasets are
  validated file-by-file with bounded per-symbol warnings and aggregate counts.
* Sync supports `--concurrency N` with a thread-safe global minimum-interval
  `RateLimiter`; provider calls run concurrently while storage writes are
  serialized; SQLite uses WAL + 30 s busy timeout for concurrent status queries.
* `quantlab data sync-all` / `data update`: staged universe sync, `--resume`,
  `--failed-only`, `--background` detached process with log file/PID/job row in
  SQLite, `--status` progress/ETA/heartbeat, interruption detection.
* `quantlab data coverage` / `data audit`: streaming Markdown + HTML + JSON
  reports computed from the real warehouse with gaps, revisions, completeness
  classification, anomalies and timing.
* New dataset `stock_dividends` (Sina per-symbol detail with Eastmoney
  fallback, per-10-share → per-share conversion) and Tencent index fallback.

## 4. Test results after fixes

```text
uv run ruff check .                         → All checks passed!
uv run pytest -o addopts="" -q              → 91 passed, 1 skipped (offline)
```

The skipped test is the opt-in live AKShare test (`QUANTLAB_RUN_LIVE=1`).
