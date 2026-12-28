---
name: quant-portfolio
description: Use when asked to optimize a portfolio with constraints or compare optimizer methods (equal weight, rank weight, inverse vol, min variance, mean variance, risk parity, risk-constrained, cost-aware) in quantlab Phase 3.5.
---

# quant-portfolio — Portfolio Optimization

Code: `src/quantlab/optimization/{base,equal_weight,minimum_variance,mean_variance,risk_parity,turnover,cost_model,solver}.py`; engine hook strategy `optimized_weights` with PIT `target_weight_panel`.

## Methods
1. Equal Weight; 2. Alpha Rank Weight; 3. Inverse Volatility; 4. Minimum Variance; 5. Mean Variance; 6. Risk Parity; 7. Risk-Constrained Alpha; 8. Transaction-Cost-Aware.
Objective: `alpha'w - lambda_risk w'Sigma w - lambda_turnover ||w-w_prev||_1 - estimated_cost(w,w_prev)`; alpha is cross-sectionally standardized (winsorized z-score), not raw return; risk annualized variance; lambdas are preference parameters, not return calibration.

## Constraints
long_only, min/max stock weight, max industry weight/deviation, max style exposure, max portfolio vol, max tracking error, max turnover, min/max positions, cash reserve, liquidity participation, frozen positions, suspended/non-tradeable holdings. Non-convex position count handled by preselection heuristic (documented). Infeasible constraints NEVER silently ignored: explicit `status=infeasible/fallback`, `infeasibility_reasons`, fallback method recorded.

Continuous target weights vs actual fills: execution uses shared engine (lots, limits, T+1, cash, costs) and reports target-vs-actual diagnostics.

## Commands
```bash
uv run quantlab portfolio optimize --method minimum_variance --json
uv run quantlab portfolio analyze --json
uv run python scripts/phase35_run_matrix_e.py --methods minimum_variance
```
Artifacts: `artifacts/experiments/phase3_5/matrix/group_e.json`, `targets_e/`, `runs/E*.json`.
Docs: `docs/PORTFOLIO_OPTIMIZATION.md`, `docs/TRADING_RULES.md`.
