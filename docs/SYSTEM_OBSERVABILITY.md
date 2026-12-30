# System Observability (7.1.5)

Modules: `src/quantlab/operations/health.py`, `src/quantlab/operations/logs.py`. CLI:

```bash
uv run quantlab health [all|data|forward|paper|scheduler|account] [--deep-reconcile] [--exporter null|json] [--json]
uv run quantlab logs list [--limit N] [--level LEVEL] [--trace-id ID] [--component C] [--json]
uv run quantlab logs show [--trace-id ID] [--limit N] [--json]
uv run quantlab logs errors [--limit N] [--json]
uv run quantlab trace show [--trace-id ID] [--json]
```

## Unified run state

`build_run_state(store, paper_store, run_id=None)` returns:

`pipeline_run_id, trading_date, started_at, completed_at, duration, status, step_status,
data_version, code_version, retry_count, last_success, last_failure, next_retry, error_code,
error_summary, affected_accounts, blocked_reason`

plus `trace_id`, `steps`. `next_retry` is the next scheduled Shanghai trigger when waiting.

## Health states and metrics

Section states: `HEALTHY / DEGRADED / WAITING / BLOCKED / FAILED / UNKNOWN`; overall state
precedence is `FAILED > BLOCKED > DEGRADED > WAITING > HEALTHY > UNKNOWN`.

Sections:
* `data` — expected trading day, readiness status, latest stock/index dates, missing count,
  update delay days, per-dataset statuses, calendar validity.
* `forward` — observation counts by provenance, evaluations, pending lifecycle, latest signal
  date, average prediction persistence latency.
* `paper` — accounts, blocked/pending accounts, latest run/step failures, consecutive success
  days/failures, duplicate orders/trades/ledger/nav checks, unsettled items (open orders +
  unreleased cash settlements), long-suspended/stale holdings (≥10 days), reconciliation
  anomalies (blocked + latest equity mismatch; optional full reconcile with `--deep-reconcile`),
  task duration.
* `scheduler` — gate action, lock, heartbeat, plist installed, timezone conversion,
  deployment info.
* `account` — per-account normalized status/NAV.

Metrics keys: `latest_trading_day, latest_stock_date, latest_index_date, missing_count,
consecutive_success_days, consecutive_failures, update_delay_days, prediction_latency_s,
reconciliation_anomalies, duplicate_orders, duplicate_trades, unsettled_items,
long_suspended_holdings, db_size_bytes, disk_free_bytes, latest_backup, task_duration_s,
peak_memory_mb`.

A `MetricsExporter` protocol is reserved (`NullMetricsExporter`, `JsonMetricsExporter`); no
Prometheus/Grafana/Elasticsearch dependency exists.

## Structured JSON logs and trace_id

Log lines are written to `<artifacts>/logs/operations.jsonl`:
`{"ts","level","component","event","trace_id","stage",...}`. Each daily run sets
`trace_id = "tr_<run_id>"` spanning stages:

`daily_run → data_update → account → order → trade → settlement → prediction/signal →
report → audit`

(`STEP_STAGE` maps pipeline steps 1..17; incremental update emits `dataset_updated`/
`update_failed` data_update logs). `trace show` returns chronological entries, stage summary
and expected stage order. Logging has no external service and never includes secrets.

Tests: `tests/unit/test_phase7_1_observability.py` (3 tests) cover run-state fields, health
states/metrics, blocked propagation, trace span, logs filters/errors, exporter interface and
CLI.

## Independent review fixes

* `build_run_state` promotes `COMPLETED_WITH_ERRORS` steps, reports `blocked_accounts`
  and a `blocked_reason` for reconciliation-blocked accounts; paper/overall health become
  `BLOCKED`.
* Health `latest_backup` includes manifest format and `verify_backup` result
  (`verification_ok`, `legacy_format`); legacy pre-7.1 backups are reported as
  unverified rather than healthy.
* `daily_doctor` checks a verified valid 7.1 backup separately from the legacy pre-backup
  note, and `scheduler doctor` uses `assess_readiness` for the latest closed day (not a
  MAX-date comparison) plus a timezone-reliability check.
* `stale_days` is computed from `price_as_of` trading-day distance so a step-10 crash/resume
  does not double-increment; T+1 unsettled cash no longer includes embedded impact cost.
