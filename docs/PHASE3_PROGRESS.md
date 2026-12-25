# Phase 3 Progress — Factor Research Platform

**Branch:** `siyu618/phase3-factor-research` (base `main` @ `1dfc923`)
**Warehouse:** `/Users/zhiyutian/quantlab/data`, data version `dv_aa0f5ec7e4e8`
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`

## Done

- [x] Baseline read + tests (135 passed, 1 skipped).
- [x] Factor registry v2 (`FactorDefinition`, `FactorRegistry`, YAML, hashes,
      aliases, disable/enable) + 39-factor library (6 categories) + legacy
      Phase 2 compatibility.
- [x] Two window modes (`valid_observations` / `trading_days`), span cap,
      staleness/carry policies, diagnostics columns; all-factor prefix
      invariance tests in both modes.
- [x] `FactorPreprocessor` (winsorise/standardise/missing/validity; neutralise
      unavailable without historical aux) + `FactorStore` cache layers.
- [x] `ResearchPanel` + `ForwardReturnCalculator` (5 return modes × 3 samples,
      reason codes, missing analysis; execution-aware exit look-ahead fixed).
- [x] Analytics: IC/RankIC (HAC/non-overlap/bootstrap), quantile non-overlap
      NAV, extreme bands & nonlinearity, decay/half-life, turnover/cost,
      stability/regimes, correlation/clusters/incremental, attribution helper,
      robustness (purge/embargo, BH-FDR, DSR).
- [x] Research engine (resumable, background, checkpoints, failure retention,
      artifact layout, report + overview, manager list/show/compare/replay/
      search) + CLI (`factor ...`, `research ...`).
- [x] Tests: `test_factors_v3.py` (48), `test_windows_preprocessing_v3.py` (9),
      `test_research_stats_v3.py` (14), `test_research_pipeline.py` (8) +
      regression tests; full suite passing; ruff clean.
- [x] Phase 2 independent correctness review script
      (`scripts/verify_phase2_reference.py`) — all 11 real-data checks pass.
- [x] Real Experiment 1: Phase 2 weekly IC + portfolio backtest reproduced
      exactly; baseline research `res_reversal_20_baseline`; trading-days
      engine backtest `p3_rev20_trading_days`.
- [x] Real Experiment 2: tail buckets `exp2_tail_buckets.{json,parquet}`.
- [x] Real Experiment 3: rebalance frequency engine variants `p3_exp3_*`.
- [x] Real Experiment 4: one-variable PIT filter engine + research masks
      (`p3_exp4_*`, `exp4_filters.json`).
- [x] Real Experiment 5: trading_days vs valid_observations research compare +
      engine (`exp5_window_definition.json`).
- [x] Real Experiment 7: attribution (`exp7_attribution.json`).
- [x] Docs: PHASE3_DESIGN, FACTOR_LIBRARY, FACTOR_RESEARCH,
      FACTOR_PREPROCESSING, STATISTICAL_METHODS, RESEARCH_DISCIPLINE,
      REVERSAL_20_RESEARCH; skills quant-research, quant-diagnostics + updates.
- [x] `scripts/example_factor_api.py`.

## In progress

- [ ] Experiment 6: 39-factor batch evaluation (`res_factor_library_2016_2025`,
      running via `configs/research/factor_library.yaml`) → factor library
      results table, overview HTML, FDR/correlation findings.
- [ ] `res_reversal_20_trading_days` full research report run.
- [ ] Independent review agent (running) → fix findings → PHASE3_REVIEW.md.
- [ ] Final docs: PHASE3_RESULTS.md, PHASE3_REVIEW.md, performance/data
      coverage updates, PHASE3_PROGRESS final.

## Blockers

- None. Historical industry classification / free-float market cap are not in
  the warehouse; neutralisation is explicitly reported unavailable (never
  backfilled). Historical ST only Shenzhen; limit pools recent dates only.

## Next

1. Finish batch run → inspect library_summary / correlation / overview.
2. Run `configs/research/reversal_20_trading_days.yaml` full.
3. Apply independent review fixes + rerun affected experiments/reports.
4. Update final docs, tests, commit, push branch.
