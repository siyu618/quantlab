# Phase 7.1 Review — PROVISIONAL (independent review findings incorporated; re-review pending)

**Status: PROVISIONAL.** The first independent review of commit `dff0e23` returned
`FIX REQUIRED` (report: `/tmp/phase7_1_independent_review.md`). Findings P0-1, P1-1..P1-4
and the actionable P2s were addressed in the follow-up commits on this branch (see table
below). This document remains **provisional until the independent reviewer re-reviews the
fixed branch and confirms the resolutions**. The earlier self-review text is retained after
the resolution table so that the scope and residual risks stay visible.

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
