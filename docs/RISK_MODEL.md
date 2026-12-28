# Lightweight Style Risk Model (Phase 3.5)

Modules: `src/quantlab/risk/{base,exposures,covariance,specific_risk,factor_risk,attribution,constraints}.py`.
**This is not a commercial Barra model** — it is a transparent weekly academic-style factor risk model.

## Exposures (PIT at weekly signal dates)
Style (10): `market_beta`, `log_market_cap`, `log_float_market_cap`, `liquidity`, `volatility`, `downside_volatility`, `momentum`, `reversal`, `log_price`, `listing_age`.
Industry: PIT CSRC `industry_csrc` snapshots (49 quarterly files, genuine historical snapshots starting **2015-01-30**) mapped to broad sector (first letter of code, e.g. `J66`→`J`). All sectors are used with a deterministic reference sector omitted; missing/unknown industry (23.7% of all panel symbol-days overall, mostly not-yet-listed rows before listing/first snapshot or unmatched; among listed stocks industry coverage is ~99%) gets an explicit `"unknown"` dummy when present rather than being pooled with the reference sector. Missing rates are reported in `risk_cache/meta.json`; nothing is backfilled from current classifications.
Standardization: per-date cross-sectional winsorized z-score cap ±3; missing style → 0 after standardization and missing rates reported. Market intercept column `market` is included in design matrix X. Factor return estimation uses an identified parameterization: `market` factor return = cross-sectional equal-weighted mean return of the weekly regression sample; style and industry relative returns are estimated by regressing excess returns (`y - market`) on style exposures + industry dummies (reference sector relative effect 0), with no intercept. This avoids conflating the omitted reference sector with the market factor.

## Model
- Weekly returns (Friday/signal-date grid) regressed cross-sectionally on lagged PIT exposures: `r_t = X_{t-1} f_t + epsilon_t` (OLS with tiny ridge). Exposures are PIT; no same-day look-ahead.
- Factor covariance `F`: EWMA (halflife 26 weeks) + Ledoit-Wolf (2004) analytic shrinkage (constant-correlation target; `rho_hat` uses `0.5*rbar*(sqrt(S_jj/S_ii)+sqrt(S_ii/S_jj))*pi_ij` off-diagonal term) + PSD projection (eigenvalue floor 1e-12); annualized ×52. Methods selectable: `ewma`, `ledoit_wolf`, `fixed`, `none`.
- Specific risk `D`: diagonal EWMA of squared residuals (halflife 13 weeks), annualized ×52, floor 5% annual vol, cross-sectional median fallback for missing; `diagnostics` report median/mean/P90 specific vol and missing fraction.
- `Sigma = X F X^T + D`; portfolio variance uses low-rank operator `(X^T w)^T F (X^T w) + sum D w^2`; never dense inversion of ~5,900 stocks. `dense_covariance()` refuses >2000 assets and exists for tests/small subsets only.

## Risk analytics
- `RiskForecast`: `portfolio_variance/vol`, `tracking_error`, `factor_exposure`, `style_exposures`, `industry_exposures`, `risk_contributions` (component/marginal/factor/specific, variance-additive; additivity error reported), `factor_risk_contributions` (by factor, style vs industry vs specific; additivity error), `forecast_vs_realized`.
- `attribution.py`: per-stock risk contribution table, factor risk table, exposure history, factor return attribution (specific residual explicitly NOT Alpha), forecast-vs-realized table.
- `constraints.py`: risk constraint evaluation (`max_portfolio_vol`, `max_tracking_error`, style/industry limits) with violation listings.

## Commands & cache
`quantlab risk exposure|covariance|attribution|report [--json]`.
Caches: `artifacts/research/phase3_5/risk_cache/{meta.json,style.npy,industry.npy,factor_history.npz,mkt_state.npz,dataset_eligible.npy}`.
Tests: covariance PSD/shrinkage, contribution additivity, tracking error, dense covariance PSD, factor attribution reconciliation.
