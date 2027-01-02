# Phase 8.4.2 Independent Review A — Custom Factor Correctness, Statistics, Look-Ahead & Research Validity

- **Reviewer:** independent review A (no development context), read-only
- **Worktree:** `<worktree>/phase8-4-2-review-a` (branch `phase8-4-2-review-a` @ `a05d30b`; base `9b415916`; worktree remained clean, no repo/acceptance/production file modified)
- **Scope:** Custom Factor SDK contract/hash semantics; unified factor validation checks (can they silently pass?); factor/backtest statistics; external `external_factor` frozen-value integration & PIT/look-ahead boundaries; absence of task-specific hardcoding; audit of independent acceptance A–D reports vs their JSON/artifact evidence (honesty, negative results, superseded versions, duplicate disclosures, quality-gate FAIL, not-run items)
- **Verdict:** **FIX REQUIRED** — 0 P0, 2 P1, 10 P2 (P1-1 is a validation bypass; P1-2 is a misleading statistical label/metric in the new unified factor analytics and in acceptance D / RESULTS).

---

## Commands run (read-only)

All repo commands were read-only; adversarial probes wrote only under `/tmp/qr_842_a/` using synthetic TEST DATA (`tests.phase41_helpers.seed_mutation_store`). No production `data/` or `artifacts/` written; no full pytest suite.

```bash
git log --oneline 9b415916..a05d30b
git diff --stat 9b415916..a05d30b
git diff 9b415916..a05d30b -- src/ | grep -niE '^\+.*(amihud|illiq|resid_vol|beta_down|signed_amount|imbalance|acceptance_[abcd]|ql_accept)'   # no hits
grep -rniE "amihud_illiq|mm_resid_vol|beta_downside|signed_amount_imbalance|ql_accept_842" tests/ src/ skills/   # no hits
.venv/bin/pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_web.py       # 15 passed
.venv/bin/pytest -q tests/unit/test_phase8_4_2_backtest_integration.py                                   # 5 passed (28.7s)
.venv/bin/pytest -q tests/integration/test_phase8_4_2_cli.py                                             # 4 passed (18.7s)
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_vacuous.py                # adversarial P1-1 probe (passed)
PYTHONPATH=src:. .venv/bin/pytest -q -s -p no:cacheprovider /tmp/qr_842_a/test_vacuous_lookahead.py      # adversarial P1-1 probe (passed)
shasum -a 256 ... acceptance values/validation/report files; comparison of values parquet hashes
python scripts reading /tmp/ql_accept_842_{A,B,C2,D} validation.json, report.json, experiments.json,
  metrics/factor_*.json, execution records; compare to docs/research/phase8_4_2/acceptance_{A,B,C,D}.{md,json}
```

---

## Findings

### P1-1 — Validation can PASS with zero compared values (`n_compared=0`) and look-ahead checks are vacuous when a factor has no finite output at/before the midpoint cutoff

**Code**
- `src/quantlab/lab/factor_validation.py:103-163` `compare_arrays`: when both arrays are all-NaN (or disjoint finite support), `both_n=0`, `n_bad=0`, and it returns `passed=True, n_compared=0, max_abs_diff=0.0` (line 153). No minimum-overlap requirement exists.
- `src/quantlab/lab/factor_validation.py:608-610` fixes `cutoff_row` at the **midpoint of the whole requested window** (`(start_row + end_row)//2`) regardless of where the factor produces finite values; `truncation_check` / `future_data_perturbation` (lines 878-942) compare **only rows ≤ cutoff**.
- Consumers that trust the boolean: `repeat_determinism` (789-802), `symbol_alignment` (804-822), `reference_comparison` (1006-1017), `duplicate_factor` (returns `SKIP` when <10 finite on the 10-symbol sample, 359-366; SKIP is non-blocking because PASS only checks `status == "FAIL"`, 1079-1080).

**Concrete failure scenario (reproduced)**
1. *Zero-overlap PASS*: a factor whose sample window (last ~80 rows × first 10 symbols) is all-NaN, with an all-NaN `tests/reference.py`, produced validation **PASS (17 PASS / 1 WARN / 0 FAIL / 1 SKIP)**:
   ```
   reference_comparison PASS independent reference matches on sample (80x10; max_abs_diff=0.0, n_compared=0)
   repeat_determinism   PASS repeat execution identical (n_compared=0, max_abs_diff=0.0)
   symbol_alignment     PASS symbol-order invariant (permutation n=10; max_abs_diff=0.0)
   duplicate_factor     SKIP sample output has too few finite values for duplicate check
   ```
   So `reference_comparison` does not actually compare anything yet reports “independent reference matches”. Same for determinism/permutation.
2. *Look-ahead bypass*: a factor returning `NaN` for every row with `date <= 2024-01-26` (the midpoint cutoff of the 2023-10-09..2024-05-17 validation window) and **leaking next-day returns** for rows after the cutoff (`out[t] = daily_return[t+1]`), with **no** reference file, produced:
   ```
   STATUS PASS {'PASS': 16, 'WARN': 3, 'FAIL': 0, 'SKIP': 0}
   truncation_check PASS ... (full_vs_truncated n_compared=0, full_vs_perturbed n_compared=0)
   future_data_perturbation PASS ... (n_compared=0)
   reference_comparison WARN no independent reference implementation found
   coverage PASS finite coverage ratio 0.4938
   ```
   The entire region where the factor emits values (49% of the validation window) is never look-ahead-tested. This is not contrived-only: any factor whose required PIT field/universe support starts after the validation-window midpoint (e.g., a field with late coverage) gets a vacuous look-ahead check. (In the Python path the code still needs explicit reviewer approval, and design docs say checks alone cannot prove absence of look-ahead, but a look-ahead validation that compares 0 rows yet reports PASS violates the hard no-look-ahead rule and the stated purpose of `truncation_check`/`future_data_perturbation`.)

**Fix direction (generic):**
- Make `compare_arrays` / callers fail or explicitly WARN when `n_compared < min_overlap` (e.g., 10): `reference_comparison`, `repeat_determinism`, `symbol_alignment`, `truncation_check`, `future_data_perturbation`.
- Pick cutoff(s) where the factor has finite output on **both** sides, or run the 3-way check at ≥2 cutoffs and include rows where `full` is finite; when no finite rows exist before cutoff, the check must not be reported PASS (choose a later cutoff / split by finite support / FAIL with reason “no finite values before cutoff”). Consider also comparing full-vs-perturbed on all finite rows of the full slice by perturbing each row after its own t (or perturbing after multiple cutoffs).
- `duplicate_factor` SKIP is non-blocking; if the sample has no finite overlap it should not silently skip (e.g., re-sample where the factor is finite).

---

### P1-2 — Quantile analytics hard-code a “5d forward returns” label and report cumulative/annualized/Sharpe from **overlapping** forward returns as if weekly portfolio returns (horizon ≠ signal spacing)

**Code**
- `src/quantlab/agent/study_common.py:252-337` `quantile_analysis`; the note is a hard-coded string at line 336: `"Theoretical frictionless equal-weight group portfolios rebalanced weekly using execution-aware next-open 5d forward returns; no costs/lots."` It does not receive `horizon`.
- Lines 294 (`cum = prod(1+r)-1`, compounding the overlapping forward returns at every signal date), 308 (annualized from endpoint), 310 (Sharpe `mean/std*sqrt(52)`) treat each signal-date forward return as a weekly period return even when the forward horizon (e.g., 20 trading days) is 4× the signal spacing (5 days). The HAC t on the spread is overlap-aware, but the levels are not.
- `src/quantlab/lab/factor_tools.py:312-333` passes the note through unchanged; `src/quantlab/lab/custom_factor_tools.py:908-919` / `1179-1290` run custom-factor `factor run` with arbitrary `--horizon`, so h20 custom factors now surface these metrics.

**Concrete evidence (real acceptance artifacts)**
- `/tmp/ql_accept_842_D/research/ql_accept_842_d/metrics/factor_signed_amount_imbalance_20_1.0.1_20270101T191915433176Z.json`: `horizon=20`, `frequency=weekly`, `quantiles.note="...5d forward returns..."`, `group_mean_weekly_return[0]=0.0099685`, `group_annualized_return[0]=0.47353`, `group_cumulative_theoretical_return[0]=42.8028`, `group_sharpe[0]=1.0069`.
- `/tmp/ql_accept_842_B/research/ql_accept_842_b/metrics/factor_mm_resid_vol_1.0.2_20270101T192037154099Z.json` (h20 run): identical wrong “5d” note, G1 cumulative 163.53×; same note in `factor_mm_resid_vol_1.1.2_20270101T194011081028Z.json` (h20).
- `docs/research/phase8_4_2/acceptance_D_novel.md:121-132` repeats the platform note (“5d forward returns”) for a **horizon-20** run and reports “Q1 cum 42.80× vs Q5 1.70×”, “annualised 47.35%”, “Sharpe 1.007”, and calls the mean 20-day forward return “mean weekly” (+0.5747%). `docs/PHASE8_4_2_RESULTS.md:515` repeats “Q1 cum 42.80 vs Q5 1.70, Q1−Q5 mean weekly +0.5747%”.
- Compounding overlapping 20-day returns every week (507 dates) instead of once per 4-week non-overlapping period inflates the cumulative figure by roughly an order of magnitude and inflates annualized return/Sharpe; the true executable primary study is −27.65%. B’s report (acceptance_B_residvol.md:149) manually added the overlap caveat, which hides the severity of the platform-level mislabel; D did not.

**Impact:** misleading statistical statement in the new unified factor-report surface and in an acceptance report / RESULTS; readers can take an h20 quantile “annualized 47% / cumulative 42.8×” at face value. The direction/significance of Q1−Q5 is unaffected (HAC t is overlap-aware), but magnitudes and labels are wrong.

**Fix direction:** pass `horizon` and `frequency`/spacing into `quantile_analysis` (or override in `evaluate_dense_on_panel`): state the actual forward horizon; when `horizon > spacing`, either (a) compute group returns over non-overlapping horizon-aligned periods and annualize with the correct period count, or (b) rename/annotate `group_cumulative_theoretical_return`/`group_annualized_return`/`group_sharpe` and `group_mean_weekly_return` as overlapping h-day forward-return statistics that are **not** annualizable portfolio returns and suppress the misleading annualized/Sharpe/cumulative numbers; update acceptance D report and RESULTS wording accordingly.

---

### P2 findings (not blocking, recommended follow-up)

1. **Documentation / evidence count inconsistencies.**
   - Unified validation has **19** checks (verified `len(checks)==19` in A/B/C/D `validation.json`; the tests expect all 19). “18 checks” claims appear in `docs/PHASE8_4_2_DESIGN.md:52`, `docs/PHASE8_4_2_RESULTS.md:64,132,181,236,570`, `CLAUDE.md` Phase 8.4.2 section, `acceptance_C_beta.md:60` (“18 checks … 18 PASS/1 WARN”), `acceptance_D_novel.md:20,98` (B correctly says 19).
   - Agent tool count: actual `len(TOOLS)=79` vs base 66 (+13 new descriptors); `docs/PHASE8_4_2_RESULTS.md:187` says “80 descriptors (+14)”; `CLAUDE.md` Phase 8.4.2 says “23 additional descriptors”.
   - `docs/PHASE8_4_2_REVIEW.md:109` says 717 passed; RESULTS says 721 passed.
   - `docs/research/phase8_4_2/acceptance_B_residvol.md:224`: “recomputed values sha256 `bc5e…` matches recorded values sha256 `False`” — the actual recorded and recomputed parquet hashes are both `bc5e193fd71e6dc6fa84ccf2992ed4f0a24cd590cf1d765384d9b053ac473b37` (verified by `shasum`); “False” is a report-assembly typo.
   - `acceptance_D_novel.md:234` says 39 execution records; actual `find … -name record.json | wc -l` = 40 (all created before the report timestamp).
2. **“Latest version” ordering is lexicographic** (`src/quantlab/lab/custom_factor.py:517-531,534-553` `sorted` directory names then `records[-1]`). With versions `1.0.9` and `1.0.10`, default `--version` (None) resolves `1.0.9`. Fix: semantic/last-registered ordering using `registered_at` or parsed version tuple.
3. **`short_history_slice` indexing typo** (`src/quantlab/lab/research_data.py:364-370`): `row_start=max(0, rows - rows)` is always 0; intended `n_rows - rows` (most recent short window). For `lookback <= 2`, `rows = min(n_rows, max(lookback-1,2))` is not actually shorter than `lookback`. Impact: short-history check exercises the oldest rows rather than recent boundary; no impact observed for A–D.
4. **Backtest path does not re-verify Python approval or validation-period coverage** (`src/quantlab/lab/custom_factor_backtest.py:91-111,202-217`): `resolve_external_factor_for_backtest` requires validation `status=PASS` + truncation/future checks and a covering factor **run**, but (a) looks up approval only to fill `approved`/`approval_id` and proceeds with `approved=false` if the approval record was removed; only `research reproduce --mode full` fails (`registry.py:741-752`, test `test_phase8_4_2_backtest_integration.py:457-469`); (b) does not check that `validation.json` start/end covers the backtest window (a validation on 2024–2025 is accepted for a 2016–2025 backtest). Docs promise “approval still required” only for full reproduction; still worth requiring a current approval hash match and validation-period coverage (or recording/disclosing the mismatch).
5. **`reference_comparison` is only blocking when it actually runs** (`factor_validation.py:967-1003`): missing reference or `APPROVAL_REQUIRED` reference is a non-critical WARN → validation PASS despite the DESIGN policy text (`PHASE8_4_2_DESIGN.md:275-277`) listing “reference comparison” among critical checks. Reuse detection is a single textual regex (`factor_validation.py:980`) catching only `import factor` / `from factor import`; `importlib.import_module("factor")` / `exec(open(...))` are not detected (mitigated because `factor.py` is not staged into the reference work dir and trusted subprocess is not a sandbox, but the stated guarantee is narrower than “must not import factor.py”). To make a reference mandatory, require `reference_comparison == PASS` for backtest or at least elevate unapproved reference to a blocking check.
6. **`duplicate_factor` semantics and sampling** (`factor_validation.py:359-456`): (a) correlation is a **pooled** rank correlation across dates on a 10-symbol × ~100–400-row sample (`sample_slice`, `research_data.py:354-361`); this is a heuristic, not mean cross-sectional rank correlation, and can differ materially from the full-panel similarity (B 60d reports 0.9571 pooled; full-panel is unknown). (b) Exact built-in duplicates yield validation PASS (non-blocking WARN policy, `factor_validation.py:413-447`, `validation_policy` 1154-1158); acceptance A’s `amihud_illiq_20` is an exact `amihud_20` replica (rank 1.0, `exact_match=True`, n_overlap 560) and validates PASS. The disclosure is present in `validation.json`, warnings, backtest lineage and report provenance (verified in A’s report.json), and is documented; flagging that downstream consumers checking only `validation_status` would miss the duplicate, and recommending a mean cross-sectional rank correlation / larger sample.
7. **Metadata/hash & snapshot scope** (`custom_factor.py:382-398,556-576,693-700`): `metadata_hash` excludes `direction`, `source_type`, `source_reference`, `author_type`, description (documented as “execution-relevant”), so a post-approval edit of `direction` in metadata neither conflicts on same-version registration nor invalidates approval; `direction` is currently not consumed by the backtest CLI (explicit `--direction`), so no behavioural leak today. Also `register_factor` snapshots `tests/test_factor.py` + `tests/reference.py` into the version dir but execution/validation read the **workspace** files and `working_matches_version` ignores test/reference changes, so `factor inspect` can say “working files match registered version” while test/reference differ from the snapshot.
8. **“Excess ann vs EW” definition undocumented** (`src/quantlab/engine/analytics.py:253-266`): it is `mean(daily strategy return − daily EW return) × 252` (arithmetic annualized active return), not the difference of annualized returns. A primary: report table baseline −11.42% (`report.json → excess_return.table`, `report.md:15198-15207`) vs headline annualized −4.92% minus EW +4.78% = −9.70%. Standard definition, but the report/section has no formula note; recommend labelling “annualized mean daily active return” (or add the CAGR-difference definition).
9. **Lifecycle not downgraded if re-validation FAILs** (`factor_validation.py:1205-1217`): after a version reached `VALIDATED`, a later validation run with FAIL updates `validation.json`/`validation_status=FAIL` but leaves `lifecycle_status=VALIDATED` (the `elif not passed and current == "DRAFT"` branch is unreachable after the preceding `if current == "DRAFT"` set `current="VALIDATING"`). Backtest still blocks on `validation.json` status, but `factor inspect`/Web could show VALIDATED lifecycle with failed validation.
10. **`prepare_full_reproduction` MISSING_ARTIFACT edge** (`custom_factor_backtest.py:417-420`, `registry.py:741-752`): a missing frozen-values artifact yields external classification `MISSING_ARTIFACT` → overall `NUMERICALLY_EQUIVALENT` and no returned error from `prepare_full_reproduction`; the subsequent `compile_spec_v2` then raises an uncaught provenance error instead of returning the `MISSING_ARTIFACT`/`FAILED` classification. Rare (frozen values verified at backtest creation), but the classifier contract is not honoured on this path. Also note “frozen hypothesis” is mutable workspace metadata (`manifest.json`/`hypothesis.md`) with no cryptographic pre-registration; A–D timestamps are consistent (frozen before registration/execution) but the platform does not enforce pre-registration.

---

## What was verified as correct / honest (no finding)

- **No task-specific hardcoding**: no acceptance factor names/formulas in `src/` diff or `skills/`; `grep` for `amihud_illiq|mm_resid_vol|beta_downside|signed_amount_imbalance|ql_accept_842` over `src/`, `tests/`, `skills/` returns nothing. Only pre-existing built-in `amihud_20/60` references exist. Skills are generic.
- **Targeted tests**: 24 Phase 8.4.2 tests pass, including the 3-way look-ahead leak test, constant/order/nondeterminism/reference-mismatch/reference-reuse tests, approval gating/hash binding, timeout/memory/output/stdout/busy/cancel limits, container `UNAVAILABLE` + command builder, immutable-spec preflight, `transformations: []` variation fix, and PIT masking after spec end.
- **3-way look-ahead check is effective for normal factors**: full/truncated/future-perturbed slices compare NaN pattern + values on rows ≤ midpoint; a global-statistic leak and a 1-day/20-day look-ahead crossing the cutoff are caught (existing unit test plus boundary analysis); slice boundary up to `end` excludes the 45-day label buffer from factor execution (`write_input_slice`/`make_slice`), and `label_valid_mask` excludes forward labels past `end_d`.
- **External-factor integration**: `external_factors.py` hash-verifies values/meta/validation evidence, enforces `data_version`, exact symbol grid, date coverage over the backtest window and `as_of >= end`, masks values after spec end to NaN (lines 372-498); engine never executes factor code; compile-time + run-time verification with store (`registry.py:349-377`); the bridge `resolve_external_factor_for_backtest` rejects unvalidated factors, period/data-version/coverage mismatches, and tampered values/meta/validation (verified by tests and code).
- **Statistical formulas**: `rank_ic_analysis` (per-date Spearman RankIC on eligible finite names ≥ min_names, Pearson IC, ICIR mean/std, Newey-West Bartlett HAC t with overlap-aware lag `max(4, ceil(h/spacing))`), `hac_t` formula, `execution_aware_forward_returns` (t+1 open entry, t+h close with backward last-valid-close fallback), per-date rank-OLS `neutralize_arrays` (PIT controls, eligibility) and performance metrics (Sharpe/MDD/CAGR, ddof=1) are implemented correctly for the horizon=signal-spacing case; only the h≠spacing quantile levels are flagged above.
- **Acceptance A–D audit (evidence-backed)**:
  - Hashes verified on disk: A values `b5e09b20…`, validation `ad978b7a…`, report.json `ab0df562…`, report.md `a0745e0f…`; D values `2159e192…`; B 60d/120d values `bc5e193f…` equal to the recomputed values file; independent references hash-match the reports (A `d1526734…`, B `62133afc…`, C `e3cfda59…`, D `a067f214…`) and contain no `factor` import; pre-fix failure records (`ModuleNotFoundError: No module named 'reference'` A/D; B 1.0.0 `6 failed, 9 passed`) exist as described.
  - Headline numbers cross-checked against `report.json`/acceptance JSON and match the reports: A −38.50% / Sharpe −0.1335 / MDD −63.38% / costs 217,296, liquidity variant −98.56%, raw RankIC +0.035168 (t 4.7797), cap+industry+liquidity residual −0.030127 (t −7.8507), raw expression-evaluated metrics exactly equal the Python factor run; B +127.24%/+162.86% with EW +56.93%, RankIC −0.06292 (t −9.30) / −0.09732 (t −8.92) / −0.05448 (t −7.70) / −0.08736 (t −7.57); C −72.90%/−60.07%/−43.85%, downside h5 RankIC −0.00430 (t −0.54); D primary −27.65% (Sharpe −0.0296, costs 687,112), raw −61.49%, liquidity −26.18%, h20 RankIC −0.037337 (t −5.6627), baseline and `raw_unneutralized` variation share `config_hash d6d1ddb467d8e71f` (verified no-op on e508243, disclosed).
  - Honesty checks pass: hypotheses declared before registration/execution (manifest `hypothesis_frozen_at` precedes registration in A/B/C/D); A falsification met via sign reversal disclosed; B sign reversal at h1/h2 and `volatility_60` 0.9571 duplicate disclosed; C `NOT_SUPPORTED` with no direction flip; D H1 supported / H2 partial / H4 `NOT_SUPPORTED`; quality gate FAIL (`formal_alpha_allowed=false`, `exploratory_allowed=false`, survivorship critical + delisting noncritical) in all report JSONs; duplicate evidence propagated to report `external_factor_provenance` (verified in A report); failed attempts and superseded versions retained (B 1.0.0/1.1.0/1.0.1/1.1.1; D 1.0.0 and 3 wrong test assertions); not-run items disclosed (B 120d full + liquidity, C ordinary/upside full + liquidity, D raw full); platform defects found by acceptance (test staging, duplicate blocking, immutable-spec config overwrite, variation no-op) disclosed and fixed on `e508243`/`5e78ce3`, with acceptance clearly labelled as run on `e508243`.
- **Caveat recorded (not a defect)**: acceptance artifacts were produced on `e508243`; because `5e78ce3` changes variation-override semantics and experiment cache keys, studies containing a `transformations` variation (D primary) are not expected to be byte-identical on re-execution under HEAD, and the docs state acceptance was on `e508243`.
