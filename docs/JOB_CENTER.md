# Job Center (Phase 8.3)

Code: `src/quantlab/assistant/jobs.py` (`JobManager`), `job_exec.py` (isolated worker entry),
`store.py` (SQLite schema), router `src/quantlab/web/routers/assistant.py` (`/api/v1/jobs*`),
frontend `web/src/pages/JobsPage.tsx`.

## Storage & embedded worker

* One consistent local SQLite database: `<artifacts>/web_agent/assistant.sqlite`
  (`jobs`, `job_logs`, `job_artifacts`, `events`). No Redis/Celery/Kafka/K8s.
* `AssistantService.start()` (called on web app startup / first execution API request)
  starts one embedded daemon worker thread. `quantlab web` needs no separate worker process.
* Heavy-job concurrency is **1** by design (single worker loop, FIFO by `submitted_at`).
* Jobs survive browser close because they are persisted rows + independent subprocesses.

## Job fields

`job_id` (`job_<timestamp>_<rand>`), `parent_job_id`, `session_id`, `agent_runtime`,
`job_type`, `title`, `research_id`, `submitted_at`, `started_at`, `completed_at`, `status`,
`progress`, `current_step`, `data_version`, `code_version`, `resource_usage_json`,
`retry_count`, `max_retries` (default 2), `error_code`, `error_message`,
`result_artifacts_json`, `params_json`, `plan_json`, `cancel_requested`,
`idempotency_key`, `updated_at`, `trace_id`.

Types: `AI_ANALYSIS`, `FACTOR_ANALYSIS`, `BACKTEST`, `RESEARCH`, `PAPER_REPLICATION`,
`AUTONOMOUS_RESEARCH`, `REPORT_GENERATION`.
States: `QUEUED`, `STARTING`, `RUNNING`, `WAITING_FOR_USER`, `WAITING_FOR_DATA`,
`BLOCKED`, `SUCCEEDED`, `FAILED`, `CANCELLING`, `CANCELLED`, `INTERRUPTED`.

## Execution isolation

1. Worker claims a `QUEUED` row atomically (`UPDATE ... WHERE status='QUEUED'`), sets
   `STARTING` then `RUNNING`, writes `request.json` under
   `<runtime_dir>/jobs/<job_id>/`.
2. Spawns `python -m quantlab.assistant.job_exec <request.json>` with
   `start_new_session=True`; cwd = job dir; stdout/stderr logs inside job dir. Outputs go to
   `<runtime_dir>/jobs/<job_id>/out/`.
3. `BACKTEST` / `RESEARCH`: validates + compiles the provided Spec V2 YAML
   (`compile_spec_v2`), strips the `memory` node (no production research-memory write),
   uses `LineageStore(root=out_dir/lineage)` (isolated), executes the real Phase 4.1
   research engine (`execute_plan`), and writes `plan.json`, `run_summary.json`,
   `report/report.html|md|json`, `experiments.json`, `spec.yaml`. Verified real run:
   2 experiments (vol_20 + max_lottery_21), 2024-01-01..2024-03-31, ~10.6 s wall,
   `plan_hash=c4470f49aabb70ca`, artifacts ~117 KB HTML / 36 KB MD.
4. `REPORT_GENERATION` / `AI_ANALYSIS`: deterministic tool-derived report job reading
   read-only services (no LLM), writes `report.md` + `run_summary.json`.
   `AUTONOMOUS_RESEARCH` / `PAPER_REPLICATION` / `FACTOR_ANALYSIS`: deterministic gap /
   hypothesis / proposal summary artifact (no long execution).
5. `DEMO` mode jobs execute a clearly labelled synthetic job (`synthetic_demo=true`) and
   never touch real data or pretend to be real results.

## Progress, logs, artifacts, events

* Child writes `progress.json` (`progress`, `current_step`, `detail`) and `job.log`; parent
  polls every 0.15 s, throttles updates (≥2% or step change), emits `job_progress` events
  (deduped via `dedupe_key`), and copies child log lines into `job_logs` (level `CHILD`,
  sanitized).
* On completion artifacts are registered in `job_artifacts` (kind, name, path, sha256,
  size), `job_artifact_created` events emitted; `report_link` points to
  `/api/v1/jobs/{id}/artifacts/{artifact_id}`. Artifact serving validates the artifact
  belongs to the job and resolves inside `<runtime_dir>/jobs/<job_id>/`; HTML is served as
  attachment with sandbox CSP, Markdown as text/plain.
* `WAITING_FOR_USER`: a job result with `error_code=WAITING_FOR_USER` (used by DEMO
  waiting-state jobs and available for budget decisions) sets status `WAITING_FOR_USER`,
  emits `job_waiting_for_user`, creates a `USER_INPUT_REQUIRED` notification, and is shown
  prominently at the top of Job Center and in Job Detail.

## Cancellation, retry, idempotency, recovery

* **Cancel**: `POST /jobs/{id}/cancel` → `QUEUED`/`WAITING_*`/`BLOCKED` become `CANCELLED`
  immediately; `RUNNING`/`STARTING` become `CANCELLING`, set `cancel_event` + write
  `cancel.signal`, parent kills the process group (SIGTERM, 3 s grace, SIGKILL), and marks
  `CANCELLED` (exit code INTERRUPTED never success). Verified on a real engine job: status
  `RUNNING→CANCELLING→CANCELLED` in <1 s, 0 lingering `job_exec` processes.
* **Retry**: `POST /jobs/{id}/retry` only for `FAILED`/`INTERRUPTED`/`CANCELLED` within
  `max_retries`; resets to `QUEUED` with `retry_count+1` and new attempt.
* **Cancellation is bounded**: timeout default 3600 s (`max_runtime_s` param); on timeout
  the group is killed and job `FAILED` with `JOB_TIMEOUT`.
* **Idempotency**: `idempotency_key` returns the existing job (`idempotent_replay=true`);
  plan approval uses `plan:<plan_id>`. Duplicate executes are rejected.
* **Restart recovery** (`recover_on_startup()`): leftover `STARTING`/`RUNNING` jobs are
  requeued (`QUEUED`, `retry_count+1`) if within retry budget under
  `RECOVERABLE_TYPES`, otherwise `INTERRUPTED` (`INTERRUPTED_ON_RESTART`) — **never marked
  success**; `CANCELLING` → `CANCELLED`; `WAITING_FOR_USER` preserved. Unit-tested and
  exercised by server restarts during real acceptance.
* **Graceful shutdown** kills active child groups and leaves rows for startup recovery.

## UI and API

* API: `GET /jobs` (filters status/job_type/q, pagination, counts, `waiting_for_user`),
  `POST /jobs` (direct controlled submission; BACKTEST/RESEARCH require validated
  `spec_yaml` or approved `plan_id`), `GET /jobs/{id}` (logs, artifacts, events,
  tool_calls, DAG, report_link, chat_link), `POST /jobs/{id}/cancel|retry`,
  `GET /jobs/{id}/logs|events|artifacts/{aid}`.
* UI (`/jobs`, `/jobs/:id`): status count cards (clickable filters), waiting-for-user banner,
  job table, detail with progress, resources, artifacts/report link, timeline, logs, tool
  calls, DAG/plan, config, cancel/retry, back-to-chat, 1 s polling while active, survives
  reload. CLI: `uv run quantlab jobs list|status [job_id] [--json]`.
