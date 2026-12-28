# Unified Walk-Forward Validation (Phase 3.5)

Modules: `src/quantlab/validation/{purged_split,walk_forward}.py`.

## Modes & reference windows
- `rolling`: default 3y train / 6m valid / 6m test, step 6m.
- `expanding`: optional 5y / 1y / 1y (training from 2016 fixed, growing).
- `purged`: rolling with explicit label purge.
- `nested`: rolling outer test windows with inner validation folds in training (hyperparameter selection).
- `embargo_days=5` trading days; `purge=True` by default; `horizon` 5 trading days (10/20 supported for labels).

## Purge/embargo rule
`label_cutoff_row = test_start_row - 1 - embargo_days`. Any training/validation signal date with calendar row `r` is usable only if `r + horizon <= label_cutoff_row` (its forward-return label must be fully realized before the embargo/test window). Tested in `test_purged_splits_no_label_overlap`; prevents train/validation/test label overlap.

## Per-window procedure (independent, frozen)
1. Data quality check (coverage, eligible names, universe PIT).
2. Factor selection + direction + correlation clustering + family cap using training-window labels realized by cutoff only.
3. Preprocessing/model fit: combiner weights/directions or ML scaler/coefficients trained on train window (labels realized).
4. Validation parameter checks/permutation importance (never test).
5. Freeze model; predict test window.
6. Outputs per window: train/valid/test intervals, selected factors, directions, weights, parameters, feature importance, data quality, test evaluation (RankIC/HAC/t quantiles/turnover/yearly).

## Stitched test backtest (continuity)
Test-window scores are concatenated into a single score panel; ONE continuous engine backtest runs from the trading day after the first test signal date through 2025-12-31. Capital, cash, positions, lots, limits, T+1 and dividend accounting continue across window boundaries — capital is never reset per window. Per-window metrics from sliced continuous NAV are reported alongside standalone test evaluations.

## Caveats
2016–2025 is historical simulation OOS only (already viewed in earlier phases); not independent forward evidence. Window intervals and selections are saved under `artifacts/experiments/phase3_5/matrix/walkforward/` and `selection_rolling.json`. Monthly/quarterly robustness variants carry the latest weekly score forward (PIT, <=14 days, documented).
