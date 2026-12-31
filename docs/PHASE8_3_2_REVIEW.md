# Phase 8.3.2 Review — Draft (independent review A–D PENDING)

Status: **implementation worker self-review complete; independent reviewers
A (Runtime/DevOps), B (Quant/Accounting), C (Frontend/AI), D (Data/Security)
pending coordinator dispatch.** This draft records the implementation worker's
own verification and known residual risks; it is NOT an independent PASS.

## Scope reviewed by implementer

* Runtime identity process-start capture vs source HEAD vs frontend build;
  consistency states; health lazy-git fix; `ops version|doctor`.
* Deployment flow: dry-run, clean-tree guard, deploy lock, active-job/daily-lock
  refusal, foreign-port refusal, candidate smoke on isolated port, graceful
  SIGTERM stop (verified QuantLab `web` CLI only), preserved-release rollback
  without git reset, restart, verify; loopback proxy bypass.
* Benchmark authority: single canonical resolver reuse, restatement fields,
  capital-weighted aggregate daily return consistency across Web/CLI/tools/export.
* Forward summary: two independent tracks counted separately, legacy audit
  missed judged by weekly rebalance cadence, V3 daily observations visible.
* Scheduler ops CLI dry-run/refusal, `launchd_state`, daily backup + run manifest
  integration, single-instance lock idempotency/recovery.
* Web operations center / health / notifications panels; zh/en i18n; responsive
  visual QA 390/1280/1440/1920; dark & English.
* Run manifests immutability/inferred historical provenance; runtime export
  allowlist/sanitization; production DB protection.

## Self-review findings fixed during implementation

| # | Finding | Severity | Resolution |
|---|---|---|---|
| 1 | Deployer process matcher treated any command line containing `web` as a QuantLab web server; a shell running `ops deploy --port … && cd web` was SIGTERM'd during isolated testing (exit 144, stopped own shell + server). | P0 (local safety) | `is_quantlab_web_command` now requires the CLI subcommand immediately after global options to be exactly `web`; current process and parent are always excluded; unit test added (`test_quantlab_web_process_detection_is_strict_and_never_matches_shell_or_self`). Verified subsequent deploy stopped only the real server PID. |
| 2 | Loopback HTTP probes went through system HTTP(S)/SOCKS proxy env (`HTTP_PROXY`, `ALL_PROXY`), so candidate health polling always timed out. | P1 | Deployment HTTP helpers use `ProxyHandler({})` opener for loopback only. |
| 3 | Runtime smoke `release_id_match` relied on `release_dir`, which is stripped by sanitization before Web/API exposure. | P1 | Smoke compares `deploy_id` (retained) or release dir name; verified on isolated deploy. |
| 4 | Active-jobs check queried non-existent `created_at` column on `assistant.sqlite.jobs`. | P1 | Uses `submitted_at` (or `created_at` fallback) from `PRAGMA table_info`. |
| 5 | Rollback/restart did not propagate `QUANTLAB_SOURCE_ROOT` so restored release reported `UNKNOWN` consistency. | P2 | Restore/restart derive workspace root from release `source_repo` or repo default. |
| 6 | Web benchmark aggregate daily return used `daily_pnl / initial_capital`, inconsistent with capital-weighted portfolio return for day 2 (`0.4233%` vs `0.4257%`). | P1 (Quant) | Aggregate uses `total_equity_t / total_equity_{t-1} − 1` with explicit basis; matches benchmark authority and overview/tools/export. |
| 7 | English topbar overflowed 44px at 1440 due to detailed status block breakpoint; freshness label still required at 1440 by existing E2E. | P2 | Detailed block moved to ≥1540px; compact freshness + date block (ordered first) used at 1280–1539; E2E 28/28 pass and capture overflow 0. |
| 8 | TrackCard long `data_version` list wrapped/overflowed; legacy provenance rendered raw JSON. | P2 | `break-all` + concise frozen counts on provenance badges. |
| 9 | DEMO overview/forward summary lacked embedded two-track data → new panels absent in DEMO. | P2 | DEMO responses include synthetic two tracks labelled `SYNTHETIC_DEMO`. |

## Independent review checklist for A–D

### A — Runtime / DevOps
* `runtime_identity` process capture really immutable; no lazy git; states
  correct for dirty/source-ahead/frontend mismatch/diverged.
* Deploy flow never stops non-QuantLab process; lock; active job refusal; clean
  tree requirement; rollback preserves previous release; no git reset/pull;
  candidate isolated; release metadata; runbook commands correct.
* Scheduler dry-run/owner authorization; NOT_INSTALLED truthful.

### B — Quant / Accounting
* Benchmark authority reuses canonical resolver only; placeholder restatement
  correct on real 2026-12-31 (B001 0.986717→1.005853, B002 1.004216→1.025369,
  cumulative +2.536861%, 7 accounts 7,000,000→6,961,765.79→6,991,399.56,
  capital-weighted +0.425665%, excess arithmetic −1.680767% / geometric
  −1.646093%).
* Reconciliation on 12-31 ERROR is truthful due to immutable placeholder-
  contaminated stored rows; confirm no suppression expected.
* Forward counts separation (legacy 18/14/4/6 vs V3 18/9/9) and missed cadence.

### C — Frontend / AI
* Operations/Health/Forward/Overview/Notifications panels accuracy & zh/en/dark;
  screenshots no real holdings/tickers/private paths.
* AI acceptance 10 questions real tool calls (40), answers accurate and honest
  about loaded version (`ebf03f15d78c`, `CONSISTENT`), NOT_INSTALLED, unknown
  historical run version and pending V3 (43 tool calls, median 24.84 s).
* Existing E2E 28 pass; Vitest 57 pass; typecheck/lint/build.

### D — Data / Security
* No production DB writes; hashes/mtimes unchanged; production 8787 untouched.
* Runtime export allowlist/sanitization verify; no paths/secrets/tickers/SQLite.
* Web read-only guarantees unchanged; new endpoints read-only; notifications
  `system_notices` derived without DB writes; loopback only; no broker/live.


## Independent review round 1 (at commit 34bf3f4) — FIX REQUIRED, resolutions

Reviewer A (Runtime/DevOps): 0 P0 / 6 P1 / 13 P2.
Reviewer B (Quant/Accounting): 1 P0 / 3 P1 / 5 P2.
Reviewer D (Data/Security): 0 P0 / 2 P1 / 5 P2.
Reviewer C (Frontend/AI): pending/not yet incorporated at the time of this draft.

| Reviewer finding | Severity | Resolution |
|---|---|---|
| A P1-1 runtime identity captured lazily on first call (old process could report newer HEAD) | P1 | Eager capture at interpreter startup via `quantlab/__init__.py`; real OS process start time (`ps -o lstart`); un-prewarmed subprocess test moves HEAD after start and asserts loaded `c1` + `SOURCE_AHEAD`. |
| A P1-2 rollback ignores active jobs/daily lock | P1 | `rollback` dry-run/apply and `restart` dry-run check `check_active_jobs`; apply blocks `BLOCKED_ACTIVE_JOBS`; deploy re-checks immediately before switch; tests added. |
| A P1-3 `uv run quantlab web` console-script process misdetected as foreign | P1 | `is_quantlab_web_command` recognises `python /venv/bin/quantlab … web`; tests added; shell lines still rejected. |
| A P1-4 / D P1-1 read-only paths create dirs in artifacts | P1 | Pure path helpers for deployment/run_manifest/backup/scheduler; mkdir only in write paths; tests assert no dirs from doctor/status/verify/dry-run/manifest/backup/scheduler reads and all Web ops GETs; production empty dirs removed (rmdir-if-empty). |
| A P1-5 / D daily backup+manifest wrong on WAITING_FOR_DATA / resumed runs | P1 | Backup only after `COMPLETED`/`COMPLETED_WITH_WARNINGS`; waiting marks `SKIPPED_NOT_COMPLETED`; manifest `update=True` on resume preserves original code version and records revision; `daily resume` passes `auto_backup=True`; waiting→completed test. |
| A P1-6 / B first 8787 deploy has no rollback target | P1 | `rollback_target_info` + preflight block for unmanaged running service unless `--accept-no-rollback`; new `ops snapshot-previous --commit … --frontend-dist … --apply` (git archive, no checkout/reset) creates preserved previous release + `previous_release_id`; failure without target reports `FAILED_NO_ROLLBACK_AVAILABLE`; tests + runbook. |
| A P2-1 / D last_daily_run_code_evidence dropped | P2 | Flat `last_daily_run_code_evidence` exposed (real data null + UNKNOWN + evidence); test added. |
| A P2-2 / B P2-2 / D docs manifest counts (4 vs 2; 7 vs 5) | P2 | Docs corrected to 3 daily runs + 2 observation manifests = 5 inferred. |
| A P2-3 inferred manifests assert execution model / misuse strategy_version | P2 | Historical inferred manifests use `execution_model_version="UNKNOWN"`, `strategy_version` recorded-only (`null` for daily runs with protocol in `input_snapshot.protocol`); versions/provenance updated; tests. |
| A P2-4 AI job manifests missed cancelled/interrupted/research type | P2 | Hooks added to cancel paths, subprocess cancel, startup recover (CANCELLED/INTERRUPTED); `RESEARCH_JOB` vs `AI_ASSISTANT_JOB`; test added. |
| A P2-5 `_post_run` audit dead / output_artifacts always all 3 | P2 | Audit issues proven wired to manifest warnings (test); `output_artifacts` lists only actual outputs. |
| A P2-6 timestamp release id not idempotent | P2 | Deterministic content fingerprints in release id + reuse + healthy idempotent no-op (`UNCHANGED_ALREADY_DEPLOYED`); tests. |
| A P2-7 dirty-at-start reported CONSISTENT | P2 | Dirty-at-start → `RESTART_REQUIRED` + warning even if later reverted to clean; test. |
| A P2-8 build branch ignored | P2 | `QUANTLAB_BUILD_BRANCH` honoured; test. |
| A P2-9 runtime_environment heuristic mislabel | P2 | Explicit env default `local`; deployer sets `deployment_local`; test. |
| A P2-10 stale state PID signalled without port check | P2 | Requires live command port == target port. |
| A P2-11 Web ops source labels expose `.sqlite` | P2 | Sanitized source labels across ops/health/forward/operations; test asserts none across 11 GETs. |
| A P2-12 timeout_minutes not enforced / no log rotation test | P2 | SIGALRM timeout in `run_with_lock` + test; log rotation test; scheduler label validation + honest enable/disable status. |
| A P2-13 doctor ok semantics / cwd | P2 | `n_failed`=errors, `n_warnings` added, `ok==n_failed==0`; docs note `--data-dir/--artifacts-dir`. |
| B P0-1 Overview KPIs/series used stored-contaminated benchmark | P0 | Overview series uses derived v2 NAV series (latest-point overwrite removed); cumulative CIs compounded from canonical matched daily returns; stored fallback removed; KPI matches derived (csi +2.5368614%, EW +0.5853117%, relative −2.6597244%/−0.7081747%); tests. |
| B P1-1 forward missed-schedule inert with settings-only store | P1 | `_calendar` builds read-only `DataStore` from settings; real expected targets 9 (legacy)/1 (V3) across Web/AI/export/CLI; future genuine missed test via settings-only store. |
| B P1-2 PAPER restatement contract inconsistent / reason null | P1 | Unified benchmark-level fields (`original_stored_nav`, `derived_nav`, `*_daily_return`, `restatement_reason`, `matched_interval`, `calculation_version`, `benchmark_source`) and separate `account_*` fields in Web/authority/export; shared restatement reasons; consistency test. |
| B P1-3 reconciliation ERROR blocked absolute accounting & note misleading | P1 | Errors kept (11 truthful), classified into accounting vs benchmark-restatement; real data `accounting_ok=true`, `n_accounting_errors=0`, `benchmark_restatement_ok=false`, `n_benchmark_restatement_errors=11`, `publishable_absolute=true`, `excess_publishable=false`, `paper_accounts_ok=true`; pipeline blocks only accounting errors; Web note corrected; cash-tamper and benchmark-mismatch tests. |
| B P2-1 read-only manifest mkdir | P2 | Fixed with pure path helpers. |
| B P2-2 docs counts / audit / placeholders 2 vs 4 | P2 | Docs corrected; `placeholder_rows_count=4` aligned with Web integrity; audit warnings tested. |
| B P2-3 digest Q9 stored B002 daily_return | P2 | `paper/digest.py` uses `benchmark_cumulative_nav`; test asserts derived daily return not stored placeholder. |
| B P2-4 authority unavailable reason / Overview stored fallback / duplicate aggregate calc | P2 | Authority emits `benchmark_reason`/`reason` when unavailable; Overview fallback removed (null + `benchmark_unavailable_reason`); shared `capital_weighted_daily_return()` used by Web and authority. |
| B P2-5 test coverage gaps | P2 | Added Overview KPI/series, PAPER contract, digest, reconciliation classification and settings-only forward schedule tests. |
| D P2-1 real 6-digit tickers in acceptance docs | P2 | Exporter redacts standalone 6-digit security/index codes and `sh`/`sz`/`bj`-prefixed codes as `[REDACTED_SYMBOL]`, while preserving decimal NAV/return values, ISO timestamps, git SHAs, tool-call ids and backup ids (narrowed regex + unit test); `--resanitize-existing` remains available. |
| D P2-2 scheduler label traversal + loose enable/disable status | P2 | Label validation + `REFUSED_INVALID_LABEL`; command-level results + final `launchd_state`; tests. |
| D P2-3 docs stale/no-op assertion | P2 | Docs refreshed; `or True` no-op replaced with real assertions; runtime/data/instruction updates. |
| D P2-4 same-day runtime snapshot refreshed in place | P2 | Documented design choice; older days untouched; snapshot commit disclosed. |
| D P2-5 review-harness production artifacts side effects | P2 | Read paths no longer write; empty dirs created by buggy read paths removed; review server launched separately by coordinator. |

| C P1-1 abnormal statuses not clickable / reconciliation ERROR no reason | P1 | `StatusBadge` now accepts `reason` and renders an accessible clickable popover (role=button, tabIndex, Enter/Space/Escape, aria-expanded, `data-testid=status-badge-clickable/status-reason-popover`); wired to reconciliation ERROR (full reason + error codes + classification note + sample errors), scheduler state, runtime consistency, data-integrity/benchmark status, health areas, Overview accounting/reconciliation/benchmark. `daily_operations` now derives `reconciliation_result.reason` (counts + error codes + classification note + errors sample) and falls back `recent_error` to the reconciliation error when the latest run has no error. Vitest + backend tests added. |
| C P1-2 AI acceptance generated on 4fd3223 dirty tree; Q5 `source_times` contradicted final code | P1 | Round 2: root cause was product compaction silently shrinking lists; fixed (protected scheduler/config lists + inline truncation sentinels + structured fallback) and re-ran the 10 real Claude Code questions on a clean isolated deploy of commit `ebf03f15d78c` (fresh process, clean tree, temp artifacts copy of real data, `CONSISTENT`, loaded `0.1.0+ebf03f15d78c`). Regenerated `docs/acceptance/phase8_3_2_ai_acceptance.{md,json}`: 10/10 answered, 43 tool calls, median 24.84 s; Q5/Q9/Q10 quote all six slots `16:30–20:00`, no false config-mismatch claim. |
| C P2-1 390px overflow on default Operations tab (recent logs row) | P2 | Log-row spans now `min-w-0`/`truncate`/bounded; capture script checks all Operations tabs at 390 (`overflowX=0`) and adds `23-operations-overview-390-demo.png` (31 unique screenshots, 56 checks on final capture, 0 failed). |
| C P2-2 Runtime panel showed backend build id/time instead of frontend build id/timestamp | P2 | RuntimePanel now shows `frontend_build_id` and `frontend_build_timestamp` explicitly, with backend/source build id/time separately labelled; Vitest test. |
| C P2-3 Data Integrity panel missing validation/readiness summary | P2 | Panel now shows gaps total, validation failed / passed-with-warnings, readiness status, expected trading date, missing symbols from `data_quality`; Vitest test. |
| C P2-4 Daily Operations "recent error" silent while reconciliation ERROR | P2 | Derived reconciliation recent error + inline reason/error codes; backend + frontend tests. |
| C P2-5 minor AI answer wording issues | P2 | Re-run on final clean build; verbatim answers recorded (wording caveats disclosed, not edited). |
| C P2-6 cold heavy endpoints slow/not coalesced; concurrent tabs saturate server | P2 | `TTLCache.get_or_set` now single-flight coalesces concurrent same-key cold loads (leader computes once, followers wait/reuse; `coalesced` stat; test with 6 threads → 1 loader call); `/accounts` list cached (ttl 10s, fingerprint-invalidated) alongside `/overview` and `/health`; React Query default retry reduced to 1. |
| C P2-7 worktree drift during review | P2 | Final commit ordering: code commit → clean isolated deploy → acceptance + screenshots + runtime export generated while worktree clean → docs/evidence commit; coordinator final deploy from merged commit. |
| C P2-8 acceptance redaction over-matched decimals, timestamps, SHAs and ids | P2 | Initial ticker regex redacted any 6 digits (corrupting `1.000000` NAVs and fractional seconds); narrowed to standalone/prefixed codes with lookarounds and added unit test; re-ran acceptance and screenshots on a clean deploy of final commit `1c7419751d05`. |

### Independent review round 2 (at commit 7a80804)

Reviewer A: FIX REQUIRED — 0 P0 / 2 remaining P1 / 4 new P2.
Reviewer B: PASS. Reviewer D: PASS (4 residual P2). Reviewer C: pending.

| Reviewer finding | Severity | Resolution |
|---|---|---|
| A P1-4 / D N2 `scheduler_status`→`scheduler_should_run`→`default_paper_store` constructed writable `PaperStore` (mkdir, WAL, schema, commit) creating `paper/paper.sqlite` from `ops scheduler status` / Web `/health` / `/operations/overview` and opening production paper db read-write | P1 | `scheduler_should_run` now opens a read-only `PaperStore` only when `paper.sqlite` exists (pure `default_paper_store_path`), skipping the db entirely when absent; `collect_health` uses `read_only_paper_store`; `scheduler_status` gate same. Tests assert fresh `ops scheduler status`/health creates no `paper/paper.sqlite`/no `artifacts/paper`, chmod-555 artifacts dir raises no PermissionError, existing db bytes + WAL/SHM mtimes unchanged, and Web `/health`,`/operations/overview` do not recreate a removed db. |
| A P1-6 first 8787 deploy rollback target ignored preserved `previous_release_id` while unmanaged service running; deploy step 4 restored nothing; `_extract_release_from_cmd` missed `<release>/web_dist` | P1 | `rollback_target_info` running branch now falls back to `state.previous_release_id` (`preserved_previous_release`) and `prior_snapshot` releases; `_extract_release_from_cmd` recognizes `<release>/web_dist` (both `--frontend-dir X` and `=X`) and nested dirs. Real 8787 preflight check with temp artifacts + preserved snapshot (commit 9001082, real old dist): `rollback_target.available=true`, `source=preserved_previous_release`; test simulates unmanaged running service → snapshot-previous → failed new start → restores snapshot (`FAILED_ROLLED_BACK`, state current = snapshot). |
| A P2-1 `_extract_release_from_cmd` web_dist | P2 | Fixed and unit-tested with actual release path. |
| A P2-2 release fingerprint excluded `configs/` | P2 | `source_fingerprint` hashes `src/` + `configs/`; config-only change yields new release id and copied configs (test). |
| A P2-3 repeated `_post_run`/`recover_post_run` appended duplicate manifest revisions | P2 | `record_run_manifest(update=True)` returns existing manifest (`manifest_reused=true`) when status/end_time/warnings/error/outputs/input_snapshot/code_version unchanged; waiting→completed still appends exactly one revision (tests). |
| A P2-4 `snapshot_previous_release` stamped `build-info.json` into old bundle lacking it | P2 | `create_release(record_build_info=False)` for snapshots preserves copied bundle metadata as-is; no `build-info.json` created for old bundle, `build_id=null`, honest `frontend_matches_commit=false` + warning; original build-info preserved when present (tests). |
| D N1 absolute `/Users/...` paths in RUNTIME_OPERATIONS / RESULTS / CLAUDE.md | P2 | Replaced with `"$HOME/quantlab/web/dist"` in all three docs. |
| D N3 stale `dea5850` export-commit note (RUNTIME_OPERATIONS, RESULTS §7) | P2 | Updated to clean commit `ebf03f15d78c` (docs/evidence commit follows, identical code) after the final evidence refresh. |

Reviewer C (round 2): FIX REQUIRED — 0 P0 / 1 remaining P1 / 3 P2.

| Reviewer finding | Severity | Resolution |
|---|---|---|
| C P1-A acceptance Q5/Q9/Q10 quoted five scheduler slots and `source_times:["16:30"]`; `_compact_result_for_model` silently shrank lists (limits 5/3/1) and health fallback emitted a cut JSON preview built from list-shrunk data | P1 | Compaction now protects scheduler/config slot lists (`scheduler_times_cst`, `next_retry_times_cst`, `source_times`, `times`, `local_times`, `local_start_calendar`) from shrinking; every truncated list carries an inline `… (+N more items truncated)` sentinel (also in bounded pre-step); final fallback is structured JSON (`truncated/original_chars/summary/protected_lists/data_scalars`) with no cut preview. Tests assert real `get_daily_operations` + `get_system_health` tool results preserve all six slots (16:30–20:00) through compaction and that no list is silently shortened. Acceptance re-run on clean deploy of `ebf03f15d78c` (real data copy): 10/10, 43 tool calls, median 24.84 s; Q5/Q9/Q10 quote all six slots with no false config mismatch; 0 bare tickers/paths. |
| C P2-1 status reason popovers overflowed viewport at right-edge badges (1440/390) | P2 | `StatusBadge` popover is `position: fixed` with viewport-clamped left/top (measured after render; flips above if bottom overflow), outside click + Escape close; Vitest test asserts clamped position; capture script opens every clickable badge and asserts popover inside viewport and zero horizontal overflow. |
| C P2-2 DEMO Operations overview rendered `[object Object]` for health sections | P2 | Frontend normalizes object-shaped section states (`v.state`) and DEMO `operations_overview` returns string states like the real API; Vitest page test asserts no `[object Object]`; capture asserts no `[object Object]` on DEMO overview and real operations. |
| C P2-3 Q10 typo "parserity" | P2 | Model output recorded verbatim (not edited); absent in the final clean-deploy re-run. |

### Independent review round 3 (at commit 54be014)

- Reviewer B: **PASS** — no accounting/quant regression; found a wall-clock-dependent
  new test (`test_readonly_scheduler_and_health_never_create_or_write_paper_db`
  hit `SKIP_BEFORE_CLOSE` at 2027-01-01 00:11 CST).
- Reviewer A: product P1-4/P1-6 and all round-2 P2s verified FIXED; only the same
  wall-clock test blocked PASS.
- Reviewer C: **PASS** (P1-A and both popover/DEMO P2s verified live; 31/56/0
  screenshots, Vitest 59, E2E 28).
- Reviewer D: **PASS** (private paths removed, read-only store, sanitized
  acceptance, production untouched; noted the same test flakiness).
- Fix: `scheduler_status` accepts keyword-only `now`; the read-only scheduler/health
  tests inject `FIXED_NOW = 2026-12-31T08:00Z` (16:00 CST trading day) and assert
  `RUN_NEW` on fresh and chmod-555 artifacts dirs; other scheduler/health tests
  audited (existing ones already inject `now` or accept `SKIP_BEFORE_CLOSE`).
  Full pytest re-run at real 2027-01-01 00:17 CST: 676 passed, 2 skipped; ruff
  clean; frontend typecheck/lint clean, Vitest 59.

**Final independent review sign-off (round 3, at `12adfb0`):**
- Reviewer A (Runtime & DevOps): **PASS** — P1-4/P1-6 product fixes verified; P2s fixed; wall-clock test fixed with `now=`/`FIXED_NOW`; merged-main full pytest **676 passed / 2 skipped**, ruff clean.
- Reviewer B (Quant & Accounting): **PASS** — no accounting/quant regression; numbers, two-track forward counts, reconciliation classification and historical DB hashes verified unchanged.
- Reviewer C (Frontend & AI): **PASS** — compaction keeps all six scheduler slots; clean-deploy AI acceptance 10/10, 43 tool calls, median 24.84 s; popovers in viewport; DEMO health sections clean; 31 unique screenshots / 56 checks / 0 failed.
- Reviewer D (Data & Security): **PASS** — private paths removed, acceptance sanitized, read-only paper store, production DBs/sidecars untouched, no launchd, runtime export verify ok 0 banned hits.
- Coordinator merged branch to `main` at `12adfb0`, reran merged-main verification (backend 676 passed/2 skipped, ruff clean, frontend typecheck/Vitest 59/lint 0 errors/89 warnings), and completed the production 8787 deployment (see below).

**Production deployment record:** `ops snapshot-previous --commit 9001082 --frontend-dist "$HOME/quantlab/web/dist" --apply` created rollback release `rel_previous_9001082`; dry-run `DRY_RUN_OK` with `rollback_target.available=true`; safety backup `backup_20261231T163808Z_before_phase8_3_2_deploy` verified; `ops deploy --apply --port 8787` returned `DEPLOYED`/`SUCCESS`, release `rel_12adfb013ff8_42e3d5be_1f7b0cd2`, old PID 30465 `STOPPED_GRACEFULLY`, new PID 82024 healthy/smoke ok; `ops verify` `ok=true`, `verify_phase8_3_2_deploy.py` `ok=true` (DB bytes unchanged, consistency `CONSISTENT`, frontend==backend==`12adfb0`), live `/api/v1/benchmark-check` 200 with derived v2 (P001 1.021064→1.025369 + restatement reason), live `/api/v1/forward` exposes separate `tracks`, scheduler `NOT_INSTALLED`/no plist, no timers installed. Live browser smoke 390/1280/1440/1920 × 7 pages: 28/28 routes HTTP 200, overflow 0, no console errors (3 mobile routes retried once after cold load). If a docs-only evidence commit follows, `ops deploy --apply` is re-run so running commit == main HEAD; functional code remains `12adfb0`.

## Residual risks / known issues

1. **Real 2026-12-31 independent reconciliation reports ERROR** because the
   original immutable ledger stored placeholder-contaminated benchmark NAV/PnL
   and PAPER `benchmark_nav` (stored 1.021064 vs derived 1.025369). This is
   surfaced honestly; a future separately authorized restatement/migration is
   required if a PASS reconciliation is desired without suppressing alerts.
   Classification now separates `accounting_ok=true`, `publishable_absolute=true`,
   `excess_publishable=false`, `n_benchmark_restatement_errors=11`.
2. **Scheduler not installed/enabled**; unattended daily automation is available
   as a runbook but not active (requires owner authorization).
3. Historical daily-run code versions remain `UNKNOWN` (never fabricated).
4. Final isolated real screenshots and AI acceptance were generated on a clean
   isolated deploy of commit `ebf03f15d78c` (`CONSISTENT`, clean tree, real data
   copy); production was deployed from merged `main` `12adfb0`.
5. AI acceptance model answers can contain minor wording inaccuracies; stored
   verbatim (secrets/paths scrubbed, standalone ticker/index codes redacted),
   tool calls are fully recorded.
