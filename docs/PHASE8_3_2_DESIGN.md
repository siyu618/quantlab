# Phase 8.3.2 — Runtime Consistency, Deployment & Daily Operations (Design)

Status: implementation complete on branch `siyu618/phase8-3-2-runtime-operations`
(base `4fd3223`). All isolated verification complete; **final production 8787
deployment is intentionally pending coordinator action** (the old process PID 30465
running old code `9001082` was never stopped by this phase). Independent review
A–D is pending.

## Goals

Make the local QuantLab workspace operationally trustworthy without changing any
historical paper/forward data:

1. A process must report the code version it actually loaded (never a lazy
   `git rev-parse` that makes old code impersonate newer source).
2. Local deployments must be reversible, guarded and never touch non-QuantLab
   processes, uncommitted work, active jobs or databases.
3. Benchmark numbers across CLI/Web/Dashboard/AI/Runtime Export must all derive
   from the single canonical v2 resolver, with original placeholder rows preserved
   and explicitly restated.
4. Forward evidence must present the two independent tracks separately (legacy
   `forward.sqlite` continuous-account ledger vs V3 `daily.sqlite` daily factor
   observations), never merged and never re-labelled.
5. The daily scheduler flow, backup, run manifests and operations UI must be
   truthful about installed/enabled state, historical unknown versions and
   pending evaluation.

## 1. Unified runtime identity (`src/quantlab/operations/runtime_identity.py`)

* Captured **once at import/process start** (eager import in `quantlab/__init__.py`;
  real OS start time via `ps -o lstart`): `process_start_commit`, branch,
  dirty flag + dirty fingerprint, `process_id`, `process_start_time`,
  `python_version`, `executable`, `package_version`, `build_id`, `build_commit`,
  `build_timestamp`, `runtime_environment`, `deploy_id`, `release_dir`.
* Deployed releases run from an immutable copy under
  `artifacts/deployments/releases/<release_id>/` with
  `QUANTLAB_BUILD_COMMIT`, `QUANTLAB_SOURCE_ROOT`, `QUANTLAB_DEPLOY_ID` set by the
  deployer, so the loaded commit is explicit even outside a git worktree.
* `compute_runtime_identity()` compares loaded process vs fresh source HEAD vs
  frontend `build-info.json` and returns a consistency state:
  `CONSISTENT`, `SOURCE_AHEAD`, `RESTART_REQUIRED`, `FRONTEND_OUTDATED`,
  `MIXED_VERSION_RISK`, `UNKNOWN`.
* Historical task versions are never backfilled: `last_daily_run_commit` is read
  from `daily_runs` meta/columns and is `UNKNOWN` when not recorded (with
  evidence). Snapshot commit comes from the latest run manifest.
* `health.code_version()` now returns the process-start snapshot
  (`version_source = PROCESS_START_SNAPSHOT`), fixing the Phase 7.1 lazy git bug.
* `sanitize_runtime_identity()` strips executable/repo/release absolute paths for
  Web API, Runtime Export and AI tools.

Frontend build metadata: `web/vite.config.ts` injects build commit/branch/dirty/
timestamp/build id at build time and emits `<dist>/build-info.json`; the deployer
re-writes it into the release snapshot so the served bundle and backend release
share one commit identity.

CLI: `quantlab ops version [--json] [--record-build]`, `quantlab ops doctor`.

## 2. Local deployment & service management (`src/quantlab/operations/deployment.py`)

CLI: `quantlab ops status|doctor|verify|deploy|restart|rollback` (all read-only
except `deploy/restart/rollback --apply`; dry-run is the default).

Release layout: `<artifacts>/deployments/` with `releases/<release_id>/`
(copied `src/`, `configs/`, `web_dist/`, `release.json`, `logs/`), `state.json`,
`deploy.lock`, `history.jsonl`.

Flow (`deploy --apply`):

1. Checks: git workspace (refuses dirty tree unless explicit `--allow-dirty`),
   active jobs + daily pipeline lock (refuses to interrupt), config/DB
   compatibility (read-only table checks, no migration), backup availability
   (warning), port owner (foreign process blocks), deploy lock.
2. Build frontend (`npm run build`) unless `--skip-frontend-build` /
   `--frontend-dist`; failure aborts before any change.
3. Snapshot immutable release (reused idempotently if the same release dir
   exists).
4. Start candidate on an isolated free loopback port with
   `QUANTLAB_CANDIDATE_SMOKE=1` / `QUANTLAB_SKIP_ASSISTANT_START=1` (candidate
   never touches assistant session/job state) and smoke-test `/healthz`,
   `/api/v1/ops/runtime` (commit + deploy id match), `/api/v1/forward`,
   `/api/v1/benchmark-check`, `/`.
5. Gracefully stop the previous verified QuantLab web process on the target port
   (SIGTERM + timeout; non-QuantLab processes are never signalled; process
   detection requires the CLI subcommand immediately after global options to be
   exactly `web`, and current process/parent are always excluded).
6. Start the new release on the target port, smoke-test it; on failure stop it,
   restore the preserved previous release and record `FAILED_ROLLED_BACK`.
7. Record state/history. Rollback never uses `git reset`/`git pull`; it simply
   starts the preserved previous release snapshot, and refuses while active
   jobs/daily lock are held.  Release ids are deterministic content fingerprints
   (identical redeploy is a no-op).  An unmanaged running service with no
   preserved release blocks deploy unless `--accept-no-rollback` is explicit.

HTTP probes bypass system HTTP(S)/SOCKS proxies for loopback. Bind is always
`127.0.0.1`. Deployment never triggers trades/resettlement and never migrates
databases.

## 3. Unified benchmark authority (`src/quantlab/operations/benchmark_authority.py`)

Wraps the existing canonical resolver (`paper/benchmark.py:benchmark_cumulative_nav`
via `benchmark_check_for_paper_store`) — no third algorithm. Normalised contract
fields per account/benchmark: `original_stored_nav`, `derived_nav`,
`original_daily_return`, `derived_daily_return`, `cumulative_return`,
`benchmark_status`, `benchmark_source`, `restatement_reason`,
`calculation_version` (`quantlab.paper_benchmark.v2`), `matched_interval`,
plus `derived_series`, `placeholder_dates`, `is_placeholder_original`.

Aggregate daily return is capital-weighted:
`total_equity_t / total_equity_{t-1} − 1` (first day: PnL / initial capital) via
one shared helper, used consistently by Web `/api/v1/benchmark-check`, Overview,
AI tools, CLI `ops benchmark`, digest and Runtime Export. Overview benchmark
series/KPIs/relative returns use only derived v2 NAVs/returns. PAPER rows carry
benchmark-level restatement fields plus separate `account_*` NAV/return fields.
Original `nav_history` rows remain immutable; placeholder rows are surfaced with
`ORIGINAL_STORED_NAV_PLACEHOLDER` restatement reasons. Reconciliation keeps
truthful errors while classifying accounting vs benchmark-restatement errors
(`accounting_ok` / `benchmark_restatement_ok` / `publishable_absolute` /
`excess_publishable`).

## 4. Two-track forward summary (`src/quantlab/operations/forward_summary.py`)

Read-only SQLite access to two independent tracks:

* `CONTINUOUS_PAPER_ACCOUNT_FORWARD` (`artifacts/forward/forward.sqlite`):
  legacy prediction ledger; provenance TRUE_PROSPECTIVE/BACKFILLED; legacy
  `evaluations` INSUFFICIENT_DATA preserved and excluded from valid returns;
  cadence judged by paper-account rebalance schedule (weekly/every_n).
* `DAILY_FACTOR_OBSERVATION_V3` (`artifacts/paper/daily_observation/daily.sqlite`):
  persistence-confirmed V3 daily full-cross-section observations; cadence daily;
  observation-only (never paper orders/positions).

Fields per track include `track`, `provenance`, `proof_grade`, `signal_date`,
`target_execution_date`, `data_cutoff`, `frozen_count`, `evaluated_count`,
`partially_evaluated_count`, `pending_count`, `missed_count`, `failed_count`,
`valid_realized_return_count`, `latest_signal_date`, `latest_evaluation_date`,
`data_version`, `per_day`, `by_provenance`, `proof_grade_counts`.

Legacy `forward audit` missed logic now judges only expected rebalance-cadence
target dates (weekly 5-day default from accounts), so non-scheduled days are not
reported MISSED; nothing is suppressed or zeroed and V3 records never count as
legacy.

Surfaced in Web API (`/api/v1/forward/tracks`, `/api/v1/ops/forward-tracks`,
embedded in `/api/v1/forward`, `/api/v1/health`, `/api/v1/operations/overview`),
Forward page, Overview/Operations/Health pages, AI tools (`get_forward_summary`,
`get_forward_quality`), CLI `ops forward-summary`, health and Runtime Export.

## 5. Daily automation scheduler & backup integration

Reuses `paper/scheduler.py` + `operations/automation.py`:
`quantlab ops scheduler status|install|uninstall|enable|disable|logs`
(thin aliases on `quantlab scheduler enable|disable`) — single implementation.
Configuration already defines 16:30/17:00/17:30/18:00/19:00/20:00 Asia/Shanghai;
`launchd_state()` performs a read-only `launchctl print`/`print-disabled` lookup
(`NOT_INSTALLED` when no plist exists). Install/enable/disable default to dry-run
and require `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`; never auto-installed.

Daily flow (`quantlab daily run --date auto`): trading calendar → provider check →
incremental sync (retry/backoff/resume) → data quality/readiness gate → paper
accounts → positions/fills/settlement → NAV → benchmark → reconciliation →
forward evaluation → next-day signal freeze → dashboard/report → runtime summary
→ **daily backup** → run manifest. `_post_run` now creates an idempotent
`backup_daily_<YYYYMMDD>` backup (skips if present) and records a run manifest.
Holiday skip, waiting-for-data gates, duplicate single-instance lock, crash
resume, missed-day catch-up and log rotation remain the existing Phase 7.1
mechanisms.

## 6. Web Operations Center, System Health & Notifications

New read-only endpoints: `GET /api/v1/ops/overview|runtime|daily|integrity|forward-tracks|manifests`.
Web `/operations/overview` and `/health` embed the same data.

* `web/services/ops.py`: runtime identity, deployment state, daily operations,
  data integrity, forward tracks, manifests, derived non-persistent
  `system_notices`. All GET paths are read-only (no directories/files created)
  and source labels hide `.sqlite` filenames.
* Operations page adds `runtime` and `forward` tabs plus compact Overview cards
  (Runtime, Daily Ops, Data Integrity, Forward tracks, Manifests).
* Health page shows Runtime Version & Consistency and both forward tracks.
* Forward page shows both tracks (V3 daily observations visible) above the
  legacy charts/table.
* Overview shows forward tracks strip, runtime consistency warning and benchmark
  restatement notice.
* Notifications endpoint appends derived read-only `system_notices` (runtime
  inconsistency, benchmark placeholders, V3 pending) without mutating the
  assistant SQLite; Notification Bell shows them with a “System” badge.

## 7. Run manifests & version provenance (`src/quantlab/operations/run_manifest.py`)

Immutable `artifacts/run_manifests/<run_id>.json` with `run_id`, `run_type`,
`trigger`, `start_time`, `end_time`, `status`, `code_version`, `data_version`,
`strategy_version`, `config_hash`, `execution_model_version`, `input_snapshot`,
`output_artifacts`, `warnings`, `error_reason` and a `versions` block separating
`task_execution_version`, `data_generation_version`,
`report_generation_version`, `current_service_version`.

Hooks: daily run `_post_run`, V3 daily observation generate/evaluate, and AI
Assistant/Research job completion (`assistant/jobs.py`). Updates are append-only
revisions; existing manifests are never overwritten. Historical daily runs and
V3 observations are exposed as `inferred: true` with `UNKNOWN`/`RECORDED`
provenance and evidence (never fabricated).

Runtime Export keeps the historical v1 `latest.json` 26-item contract unchanged
(“old snapshots immutable”) and writes a new versioned `summary_v2.json`
(`schema = quantlab.runtime_export.v2`) with runtime identity/consistency,
two-track forward summary, derived benchmark fields and run manifests headline;
v1 top-level also carries the sanitized new sections. Both are allowlisted and
scanned for path/SQLite/ticker/holding/secret content.

## 8. Safety boundaries

* No modification of formal paper/forward/daily databases (verified by SHA-256
  and mtimes; see `PHASE8_3_2_RESULTS.md`).
* No production 8787 restart; all tests used isolated ports 8790/8792 and temp
  artifact copies.
* No permanent launchd timer installed/enabled; only dry-run/refusal paths tested.
* No broker/live orders, no KMS/Docker/Redis/Celery, loopback only.
