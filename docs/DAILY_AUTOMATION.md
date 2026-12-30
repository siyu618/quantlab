# Daily Automation & Scheduler Acceptance (7.1.1 / 7.1.4)

Modules: `src/quantlab/operations/automation.py`, `scheduler_sim.py`, `simdata.py`,
`src/quantlab/paper/scheduler.py`; CLI:

```bash
uv run quantlab daily run --date auto [--dry-run] [--no-update] [--json]
uv run quantlab daily resume [--run-id ID] [--json]
uv run quantlab daily doctor [--json]
uv run quantlab daily status|history|audit|report|digest
uv run quantlab scheduler status|doctor|gate|simulate|install --dry-run|uninstall --dry-run|log|example
```

## One-command chain

`daily run --date auto --mode forward`:

1. `scheduler_should_run` gate: trading day, after 15:05 CST, lock free, safe skip if the
   same-day run is already COMPLETED/COMPLETED_WITH_WARNINGS/NO_TRADING_DAY.
2. Resolve missed trading days/unfinished runs; resume earliest unfinished run and run missed
   days (`auto_catch_up` for `--date auto`, `--catch-up --catch-up-from` explicit).
3. Pipeline steps: market-time check (WAITING_FOR_MARKET_CLOSE before 15:05 CST for today) →
   trading-day check → data availability/readiness (`NEEDS_UPDATE` when auto-update enabled) →
   incremental update stock → index → reference/corporate actions → quality audit → corporate
   actions → apply prior frozen orders → simulate executions → update positions → settle →
   mark to market → reconcile → evaluate matured forward signals + Track A → compute new
   signals (on protocol frequency dates) → freeze next-day predictions manifest → risk →
   daily report → archive.
4. Post-run: dashboard HTML and run audit summary written to `paper/runs/automation_<date>.json`.

`--no-update` disables automatic incremental update and turns missing data into an explicit
`WAITING_FOR_DATA`. `--dry-run` returns plan (market time check, readiness, missing days,
unfinished runs, due accounts) without mutation.

## Failure, resume and idempotency

* Each step persists `status, inputs, outputs, elapsed_s, retry_count, error_code, reason,
  gate_ok`; completed steps are skipped on every retry.
* A failed step closes the gate for later steps; retry re-executes only FAILED/SKIPPED steps
  and keeps the same `run_id`.
* WAITING_FOR_DATA runs keep all progress (e.g. stock bars updated) and resume through fills/
  settlement/attribution once index/reference data recovers.
* `MISSED_SIGNAL` is recorded when a due signal date has no frozen prediction; settlement
  resumes only for already-frozen predictions; genuine forward returns are never backfilled
  with after-the-fact predictions.
* Single-instance flock lock returns `DUPLICATE_SKIPPED`; SQLite busy timeout handles
  transient write-lock contention; run records are never deleted.

## Scheduler environment acceptance

* `shanghai_times_to_local` explicitly converts the Shanghai schedule
  (16:30/17:00/17:30/18:00/19:00/20:00) to the host timezone for launchd
  `StartCalendarInterval`, with DST variability warning.
* `resolve_deployment_root` prefers config/env or the git common worktree (stable checkout),
  never the temporary Orca workspace; records workspace/deployment commits and a rollback
  command.
* `launchd_plist` uses an absolute venv python (`-m quantlab`) or `uv run --directory
  <deployment_root>`, minimal explicit `EnvironmentVariables` (PATH, HOME, TZ=Asia/Shanghai,
  data/artifacts dirs, LANG, QUANTLAB_NONINTERACTIVE=1), WorkingDirectory and log paths.
* `scheduler doctor` checks timezone conversion, stable deployment path, rollback version,
  clean-environment python import, cwd/writable dirs, lock, heartbeat, data fresh, DB readable,
  disk, non-interactive env, sleep-recovery policy (multiple triggers + idempotent resume),
  and a reserved network probe note (no external call).
* `scheduler install --dry-run` / `uninstall --dry-run` never modify the system; actual
  installation still requires `--apply` and explicit owner authorization.

## 13-step isolated simulation

`uv run quantlab scheduler simulate --json` runs in a temporary directory with synthetic TEST
DATA only (never production, no timer installed). All 13 steps pass:

1. isolated_environment_created
2. data_one_day_behind_detected
3. trigger_1_gate_passes
4. stock_bars_update_succeeds
5. index_transient_failure_progress_saved (`WAITING_FOR_DATA`, same run id)
6. no_orders_or_trades_on_partial_data
7. trigger_2_index_recovers_same_run_resumes
8. fills_executed_at_open
9. settlement_and_reconciliation_pass
10. new_prediction_frozen_for_next_day
11. daily_report_and_dashboard_generated
12. audit_summary_and_state_archive_recorded
13. repeat_trigger_safe_skip_no_duplicates

Tests: `tests/unit/test_phase7_1_scheduler.py` (5), `tests/unit/test_phase7_1_automation.py`
(7).

## Independent review fixes

* Real updater return-value failures (`status=partial/failed`) trigger bounded
  retry/backoff; retries use `failed_only=True` per-symbol checkpoint recovery; config errors
  are non-retryable (`docs/DATA_READINESS.md`).
* Catch-up is capped (`max_catch_up_days=10` default) so a missing run history never loops
  the whole protocol effective range.
* Crash after a run is marked COMPLETED but before post-run artifacts: `recover_post_run`
  regenerates dashboard/audit/summary idempotently; `daily run --date auto` invokes it when
  the gate is `SKIP_ALREADY_COMPLETED` and the automation summary is missing.
* Reconciliation-blocked accounts now promote the run status to `COMPLETED_WITH_ERRORS`
  (not `COMPLETED`), so the scheduler does not safe-skip a run that needs attention.
* Calendar expiry returns `SKIP_CALENDAR_EXPIRED` instead of a silent non-trading-day skip.
* `shanghai_times_to_local` resolves a DST-aware host timezone (explicit, `TZ`,
  `/etc/localtime` ZoneInfo) and reports `host_timezone_source`, `dst_checked`,
  `timezone_reliable`; `scheduler doctor` adds an ERROR-severity reliability check.

## Round-2 review fixes

* P1-5: pipeline trades only on readiness `READY` (stock_bars/index_bars/trade_calendar);
  no coverage-ratio tolerance, PARTIAL waits and retries update, partial progress saved.
* Updater attempts are keyed per `(trading_date, dataset)`: a new day's first attempt is
  never `failed_only=True` (multi-day catch-up fix); retries of the same day use
  `failed_only=True`. Returned `retryable=false`/unknown statuses are non-retryable;
  partial/failed task summaries are retryable.
* Orphan prediction confirmation files are safely recovered by audit/signal skip path
  (original confirmation time and stricter classification preserved); CLI post-run recovery
  failures fall back to the skip message with `post_run_recovery_error`.
