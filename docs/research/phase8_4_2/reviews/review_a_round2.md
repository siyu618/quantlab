# Phase 8.4.2 Independent Review Round 2 — Reviewer A

- **Reviewer:** independent review A (round 2), read-only
- **Worktree:** `<worktree>/phase8-4-2-review-a` @ `218428c7c01d802464785a6973b4c4637e3d3cb4` (round-1 base `a05d30b`); worktree clean, no repo/acceptance/production file modified; temp probes only under `/tmp/qr_842_a/`
- **Scope:** verify round-1 findings A-P1-1, A-P1-2, A-P2-1..10 in code/tests (not only docs); check for new P0/P1 regressions in changed code
- **Verdict:** **FIX REQUIRED** — 0 P0, **1 P1 (A-P1-2 only partially fixed: engine backtest report quantile path still wrong)**, 6 P2 (3 new, 3 minor residuals). A-P1-1 and all 10 round-1 P2s are otherwise fixed/waived-with-reason.

---

## Commands run (read-only; probes in /tmp/qr_842_a)

```bash
git log --oneline a05d30b..218428c            # f936a83 (code/tests/frontend/Dockerfile), 218428c (docs/skills/corrections)
git diff --stat a05d30b..218428c
git diff a05d30b..218428c -- src/quantlab/lab/factor_validation.py src/quantlab/lab/custom_factor.py \
  src/quantlab/agent/study_common.py src/quantlab/lab/factor_tools.py src/quantlab/engine/analytics.py \
  src/quantlab/engine/registry.py src/quantlab/lab/custom_factor_backtest.py src/quantlab/lab/research_data.py \
  src/quantlab/lab/custom_factor_tools.py src/quantlab/lab/research_execution.py src/quantlab/engine/report.py \
  src/quantlab/agent/report.py
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py \
  tests/unit/test_phase8_4_2_web.py tests/integration/test_phase8_4_2_cli.py     # 35 passed (1m52s)
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_vacuous.py           # round-1 all-NaN probe, re-run
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_vacuous_lookahead.py # round-1 midpoint-empty leak probe, re-run
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_late_leak.py         # new late-tail leak probe
python snippets: quantile_analysis(frequency/horizon matrix), metadata_hash/working_matches_version on old /tmp/ql_accept_842_* workspaces,
  auxiliary_snapshot_mismatches on A-D workspaces, inspection of /tmp/ql_accept_842_D report.json/report.md
```

---

## Round-1 finding dispositions

| Finding | Round-1 severity | Verification / evidence (round 2) | Status |
|---|---|---|---|
| A-P1-1 validation PASS with `n_compared=0` / vacuous look-ahead when finite support misses midpoint cutoff | P1 | `compare_arrays(..., min_overlap=...)` now requires `both_n >= min_overlap` (`factor_validation.py:104-175`); `VALIDATION_MIN_OVERLAP=10` passed to repeat/permutation/reference/truncation/perturbation (`factor_validation.py:998,1023,1129-1137,1292`); `_robust_sample_slice`/`_robust_duplicate_slice` choose finite-rich windows/symbols (`factor_validation.py:552-598,1179`); `_choose_lookahead_cutoffs` chooses cutoffs with ≥10 finite before and ≥1 finite after, empty → FAIL "look-ahead invariance NOT verified" (`factor_validation.py:600-636,1091-1110`). Re-ran both round-1 adversarial probes: all-NaN reference → `reference_comparison FAIL insufficient finite overlap (n_compared=0 < min_overlap=10)`, determinism n_compared=790, duplicate actually checked; midpoint-empty leaky factor → `STATUS FAIL ... ['truncation_check','future_data_perturbation']`. New regression test `test_validation_no_vacuous_pass_all_nan_and_midpoint_empty_leak` passes. | **FIXED** (residual late-tail gap noted as P2-1 below) |
| A-P1-2 quantile “5d” label + overlapping 20d compounding claimed as weekly portfolio returns | P1 | `quantile_analysis` now accepts `horizon_days`/`frequency`/`signal_spacing_days`, actual horizon in note, non-overlapping stride `ceil(h/spacing)` for cum/ann/Sharpe/MDD, `group_mean_weekly_return=None` when mismatched, `overlap_warning` (`study_common.py:255-445`); `factor_tools.evaluate_dense_on_panel` passes horizon/frequency (`factor_tools.py:318-322`) and adds warning; lab HTML report renders `Mean period` + note + warning (`agent/report.py:209-218`); test `test_quantile_horizon_labels_and_overlap_semantics` passes. **BUT** the engine backtest report path still calls `an.quantiles(fmat, fwd, elig, lmask, n_groups=10, min_names=50)` with **no horizon/frequency args** (`src/quantlab/engine/executor.py:1774`, `fwd = an.label_vector(panel, horizon, rows)` with `horizon = sp["data"]["label_horizon"]` at 1729/1768), so a 20d-labelled backtest report still gets `horizon=spacing=5`, note “5d forward returns”, `group_mean_weekly_return` from overlapping 20d returns and weekly compounding. Verified: acceptance D (`label_horizon: 20`) `report.json factor_analysis.quantiles.signal_neutralized.note` = “…5d forward returns…”, Q1 cum 4535.32% / ann 0.4833 / Sharpe 1.025 and `report.md:15151-15169` renders “Mean wk”/“Cum 4535.32%”; direct call to `quantile_analysis` with defaults shows the same; D §6.3 (`Q1 cum 45.35× … mean weekly 0.007741`) and §6.5 (`46.90× … mean weekly 0.007936`) have no overlap caveat (only §5.2 factor-run table was caveated). | **PARTIALLY FIXED — REMAINING P1** (P1-R1 below) |
| A-P2-1 doc/evidence counts (18 vs 19 checks, tools 79/13, 717→721, B sha sentence, D 39→40) | P2 | Docs/skills/CLAUDE/AGENTS/README/CORRECTIONS now say “18 checks expression / 19 Python”; tools 79 total/13 new; B md sentence corrected (“identical”); D md 9 SUCCEEDED/40 records; counts verified against `len(checks)==19` and `len(TOOLS)==79`. Residual: D §6.3/§6.5 backtest-report quantile figures lack the overlap caveat (P1-R1 related). | **FIXED** (residual in P1-R1) |
| A-P2-2 lexicographic version ordering | P2 | `parse_version_key` + sorted `list_versions`/`resolve_version` (`custom_factor.py:519-566`); test `test_semantic_version_ordering` (1.2.0 < 1.9.0 < 1.10.0) passes. Minor: pre-release suffix ordering is not full semver (text part sorts after numeric), harmless here. | **FIXED** |
| A-P2-3 `short_history_slice` indexing typo | P2 | `research_data.py:392-402` uses `row_start=n_rows-rows, row_end=n_rows-1`; test `test_short_history_slice_uses_recent_rows` verifies trailing rows. (For `lookback=1`, `rows=1` equals lookback, unavoidable since ≥1 row is required.) | **FIXED** |
| A-P2-4 backtest required no current approval / validation-period coverage | P2 | `resolve_external_factor_for_backtest` now requires latest validation record PASS (`custom_factor_backtest.py:81-111`), validation period covering backtest window (`E_FACTOR_NOT_VALIDATED`, 112-131), current Python approval matching code/metadata hashes (`E_APPROVAL_REQUIRED`) and approval aux hashes covering version-snapshot tests/reference (133-171); tests in `test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations` (approval removal + earlier-start period rejection) pass. | **FIXED** (new hash-compat side effect in P2-2 below) |
| A-P2-5 reference policy wording / narrow reuse regex | P2 | Reuse detection expanded (`import factor`, `from factor`, `importlib.import_module("factor")`, `exec`/`spec_from_file_location` on factor.py; `factor_validation.py:663-674`); optional reference policy kept per C-P1-1 (missing/stub/unapproved WARN, mismatch/reuse/insufficient-overlap FAIL) and DESIGN/CUSTOM_FACTOR_SDK/Skills aligned; tests updated. | **FIXED / policy kept optional (documented)** |
| A-P2-6 duplicate sampling heuristic | P2 | Mean cross-sectional Spearman rank corr across dates (fallback pooled), finite-rich sample up to 160×30 from `full_values`, `method` evidence, explicit SKIP reason (`factor_validation.py:400-540`); docs/CORRECTIONS disclose heuristic; probe showed real duplicate evaluated (not SKIP). | **FIXED** |
| A-P2-7 metadata hash excludes direction/source/author; snapshot not checked | P2 | `metadata_hash` includes direction/source_type/source_reference/author_type (`custom_factor.py:380-400`); `auxiliary_snapshot_mismatches` enforced at approval (`research_execution.py:242-254`) and execution (`research_execution.py:989-1000`); tests added. Residuals: `inspect_factor` `working_files_match_registered_version` still ignores aux mismatch (P2-6); hash-scheme change breaks old registered workspaces (P2-2). | **FIXED** (residual P2-2/P2-6) |
| A-P2-8 “excess ann vs EW” definition undocumented | P2 | Definition added to `daily_summary.active_vs_ew` (`engine/analytics.py:262-269`) and report `excess_return.definition` (`engine/report.py:377-384`), docs/CORRECTIONS/AGENT_RESEARCH_GUIDE. Residual: `agent/report.py` section 10 renders only table/series and does not print `definition` in HTML/MD (P2-5). | **FIXED** (minor rendering residual P2-5) |
| A-P2-9 failing re-validation left lifecycle VALIDATED / unreachable branch | P2 | `_finalize_validation` appends VALIDATING at validation start, on failure force-appends VALIDATING with `validation FAILED (...)` (+ “previous VALIDATED state superseded” when applicable) (`factor_validation.py:1549-1603`); `append_lifecycle(force=True)` (`custom_factor.py:606-625`); tests cover fresh failure and start/validated order; VALIDATED→FAIL branch verified by code read (no direct test). | **FIXED** |
| A-P2-10 `prepare_full_reproduction` MISSING_ARTIFACT / classification priority / uncaught CompileError | P2 | Rank priority FAILED/APPROVAL_REQUIRED > MISSING_ARTIFACT > DIFFERENT > NUMERICALLY_EQUIVALENT > IDENTICAL (`custom_factor_backtest.py:405-420,475-478`); registry returns structured `MISSING_ARTIFACT` for any non-equivalent class and wraps compile/execute errors (`registry.py:748-774`); tests pass (MISSING_ARTIFACT never equivalent; FAILED never downgraded). | **FIXED** |

---

## Remaining / new findings

### P1-R1 (remaining part of A-P1-2) — Engine backtest report quantile analytics still unlabelled/overlapping for non-5d label_horizon

**Code**
- `src/quantlab/engine/executor.py:1729` `horizon = int(self.sp["data"]["label_horizon"])`; `:1768` `fwd = an.label_vector(panel, horizon, rows)`; `:1774` `an.quantiles(fmat, fwd, elig, lmask, n_groups=10, min_names=50)` — no `horizon_days`/`frequency`.
- `src/quantlab/engine/analytics.py:222-237` `quantiles(..., horizon_days=None, frequency="weekly")` → `quantile_analysis` defaults `horizon = spacing = 5`, so `mismatch=False`, note “next-open 5d forward returns”, `group_mean_weekly_return` populated with **overlapping `label_horizon`-day forward returns**, cumulative/annualized/Sharpe from weekly compounding (`study_common.py:285,346-365`).
- `src/quantlab/engine/report.py:165-168,371` passes this raw block into `factor_analysis.quantiles`; `src/quantlab/agent/report.py:209-214` renders `Mean period`/`Cum (theo)`/`Ann`/`Sharpe` and falls back to `group_mean_weekly_return`.

**Concrete failure scenario / evidence (acceptance D primary study, `label_horizon: 20`)**
- `/tmp/ql_accept_842_D/research/ql_accept_842_d/configs/spec_v2.yaml:34` `label_horizon: 20`; `research/phase4_1/ql_accept_842_d/report/report.json` → `factor_analysis.quantiles.signal_neutralized`: `note = "…next-open 5d forward returns…"`, `group_cumulative_theoretical_return[0] = 45.353` (4535.32%), `group_annualized_return[0] = 0.4833`, `group_sharpe[0] = 1.025`, `group_mean_weekly_return[0] = 0.01002`; `report.md:15151-15169` prints `Mean wk | Cum 4535.32% | Ann 0.4833 | Sharpe 1.025`. These are overlapping **20-day** forward returns compounded weekly for a 10-year study, and the note says 5d. A re-run of any `--custom-factor` backtest with `--horizon 20` (or Spec V2 `data.label_horizon != 5`) on HEAD produces the same wrong block; the A-P1-2 fix only covered `factor run` and direct `quantile_analysis` calls.
- `docs/PHASE8_4_2_RESULTS.md:593-594` / `CLAUDE.md` Phase 8.4.2 / `PHASE8_4_2_CORRECTIONS.md:28-35` claim quantile analytics label the actual horizon/use non-overlapping periods for `horizon_days > signal_spacing_days`, which is not true for the backtest report path. D md §6.3/§6.5 repeat “Q1 cum 45.35× … mean weekly 0.007741” / “46.90× … mean weekly 0.007936” without caveat.

**Fix:** pass `horizon_days=horizon, frequency="weekly"` (signal spacing is weekly `every_n=5`) at `executor.py:1774` (and any other engine `an.quantiles` call site); use the corrected note/overlap fields in `startswith` report tables; add a regression test with `label_horizon=20` asserting `horizon_days==20`, note contains “20d”, `group_mean_weekly_return is None` and warning present; add the caveat to D §6.3/§6.5 / RESULTS.

---

### New / residual P2 findings

#### P2-1 (residual of A-P1-1) — Look-ahead cutoffs sample only up to ~75% of finite support; leak activating in the final quarter passes validation

- `src/quantlab/lab/factor_validation.py:629-636`: `primary` nearest midpoint; `second` nearest `candidates[0] + 0.75*(hi - candidates[0])`; the last candidate `hi` (row before the last finite row) is never chosen as a cutoff. Only rows ≤ chosen cutoffs are compared (`1118-1176`), so a look-ahead that activates after the second cutoff is never compared.
- **Reproduced** (`/tmp/qr_842_a/test_late_leak.py`): synthetic factor = normal trailing `|r|/amount` values everywhere, but for `calendar > 2024-04-15` returns `daily_return[t+1]` (next-day leak) in the validation window 2023-10-09..2024-05-17. Result: `STATUS PASS {'PASS': 17, 'WARN': 2, 'FAIL': 0, 'SKIP': 0}`; cutoffs `2024-01-26` and `2024-03-22` both PASS; the leaked region (2024-04-15..2024-05-17) is never compared. (The round-1 midpoint-empty leak is now caught; only leaks activating in the last ~25% of finite support slip.)
- **Fix:** add a cutoff at/near `hi` (the last candidate, i.e., row before the last finite row) — full vs truncated at `end_row-1` compares essentially all finite rows and catches late-tail leaks; or add a third cutoff at ~90–95% of finite support and document the sampled-cutoff property in `checks.md`.

#### P2-2 (new compatibility side effect of A-P2-7) — `metadata_hash` scheme change breaks previously registered versions' working-file verification

- `src/quantlab/lab/custom_factor.py:380-400` now hashes `direction`/`source_type`/`source_reference`/`author_type`, so hashes of versions registered before `f936a83` (all acceptance A–D workspaces) no longer equal the recomputed hash. `working_matches_version` (`custom_factor.py:577-600`) compares old stored hash with new computed hash → `False`. Verified read-only on `/tmp/ql_accept_842_A` (`amihud_illiq_20@1.0.0`): `working match: False — working metadata.yaml differs from registered version`; stored `f4892182…` vs computed `85940635…` (files unchanged). Consequently `factor run`/`factor test` on any pre-fix workspace raise `E_FACTOR_VERSION_MISMATCH`, and `factor inspect` reports working files mismatch, even though snapshots/reproduce still work.
- **Fix:** record a metadata-hash scheme version (e.g., `metadata_hash_version: 2`) in new version records and compare/verify legacy versions with the scheme they were registered under (or document required re-registration and handle old records explicitly). Acceptance artifacts under `/tmp/ql_accept_842_*` were not modified.

#### P2-3 (new statistical bug in the extended quantile frequency support) — `periods_per_year` is hard-coded 52 whenever `horizon == spacing`, regardless of frequency

- `src/quantlab/agent/study_common.py:346-350`: `if mismatch: ... else: periods_per_year = 52.0`. With `horizon_days == signal_spacing_days` for non-weekly frequencies (`daily` h=1, `biweekly` h=10, `monthly` h=21), annualized return/Sharpe still use 52 periods/year instead of `252/spacing`. The mismatch branch correctly uses `252/horizon` or `252/spacing` (339/344), so results are discontinuous across horizon choices.
- Verified: `quantile_analysis(... horizon_days=1, frequency="daily")` → `signal_spacing_days=1, periods_per_year=52.0` (expected 252); `monthly` h=21 → 52.0 (expected 12); `weekly` h=5 → 52.0 (historical weekly convention OK). Affects `factor run --frequency daily --horizon 1` / `--frequency monthly --horizon 21` annualized/Sharpe only (IC/HAC/quantile means unaffected; weekly default unaffected and pre-fix behaviour was the same 52).
- **Fix:** `periods_per_year = 52.0 if frequency == "weekly" else 252.0 / spacing` (or 252/spacing with explicit note for the weekly 52 convention) for the `mismatch == False` branch; add daily/monthly assertions to `test_quantile_horizon_labels_and_overlap_semantics`.

#### P2-4 (cosmetic evidence metadata) — Immutable validation record writes `"persisted": false`

- `src/quantlab/lab/factor_validation.py:1547` builds `result` with `"persisted": False`; `_finalize_validation` calls `write_validation_record(..., result)` (`1554-1556`) which serializes that payload, and only afterwards sets `result["persisted"] = True` and `validation_record_path/sha256/...` in memory (`1597-1603`). The on-disk immutable `validation_records/val_*.json` therefore says `persisted: false` and lacks record path/hash fields. No behavioural impact; confusing provenance metadata.
- **Fix:** set `persisted=True` and record linkage before writing (or add a small `record` block) and exclude only self-referential path fields.

#### P2-5 (minor residual of A-P2-8) — Excess-return definition exists in JSON/docs but is not rendered in report HTML/MD

- `engine/report.py:377-384` adds `excess_return.definition`, but `agent/report.py:232-239` (section 10) renders only `table`/`series`, so report HTML/MD still shows “Excess ann vs EW” without the definition note (`report.md:15198-15207` in acceptance A). JSON consumers and docs have it.
- **Fix:** render `ex.get("definition")` as a muted note under the section 10 table; optionally update the header label.

#### P2-6 (minor residual of A-P2-7) — `factor inspect` still reports working files match while aux snapshot differs

- `custom_factor.py:1275` `working_files_match_registered_version` comes from `working_matches_version`, which checks only `factor.py` + `metadata_hash`; workspace `tests/reference.py`/`test_factor.py` differing from `versions/<ver>/tests/*` is not included, although approval/execution now block it (`auxiliary_snapshot_mismatches`). `factor inspect` should also surface `auxiliary_snapshot_mismatches` (and `working_files_match_registered_version` should be false when aux differs).
- **Fix:** include aux snapshot comparison in `inspect_factor` output / `working_matches_version` (or a separate `auxiliary_matches_registered_version` field).

---

## Verified correct in round-2 changes (no finding)

- A-P1-1 mechanisms work on both original adversarial probes; new test covers all-NaN and midpoint-empty leak; `truncation_check` evidence now keeps per-cutoff reports and top-level backward-compatible `full_vs_truncated`/`full_vs_perturbed`; `future_data_perturbation`/`truncation_check` fail on insufficient overlap; `duplicate_factor` resamples from finite support; all 35 Phase 8.4.2 targeted tests pass (unit custom factors, backtest integration incl. preflight/tamper/MISSING_ARTIFACT/immutable-spec/variation override, web, CLI).
- Quantile non-overlapping stride logic (`ceil(horizon/spacing)` signal dates, gap-safe because `row_i` are scheduled-index positions; `periods_per_year=252/horizon`) is correct for the weekly mismatch case; `group_1_minus_last` keeps overlapping spread with overlap-aware HAC lag; factor-run path (`factor_tools.py:318-322`) and lab HTML note/warning rendering are wired; test asserts 20d/5d semantics.
- Backtest resolution now rejects missing latest validation record, non-covering validation period, missing/stale Python approval and snapshot-aux-covered approval; existing A–D workspace snapshots match workspace aux (`auxiliary_snapshot_mismatches == []` verified for A, B 1.0.2/1.1.2, C downside, D 1.0.1); class metadata vs registered metadata for the newly hashed fields (`direction`, `source_type`, `source_reference`, `author_type`) is consistent for all 7 acceptance factor versions checked.
- Reproduce integrity: saved manifest (sha, window_start_row, identity) verified before compare; `MISSING_ARTIFACT` classification priority and registry structured returns; existing full-reproduction tests still pass.
- No task-specific hardcoding reintroduced (`grep` for acceptance factor names in `src/`/`skills/` clean); no changes to acceptance artifacts or production data (docs-only corrections; worktree clean).

---

## Summary

- **P0:** 0
- **P1:** 1 — **P1-R1**: engine backtest report quantile analytics (`src/quantlab/engine/executor.py:1774`) still omits `horizon_days`/`frequency`, so Spec V2 backtests with `data.label_horizon != 5` (e.g. acceptance D `--horizon 20`) still emit a “5d forward returns” note and weekly-compounded overlapping 20-day forward-return cumulative/annualized/Sharpe figures (`Cum 4535.32%`, `Ann 0.4833`, `Sharpe 1.025`) in `factor_analysis.quantiles` / report tables; A-P1-2 is therefore only partially fixed. Fix is one call-site change plus a test and the D §6.3/§6.5 caveat.
- **P2:** 6 — late-tail look-ahead cutoffs (leak after second cutoff passes; reproduced), legacy `metadata_hash` compatibility for pre-fix workspaces, `periods_per_year=52` for non-weekly equal-horizon quantiles, immutable validation record `persisted:false`, excess-return definition not rendered in HTML/MD, `factor inspect` aux snapshot residue.
- **Verdict: FIX REQUIRED** (only P1-R1 blocks; all other round-1 items are fixed).
