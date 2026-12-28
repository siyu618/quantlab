# Research Workflow (Lightweight DAG)

Code: `src/quantlab/agent/workflow.py`, `runner.py`. No heavy scheduler.

## Standard steps
`data_audit → universe → factor_analysis → bias_audit → portfolio_construction →
backtest → risk_analysis → attribution → robustness → statistical_validation →
quality_gate → independent_review → report → memory`

Each step records: name, inputs/outputs, state, dependencies, duration, attempts, error,
data version, artifacts, `recoverable` flag, `gate`; persisted in SQLite
(`workflow_steps`) and JSON checkpoint files under
`artifacts/research/phase4/checkpoints/<research_id>/v<version>/<step>.json`.

## Features
- **Dry-run**: `quantlab research run --study-id X --dry-run --json` / `research plan --id X`
  lists steps, dependencies, cache keys without executing.
- **Resume**: checkpoints keyed by sha256(step, plan_hash, data_version, implementation
  code fingerprint, step inputs); completed steps are cached and skipped; failed steps
  retryable (`research resume --id X` through CLI; for background resumable processes see
  `--background` + `research status`).
- **Retry**: per-step `retries`; attempts/timeouts recorded; optional `default_retries`.
- **Timeout**: per-step `timeout_seconds` (reported as timeout failure).
- **Cancel**: creating `CANCEL` in the run directory (`artifacts/research/phase4/runs/<run_id>/CANCEL`)
  stops before next step; run status `CANCELLED`.
- **Parallel independent steps**: `--max-workers N` executes ready independent steps
  concurrently; dependencies enforce order.
- **Cache reuse / invalidation**: code edit, plan/config edit, or data-version change
  changes the cache key and invalidates affected checkpoints (documentation edits do not
  affect the implementation fingerprint).
- **Failure recovery**: non-recoverable step or blocking quality-gate FAIL stops the
  workflow; remaining steps marked blocked; study status `BLOCKED`; resume allowed.
- **Budget guard**: `max_experiments` from spec; exceeded attempts block statistical
  validation step.

## Determinism & logging
Deterministic seeds/configs; elapsed seconds and peak memory (`resource.getrusage` RSS
peak, no tracemalloc overhead) recorded in runs; engine artifacts carry config_hash,
data_version, implementation fingerprint, override hash. Same code+config+data version
reproduces identical metrics/NAV/reports (verified by `research reproduce` and tests).
