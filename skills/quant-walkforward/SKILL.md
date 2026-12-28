---
name: quant-walkforward
description: Use when asked to run or inspect unified walk-forward validation (rolling/expanding/purged/embargo/nested), understand purge/embargo label overlap, or verify stitched continuous test backtests in quantlab Phase 3.5.
---

# quant-walkforward — Unified Walk-Forward Validation

Code: `src/quantlab/validation/{purged_split,walk_forward}.py`; experiments `scripts/phase35_run_matrix_cd.py`.

## Reference design
- Primary: rolling 3y train / 6m valid / 6m test, step 6m (weekly signal dates).
- Supplemental: expanding 5y/1y/1y.
- Modes: `rolling`, `expanding`, `purged`, `nested` (inner validation folds).
- Purge: training/validation dates must satisfy `row + horizon <= label_cutoff_row` where `label_cutoff_row = test_start_row - 1 - embargo_days`. Embargo default 5 trading days. No validation/test label overlap.
- Each window independently: data quality → universe (PIT eligibility) → factor selection/direction/clustering (training only) → preprocessing scaler → model train → validation params → freeze → test prediction.
- Scores from non-overlapping test windows are stitched into one panel and backtested in ONE continuous engine run so cash/holdings carry across window boundaries (capital is never reset per window).
- 2016–2025 is historical simulation OOS, exploratory (already viewed), not truly independent forward.

## Commands
```bash
uv run quantlab walkforward run --model C3_family_equal_weight --json
uv run quantlab walkforward run --model D2_ridge --json
uv run python scripts/phase35_run_matrix_cd.py --models C3_family_equal_weight,D2_ridge
```
Artifacts: `artifacts/experiments/phase3_5/matrix/walkforward/` (per-window train/valid/test, selected factors, weights, params, importances, test evaluation), `selection_rolling.json`.
Docs: `docs/WALK_FORWARD.md`, `docs/RESEARCH_DISCIPLINE.md`.
