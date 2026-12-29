# Research Scheduler (Phase 6.5)

Code: `src/quantlab/phase6/scheduler.py`; CLI: `quantlab queue list|submit|status|run|pause|resume|cancel|history` and `quantlab autonomous plan|run|status|report [--json]`. Storage: `phase6.sqlite` table `queue_jobs` (+ `artifacts/research/phase6/artifacts/queue_runs/*.json`, `artifacts/research/phase6/artifacts/autonomous/`).

## Design
Lightweight SQLite queue + DAG; no external scheduler/queue service. States: `PENDING`, `READY`, `RUNNING`, `PAUSED`, `COMPLETED`, `FAILED`, `CANCELLED`, `BLOCKED`, `BUDGET_EXCEEDED`.

Priority (0–1) combines pre-registered components: economic rationale 0.18, historical evidence 0.15, novelty 0.15, difference from existing 0.12, falsifiability 0.15, data availability 0.10, expected information gain 0.10, cost efficiency 0.05. **Historical backtest return is never an input.** Cheap, strongly falsifiable, well-evidenced research ranks higher.

## Dependencies, idempotency, locking, recovery
- `submit_job` deduplicates via unique `dedupe_key` (repeat returns existing `idempotent_existing=True`); dependencies may be job_ids or dedupe keys; missing dependency raises; cyclic dependency detected by DFS.
- `refresh_ready`: promotes PENDING to READY only when all dependencies COMPLETED; marks BLOCKED when a dependency is FAILED/CANCELLED.
- `acquire_job`: SQLite `BEGIN IMMEDIATE` transaction + worker_id + lock_token + lock_expires_at; only one worker claims a job.
- `_expire_locks`: stale RUNNING locks (e.g., killed process) are recovered to PENDING (if attempts ≤ retry_limit+1) else FAILED; resume checkpoints stored in `resume_checkpoint_json`.
- `finish_job`: FAILED with attempts ≤ retry_limit requeues PENDING; exhausted becomes FAILED. `pause/resume/cancel` supported.
- Job kinds: `research_spec` (generic Spec V2 `run_registered`), `gap_discovery`, `analysis`, `noop`, `agent_step` (never faked: remains READY and run returns `WAITING_FOR_AGENT`).

## Finite autonomous runner
`autonomous plan --max-hypotheses 5 --max-experiments 60 --max-runtime-minutes 120 --max-memory-gb 24` writes a structured work package (top gaps, existing/runnable hypotheses, budgets, agent handoff instructions, `token_budget: unknown`). If no pre-registered runnable hypotheses/specs exist, status is explicitly **`WAITING_FOR_AGENT`**; no template pretends autonomous reasoning occurred.

`autonomous run` executes only queued pre-registered `research_spec` jobs (and respects existing work package), enforcing:
- `--max-hypotheses`: number of distinct hypothesis IDs admitted,
- `--max-experiments`: number of jobs/experiments admitted and runtime accumulation (queue also checks per-job `max_experiments`),
- `--max-runtime-minutes`: wall-clock stop (checked in loop),
- `--max-memory-gb`: RSS check before claiming each job,
- finite loop only; `stopped_reason` recorded; `token_budget` always `"unknown"` because runtime does not expose token usage.

`autonomous status/report` summarize job/hypothesis states, budgets, token budget unknown, waiting agent jobs.

## Tests
`test_queue_dedup_dependencies_locking_recovery_retry_and_agents` covers idempotent submit, dependency ordering/blocking, pause/resume/cancel, stale-lock recovery, retry exhaustion, cycle/missing dependency, max_jobs cap, agent_step WAITING_FOR_AGENT. `test_autonomous_e2e_queue_dashboard_digest` covers plan/run WAITING_FOR_AGENT, gap job execution, status/report. CLI tests cover all queue/autonomous commands.
