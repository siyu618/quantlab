# Phase 8.3.2 Results — Runtime Consistency, Deployment & Daily Operations

Branch `siyu618/phase8-3-2-runtime-operations` (base `main` `4fd3223`).
Evidence labels are kept strictly separate: **code complete**, **isolated tests**,
**isolated deploy dry-run/apply**, **real AI acceptance**, **visual QA**,
**production deployment pending coordinator**, **historical data protected**,
**unresolved risks**.

## 1. Unified Runtime Identity — code complete + isolated verified

Implemented `src/quantlab/operations/runtime_identity.py`, fixed
`operations/health.py` (process-start snapshot instead of lazy git HEAD), added
frontend build metadata (`web/vite.config.ts` → `dist/build-info.json`), CLI
`quantlab ops version|doctor`, and Web `/api/v1/ops/runtime`.

Isolated evidence:
* `ops version --json`: loaded commit captured at process start; states
  `CONSISTENT`, `SOURCE_AHEAD`, `RESTART_REQUIRED`, `FRONTEND_OUTDATED`,
  `MIXED_VERSION_RISK`, `UNKNOWN` covered by unit tests (real temp git repos,
  new commit after start, dirty-after-start, frontend mismatch, diverged commit).
* Deployed isolated server (8790) reported `CONSISTENT`, loaded/frontend/source
  commit all `4fd322309112`; after source edits it truthfully flipped to
  `RESTART_REQUIRED` until redeployed.
* **Eager startup capture**: `quantlab/__init__.py` imports `runtime_identity`
  at interpreter startup, so web/CLI/daily/scheduler/job_exec capture the loaded
  commit + real OS process start time (`ps -o lstart`, source
  `OS_PROCESS_START`) at process start — never lazily on the first request. An
  un-prewarmed subprocess test starts from commit c1, the parent creates c2
  before any identity call, and the child still reports
  `process_start_commit=c1`, `source_head_commit=c2`, `SOURCE_AHEAD` (real git
  repo).
* A process started from a **dirty working tree** is reported `RESTART_REQUIRED`
  with a `dirty working tree` warning (even if the tree is later reverted to
  clean). `process_start_branch` honours deployer `QUANTLAB_BUILD_BRANCH`;
  `runtime_environment` is explicit (`QUANTLAB_RUNTIME_ENV`, deployer sets
  `deployment_local`, default `local` — no “production” heuristic).
* `sanitize_runtime_identity` strips executable/repo/release paths; Web and
  Runtime Export contain no `/Users/` paths.
* `last_daily_run_commit` on real data is `null` with
  `last_daily_run_code_source=UNKNOWN` and an explicit
  `last_daily_run_code_evidence` string (“daily_runs row has no code_version
  column/meta field; historical execution version is unknown …”) — never
  backfilled from the current service version.
* Clean isolated deploy (8790) reported `CONSISTENT` with loaded/frontend/source
  commit equal; editing source after startup flips consistency to
  `RESTART_REQUIRED`/`SOURCE_AHEAD` (subprocess test + live isolated runs).

## 2. Unified Deployment & Service Management — code complete + isolated apply/rollback

Implemented `src/quantlab/operations/deployment.py` and CLI
`quantlab ops status|doctor|verify|deploy|restart|rollback` (dry-run default).

Isolated verification (temp artifacts copy, production `data/` read-only):
* **Read-only by construction**: path helpers (`deployment_root`, `releases_dir`,
  `lock_path`, `run_manifest.manifest_dir`, `backup_root`, `scheduler_dir`) are
  pure; directories are created only in real write functions. Unit tests assert
  `ops doctor/status/verify/deploy --dry-run/rollback --dry-run/restart
  --dry-run`, manifest/backup/scheduler read APIs and all Web ops GETs create no
  files/directories. `scheduler_should_run`/`scheduler_status`/health read paths
  open `PaperStore(read_only=True)` only when the db exists and never construct
  a writable store; tests assert `ops scheduler status`/health/Web `/health`,
  `/operations/overview` create no `paper/paper.sqlite` (fresh or read-only
  artifacts dir, no PermissionError) and leave existing db bytes and WAL/SHM
  sidecars untouched.
* `ops deploy --dry-run`: `DRY_RUN_OK` on clean fixture; blocked on uncommitted
  changes unless explicit `--allow-dirty`; blocked by held deploy lock; blocked
  by active `RUNNING` job; foreign port blocked. Active jobs/daily lock are
  re-checked immediately before the switch and in `rollback` (dry-run
  `DRY_RUN_BLOCKED`, apply `BLOCKED_ACTIVE_JOBS`; no service stopped) and
  `restart` dry-run.
* **Release identity/idempotency**: `release_id = rel_<commit12>_<srcfp8>_<fefp8>`
  (content fingerprints; source fingerprint hashes `src/` **and** `configs/`).
  Re-deploying identical code/bundle reuses the snapshot and, when it is
  already the healthy current service, returns `DEPLOYED` /
  `UNCHANGED_ALREADY_DEPLOYED` with `idempotent_noop=true` (no restart).
* **Process detection** recognises `python -m quantlab … web` and the console
  script form `python /venv/bin/quantlab … web` from `uv run quantlab web`;
  shell lines mentioning `web` are rejected; current PID/parent excluded; stale
  state PIDs only signalled if their live command is a QuantLab web server on
  the same port.
* **First-deploy rollback safety**: with an unmanaged running service and no
  preserved release, preflight sets `rollback_target.available=false` and
  blocks unless `--accept-no-rollback` is explicit (failure then reports
  `FAILED_NO_ROLLBACK_AVAILABLE`, never “rolled back”). New
  `ops snapshot-previous --commit <rev> [--frontend-dist PATH] --apply` uses
  `git archive` (no checkout/reset) to create a preserved previous release and
  sets `previous_release_id`; `rollback_target_info` recognizes that preserved
  snapshot while an unmanaged service is running (also `prior_snapshot`
  releases and `<release>/web_dist` command lines), so preflight shows
  `rollback_target.available=true` and a failed first start restores the
  snapshot. The snapshot preserves the copied frontend bundle's metadata as-is
  (no fabricated `build-info.json` for older bundles that had none).
* Real isolated deploy on `127.0.0.1:8790`: `DEPLOYED`, candidate smoke passed;
  second deploy stopped previous PID gracefully and preserved
  `previous_release_id`; `ops rollback --apply` → `ROLLED_BACK` /
  `RESTORED_PREVIOUS_RELEASE`; redeploy → `DEPLOYED`; `ops verify` → `ok=true`.
* Failure rollback, active-job rollback block, unmanaged-service preflight,
  deterministic release reuse and idempotent no-op covered by unit tests.
  Loopback HTTP probes bypass system HTTP(S)/SOCKS proxies. `doctor()` reports
  consistent `n_failed` (errors)/`n_warnings` (`ok == n_failed==0`).

## 3. Unified Benchmark Authority — code complete + real-data consistency

`src/quantlab/operations/benchmark_authority.py` wraps the existing canonical
`benchmark_cumulative_nav()`/`benchmark_check_for_paper_store()` (no third
algorithm) and exposes `original_stored_nav`, `derived_nav`,
`original_daily_return`, `derived_daily_return`, `cumulative_return`,
`benchmark_status`, `benchmark_source`, `restatement_reason`,
`calculation_version`, `matched_interval`. Wired into Web
`/api/v1/benchmark-check`, Overview, Paper accounts, Dashboard, AI tools
(`get_benchmark_check`, account tools), CLI `ops benchmark`, Runtime Export
(`account_summary` + `derived_benchmark`) and reconciliation.

Observed real-data values on 2026-12-31 (computed, not hardcoded, via isolated
read-only server + `benchmark_cumulative_nav`):
* **B002 / CSI 500**: 12-30 derived NAV **1.004216** (+0.421551%); 12-31 derived
  NAV **1.025369**, daily **+2.106431%**, cumulative **+2.536861%**.
  Original stored: 12-30 `1.000000` placeholder, 12-31 `1.021064`
  (placeholder-contaminated cumulative path).
* **B001 / equal-weight market**: 12-30 derived NAV **0.986717**, 12-31 derived
  NAV **1.005853** (daily +1.9393%, cumulative **+0.5853%**); original stored
  12-30 `1.000000`, 12-31 `1.019393`.
* **7 paper accounts**: initial **7,000,000.00**; 12-30 **6,961,765.79**;
  12-31 **6,991,399.56**; cumulative **−0.122863%**; capital-weighted daily
  return **+0.425665%** (daily PnL 29,633.77 vs 6,961,765.79); CSI500 matched
  daily +2.106431%; arithmetic excess **−1.680767%**, geometric relative
  **−1.646093%**; vs equal-weight cumulative +0.5853%.
* **Overview uses derived v2 everywhere**: `series.benchmarks` B001
  `[0.986717, 1.005853]`, B002 `[1.004216, 1.025369]`; `csi500_cumulative_return`
  **+2.5368614%**, `equal_weight_cumulative_return` **+0.5853117%**,
  `relative_csi500_return` **−2.6597244%** (geometric −2.5939203%),
  `relative_equal_weight_return` **−0.7081747%** (geometric −0.7040538%), with
  `csi500_cumulative_return_source=derived_benchmark_v2` and
  `benchmark_restatement_reason`. The latest-point overwrite
  (`1+single_day_return`) and stored-NAV fallback were removed.
* **PAPER contract standardized** (Web = authority = CLI = Runtime Export):
  `original_stored_nav`/`derived_nav`/`original_daily_return`/`derived_daily_return`
  are benchmark-level restatement fields (P001–P007: stored benchmark NAV
  1.021064 → derived 1.025369, `restatement_reason=ORIGINAL_STORED_NAV_PLACEHOLDER…`,
  `matched_interval`, `calculation_version`, `benchmark_source`); account
  NAV/return live in separate `account_nav`, `account_original_stored_nav`,
  `account_daily_return`, `account_cumulative_return` (P001 account NAV 1.007255
  vs benchmark NAV 1.025369). Shared `capital_weighted_daily_return()` helper
  is used by both Web and authority.
* Historical placeholder rows preserved: **4 rows** (B001/B002 × 2026-12-30 and
  2026-12-31) with explicit `ORIGINAL_STORED_NAV_PLACEHOLDER` restatement reason;
  `placeholder_rows_count=4` in authority/export and
  `benchmark_placeholders_count=4` in Web data integrity; original
  `nav_history` bytes unchanged.
* Digest Q9 (`paper/digest.py`) uses `benchmark_cumulative_nav` instead of stored
  B002 `daily_return` (12-30 placeholder 0.0 → derived +0.421551% fixed).
* Unit tests prove `derived_nav` equals `benchmark_cumulative_nav` and cover
  Overview KPIs/series vs derived aggregate, Paper/Web/authority contract
  consistency and digest derived benchmark.

## 4. Unified Forward Summary Service — code complete + real-data counts

`src/quantlab/operations/forward_summary.py` (read-only SQLite) + Web
`/api/v1/forward/tracks`, `/api/v1/ops/forward-tracks`, embedded in `/forward`,
`/health`, `/overview`, `/operations/overview`; Forward/Overview/Operations/
Health pages; AI tools; CLI `ops forward-summary`; Runtime Export.

Observed real data (2026-12-31 audit time):
* **Track A `CONTINUOUS_PAPER_ACCOUNT_FORWARD`** (`forward.sqlite`): frozen
  **18** = 9 TRUE_PROSPECTIVE + 9 BACKFILLED; evaluated **14**, partially
  evaluated **4** (TRUE_PROSPECTIVE: 6 evaluated + 3 partial; BACKFILLED:
  8 evaluated + 1 partial); valid realised returns **6** (TRUE_PROSPECTIVE only);
  legacy INSUFFICIENT_DATA evaluation records preserved **9**; zero missed under
  the weekly account-rebalance cadence; latest signal 2026-12-29; latest
  evaluation 2026-12-31T10:32:12Z.
* **Track B `DAILY_FACTOR_OBSERVATION_V3`** (`daily.sqlite`): frozen **18**,
  evaluated **9**, pending **9**, partial **0**; all 18
  `TRUE_PROSPECTIVE` / `PERSISTENCE_CONFIRMED_V3`; per-day 2026-12-30→2026-12-31
  9 frozen / 9 evaluated; 2026-12-31→2027-01-04 9 frozen / 0 evaluated / 9
  pending; data versions `dv_5d0a2d11d41b` and `dv_3d1780008440`; latest
  evaluation 2026-12-31T10:32:32Z.
* Tracks are reported separately and never summed; V3 rows are visibly rendered
  on Forward/Operations/Health pages and returned separately by AI tools.
* Missed-schedule check is live on all surfaces: `_calendar()` now builds a
  read-only `DataStore` from settings-only wrappers (Web/AI/export/ops CLI), so
  real data computes `expected_recent_targets=9` (legacy, 12-29 window, 0
  missed) and `1` (V3 daily, 12-31, 0 missed) instead of the previous inert
  `0`/reason. A synthetic test proves future genuinely missed weekly/daily
  targets are reported (`n_missed >= 1`), including via a settings-only store.
* Legacy `forward audit` uses per-account rebalance cadence (`weekly:5` in
  production accounts); daily cadence belongs only to the V3 track.

## 5. Daily Automation Scheduler & Backup — code complete + dry-run verified

`quantlab ops scheduler status|install|uninstall|enable|disable|logs` reuses
`paper/scheduler.py`/`operations/automation.py`; `launchd_state()` read-only
lookup; install/enable/disable dry-run by default and refuse without
`QUANTLAB_ALLOW_TIMER_INSTALL=1` + `--apply`. Live status on isolated real server:
`scheduler_installed=false`, `scheduler_enabled=false`,
`scheduler_state=NOT_INSTALLED`. No permanent launchd plist/job was installed or
enabled (verified `NOT_INSTALLED`; tests use temp `HOME`).

Daily flow backup integration: `_post_run` creates the idempotent
`backup_daily_<YYYYMMDD>` backup **only after a completed trading day**
(`COMPLETED`/`COMPLETED_WITH_WARNINGS`); `WAITING_FOR_DATA` records
`backup.status=SKIPPED_NOT_COMPLETED` and leaves the official backup for the
later resumed completion (waiting→completed test). The run manifest is updated
append-only on resume (`updates[0].status`, `current_service_version`; original
`code_version` preserved) and audit issues populate warnings. `daily run` and
`daily resume` both pass `auto_backup=True`. `timeout_minutes` is enforced via
`run_with_lock(timeout_s=...)` (SIGALRM; status `TIMEOUT`, heartbeat `TIMEOUT`,
lock released; tested). Scheduler `--label` is validated
(`^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$`, no `..`; invalid →
`REFUSED_INVALID_LABEL`); enable/disable derive status from `launchd_state` and
report per-command results (`ENABLED`/`ENABLE_FAILED`,
`DISABLED`/`DISABLE_FAILED`). Log rotation has a test; existing single-instance
lock, duplicate-trigger, recovery/catch-up, holiday skip, waiting gates and
cross-year tests continue to pass.

## 6. Web Operations Center + System Health + Notifications — code complete + visual QA

New panels/components (`web/src/components/OpsPanels.tsx`) and pages:
* Operations tabs `runtime` + `forward`, compact Overview panels (Runtime,
  Daily Ops, Data Integrity, Forward tracks, Manifests).
* System Health runtime identity card + two-track forward panels.
* Forward page two-track cards with per-day V3 observations visible.
* Overview forward tracks strip, runtime consistency warning, benchmark
  restatement notice.
* Notification Center derived system notices (runtime inconsistency, benchmark
  placeholders, V3 pending) exposed read-only by `/api/v1/notifications`
  `system_notices` and rendered with a “System” badge — no DB writes, no popups.
* zh/en complete (i18n key test passes), light/dark/system, dense design,
  no keys/private paths. **Abnormal status badges are actionable**: `StatusBadge`
  with a `reason` renders a keyboard-accessible clickable popover (Enter/Space/
  Escape, `aria-expanded`, dialog role) showing the exact reason; wired to
  reconciliation ERROR (full derived reason + error codes + classification note
  + sample errors), scheduler state, runtime consistency, data-integrity/
  benchmark status, health areas, Overview accounting/reconciliation/benchmark.
  Daily Operations now derives `reconciliation_result.reason` and falls back
  `recent_error` to the reconciliation error when no daily-run error exists.
  Runtime panel shows `frontend_build_id`/`frontend_build_timestamp` separately
  from backend build metadata; Data Integrity shows gaps/validation/readiness
  rows. 390px default Operations tab overflow fixed (log rows) and all
  Operations tabs are checked at 390.
* **Performance / coalescing**: `TTLCache.get_or_set` is single-flight (leader
  computes once, concurrent same-key followers wait and reuse; `coalesced`
  stat); `/accounts` is cached like `/overview` and `/health`; React Query
  retry reduced to 1. Web ops API source labels no longer expose `.sqlite`
  filenames and all ops GETs create no files/directories.

## 7. Run Manifest / Version Provenance / Runtime Export — code complete

`src/quantlab/operations/run_manifest.py`: immutable manifests under
`artifacts/run_manifests/`, append-only updates, `versions` block separating
task/data/report/service versions. Hooks: daily `_post_run`, V3 daily observation
generate/evaluate, AI Assistant/Research job success/failure. Historical
`daily_runs` rows inferred as `inferred=true`, `task_execution_version=UNKNOWN`
(with evidence); V3 observation rows use recorded `code_version` hash labelled
`RECORDED`. Real data exposes **5 inferred manifests**: 3 daily runs (task
execution version `UNKNOWN`, evidence recorded) + **2** daily observation
manifests (`daily_observation_2026-12-30` EVALUATED,
`daily_observation_2026-12-31` FROZEN; `RECORDED` code hash). Historical
inferred manifests set `execution_model_version="UNKNOWN"` and `strategy_version`
from recorded rows only (`null` for daily runs with `input_snapshot.protocol`
preserved); they never assert current execution/strategy versions. AI/Research
job manifests cover success/failure/cancel/interrupt with
`run_type=RESEARCH_JOB` for research/backtest/factor/autonomous/replication jobs
and `AI_ASSISTANT_JOB` otherwise; daily manifest `output_artifacts` lists only
actual outputs and audit issues populate warnings.

Runtime Export: v1 `latest.json` keeps its 26-item contract; versioned
`summary_v2.json` carries runtime identity/consistency, two-track forward
summary (including live missed-schedule counts), derived benchmark restatement
fields and run manifests headline; `verify_runtime_export` passes with 0 banned
hits (no paths/SQLite/tickers/holdings/secrets). `docs/runtime` was refreshed
at clean commit `ebf03f15d78c` (`CONSISTENT`; docs/evidence commit follows with
identical code), and
same-day `daily/2026-12-31.*` is refreshed in place while older days
(`2026-12-30`, screenshots) remain untouched — documented design choice
(current-day snapshot, not append-only per day). A further refresh is expected
after merge/final deploy.

## 8. Isolated Deployment Verification — complete

Isolated temp artifact copies + ports 8790 (real data read-only) and 8792 (DEMO)
used throughout; production 8787 was never stopped/restarted and production data
was never written. See `RUNTIME_OPERATIONS.md` for exact commands.

## 9. Real AI Assistant Acceptance (10 questions, real Claude Code over live HTTP) — complete

Script: `scripts/phase83_2_ai_acceptance.py` against live isolated server
`127.0.0.1:8790`; real `claude_code` adapter (no mock); fresh session per
question; no hardcoded answers. Results:
`docs/acceptance/phase8_3_2_ai_acceptance.{json,md}`.

Run environment: isolated clean deploy on commit `ebf03f15d78c`
(`rel_ebf03f15d78c_8e6d4e08_1f7b0cd2`), loaded `0.1.0+ebf03f15d78c`,
process-start/source/frontend all `ebf03f1…`, `CONSISTENT`; the isolated server
read a temp copy of production paper/forward/backups/logs (production DBs
never opened writable); the worktree stayed clean throughout (outputs written
to temp files first, then copied).

Summary: **10/10 answered**, **10/10 with real tool calls**, **43 total tool
calls**, median elapsed **24.84 s** (range 6.99–37.87 s). Tools included
`get_runtime_identity`, `get_daily_operations`, `get_run_manifests`,
`get_benchmark_check`, `get_data_integrity`, `get_account_summary`,
`get_account_daily_pnl`, `get_forward_summary`, `get_forward_quality`,
`get_forward_observations`, `get_pipeline_status`, `get_system_health`,
`get_data_quality`, `get_execution_parity`.

Spot-check of accuracy (paraphrased; verbatim in JSON/MD):
1. Runtime: reported loaded `0.1.0+ebf03f15d78c`, process-start/source/frontend
   commit all `ebf03f15d78c`, `CONSISTENT`, `restart_required=false`; last
   daily run code version honestly `UNKNOWN` (not inferred from the running
   process).
2. 12-31 settlement: code/engine version `UNKNOWN` (run manifest inferred, no
   recorded evidence), while `day_forward_paper_20261231`
   (`COMPLETED_WITH_WARNINGS`, 17/17 steps), data version `dv_3d1780008440`,
   config hash and `THEORETICAL_OPEN_V2` are recorded.
3. CSI500 difference: explained 12-30 `1.000000` placeholder omitted first-day
   matched return; derived v2 12-31 cumulative +2.5369% vs stored +2.1064%
   (12-30 derived 1.004216).
4. Seven accounts two-day cumulative −8,600.44 CNY (−0.123%) vs CSI500
   +2.5369% → underperformed; notes reconciliation ERROR and excess not
   publishable.
5. Unattended automation: **not implemented** — scheduler `NOT_INSTALLED`
   (installed/enabled false), last trigger `cli_daily_run`; the configured
   schedule is quoted as all six slots `16:30, 17:00, 17:30, 18:00, 19:00,
   20:00` CST (no false config-mismatch claim; compaction preserves complete
   scheduler lists).
6. Forward: separated Track A legacy (`forward.sqlite`: 18 frozen, 9
   TRUE_PROSPECTIVE / 9 BACKFILLED, 14 evaluated, 4 partial, 6 valid realised
   returns) from Track B V3 (`daily_observation/daily.sqlite`: 18 frozen all
   TRUE_PROSPECTIVE, 9 evaluated / 9 pending).
7. 12-31 frozen V3 observations: target 2027-01-04, 9 frozen, 0 evaluated,
   9 pending, `PERSISTENCE_CONFIRMED_V3`; evaluate after 2027-01-04 data and
   daily pipeline.
8. Data-trust issues listed: 217 registered gaps, validation 6 failed /
   7 passed-with-warnings, readiness READY, benchmark placeholder restatement,
   parity PARTIAL, early forward sample/confirmation gaps, exploratory history.
9. No market data tomorrow: 2027-01-01 is not a trading day → calendar skip
   (`SKIP_NOT_TRADING_DAY`); nothing auto-triggers because the scheduler is not
   installed; a manual trading-day run with missing data goes through the
   readiness gate/retry path with no fabricated predictions; quotes the six
   configured retry slots.
10. Restart/manual items: no restart required (`CONSISTENT`); scheduler not
    installed (owner authorization needed); reconciliation ERROR (11 benchmark
    restatement errors, 0 accounting); historical run code version unknown.
Known caveat: model answers can contain minor wording issues; they were not
edited and are stored verbatim (secrets/paths scrubbed). Only standalone
6-digit security/index codes (and `sh`/`sz`/`bj`-prefixed codes) are redacted as
`[REDACTED_SYMBOL]`; decimal NAV/return values, ISO timestamps, git SHAs,
tool-call ids and backup ids are preserved. The exporter applies the same
redaction on future runs and `--resanitize-existing` regenerates existing files
without calling the model.

## 10. Visual QA & Playwright — complete

`web/e2e/capture_phase832.mjs`: **31 unique screenshots, 56 checks, 0 failures**,
zero horizontal overflow across 390/1280/1440/1920, zh/en, light/dark, all
Operations tabs checked at 390, reason popovers opened on every clickable badge
and asserted inside the viewport (including right-edge badges at 1440/390), and
no `[object Object]` on DEMO overview / real operations. Captured on the clean
isolated deploy of commit `ebf03f15d78c` (worktree clean throughout).
Gallery: `docs/PHASE8_3_2_GALLERY.md`; report:
`docs/screenshots/phase8_3_2/_capture_report.json`.

## 11. Tests & regression evidence

* Backend: `ruff check .` clean; `pytest` **678 collected → 676 passed, 2 skipped**
  (re-run on 2027-01-01 after the round-3 wall-clock fix: 265.12 s; baseline 630
  passed / 2 skipped + 46 tests in
  `tests/unit/test_phase8_3_2_runtime_ops.py`). `scheduler_status(..., now=...)`
  accepts an injected time so scheduler/health read-only tests are deterministic
  regardless of wall clock/holiday. New tests cover eager startup
  capture/real Git HEAD moved after start, dirty-at-start, process/frontend
  version mismatch, deploy dry-run/lock/active-job refusal/failure rollback/
  rollback dry-run/active-job rollback block/unmanaged rollback preflight/
  snapshot-previous/deterministic release+idempotent no-op, strict uv/console
  process detection, read-only no-dir creation (CLI + Web GETs), scheduler
  dry-run/refusal/label validation/timeout/log rotation/status, waiting→completed
  backup+manifest update, benchmark derived consistency, Overview derived KPIs/
  series, PAPER contract Web-vs-authority, digest derived benchmark,
  reconciliation accounting-vs-benchmark-restatement classification, legacy/V3
  forward separation + settings-only missed cadence, historical placeholder
  restatement, job manifest types/cancel/interrupt, runtime export
  sanitization/v2 summary, Web ops endpoints/CLI, cold benchmark-check smoke
  timeout, (C fixes) ticker redaction preserving decimals/SHAs/timestamps, and
  (round-2) read-only PaperStore for scheduler/health, preserved-snapshot
  rollback target + unmanaged restore, configs fingerprint, manifest dedupe,
  snapshot build-info preservation, and model-result compaction preserving all
  six scheduler slots with explicit truncation sentinels.
  Clean isolated deploy at final round-2 commit `ebf03f15d78c`
  (`rel_ebf03f15d78c_8e6d4e08_1f7b0cd2`) returned `DEPLOYED`, `CONSISTENT`
  (process-start/source/frontend all `ebf03f1…`), database bytes unchanged,
  rollback target available; earlier review-fix deploys (`d578178`, `a3bf75e`,
  `9126ee8`, `1c74197`) also verified idempotent no-op/consistency.
* Frontend: `npm run typecheck` clean, `npm run lint` 0 errors (pre-existing
  warnings only), `npm test` **59 passed** (13 files; 50 baseline + 9 new/updated
  ops/status/popover/demo tests), `npm run build` succeeds (production bundle
  at the final review commit), Playwright E2E **28 passed**, visual QA capture
  refreshed on the clean final commit: **31 unique screenshots / 56 checks /
  0 failed**, zero overflow, popover-in-viewport and no-`[object Object]`
  checks; Playwright E2E **28 passed**.

## 12. Evidence separation, protection & unresolved risks

* **Read-only paths leave production artifacts untouched**: `ops doctor/status/
  verify/deploy --dry-run`, manifest/backup/scheduler read APIs and Web ops GETs
  no longer create `deployments/`, `run_manifests/`, `backups/` or
  `paper/scheduler/`. Empty `run_manifests/` and `deployments/releases/` dirs
  created earlier by the buggy read paths in production artifacts were removed
  (rmdir-if-empty); no user data/DB file touched.
* **docs/runtime snapshot honesty**: committed export generated at clean commit
  `ebf03f15d78c` on the isolated deploy (clean tree during export); same-day
  2026-12-31 snapshot refreshed in place, earlier days unchanged.
* **Historical data protected**: production `artifacts/paper/paper.sqlite`
  (`1a930e74e9dc8cee…`, mtime 2026-12-31 18:32:37), `artifacts/forward/forward.sqlite`
  (`a08bc81a57823d5a…`, 18:32:22), `artifacts/paper/daily_observation/daily.sqlite`
  (`840ccabd59aa84de…`, 18:32:32) unchanged throughout; production 8787 PID 30465
  (old code `9001082`) untouched.
* **Real 2026-12-31 reconciliation is ERROR (truthful) with separated flags**:
  the immutable original ledger stored legacy placeholder-contaminated
  B001/B002 NAV/PnL and paper `benchmark_nav` (e.g. 1.021064 vs derived
  1.025369). Independent reconciliation keeps all **11 errors** (B001/B002:
  DAILY_PNL_ROLLFORWARD + BENCHMARK_NAV_VS_DERIVED; P001–P007:
  BENCHMARK_STORED_MISMATCH) and truthfully reports `level=ERROR`,
  `status=FAIL`, `ok=false`; nothing was suppressed or rewritten. Classification
  separates `accounting_ok=true`, `n_accounting_errors=0` from
  `benchmark_restatement_ok=false`, `n_benchmark_restatement_errors=11`
  (benchmark-account NAV/PnL restatement is benchmark restatement, not cash/
  ledger failure). `publishable_absolute=true`, `excess_publishable=false`,
  `paper_accounts_ok=true`; per-account `accounting_ok`/
  `benchmark_restatement_ok` and `error_classification` are exposed and the Web
  note describes the split accurately. Pipeline no longer blocks PAPER accounts
  solely for benchmark restatement mismatches, while real accounting errors
  (e.g. cash tamper) still block and set `accounting_ok=false` (tested).
* **Historical run code versions are UNKNOWN**: 12-31 simulated accounts were
  settled by the old code path; manifests mark task execution version `UNKNOWN`
  rather than fabricating it.
* **Scheduler remains NOT_INSTALLED / NOT_ENABLED**; unattended operation is not
  yet active. Installing requires explicit owner authorization.
* **Final production 8787 deployment completed by coordinator**: snapshot-previous
  `rel_previous_9001082`, backup `backup_20261231T163808Z_before_phase8_3_2_deploy`,
  `ops deploy --apply` `DEPLOYED` release `rel_12adfb013ff8_42e3d5be_1f7b0cd2`
  (old PID 30465 stopped gracefully; new PID 82024), `ops verify` + deploy verify
  script `ok=true` with DB bytes unchanged and `CONSISTENT`; live browser smoke
  28/28 routes 200/0 overflow across 390/1280/1440/1920; scheduler remains
  `NOT_INSTALLED` (no plist). See `PHASE8_3_2_REVIEW.md` for full records.
* Other unchanged gaps: 2026-12-31 forward evaluation pending data; data gaps
  (217 recorded); Codex sandbox limitations; 2016–2025 exploratory research;
  model answer latency dominated by external LLM.

## 13. Handoff / coordinator actions

1. Run independent reviewers A (Runtime/DevOps), B (Quant/Accounting),
   C (Frontend/AI), D (Data/Security); resolve findings in
   `docs/PHASE8_3_2_REVIEW.md`.
2. Merge to `main`; ensure clean tree; `cd web && npm ci`.
3. Production deploy (first ops deploy has no preserved release yet):
   `uv run quantlab ops snapshot-previous --commit 9001082 --frontend-dist "$HOME/quantlab/web/dist" --apply --json`
   (creates preserved `rel_previous_9001082` from git archive + old built
   frontend; no checkout/reset), then `uv run quantlab ops doctor --json`
   (run from repo root or pass `--data-dir/--artifacts-dir`),
   `uv run quantlab ops deploy --dry-run --port 8787 --json` (must show
   `rollback_target.available=true`), `uv run quantlab backup create --json`,
   `uv run quantlab ops deploy --apply --port 8787 --json`,
   `uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json`.
   Without a snapshot, deploy refuses unless `--accept-no-rollback` is passed
   explicitly (failure then reports `FAILED_NO_ROLLBACK_AVAILABLE`). Rollback/
   restart refuse while active jobs or the daily lock are held.
4. Scheduler installation only with explicit owner authorization (dry-run shown;
   `QUANTLAB_ALLOW_TIMER_INSTALL=1 ... install --apply`, then `enable --apply`).
