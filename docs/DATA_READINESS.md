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
