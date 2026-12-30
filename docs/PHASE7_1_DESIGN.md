# Phase 7.1 Design — Reliable Daily Operations, Execution Parity & Observability

Status: implementation complete on branch `phase7-1-reliable-daily-operations` (base `9144163`).
All new runtime code lives under `src/quantlab/operations/` plus targeted extensions to
`quantlab.paper.{pipeline,signals,track_a,protocol,scheduler,dashboard,oms}` and the Typer CLI.
No existing production artifact was modified during development; production was read only for
the sanitized runtime export preview (`docs/runtime/`).

## Goals

1. One command (`quantlab daily run --date auto`) truthfully runs the daily chain from data
   update through report/dashboard/audit, with resumable checkpoints and idempotency.
2. Dataset readiness is per-trading-day, per-dataset — never `MAX(stock_bars.date)`.
3. Execution parity is observable at ten levels (L1..L10) against an independent reference
   implementation and across legal protocol differences.
4. Prediction publication is unified with crash-honest persistence confirmation; `frozen_at`
   alone is never accepted as true prospective proof.
5. Track A daily factor observation is fully separated from Track B continuous paper trading.
6. Scheduler is accepted end-to-end in an isolated 13-step simulation; nothing is installed.
7. Operations are observable: unified run state, health states, structured JSON logs + traces.
8. Sanitized runtime export is safe to commit; backups are verified and restore-tested in isolation.
9. Phase 8 read-only domain schemas are published for a future web API.

## Architecture

```
src/quantlab/operations/
  readiness.py       per-day/dataset readiness, calendar validation, incremental update w/ retry + audit
  automation.py      daily chain wrapper, default incremental updater, lock/heartbeat, daily_doctor
  reference.py       independent reference fee/lot/sizing/fill/accounting/CA/delisting implementation
  parity.py          L1..L10 comparison, divergence records, root causes, experiment A/B/C, report
  publisher.py       unified prediction publication/confirmation, proof grades, audit/verify/lineage
  logs.py            structured JSON logs + trace_id context + trace timeline
  health.py          unified run state, health sections/metrics, reserved metrics exporter interface
  runtime_export.py  allowlist sanitizer, preview PNG, banned-content verification, diff
  backup.py          SQLite online backup snapshots, manifest hashes, corruption detection, restore drill
  webapi.py          read-only Phase 8 domain schemas + paginated/filtered/sorted query layer
  simdata.py         synthetic TEST DATA builder for isolated simulations
  scheduler_sim.py   13-step scheduler acceptance scenario (temporary dir only)
```

Key invariants:

* **No look-ahead**: parity and publisher timing checks enforce `source_data_available_at <=
  computed_at <= payload_created_at <= persistence_started_at <= persistence_confirmed_at`.
* **Crash honesty**: failed/unconfirmed predictions stay UNVERIFIED/INVALID and are never
  retroactively confirmed; pipeline steps already COMPLETED are skipped on resume.
* **Idempotency**: every write path (steps, orders, fills, ledger, confirmations, backups)
  has an idempotency key or write-once guard; duplicate triggers safe-skip.
* **Layer honesty**: `FORWARD_PAPER`, `HISTORICAL_REPLAY`, `SYNTHETIC_TEST` and
  `FORWARD_OBSERVATION` are labelled explicitly in dashboards, API responses and exports.
* **Isolation**: all tests/simulations use temp dirs (`QUANTLAB_DATA_DIR`/
  `QUANTLAB_ARTIFACTS_DIR` or `Settings`); production runtime assets are never written.

## Daily chain (A)

`market time check` → `trading-day check` → `missing trading days/unfinished runs` → step 3
incremental update (`stock_bars` → `index_bars` → `reference`/`corporate_actions` as needed)
→ dataset readiness/integrity → paper fills → valuation → settlement → reconciliation →
evaluate matured forward signals → generate new legal signals → next-rebalance orders → risk →
daily report → dashboard → run audit summary.

`PipelineConfig.auto_update` is wired through `operations.automation.build_pipeline`: in
forward mode without `--no-update` the real incremental updater is used only when readiness is
not READY. `--date auto` additionally auto-catches up missed trading days and resumes an
earliest unfinished run; same-day completed runs are safe-skipped by `scheduler_should_run`.

## Data readiness (B)

`assess_readiness(store, day)` returns `quantlab.dataset_readiness.v1` with a record per
dataset: `expected_trading_date, dataset_name, latest_date, expected_symbols, received_symbols,
missing_symbols, suspended_symbols, newly_listed_symbols, delisted_symbols, invalid_rows,
duplicate_rows, coverage_ratio, provider, ingested_at, data_version, readiness_status` where
status ∈ {READY, PARTIAL, STALE, WAITING_FOR_PROVIDER, DEGRADED, BLOCKED}. Required indices
are `000300, 000905, 000852, 932000`. Publication cutoff is 21:00 CST (documented assumption;
exchange close 15:00 CST is not publication time). `run_incremental_update` adds bounded
retries, exponential backoff, optional rate limit, per-dataset partial success persistence and
a JSON update audit with data-version before/after and retryable classification.

## Execution parity (D)

See `docs/EXECUTION_PARITY.md`. Production OMS fix found by the parity framework: buy order
cash reservations were released into available cash before sequential execution and order
execution is now deterministic by `(side SELL first, symbol, order_id)`. Before the fix a
cash-tight 50/50 target produced partial fills 58,800/32,800 vs reference 59,000/32,700
(fee diff 0.05 CNY, NAV diff 2e-6); after the fix L1..L10 are identical.

## Unified prediction publisher (E)

See `docs/PREDICTION_PUBLISHER.md`. Grades: `LEGACY_V1`, `LEGACY_V2`,
`PERSISTENCE_CONFIRMED_V3`, `UNVERIFIED`, `INVALID`. The existing 9 `TRUE_PROSPECTIVE`
v2 observations remain `LEGACY_V2` (no retroactive upgrade). New paper signals in
`FORWARD_PAPER` mode are confirmed via the publisher (payload file + DB re-read verification +
real-clock confirmation + write-once confirmation record + publisher SQLite table).

## Track A / Track B (F)

New signals freeze the full eligible cross-section under
`<paper_root>/track_a/cross_sections/<signal_date>_<strategy>_<sha12>.json`, referenced by
payload fields `full_cross_section_file/sha256/n`, `eligible_symbols_count`,
`rank_ic_scope=FULL_ELIGIBLE_UNIVERSE`. Track A computes 1/5/10/20d forward returns, full
eligible-universe Rank IC, IC decay, 5-quantile returns, and signal stability
(rank IC + top-quintile overlap/turnover vs prior signal). Legacy predictions without a cross-
section are labelled `SELECTED_ONLY_TARGET_SYMBOLS` and never claim full-market IC. Protocol
frequencies: `daily`, `weekly`, `biweekly`, `monthly`, `every_n_trading_days`,
`custom_calendar`; Track A runs daily observation without forcing Track B rebalance.

## Scheduler (G)

See `docs/DAILY_AUTOMATION.md`. Explicit Asia/Shanghai → host timezone conversion for launchd
`StartCalendarInterval`; stable deployment root resolution (never the temporary Orca worktree);
rollback commit recorded; clean-environment probe; 13-step isolated simulation.

## Observability (H)

`RUN_STATE_FIELDS` (17 fields), `health` sections/metrics, structured logs
`artifacts/logs/operations.jsonl` with `trace_id` across stages, `logs list|show|errors`,
`trace show`, reserved `MetricsExporter` protocol (no Prometheus/Grafana/ES).

## Runtime export (I), Backup (J), Dashboard/Web API (K)

See `docs/RUNTIME_EXPORT.md`, `docs/BACKUP_RECOVERY.md`, `docs/WEB_API_READINESS.md`.
Dashboard overview first screen answers 7 questions; operations panels cover pipeline,
freshness, forward timeline, broker execution (local simulation), reconciliation, scheduler,
backup, parity, risk alerts. Browser acceptance performed with headless Chrome on a sanitized
view (`docs/runtime/screenshots/dashboard_overview_1440.png`).
