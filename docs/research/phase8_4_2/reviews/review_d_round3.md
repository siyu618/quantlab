# Phase 8.4.2 Independent Review D — Round 3

- **Reviewer:** D (read-only; no development context)
- **Worktree:** `<worktree>/phase8-4-2-review-d` @ `402c07adc5f8f757fe0ee2991714a02a2e3cf17c` (round-2 base `218428c`; code commit `7f03246`, docs `402c07a`); worktree clean, no repo/acceptance/production writes.
- **Probes:** all temporary under `/tmp/qr_842_d` (`r3_checks.py`, `r3_checks2.py`, inline checks on read-only copies of `/tmp/ql_accept_842_*`).

## VERDICT: **PASS** (0 P0, 0 P1, 2 documented non-blocking P2 residuals + 1 note)

Round-2 P1 (legacy metadata_hash/content_hash compatibility) is genuinely fixed in code and verified against actual pre-upgrade acceptance workspaces and a new simulated legacy-record test. All round-2 P2s are fixed or documented. No new P0/P1 regression found in the round-3 diff.

## Round-2 finding disposition

| Finding | Status | Verification / evidence |
|---|---|---|
| **D-R2-P1** (P1) legacy `metadata_hash`/`content_hash` compatibility broken (`working_matches_version` false, `factor test`/`run` `E_FACTOR_VERSION_MISMATCH`, restore no fix, re-register conflict) | **FIXED** | Code: scheme-1 `legacy_metadata_hash`/`legacy_effective_content_hash` (`lab/custom_factor.py:410-468`), scheme-2 marker `metadata_hash_version: 2`/`content_hash_version: 2` (`:826-828`), `metadata_hash_matches` accepts current or legacy hash for unmarked records (`:420-449`), `working_matches_version` uses it (`:650-667`), `register_factor` accepts unchanged legacy content hash idempotently (`:764-786`). Independent verification on copied acceptance workspaces (files unchanged): A `amihud_illiq_20@1.0.0`, B `mm_resid_vol@1.1.2` (+ `1.0.2` after restore), C `beta_downside/ordinary/upside@1.0.0`, D `signed_amount_imbalance_20@1.0.1` all have `stored metadata_hash == legacy_metadata_hash(meta)` (and stored content == legacy content), `metadata_hash_matches=True`, `working_matches_version=(True,None)`, `auxiliary_snapshot_mismatches=[]`, idempotent `register_factor` → `created=False` (no conflict), `restore_version` → `working_matches=(True,None)`, approval match found, and runner scheme-2 class metadata hash == expected metadata hash with zero field diffs. Unmarked scheme-2 record created at `218428c` (`r2_env`) also matches and re-registers idempotently. E2E on copied legacy A workspace with synthetic TEST DATA: `run_factor_test` **PASS** (test+smoke executions SUCCEEDED) and `run_custom_factor` completed a new evaluation run (no `E_METADATA_MISMATCH`). Unit test `test_legacy_metadata_hash_scheme_compatibility` passes; docs note migration/limitation (`CUSTOM_FACTOR_SDK.md:84-90`, `CORRECTIONS.md:139-144`). |
| **D-P2-1** (P2) corrupt/truncated parquet raised uncaught `polars` error; manifest sha checked after parse | **FIXED** | `reproduce_factor` now hashes/validates manifest before parsing (`lab/custom_factor_tools.py:1432-1516`); corrupt bytes wrapped. Verified (synthetic r2_env): append-garbage → `DIFFERENT` (`saved_values_sha256_mismatch`, `saved_values_parquet_parsed=False`, parse skipped); truncated with matching meta sha → `DIFFERENT` (`saved_values_parquet_unreadable`, `parse_error=ComputeError: parquet: File out of specification…`); corrupt meta JSON → `MISSING_ARTIFACT` (`saved_values_meta_unreadable`); valid-parquet value tamper with updated sha → `DIFFERENT` (content mismatch); clean → `IDENTICAL`; missing artifact → `MISSING_ARTIFACT`. Test `test_factor_reproduce_manifest_tamper_and_missing_external_artifact` passes standalone (see D-P2-3). |
| **D-P2-2** (P2) prerelease ordering (`2.0.0-rc1` as latest) | **FIXED** | `parse_version_key` rewritten (`lab/custom_factor.py:572-605`): semantic numeric release tuple + prerelease sorts before release. Verified: sorted `['1.0.0+build5','1.2.0','1.9.0','1.10.0','v1.11.0','2.0.0-alpha','2.0.0-beta','2.0.0-rc1','2.0.0']`; `2.0.0-rc1 < 2.0.0`; `1.10.0 > 1.9.0`. Test `test_semantic_version_ordering` passes. |
| **D-P2-3** (P2) manifest/preflight tests failed standalone (module fixture order dependence) | **FIXED** | `_ensure_base_study` added in `tests/unit/test_phase8_4_2_backtest_integration.py:236-248`, used by preflight (`:393`) and manifest (`:811`) tests. Verified standalone: `pytest ...::test_factor_reproduce_manifest_tamper_and_missing_external_artifact ...::test_backtest_preflight_rejects_...` → **2 passed** (15.2 s), no prior test needed. |
| **D-P2-4** (P2) re-validation → identical backtest rerun `E_SPEC_IMMUTABLE` | **Documented (non-blocking)** | Behavior unchanged (latest validation record pinned in spec); documented in `CUSTOM_FACTOR_SDK.md:416-420`, `skills/.../references/workflow.md:96`, `phase8_4_2/lab/cli.py` next_actions, `CORRECTIONS.md`; existing study remains reproducible. Accepted as non-blocking disposition. |
| **D-P2-5** (P2) cache `reproduce --mode cache_verification` raised `CompileError` for missing/corrupt external values | **FIXED** | `engine/registry.py:667-706` wraps cache compile/execute failures and returns structured classification + `reason`/`error_code`/`external_factor_reproduction`. Verified on r2_env: clean `NUMERICALLY_EQUIVALENT` (pre-round-3 baseline report; fresh study `IDENTICAL`), missing values → `MISSING_ARTIFACT` (`E_EXTERNAL_FACTOR_PROVENANCE`, ext `MISSING_ARTIFACT`), corrupt values → `DIFFERENT` (ext `DIFFERENT`), full after restore `NUMERICALLY_EQUIVALENT` ext `IDENTICAL`. Test assertions included in manifest test (passed). |

## Remaining / non-blocking observations

1. **P2 (documented inherent limit, non-blocking):** legacy scheme-1 records do not detect edits to `direction`/`source_type`/`source_reference`/`author_type` until a new version is registered (`CUSTOM_FACTOR_SDK.md:90`, `CORRECTIONS.md:144`, `REVIEW.md` honest limits). Independently confirmed: editing `direction` on copied legacy A/D metadata still yields `metadata_hash_matches=True`. Explicitly disclosed; new scheme-2 records store the marker and detect such edits.
2. **P2 (documented UX interaction, non-blocking):** re-validating an immutable version after a study is registered creates a new latest validation record; re-running an identical `lab backtest run` on the same `research_id` fails `E_SPEC_IMMUTABLE` (record reuse not implemented; use a new `research_id`). Existing study still verifies/reproduces (`validation_records/` immutable). Documented in SDK/workflow/CLI next_actions; verified docs present.
3. **Note (not a defect):** cache verification of studies built before round-3 reports `NUMERICALLY_EQUIVALENT` rather than `IDENTICAL` on this code when the regenerated report payload differs due to code-driven report fields (0 numeric diffs, 0 diffs); a fresh study on current code is `IDENTICAL` (cache) / `NUMERICALLY_EQUIVALENT` (full, external `IDENTICAL`). Classification is honest; baseline bytes unchanged.
4. **Note (no action):** `parse_version_key` ignores SemVer `+build` for precedence but uses raw string tiebreak, so `1.0.0+build5` sorts after `1.0.0` deterministically; harmless.

## New-code regression sweep (touched files)

- Validation placeholder/immutability (`custom_factor.py:1006-1055`, `:836-840`): new factor register leaves no `validation.json` placeholder; first validation writes it (`persisted: true` on disk), re-validation writes new `validation_records/` record and leaves `validation.json` bytes unchanged (verified: markers `2/2`, `legacy_written` true→false, 2 records, bytes identical). Test `test_validation_placeholder_upgrade_and_immutability` passes.
- Auxiliary-snapshot optional semantics (`custom_factor.py:926-978`, `research_execution.py:985-1005`, `custom_factor_tools.py:645-665,966-980`): present-but-changed/extra files → `CONTENT_MISMATCH`/`E_FACTOR_CONTENT_MISMATCH`; absent optional test/reference files are non-blocking. Tests `test_optional_reference_and_test_deletion_and_present_change_mismatch`, `test_blocked_execution_and_aux_snapshot_mismatch`, CLI `test_cli_optional_aux_deletion_and_content_mismatch_consistency` all pass.
- Other touched code inspected (`lab/__init__.py` lazy exports, `storage/metadata.py` read-only WAL snapshot, `engine/executor.py`/`analytics.py`/`study_common.py` horizon quantiles, container runtime/cancel, report excess definition): targeted tests `test_lab_lazy_exports…`, `test_warehouse_metadata_readonly_nonempty_wal_no_sidecars`, `test_late_tail_lookahead…`, `test_container_running_record_runtime_and_cancel`, `test_engine_backtest_report_horizon20_quantiles_and_excess_definition` pass; no P0/P1 issue found.
- P1b preflight/transformations and classification-priority regression tests re-run: **3 passed**.

## Commands run

```bash
cd <worktree>/phase8-4-2-review-d
git log --oneline -6; git diff --stat 218428c..402c07a
git diff 218428c..402c07a -- src/quantlab/lab/{custom_factor,custom_factor_tools,factor_validation,research_execution,custom_factor_backtest}.py src/quantlab/engine/registry.py
.venv/bin/python /tmp/qr_842_d/r3_checks.py     # legacy acceptance copies: matches, restore, register, runner hash, approval
.venv/bin/python /tmp/qr_842_d/r3_checks2.py    # B1.0.2, markers/placeholder, corrupt parquet, cache structured, legacy E2E test/run
.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py::test_factor_reproduce_manifest_tamper_and_missing_external_artifact tests/unit/test_phase8_4_2_backtest_integration.py::test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations -q
.venv/bin/pytest tests/unit/test_phase8_4_2_custom_factors.py -q -k "legacy_metadata_hash or validation_placeholder or optional_reference_and_test_deletion or semantic_version_ordering or immutable_validation_evidence or blocked_execution_and_aux_snapshot_mismatch"
.venv/bin/pytest tests/unit/test_phase8_4_2_custom_factors.py -q -k "lab_lazy_exports or warehouse_metadata_readonly_nonempty_wal or late_tail_lookahead or container_running_record_runtime"
.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "rejected_immutable_spec or transformations_override or priority"
.venv/bin/pytest tests/integration/test_phase8_4_2_cli.py -q -k "optional_aux_deletion or custom_factor_end_to_end or portfolio_backtest_report_reproduce"
.venv/bin/pytest tests/unit/test_phase8_4_2_web.py -q
.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py::test_engine_backtest_report_horizon20_quantiles_and_excess_definition -q
# inline probes: fresh expression custom-factor study cache/full; unmarked scheme-2 record compatibility
```

Results: 2 passed (standalone manifest/preflight); 6 passed (legacy/placeholder/aux/semver/immutable); 4 passed (cross-cutting touched-code); 3 passed (P1b/priority); 3 passed (CLI); 2 passed (web); 1 passed (horizon); independent probes all as reported.

**Verdict: PASS** — blocking P1 from round 2 fixed in code/tests; remaining P2s are documented non-blocking limitations.
