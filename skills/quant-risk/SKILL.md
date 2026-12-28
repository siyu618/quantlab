---
name: quant-risk
description: Use when asked about the lightweight style risk model (exposures, covariance, specific risk, risk contributions, tracking error, factor risk attribution) in quantlab Phase 3.5.
---

# quant-risk — Lightweight Style Risk Model

Not a commercial Barra model. Code: `src/quantlab/risk/{base,exposures,covariance,specific_risk,factor_risk,attribution,constraints}.py`.

## Model
- `r = X f + epsilon`; PIT weekly exposures: market_beta, log_market_cap, log_float_market_cap, liquidity, volatility, downside_volatility, momentum, reversal, log_price, listing_age + PIT CSRC industry sector dummies (+ market intercept).
- Cross-sectional OLS factor returns (weekly returns on lagged PIT exposures), EWMA + Ledoit-Wolf shrinkage factor covariance with PSD projection, EWMA squared-residual diagonal specific risk.
- `Sigma = X F X^T + D` applied via low-rank operators; dense covariance only for small subsets/tests; never dense inversion of ~5,900 stocks.
- Risk contributions: per-stock factor/specific + marginal risk + tracking error; additivity checked.

## Commands
```bash
uv run quantlab risk exposure --json
uv run quantlab risk covariance --json
uv run quantlab risk attribution --json
uv run quantlab risk report --json
```
Caches: `artifacts/research/phase3_5/risk_cache/` (weekly style/industry arrays, factor history, meta).
Gaps: CSRC industry snapshots start 2019 (earlier unknown → 0 dummies); free-float unavailable; SH/BJ ST gaps.
Docs: `docs/RISK_MODEL.md`, `docs/RETURN_ATTRIBUTION.md`.
