# Multi-Factor Alpha Models (Phase 3.5)

Modules: `src/quantlab/alpha/{base,weighting,combination,selection,evaluation,prediction,ml}.py`; pipeline `src/quantlab/experiments/phase35_alpha_pipeline.py`.

## Abstractions
- `AlphaDataset`: signal dates, rows (trading calendar indices), symbols, feature matrices [n_dates, n_syms], PIT eligibility, forward-return labels, horizon, factor families.
- `AlphaSignal`, `AlphaModel`, `FactorCombiner`, `FactorSelector` + `FactorSelectorConfig/Result`.
- `AlphaTrainer` orchestration lives in `validation/walk_forward.py` (`WalkForwardTrainer`).

## 8 combiners
1. `equal_weight` (cross-sectional z-scores, equal weights)
2. `equal_rank` (rank percentile, equal weights)
3. `family_equal_weight` (equal weight across governance families, equal within family)
4. `historical_ic_weight` (|realized mean RankIC|)
5. `historical_icir_weight` (|realized ICIR|)
6. `exponential_ic_weight` (exponentially decayed IC, halflife in dates)
7. `covariance_adjusted` (ridge-regularized inverse factor-score correlation × IC vector, non-negative clipped)
8. `orthogonalized` (sequential per-date cross-sectional residualization against earlier factors, re-standardized)

All combiners align direction using training-window realized labels, handle missing factors by reweighting over available factor weights (`reweight`) or requiring all (`strict`), and freeze weights at training cutoff. **IC weight label delay rule**: a label at signal date index *s* with horizon *h* trading days is realized at `rows[s] + h`; it may be used at signal date *t* only if `rows[s] + h <= rows[t]` (and <= `label_cutoff_row`). A 5d label from T-1 cannot be used at T. Tested in `test_ic_weight_label_delay`.

## ML alpha (`alpha/ml.py`)
- Algorithms: Linear, Ridge, Lasso, ElasticNet (scikit-learn) and LightGBM (optional; explicit `MLUnavailable` if absent).
- Labels: 5/10/20d forward return, excess return (cross-sectional demean), cross-sectional rank; explicit next-open execution via execution-aware forward returns.
- Inputs: selected audited price-volume factors + PIT risk style exposures (`risk_*`) + cap/liquidity/momentum/etc. + historically known market state (`mkt_ret_20`, `mkt_vol_20`).
- Isolation: training dates restricted to labels realized by cutoff; per-date cross-sectional standardization only (causal); pooled scaler fit on training rows only; no random shuffle across time; test labels never enter training; serializable payload (`to_dict/from_dict`, hash-checked by model registry).
- Compare with equal-weight; keep only if robustly better (otherwise record).

## Factor screening & governance (`phase35_screening.py`, `alpha/selection.py`)
Descriptive screening over all registered factors (64; 1 unavailable `free_float_market_cap`): coverage, 5d RankIC/Pearson IC, ICIR, HAC t, BH-FDR q, decay (1/5/10/20d), quintile monotonicity/spread, rank stability, top/bottom decile turnover + cost proxy, yearly stability, style rank correlations, industry R², extreme-tail coverage, cross-factor correlation/clustering, high-corr/opposite-equivalent/same-formula-different-window groups, approximate incremental IC, and Bias Audit.
Model selection (`FactorSelector`) runs inside each walk-forward training window only: filters by coverage/|RankIC|/|t|/FDR/status, complete-linkage correlation clustering, cluster representative, same-base dedupe, family cap (`max_per_family=1`), incremental IC, and reports rejected reasons. This prevents multi-window same-factor implicit over-weight and full-sample leakage.

## Known limitations
Approximate incremental IC is derived from the correlation matrix and IC vector; full-sample screening is exploratory; Walk-Forward test periods overlap historical research; no true prospective evidence yet.
