# Phase 8.4.2 Independent Review Round 3 — Reviewer A

- **Reviewer:** independent review A (round 3), read-only
- **Worktree:** `<worktree>/phase8-4-2-review-a` @ `402c07adc5f8f757fe0ee2991714a02a2e3cf17c` (round-2 base `218428c`: `7f03246` code/tests, `402c07a` docs/skills/corrections/review record); worktree clean, no repo/acceptance/production files modified; probes only under `/tmp/qr_842_a/`
- **Scope:** verify round-2 findings A-P1-R1 and A-P2-1..6; check for new P0/P1 regressions in touched code
- **Verdict:** **PASS** — 0 P0, 0 P1, 2 minor non-blocking P2 residuals. Every round-2 finding of Reviewer A is fixed in code/tests and verified by targeted commands/probes.

---

## Commands run (read-only; probes in /tmp/qr_842_a)

```bash
git log --oneline 218428c..402c07a
git diff --stat 218428c..402c07a
git diff 218428c..402c07a -- src/quantlab/engine/executor.py src/quantlab/engine/analytics.py src/quantlab/agent/study_common.py \
  src/quantlab/agent/report.py src/quantlab/lab/factor_validation.py src/quantlab/lab/custom_factor.py \
  src/quantlab/lab/custom_factor_backtest.py src/quantlab/lab/custom_factor_tools.py src/quantlab/lab/research_execution.py \
  src/quantlab/engine/registry.py src/quantlab/lab/cli_custom.py src/quantlab/lab/__init__.py \
  docs/research/phase8_4_2/acceptance_D_novel.md
.venv/bin/pytest -q tests/unit/test_phase8_4_2_backtest_integration.py -k "horizon20 or preflight or missing"   # 3 passed
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py \
  tests/unit/test_phase8_4_2_web.py tests/integration/test_phase8_4_2_cli.py     # 44 passed (18m wall under host contention; exit 0)
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_late_leak.py            # round-2 late-tail leak probe
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_vacuous.py \
  /tmp/qr_842_a/test_vacuous_lookahead.py                                                               # round-1 vacuous probes
python snippet: working_matches_version + legacy/new hashes on /tmp/ql_accept_842_{A,D} (read-only)
```

---

## Round-2 finding dispositions

| Round-2 finding | Severity | Verification / evidence (round 3) | Status |
|---|---|---|---|
| **A-P1-R1** engine backtest report quantile path (`executor.py:1774`) omitted horizon/frequency → `label_horizon != 5` reports said “5d forward returns” and compounded overlapping 20d returns weekly | P1 | `engine/analytics.quantiles` accepts `signal_spacing_days` (`analytics.py:222-238`); `executor.ensure_analytics` now calls `an.quantiles(..., horizon_days=horizon, frequency="weekly", signal_spacing_days=5)` (`executor.py:1774-1777`); `study_common.quantile_analysis` yields actual-horizon note/warning, non-overlapping period metrics, `group_mean_weekly_return=None`; `agent/report.py:209-218` renders `Mean period` + note + warning. New regression test `test_engine_backtest_report_horizon20_quantiles_and_excess_definition` (`tests/unit/test_phase8_4_2_backtest_integration.py:931-963`) runs a real `--horizon 20` backtest and asserts `horizon_days==20`, `signal_spacing_days==5`, `"20d forward returns"` in note, `"NOT weekly portfolio returns"`, `overlapping_forward_returns is True`, `metrics_basis=="non_overlapping_horizon_aligned_periods"`, `group_mean_weekly_return is None`, `periods_per_year==12.6`, and md/html contain `20d forward returns`, `Mean period`, `Warning:` — passed. Acceptance D §6.3/§6.5 caveats added (`acceptance_D_novel.md:181,212`, artifacts unchanged). | **FIXED** |
| **A-P2-1** look-ahead cutoffs sampled only midpoint/~75%; late-quarter leak passed | P2 | `_choose_lookahead_cutoffs` now also appends `hi` = last candidate row (last finite row with ≥1 finite after it) (`factor_validation.py:600-641`); up to 3 cutoffs. Re-ran `/tmp/qr_842_a/test_late_leak.py` (factor leaking next-day returns only after 2024-04-15): now `STATUS FAIL ... ['truncation_check','future_data_perturbation']` with cutoffs `2024-01-26`, `2024-03-22`, and `2024-05-16` (`hi`) failing; regression test `test_late_tail_lookahead_cutoff_and_final_quarter_leak` passes. Round-1 probes still FAIL validation as expected. | **FIXED** |
| **A-P2-2** legacy `metadata_hash` compatibility (pre-fix workspaces reported mismatch) | P2 | Scheme versioning added: `METADATA_HASH_VERSION=2`, `legacy_metadata_hash`, `metadata_hash_matches` accepting scheme-1 or scheme-2 for records without marker; new records store `metadata_hash_version: 2`; `working_matches_version` uses `metadata_hash_matches` (`custom_factor.py:380-470,662-670`); `register_factor` idempotent comparison accepts legacy `content_hash` (`custom_factor.py:764-780`); SemVer prerelease ordering also refined (`parse_version_key`). Verified read-only: `/tmp/ql_accept_842_A` and `/tmp/ql_accept_842_D` old versions now `working_matches_version -> (True, None)`; `legacy_effective_content_hash == stored content_hash` True, `legacy_metadata_hash == stored metadata_hash` True. Test `test_legacy_metadata_hash_scheme_compatibility` passes; documented in `CUSTOM_FACTOR_SDK.md:83-91`. | **FIXED** |
| **A-P2-3** `periods_per_year` hard-coded 52 when `horizon == spacing` | P2 | `study_common.py:346-357`: weekly keeps 52.0; other frequencies use `252/spacing` (daily h1 → 252, monthly spacing 21 → 12). Assertions added to `test_quantile_horizon_labels_and_overlap_semantics` (`qd → 252.0`, `qm → 12.0, 21d note`); test passes. | **FIXED** |
| **A-P2-4** immutable validation record serialized `persisted: false` | P2 | `_finalize_validation` now sets `"persisted": bool(save and research_id)` before `write_validation_record` serializes the payload (`factor_validation.py:1594-1601`); test reads on-disk record and asserts `persisted is True` (`test_phase8_4_2_custom_factors.py:1229-1239,1562-1565`); passes. | **FIXED** |
| **A-P2-5** excess-return definition not rendered in report HTML/MD | P2 | `agent/report.py:234-240` section 10 now emits `<b>Definition:</b> <excess_return.definition>`; `test_engine_backtest_report_horizon20_quantiles_and_excess_definition` asserts the definition string appears in both `report.md` and `report.html`; passes. | **FIXED** |
| **A-P2-6** `factor inspect` ignored auxiliary snapshot mismatch | P2 | `inspect_factor` computes `auxiliary_snapshot_mismatches`/`auxiliary_snapshot_missing_optional`, sets `working_files_match_registered_version = working_match and not aux_mismatches`, adds `auxiliary_snapshot_matches_registered_version`, mismatch list, optional-missing list and `metadata_hash_version` (`custom_factor.py:1347-1416`); `factor versions` latest carries aux fields (`custom_factor_tools.py:510-545`); tests `test_optional_reference_and_test_deletion_and_present_change_mismatch` etc. pass. | **FIXED** |

---

## New / residual findings (non-blocking)

- **P2-R3-1 (stale doc count):** `docs/PHASE8_4_2_REVIEW.md:101` says “Python validation executes code up to 9 times”. With the added `hi` cutoff, validation now runs up to 3 cutoffs × 2 (truncated + perturbed) plus full/sample/repeat/permuted/NaN/short/reference ≈ up to 13 executions (code `factor_validation.py:1092-1158`). Docs/CORRECTIONS should say “up to ~13” (performance wording only; no correctness impact).
- **P2-R3-2 (preserved pre-fix acceptance artifacts):** acceptance D's archived `report.json`/`report.md` still contain the pre-fix engine-report quantile block (`note: “…5d forward returns…”`, `Cum 4535.32%`) because artifacts were intentionally not regenerated; the Markdown report now carries explicit post-review caveats in §6.3/§6.5 and `CORRECTIONS.md`. Non-blocking; historical evidence preserved and labelled.

(Also intentional/documented, not defects: legacy scheme-1 records do not detect edits to direction/source fields until a new version is registered — documented `CUSTOM_FACTOR_SDK.md:89-91`; deleting optional workspace `tests/reference.py`/`test_factor.py` after registration is allowed and reported as optional-missing, present-but-changed/extra files yield `CONTENT_MISMATCH`/`E_FACTOR_CONTENT_MISMATCH`.)

---

## Regression check (touched code, Reviewer A scope)

- `executor.py` change is a single call-site extension; weekly/h=5 engine reports keep previous semantics (test suite + prior tests pass).
- `factor_validation.py` new CONTENT_MISMATCH preflight occurs before any execution/persistence, returns `persisted=false` and skips remaining checks (`factor_validation.py:806-845`); all-NaN/midpoint-empty/late-tail probes behave correctly; `compare_arrays` min-overlap unchanged.
- `custom_factor.py` metadata-hash scheme change verified compatible with old runs; new registrations store scheme version; `restore`/`inspect`/`versions` consistent.
- `custom_factor_tools.reproduce_factor` manifest/parse handling hardened (structured `MISSING_ARTIFACT`/`DIFFERENT`, no uncaught parse errors); existing reproduction/backtest tests pass (44 targeted tests).
- No task-specific hardcoding introduced; no acceptance JSON/production files modified; ruff/full-suite reported by development (741 passed / 2 skipped) consistent with 697 baseline + 44 Phase 8.4.2 tests (29 unit custom-factor, 8 backtest integration, 5 CLI, 2 web).

**Verdict: PASS** (0 P0, 0 P1; 2 minor P2 residuals; no blocking items).
