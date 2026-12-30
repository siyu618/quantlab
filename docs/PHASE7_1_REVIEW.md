# Phase 7.1 Review — PASS after independent rounds 1–3

**Status: PASS (independent round-3 re-review of `a7ec1c5`).** Round-1 independent review of
`dff0e23` returned `FIX REQUIRED` (`/tmp/phase7_1_independent_review.md`); P0-1, P1-1..P1-4
and actionable P2s were fixed (`724198d`, `3f51dc8`, `b396d9f`). Round-2 independent review
of `b396d9f` returned `FIX REQUIRED (narrow)` with P0=0, one new P1 (P1-5 coverage-threshold
readiness bypass) and P2-R1..R12 (`/tmp/phase7_1_independent_review_round2.md`); these were
fixed at `a7ec1c5` (`daa7ca1` code). Round-3 independent re-review of `a7ec1c5` returned
**PASS** with P0=0, no remaining P1 (P1-5 FIXED; prior P0-1 and P1-1..P1-4 remain fixed) and
only P2 residual notes (`/tmp/phase7_1_independent_review_round3.md`), including: direct
republish fast path uses lighter validation than audit recovery, `missing_symbols` list still
uncapped on WAITING days, audit orphan recovery can insert a recovered publisher row, and
orphan payload-path fallback edge. Full suite verified by reviewer and coordinator:
**541 passed, 1 skipped**; `ruff check .` clean.

**Coordinator production verification after merge (`main` `a7ec1c5`):** created
`backup_20261230T032316Z_phase7_1_pre_real_run` (manifest `quantlab.backup_manifest.v1`,
20 files, 1,581,012 bytes, forward+paper integrity ok, 18 observations / 9 evaluations /
9 strategies, 9 accounts, 0 orders/trades/positions, 9 paper predictions, 9 legacy
evaluations); `backup verify` ok with no issues; `backup restore --dry-run` ok; isolated
restore drill into `/tmp/quantlab_p71_restore_drill` (`--apply --to`) returned
`drill.ok=true` and all 11 comparisons matched (accounts, cash/positions, orders, trades,
NAV, ledger, daily-run status, forward count/hash/evaluations, 18 payload hashes),
`production_untouched=true`. Refreshed sanitized `docs/runtime/` export + verify ok
(0 banned hits, 9 files, 311,370 bytes, 1 screenshot scanned). Real 2026-12-30 data update
and simulated fills remain pending real market-data publication (clock: 2026-12-30
11:30 CST, market open; no 12-30 bars yet) and are not claimed here.

## Independent review findings — resolution status

| finding | resolution | evidence (tests / artifacts) |
|---|---|---|
| **P0-1 readiness deadlock** | `assess_stock_bars` now classifies absent symbols using actual suspension evidence (`suspensions` + `trading_status_history`) and evidence-based recently-traded non-trading candidates: isolated absences (≤0.5 % of tradeable expected, recent prior bar, no suspension evidence) are reported in `missing_symbols`/`non_trading_candidate_symbols` without fabricating suspension status and no longer block READY; unexplained/stale or mass absences still block PARTIAL. Auto-update now fetches `reference` and `status_snapshot` (st_status/suspensions) alongside stock/index; corporate_actions is refreshed even when core is ready. Production-shaped isolated fixture + WAITING_FOR_DATA recovery tests added. | `test_production_shaped_isolated_missing_symbols_auto_recover`, `test_readiness_*`, `test_corporate_actions_refreshed_when_core_ready`; production read-only check: 2026-12-29 stock_bars READY with 3 reported non-trading candidates, 0 blocking; corporate_actions PARTIAL is refreshed on next update |
| **P1-1 backup legacy manifest** | `verify_backup` detects non-`quantlab.backup_manifest.v1` manifests and returns honest `ok=false`, `legacy_format=true`, `valid_phase7_1_backup=false`, `recovery_ready=false` while still checking available hashes/integrity; no crash. `list_backups`/`backup_status` normalise legacy timestamps and report format. `daily_doctor`/health verify the latest backup rather than checking name only. Restore now rewrites restored forward DB paths, verifies payload file hashes, and refuses production/legacy backups. Docs state production has no valid 7.1 backup yet (coordinator must create one and run an isolated drill). | `test_legacy_simplified_backup_manifest_handled_honestly`, `test_backup_isolated_restore_drill_comparisons` |
| **P1-2 synthetic screenshot mislabelled FORWARD_PAPER** | `docs/runtime/screenshots/dashboard_overview_1440.png` regenerated from the real production paper/warehouse store read-only (`scripts/browser_check_dashboard.py --mode production`; holdings/trades/orders stripped; shows 2026-12-29, 0 orders/trades, PENDING_START, legacy backup). The synthetic mode now labels `SYNTHETIC_TEST` and never writes to docs/runtime. `verify_runtime_export` scans screenshots and every extra file, validates daily JSON top-level allowlist/layer consistency, and rejects unexpected files. | screenshot (253,265 bytes, layer FORWARD_PAPER); `test_runtime_verify_scans_screenshots_extra_files_and_daily_allowlist` |
| **P1-3 real parity & independent L1-L5** | Real 60d (all 7 accounts) and 250d (all 7 accounts) parity ran on isolated copies of the Phase 7 replay DBs with read-only production data; `IndependentSignalBuilder` clean-room recomputes L1-L5 (eligibility, factor formulas, ranking/targets) — 0 divergent days L1-L5 in both windows. First real pre-fix divergences documented (L7 fill/cash reservation; L6 ex-dividend sizing equity inflation). Fresh 60d replay with current code gives before/after metrics; ex-dividend sizing bug fixed in current code. Pre-fix L7 divergence regression test added. | `docs/EXECUTION_PARITY.md` tables; `test_parity_pre_fix_l7_divergence_reproduced`, `test_independent_signal_builder_clean_room_levels`; real result files under `/tmp/p71_parity/` (not committed) |
| **P1-4 real updater retry semantics** | `run_incremental_update` treats returned `partial`/`failed` summaries (and `failed_tasks>0`) as failures, retries with bounded exponential backoff, and honours `retryable=false`. `make_default_updater` converts partial/failed `run_sync_all` summaries to explicit failures and on retries runs `failed_only=True` (per-symbol checkpoint recovery); config errors raise `NonRetryableUpdateError`. | `test_update_result_partial_and_nonretryable_semantics_and_default_updater` |
| P2-1 corporate_actions gating | Step 3 no longer early-returns when core is READY but corporate_actions is PARTIAL: it updates corporate_actions (warning if update fails rather than blocking core). | `test_corporate_actions_refreshed_when_core_ready` |
| P2-2 run status hides reconciliation failures | `_run_one` now promotes `COMPLETED_WITH_ERRORS` step statuses (fixed dict-vs-status bug in the check); `build_run_state` reports blocked accounts/reason; scheduler does not safe-skip COMPLETED_WITH_ERRORS. | `test_pipeline_blocked_reconciliation_rejects_further_settlement`, `test_blocked_run_status_and_health_blocked_reason` |
| P2-3 DST detection | `_resolve_host_timezone` uses explicit name, `TZ`, `/etc/localtime` ZoneInfo or fixed fallback; conversion reports `host_timezone_source`, `dst_checked`, `timezone_reliable`; doctor adds ERROR-severity reliable check. | `test_timezone_default_host_detection_uses_dst_aware_zoneinfo` |
| P2-4 publisher proof/grade/validation | INVALID classification now carries `proof_grade=INVALID` (unconfirmed stays UNVERIFIED); weights validated finite/non-negative/sum≈1; `started_at <= computed_at` checked; forward v3 delegates timing/weight classification to shared `classify_publication`. | `test_publisher_invalid_grade_invariant_weight_validation_and_crash_recovery`; forward v3 tests |
| P2-5 confirmation-file crash window | Orphan confirmation file without publisher row is recovered idempotently with its original confirmation time (never re-sampled/upgraded); unverifiable existing files are refused. | same publisher test (`fault_inject=crash_after_confirmation_file`) |
| P2-6 T+1 impact residual | `net_cash = notional - fees` for unsettled cash/settlement rows (impact embedded in fill price). | `test_t_plus_one_cash_settlement_impact_residual` |
| P2-7 stale_days resume double increment | Step 10 computes stale days from `price_as_of` trading-day distance; resume idempotent. | `test_stale_days_step10_resume_does_not_double_increment` |
| P2-8 verify coverage gaps | verify scans all files recursively (screenshots/extra), daily allowlist/layer consistency, size total includes all files. | runtime verify test above |
| P2-9 stale runtime export | runtime export regenerated after final code commit; screenshot regenerated from real production read-only. | `docs/runtime/latest.json` health/code version; screenshot |
| P2-10 backup observability | health latest_backup includes format + verification; daily_doctor checks valid 7.1 backup separately from legacy pre-backup note. | health/doctor code; backup tests |
| P2-11 doctor freshness/timezone | doctor uses `assess_readiness` (not MAX date) for latest closed day and adds timezone reliability check. | `test_scheduler_doctor_and_status_extended_fields` |
| P2-12 tautological tests | removed `or True` plist check (redirected install path into tmp), removed simulation `SELECT 1` tautology (real AccountService reconciliations), removed pipeline `or True` diagnostics assertion; parity pre-fix test added. | tests above |
| P2-13 delisting haircut | disclosed in `EXECUTION_PARITY.md` / results: default `delisted_haircut=0.0` is optimistic; phase 7 replays used 0. | docs |
| P2-14 protocol payload fields | `protocol_rebalance_config` falls back to per-account frozen specs when legacy protocol lacks top-level fields (source reported); new protocols include top-level fields. | `test_protocol_legacy_fallback_fields_and_catchup_cap` |
| P2-15 WAL sidecar read-only discipline | read-only PaperStore opens with `immutable=1` when WAL is absent/empty; prediction audit CLI opens paper DB read-only; runtime export does not init DataStore. Production content untouched (no writes); read-only export/screenshot regenerated. | code; runtime tests |
| P2-16 operational edges | catch-up capped (`max_catch_up_days=10` default); post-run recovery after crash (`recover_post_run`, CLI gate); calendar expiry returns `SKIP_CALENDAR_EXPIRED`; `next_trigger_after` still weekday-based (holidays gated by calendar). | `test_post_run_recovery_after_crash_and_catchup_gate`, `test_scheduler_gate_calendar_expired` |
| P2-17 restore drill scope | restore rewrites restored DB payload paths, verifies payload hashes in drill, defaults production guard to `~/quantlab/artifacts`. | backup tests |

## Round-2 independent review findings — resolution status

| finding | resolution | evidence |
|---|---|---|
| **P1-5 `_core_ready` accepted PARTIAL ≥98% coverage** | `min_stock_coverage` removed; `_core_ready` now requires `stock_bars`, `index_bars`, `trade_calendar` all `READY`, identical to the readiness status (the evidence-based isolated non-trading candidate rule inside `assess_stock_bars` is the only allowance). No unexplained PARTIAL (including 0.99/0.979 coverage) bypasses the gate or skips refetch; step 4 now emits explicit readiness warnings (isolated absent candidates count, corporate_actions PARTIAL) instead of the false "recorded in step 4" comment. Tests cover 0.99/0.979 PARTIAL rejection, 5-missing-of-700 (coverage 0.9929) blocking with zero trades then updater recovery, 20-missing partial progress saved/resumed without trading, and production-shaped 3/700 evidence READY passing. | `test_p1_5_partial_coverage_is_never_ready_and_blocks_trading`, `test_p1_5_partial_progress_saved_resumable_without_trading`, `test_production_shaped_isolated_missing_symbols_auto_recover` |
| **P2-R1 cross-day `failed_only` updater** | attempt counters keyed by `(day.isoformat(), dataset)` so each new trading day's first attempt is `failed_only=False`; same-day retries still use per-symbol failed-only recovery. | extended `test_update_result_partial_and_nonretryable_semantics_and_default_updater` (day 2 first attempt false) |
| **P2-R2 tautological `retryable`** | default updater now classifies returned failures explicitly: task/partial failures retryable unless summary marks `retryable=false`; unknown status / zero-failure failed status non-retryable. | same test (`retryable=false` summary, unknown status, partial with failed tasks) |
| **P2-R3 INVALID-with-V3 early branch** | `classify_publication` missing-field early return now `proof_grade=INVALID`; added direct test for missing `target_execution_time`. | `test_publisher_missing_timing_grade_invariant_and_orphan_audit_recovery` |
| **P2-R4 orphan confirmation recovery** | Added `recover_orphan_confirmations` / `recover_orphan_confirmation_for_prediction`: validates orphan confirmation file against committed paper prediction payload/hash/confirmed flag/timing, preserves original `persistence_confirmed_at` and stricter classification (never upgrades), inserts publisher row safely; invalid/mismatched files reported not recovered. Wired into `audit_predictions` (default `recover_orphans=True`, result includes `orphan_confirmation_recovery`), `verify_prediction` (detects/report recoverable orphan without mutation), and signal engine existing-prediction skip path. | publisher test above (audit recovers orphan, idempotent second audit, invalid orphan stays UNVERIFIED) |
| **P2-R5 PNG scanning** | Clarified docs: verification scans PNG metadata (`PIL img.info`/text chunks) for banned content; rendered pixel text was visually inspected for the committed production screenshot (no OCR available). Pixel-level OCR remains a disclosed limitation. | `docs/RUNTIME_EXPORT.md` |
| **P2-R6 docs/comment drift** | Fixed test counts (publisher 6, backup 5, runtime 5, etc.), removed false step-4 warning comment, removed undocumented `min_stock_coverage`, updated totals. | docs |
| **P2-R7 WAITING readiness payload bloat** | `assess_stock_bars` keeps full lists capped at 200 entries with explicit count fields; on WAITING/STALE (no rows) days extra symbol lists are empty with counts only (`missing_count_total`, `*_count`). | `test_waiting_day_extra_lists_are_normalized` |
| **P2-R8 parity hygiene** | Docs compact/sanitized (no raw trade rows or large artifacts committed; symbol-level examples reduced to aggregate counts/differences); explicitly note `/tmp/p71_parity` is temporary/uncommitted, `final_60d_C`/`final_after60d_C` supersede stale intermediate `results_60d_C/P002_C.json`, fresh 250d after-fix full replay NOT run, engine-side L1-L5 not recomputed (disclosed), float32 emulation for `float_market_cap` disclosed. | `docs/EXECUTION_PARITY.md` |
| **P2-R9 production 7.1 backup** | Remains a disclosed coordinator prerequisite; legacy backup honestly reported as unverified/not 7.1. | docs |
| **P2-R10 WAL sidecar** | Added shared `read_only_uri` (`immutable=1` when WAL absent/empty) used by `PaperStore(read_only=True)`, runtime export SQLite reads, health forward read, backup source snapshot. Test verifies empty WAL/SHM sidecar mtimes are untouched by read-only open. | `test_readonly_uri_immutable_avoids_wal_sidecar_touch` |
| **P2-R11 CLI post-run recovery unguarded** | `recover_post_run` call wrapped in try/except; failure falls back to skip output with `post_run_recovery_error` instead of raising. | `test_cli_post_run_recovery_failure_falls_back_to_skip` |
| **P2-R12 corporate_actions PARTIAL warning** | Remains explicit: step 4 adds `corporate_actions readiness=PARTIAL (...)` warning and step 3 returns `COMPLETED_WITH_WARNINGS` with explicit warning when the refresh still leaves PARTIAL; readiness overall stays PARTIAL and docs disclose. | `test_corporate_actions_refreshed_when_core_ready`, code |

## Original self-review (pre-independent-review; kept for context)

Scope: reliability of daily operations, execution parity, prediction publication proof,
Track A/B separation, scheduler acceptance, observability, sanitized export, backup/restore,
dashboard overview and Phase 8 readiness.

### Verified by synthetic tests (TEST DATA)

* Readiness per-day/dataset, missing index, partial publication, WAITING vs STALE cutoff,
  invalid/duplicate DEGRADED, cross-year calendar validation, incremental update retries/
  backoff/non-retryable stop/partial resume/audit.
* Four-run WAITING_FOR_DATA recovery, crash/failure resume, missed days, market-close block,
  duplicate trigger lock skip, SQLite busy contention.
* Execution parity reference arithmetic, L1-L10 fixed-signal parity (synthetic), stage
  mutation detection, Experiment B construction parity, pre-fix L7 regression.
* Publisher prospective/backfilled cutoff, look-ahead/missing-data invalid, fault injection
  no-retroactive-upgrade, legacy grades preserved, crash recovery.
* Track A cross-section/full-universe IC/decay/quantiles/stability, frequency modes,
  Track A/B isolation.
* Scheduler timezone conversion, stable deployment path, clean-env probe, dry-run install/
  uninstall, gate states, 13-step isolated simulation.
* Observability run-state/health/trace/logs/exporter, sanitized export allowlist/verify,
  backup snapshot/corruption/restore drill, dashboard overview + web API schemas.

### Residual risks / limitations (honest, updated)

1. **Production 2026-12-30 execution pending**: real 2026-12-30 data/fills/returns did not
   exist during development; coordinator runs recovery after publication. Real backup
   create/verify/restore drill on production also still to be run by coordinator (legacy
   pre-7.1 backup is not a valid 7.1 backup).
2. **Real backtest-engine parity**: paper-side L1-L10 parity is exact (fresh after-fix 60d
   all accounts identical); engine-side L1-L5 values are not in the preserved Phase 7
   comparison artifact so exact engine L1-L10 was not recomputed. The 60d P001 residual gap
   is unchanged by the execution fix (P001 had no partial/ex-date orders); documented
   protocol differences remain (factor/window, sizing/sequence, rounding, dividend-vs-adj,
   rejection policy).
3. **250d after-fix fresh replay**: parity was run on both pre-fix 60d/250d replay copies;
   fresh after-fix replay was run for 60d (all accounts). Fresh 250d full replay was not
   re-run (runtime cost; pre-fix 250d parity plus 60d before/after plus synthetic regression
   evidence cover the fixes).
4. **Scheduler on DST host**: explicit conversion reports `timezone_reliable=false` and
   doctor fails reliability when the host zone has DST; a wrapper/generation step would be
   needed on such hosts. Host here is CST.
5. **Network probe**: doctor does not call external networks.
6. **Backup scope**: paper/forward/publisher snapshot + referenced forward payloads; large
   replay/research artifacts are not included.
7. **Web API**: read-only Python contracts only; no HTTP server added.
8. **Delisting haircut default 0.0** is optimistic and disclosed.
