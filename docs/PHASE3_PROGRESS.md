# Phase 3 Progress — Factor Research Platform

**Branch:** `siyu618/phase3-factor-research` (base `main` @ `1dfc923`)
**Warehouse:** `/Users/zhiyutian/quantlab/data`, data version `dv_aa0f5ec7e4e8`
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`

## Done

- [x] Baseline read + tests (135 passed, 1 skipped).
- [x] Factor registry v2 (`FactorDefinition`, `FactorRegistry`, YAML, hashes,
      aliases, disable/enable, parameter overrides) + 39-factor library (6
      categories) + legacy Phase 2 compatibility.
- [x] Two window modes (`valid_observations` / `trading_days`), span cap,
      staleness/carry policies, diagnostics columns; all-factor prefix
      invariance tests in both modes; `resolve_definition` lookback/min_obs
      scaling fixed (independent review).
- [x] `FactorPreprocessor` (winsorise/standardise/missing/validity; neutralise
      unavailable without historical aux) + `FactorStore` cache layers.
- [x] `ResearchPanel` + `ForwardReturnCalculator` (5 return modes × 3 samples,
      reason codes, missing analysis; execution-aware exit look-ahead fixed;
      metadata-based delisting classification; no-bar signal guard).
- [x] Analytics: IC/RankIC (HAC/non-overlap/bootstrap), quantile non-overlap
      NAV + per-group turnover (oriented score), extreme bands & nonlinearity
      (Spearman), decay/half-life, turnover/cost, stability/regimes,
      correlation/clusters/incremental, attribution helper, robustness
      (purge/embargo, BH-FDR, DSR), constant/empty edge cases.
- [x] Research engine (resumable with data-version + implementation guards,
      background, checkpoints, failure retention, holdout enforcement,
      artifact layout, report + overview, manager list/show/compare/replay/
      search/export) + CLI (`factor ...`, `research ...`).
- [x] Tests: 223 passed, 1 skipped; ruff clean. New modules:
      `test_factors_v3.py`, `test_windows_preprocessing_v3.py`,
      `test_research_stats_v3.py`, `test_research_pipeline.py`.
- [x] Phase 2 independent correctness review
      (`scripts/verify_phase2_reference.py`) — all 11 real-data checks pass.
- [x] Real Experiment 1: Phase 2 weekly IC + portfolio backtest exact
      reproduction; Phase 3 baseline research; trading-days engine backtest.
- [x] Real Experiment 2: tail buckets `exp2_tail_buckets.{json,parquet}`.
- [x] Real Experiment 3: rebalance frequency engine variants `p3_exp3_*`.
- [x] Real Experiment 4: one-variable PIT filter engine + research masks.
- [x] Real Experiment 5: trading_days vs valid_observations research + engine.
- [x] Real Experiment 7: attribution + engine decomposition.
- [x] Independent adversarial review agent: all P0/P1 fixed with regression
      tests; selected P2 fixed; findings documented in `docs/PHASE3_REVIEW.md`.
- [x] Docs: PHASE3_DESIGN, FACTOR_LIBRARY, FACTOR_RESEARCH,
      FACTOR_PREPROCESSING, STATISTICAL_METHODS, RESEARCH_DISCIPLINE,
      REVERSAL_20_RESEARCH, PHASE3_REVIEW, PHASE3_RESULTS (final numbers
      pending the post-review reruns).
- [x] Skills: quant-research, quant-diagnostics + updated quant-factor,
      quant-review, quant-report.
- [x] `scripts/example_factor_api.py` + `scripts/phase3_library_summary.py`.

## In progress (post-review reruns)

- [ ] Experiment 6: 39-factor batch evaluation rerun with orientation + review
      fixes (`res_factor_library_2016_2025`) → fill results table/correlation
      in PHASE3_RESULTS, regenerate overview.
- [ ] Baseline + trading_days research rerun with review fixes.
- [ ] Experiments 2/4/5/7 rerun after review fixes.
- [ ] Final independent phase2 verification on refreshed baseline artifacts.
- [ ] Final docs numbers, test count, commit & push.

## Blockers

- None external. Historical industry classification / free-float market cap are
  unavailable (reported explicitly; never backfilled). Historical ST only SZ;
  limit-pool history recent only.

## Next

1. Finish reruns, extract final numbers via `scripts/phase3_library_summary.py`.
2. Update PHASE3_RESULTS/REVERSAL docs and PERFORMANCE.
3. Final ruff + pytest + replay/report checks, commit, push branch, report.
