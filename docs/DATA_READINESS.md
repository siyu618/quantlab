# Data Readiness & Incremental Update (7.1.1 / 7.1.B)

Module: `src/quantlab/operations/readiness.py`; CLI:

```bash
uv run quantlab data readiness --date auto --json --write
uv run quantlab data calendar-check --year 2026 --json
```

## Per-trading-day, per-dataset readiness

`assess_readiness(store, trading_date)` returns `quantlab.dataset_readiness.v1`:

* Datasets: `stock_bars`, `index_bars`, `corporate_actions`, `trade_calendar`.
* Fields per dataset: `expected_trading_date, dataset_name, latest_date, expected_symbols,
  received_symbols, missing_symbols, suspended_symbols, newly_listed_symbols,
  delisted_symbols, invalid_rows, duplicate_rows, coverage_ratio, provider, ingested_at,
  data_version, readiness_status, reason, extra`.
* Statuses:
  * `READY` — all expected non-suspended symbols / required indices present, no invalid or duplicate rows;
  * `PARTIAL` — some expected symbols/indices received;
  * `WAITING_FOR_PROVIDER` — no rows yet and before the 21:00 CST operational publication cutoff;
  * `STALE` — expected date passed the 21:00 CST cutoff with no rows;
  * `DEGRADED` — rows present but invalid or duplicate rows;
  * `BLOCKED` — target is not a trading day in the calendar or calendar is empty.
* `stock_bars` expectation is derived from `stock_list` list dates and `delistings` delist
  dates, adjusted for `suspensions`; `newly_listed` is listing age ≤ 60 calendar days.
* `index_bars` defaults to required indices `000300, 000905, 000852, 932000`.
* Overall status combines dataset statuses (BLOCKED > WAITING/STALE > DEGRADED > PARTIAL > READY).

A single `MAX(stock_bars.date)` is never used as readiness: a current max date can still have
missing indices or missing symbols (`test_readiness_per_dataset_not_max_date`).

## Calendar validation

`validate_calendar(store, reference_year=2026)` checks: duplicates, weekend dates, large gaps
(> 12 calendar days), holiday closures, last trading day of reference year, first trading day
of next year, year-rollover ordering and continuous cross-year coverage. Validated
observations use the warehouse `trade_calendar` as stored; public sources are documented as
SSE/SZSE annual market-closure arrangements and the State Council holiday schedule. No dates
are fetched or invented by this function. The function validates whatever year is present:
for the production calendar the 2026 last trading day is 2026-12-31 and 2027 first trading
day is 2027-01-04 (validated live via `data calendar-check`, which the coordinator can run
read-only on production).

## Incremental update with retries, backoff, partial success and audit

`run_incremental_update(store, target_date, updater, datasets=("stock_bars","index_bars"),
max_attempts=3, base_delay_s=1.0, max_delay_s=30.0, min_interval_s=0.0, sleep_fn=...)`:

* incremental dataset fetches only (no full-history re-fetch);
* bounded retries with exponential backoff; non-retryable errors (`ValueError`,
  `NonRetryableUpdateError`) stop immediately;
* per-dataset partial success is preserved by the updater's idempotent warehouse writes;
  remaining failed datasets are retried on the next invocation;
* each run writes `artifacts/paper/updates/update_audit_<date>_<stamp>.json` containing per-
  attempt status/elapsed/error/retryable, `data_version_before/after`, `partial_success`;
* provider publish time/latency is recorded when the updater returns it (`default_updater`
  returns provider_publish_time and latency_s from the sync summary);
* data-version protection: writes are content-addressed by the existing DataStore; prior
  versions are retained and never overwritten in place.

## Pipeline integration

Step 2 (`Data Availability`) assesses readiness and either completes, returns
`WAITING_FOR_DATA`, or returns `NEEDS_UPDATE` when forward auto-update is enabled. Step 3
(`Incremental Update`) updates only datasets whose status is not READY (stock bars → index
bars → reference/corporate actions as needed), refreshes caches/data version, and re-checks
readiness. A partial update returns `WAITING_FOR_DATA` gate closed with progress saved in the
same run; the next trigger resumes the same run.

Tests: `tests/unit/test_phase7_1_readiness.py` (7 tests), automation recovery tests in
`test_phase7_1_automation.py`.

## P0-1 fix: expected-symbol evidence and updater completeness (independent review)

The production 2026-12-29 readiness was `PARTIAL` because three symbols
(`000679`, `000826`, `688076`) had recent bars but no bar on 2026-12-29 and were not in
the incomplete `suspensions` snapshot. Missing-data detection is not weakened and no
suspension status is fabricated:

* Suspension evidence now comes from both `suspensions` and `trading_status_history`
  (`event_type='suspension'` covering the day) — only actual recorded evidence is used.
* Absent symbols with a bar in the prior 14 calendar days are reported as
  `missing_symbols` **and** in `extra.non_trading_candidate_symbols` (trading status unknown).
  If their count ratio is ≤ 0.5 % of tradeable expected symbols and there are no unexplained
  absences, stock_bars is `READY` with an explicit reason; above that threshold (or with
  unexplained/new-listing/stale absences) it stays `PARTIAL` with
  `extra.blocking_missing_symbols`. A partial provider outage or full missing day still
  blocks (`PARTIAL`/`WAITING_FOR_PROVIDER`/`STALE`).
* The auto updater now fetches `reference` (trade_calendar/stock_list/delistings) and
  `status_snapshot` (st_status/suspensions) alongside stock/index when updating, and step 3
  refreshes `corporate_actions` even when core datasets are already READY (warning if the
  corporate-action refresh fails, rather than deadlocking trading).
* Updater result semantics: returned `partial`/`failed` status (or `failed_tasks>0`) is a
  failure, not ok; `run_incremental_update` retries with bounded exponential backoff and
  honours `retryable=false`; `make_default_updater` retries with `failed_only=True` for
  per-symbol checkpoint recovery and raises `NonRetryableUpdateError` for configuration
  errors.

Regression tests: `test_production_shaped_isolated_missing_symbols_auto_recover` (700-symbol
isolated fixture: 3 recently-traded absent symbols → READY with missing reported; 147 absent
→ PARTIAL), `test_update_result_partial_and_nonretryable_semantics_and_default_updater`,
`test_corporate_actions_refreshed_when_core_ready`.

## P1-5 round-2 fix: no coverage-threshold bypass

`PipelineConfig.min_stock_coverage` was removed. `_core_ready` requires `stock_bars`,
`index_bars` and `trade_calendar` all `READY`, matching the readiness status exactly; no
unexplained `PARTIAL` (including 0.99 or 0.979 coverage) can bypass the gate or skip stock
refetch. The only allowance is the evidence-based isolated non-trading candidate rule inside
`assess_stock_bars` (≤0.5 % ratio, prior bar within 14 days, no suspension evidence — still
reported in `missing_symbols` and counted in `extra`). Step 4 emits explicit warnings for
isolated absent candidates and corporate_actions PARTIAL; unresolved PARTIAL returns
`WAITING_FOR_DATA` without trading, saving partial update progress for the next retry.
Readiness extra lists are capped at 200 entries with full counts (`*_count`); on
WAITING/STALE days with no rows, extra symbol lists are empty and counts are reported to
avoid duplicating the whole expected universe in step outputs.
