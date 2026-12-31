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
* `sanitize_runtime_identity` strips executable/repo/release paths; Web and
  Runtime Export contain no `/Users/` paths.
* `last_daily_run_commit` on real data is `UNKNOWN (UNKNOWN)` with evidence —
  historical `daily_runs` rows never stored a code version and are not
  backfilled from the current service version.

## 2. Unified Deployment & Service Management — code complete + isolated apply/rollback

Implemented `src/quantlab/operations/deployment.py` and CLI
`quantlab ops status|doctor|verify|deploy|restart|rollback` (dry-run default).

Isolated verification (temp artifacts copy, production `data/` read-only):
* `ops deploy --dry-run`: `DRY_RUN_OK` on clean fixture; blocked on uncommitted
  changes unless explicit `--allow-dirty`; blocked by held deploy lock; blocked
  by active `RUNNING` job in `assistant.sqlite`; foreign port blocked.
* Real isolated deploy on `127.0.0.1:8790` (`--allow-dirty` branch build):
  `DEPLOYED`, candidate smoke on isolated free port passed (`healthz`,
  `runtime_identity`, `release_id_match` via `deploy_id`, `api_forward`,
  `api_benchmark_check`, `frontend_index`).
* Second deploy over running service: `STOPPED_GRACEFULLY` previous PID,
  `previous_release_id` preserved, new release `DEPLOYED`.
* `ops rollback --dry-run` → `DRY_RUN_OK`; `ops rollback --apply` →
  `ROLLED_BACK` / `RESTORED_PREVIOUS_RELEASE`; redeploy latest → `DEPLOYED`.
* `ops verify --port 8790` → `ok=true` (`service_listening`, `service_is_quantlab`,
  `runtime_api_reachable`, `local_consistent`, `smoke_ok`).
* Failure rollback covered by unit test (`FAILED_ROLLED_BACK`, previous release
  restored, candidate tested on isolated port); process detection test proves a
  shell command mentioning `web` is never mistaken for a server and current
  process/parent are always excluded (fixed a real self-stop bug found during
  isolated testing).
* Loopback HTTP probes bypass system HTTP(S)/SOCKS proxies.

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
* Historical placeholder rows preserved: 4 rows (B001/B002 × 2026-12-30 and
  2026-12-31) with explicit `ORIGINAL_STORED_NAV_PLACEHOLDER` restatement reason;
  original `nav_history` bytes unchanged.
* Unit tests prove `derived_nav` equals `benchmark_cumulative_nav` exactly and
  differs-path restatement triggers when stored != derived.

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
* Legacy `forward audit` missed schedule now uses per-account rebalance cadence
  (`weekly:5` in production accounts) and reports `n_missed_recent=0` for
  genuine expected targets; daily cadence belongs only to the V3 track.

## 5. Daily Automation Scheduler & Backup — code complete + dry-run verified

`quantlab ops scheduler status|install|uninstall|enable|disable|logs` reuses
`paper/scheduler.py`/`operations/automation.py`; `launchd_state()` read-only
lookup; install/enable/disable dry-run by default and refuse without
`QUANTLAB_ALLOW_TIMER_INSTALL=1` + `--apply`. Live status on isolated real server:
`scheduler_installed=false`, `scheduler_enabled=false`,
`scheduler_state=NOT_INSTALLED`. No permanent launchd plist/job was installed or
enabled (verified `NOT_INSTALLED`; tests use temp `HOME`).

Daily flow backup integration: `_post_run` now creates an idempotent
`backup_daily_<YYYYMMDD>` backup (second call same day → `ALREADY_EXISTS`,
`idempotent_skip=true`), and writes a run manifest. Existing Phase 7.1
single-instance lock, duplicate-trigger `DUPLICATE_SKIPPED`, recovery/catch-up,
holiday skip, waiting-for-data gates and log rotation tests continue to pass;
new tests cover lock duplicate/reuse after release and post-run backup
idempotency + manifest.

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
  abnormal state badges show reasons, no keys/private paths.

## 7. Run Manifest / Version Provenance / Runtime Export — code complete

`src/quantlab/operations/run_manifest.py`: immutable manifests under
`artifacts/run_manifests/`, append-only updates, `versions` block separating
task/data/report/service versions. Hooks: daily `_post_run`, V3 daily observation
generate/evaluate, AI Assistant/Research job success/failure. Historical
`daily_runs` rows inferred as `inferred=true`, `task_execution_version=UNKNOWN`
(with evidence); V3 observation rows use recorded `code_version` hash labelled
`RECORDED`. Real data exposes 3 inferred daily runs (UNKNOWN) + 4 inferred daily
observation manifests (RECORDED/EVALUATED/FROZEN).

Runtime Export (`docs/runtime` refresh pending final commit; unit test verifies):
43 allowlisted items including runtime identity/consistency, two-track forward
counts, benchmark restatement fields; `runtime_identity`, `forward_tracks`,
`derived_benchmark` sections; `verify_runtime_export` passes with 0 banned hits
(no paths/SQLite/tickers/holdings/secrets).

## 8. Isolated Deployment Verification — complete

Isolated temp artifact copies + ports 8790 (real data read-only) and 8792 (DEMO)
used throughout; production 8787 was never stopped/restarted and production data
was never written. See `RUNTIME_OPERATIONS.md` for exact commands.

## 9. Real AI Assistant Acceptance (10 questions, real Claude Code over live HTTP) — complete

Script: `scripts/phase83_2_ai_acceptance.py` against live isolated server
`127.0.0.1:8790`; real `claude_code` adapter (no mock); fresh session per
question; no hardcoded answers. Results:
`docs/acceptance/phase8_3_2_ai_acceptance.{json,md}`.

Summary: **10/10 answered**, **10/10 with real tool calls**, **40 total tool
calls**, median elapsed **28.82 s** (range 9.55–36.47 s). Tools included
`get_runtime_identity`, `get_daily_operations`, `get_run_manifests`,
`get_benchmark_check`, `get_data_integrity`, `get_account_daily_pnl`,
`get_forward_summary`, `get_forward_quality`, `get_pipeline_status`,
`get_system_health`, `get_data_quality`, `get_execution_parity`.

Spot-check of accuracy (paraphrased; verbatim in JSON/MD):
1. Runtime: reported loaded `0.1.0+4fd322309112`, commit == Git HEAD,
   `CONSISTENT`, and explicitly noted dirty isolated build.
2. 12-31 settlement: stated code commit is `UNKNOWN` (run manifest inferred, no
   recorded evidence), but execution model `THEORETICAL_OPEN_V2`, protocol,
   config hash and data version are recorded.
3. CSI500 difference: explained 12-30 `1.000000` placeholder omitted first-day
   matched return; derived v2 12-31 cumulative +2.5369% vs stored +2.1064%;
   single-day returns match.
4. Seven accounts two-day cumulative −0.1229% vs CSI500 +2.5369% → underperformed.
5. Unattended automation: **not implemented** — scheduler not installed/enabled;
   manual `cli_daily_run` triggers.
6. Forward: separated Track A legacy (18 frozen, 9 TP / 9 BACKFILLED, 14 eval,
   4 partial, 6 valid returns) from Track B V3 (18 frozen, 9 eval, 9 pending).
7. 12-31 frozen V3 observations evaluate on 2027-01-04 after data lands.
8. Data-trust issues listed: tiny sample, confirmation gaps, placeholder history,
   unused/uncertain data gaps, historical research exploratory.
9. No market data tomorrow: 2027-01-01 is not a trading day → calendar skip;
   trading-day missing data → readiness gate/retry, no fabricated predictions.
10. Restart/manual items: scheduler not installed; historical run code version
   unknown; placeholder ledger rows; workspace dirty build (isolated).
Known caveat: model answers can contain minor wording issues; they were not
edited and are stored verbatim (secrets scrubbed).

## 10. Visual QA & Playwright — complete

`web/e2e/capture_phase832.mjs`: **30 unique screenshots, 31 checks, 0 failures**,
zero horizontal overflow across 390/1280/1440/1920, zh/en, light/dark.
Gallery: `docs/PHASE8_3_2_GALLERY.md`; report:
`docs/screenshots/phase8_3_2/_capture_report.json`.

## 11. Tests & regression evidence

* Backend: `ruff check .` clean; `pytest` **648 collected → 646 passed, 2 skipped**
  (baseline 630 passed / 2 skipped + 16 new tests in
  `tests/unit/test_phase8_3_2_runtime_ops.py`). New tests cover process/frontend
  version mismatch, Git HEAD change after process start, deploy dry-run/lock/
  active-job refusal/failure rollback/rollback dry-run, strict process detection,
  scheduler dry-run/refusal + lock idempotency/recovery, backup+manifest
  idempotency, benchmark derived consistency, legacy/V3 forward separation and
  missed cadence, historical placeholder restatement, runtime export
  sanitization/v2 summary, Web ops endpoints/CLI.
* Frontend: `npm run typecheck` clean, `npm run lint` 0 errors (pre-existing
  warnings only), `npm test` **55 passed** (50 baseline + 5 new ops panel tests),
  `npm run build` succeeds (production bundle + `build-info.json`), Playwright
  E2E **28 passed** (baseline), visual QA capture **30 unique screenshots / 31
  checks / 0 failed**.

## 12. Evidence separation, protection & unresolved risks

* **Historical data protected**: production `artifacts/paper/paper.sqlite`
  (`1a930e74e9dc8cee…`, mtime 2026-12-31 18:32:37), `artifacts/forward/forward.sqlite`
  (`a08bc81a57823d5a…`, 18:32:22), `artifacts/paper/daily_observation/daily.sqlite`
  (`840ccabd59aa84de…`, 18:32:32) unchanged throughout; production 8787 PID 30465
  (old code `9001082`) untouched.
* **Real 2026-12-31 reconciliation is ERROR (truthful)**: the immutable original
  ledger stored legacy placeholder-contaminated B001/B002 NAV/PnL and paper
  `benchmark_nav` (e.g. 1.021064 vs derived 1.025369). Independent reconciliation
  reports these mismatches as errors; nothing was suppressed or rewritten.
  Derived benchmark v2 is authoritative for display/excess; original rows stay
  immutable. This is a known ledger-restatement issue, not a hidden failure.
* **Historical run code versions are UNKNOWN**: 12-31 simulated accounts were
  settled by the old code path; manifests mark task execution version `UNKNOWN`
  rather than fabricating it.
* **Scheduler remains NOT_INSTALLED / NOT_ENABLED**; unattended operation is not
  yet active. Installing requires explicit owner authorization.
* **Final production 8787 deployment pending coordinator** after review/merge;
  this branch only deployed to isolated 8790/8792.
* Other unchanged gaps: 2026-12-31 forward evaluation pending data; data gaps
  (217 recorded); Codex sandbox limitations; 2016–2025 exploratory research;
  model answer latency dominated by external LLM.

## 13. Handoff / coordinator actions

1. Run independent reviewers A (Runtime/DevOps), B (Quant/Accounting),
   C (Frontend/AI), D (Data/Security); resolve findings in
   `docs/PHASE8_3_2_REVIEW.md`.
2. Merge to `main`; ensure clean tree; `cd web && npm ci`.
3. Production deploy: `uv run quantlab ops doctor --json`;
   `uv run quantlab ops deploy --dry-run --port 8787 --json`;
   `uv run quantlab backup create --json`;
   `uv run quantlab ops deploy --apply --port 8787 --json`;
   `uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json`.
4. Scheduler installation only with explicit owner authorization (dry-run shown;
   `QUANTLAB_ALLOW_TIMER_INSTALL=1 ... install --apply`, then `enable --apply`).
