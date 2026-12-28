# Machine Learning Alpha (Phase 3.5)

Module: `src/quantlab/alpha/ml.py`; Group D runner `scripts/phase35_run_matrix_cd.py`; artifacts `artifacts/experiments/phase3_5/matrix/group_d.json`, `walkforward/D*.json`.

## Models
D1 Linear, D2 Ridge (alpha=1.0), D3 Lasso (alpha=1e-4, max_iter=5000), D4 ElasticNet (alpha=1e-4, l1_ratio=0.5), D5 LightGBM (`n_estimators=100, learning_rate=0.05, num_leaves=15, max_depth=4, min_child_samples=100, subsample=0.8, colsample_bytree=0.8`, optional dependency; if unavailable an explicit error is recorded and the cell is retained as failed).

## Labels
Primary Group D label: 5-day forward excess return (cross-sectional demeaned per date) computed with execution-aware forward returns (next-open entry → close at t+h, mark-to-market on gaps, no look-ahead escape). Supported label builders: `return`, `excess_return`, `rank`; horizons 5/10/20.

## Inputs
- Training-window selected audited price-volume/share/liquidity/technical factors (selected by the same training-only FactorSelector).
- Historical PIT risk style exposures (`risk_market_beta`, `risk_log_market_cap`, `risk_log_float_market_cap`, `risk_liquidity`, `risk_volatility`, `risk_downside_volatility`, `risk_momentum`, `risk_reversal`, `risk_log_price`, `risk_listing_age`).
- Historically known market state (`mkt_ret_20`: trailing 20-day EW market return; `mkt_vol_20`: annualized trailing 20-day EW market return volatility), broadcast across symbols.

## Leakage protections (tested)
- Strict time-series walk-forward (rolling 3y/6m/6m, purge + 5-day embargo); no random shuffle across time.
- Training dates restricted to `rows + horizon <= label_cutoff_row` (immature future labels cannot enter training).
- Feature cross-sectional standardization uses only each date's cross-section (causal); pooled scaler mean/std fit on training rows only; applied to test unchanged.
- Test labels/features never enter fit or scaler; predictions depend on test features only; mutable test labels do not change fitted state/predictions.
- Validation window (inside training, purged) used for permutation importance; never test.
- Model payload is schema-validated/checksummed in Model Registry; no pickle.

## Evaluation & comparison
Walk-forward test scores are stitched and run in one continuous engine backtest (same costs/constraints as Group C). Compare against C1/C3 equal-weight and simple combinations; if not robustly better, record and do not force keep as formal candidate. Feature importance (coefficients / LightGBM split importance / validation permutation) recorded per window and aggregated. Full results in `docs/PHASE3_5_RESULTS.md`.

## Reproduction
`uv run quantlab walkforward run --model D2_ridge --json`; `scripts/phase35_run_matrix_cd.py --groups D`.
Tests: `test_ml_data_isolation_scaler_and_serialization`.
