# Portfolio Optimization (Phase 3.5)

Modules: `src/quantlab/optimization/{base,equal_weight,minimum_variance,mean_variance,risk_parity,turnover,cost_model,solver}.py`; engine strategy `optimized_weights` + `target_weight_panel` hook.

## Problem & objective
`OptimizationProblem`: symbols, alpha scores (higher better), `RiskForecast` (low-rank `Sigma=XFX^T+D`), previous weights, constraints, frozen weights, tradeable mask, ADV20, capital, benchmark weights, risk aversion λ, turnover aversion γ, `TransactionCostModel`.

Objective (mean-variance / cost-aware): `max alpha_std^T w - λ_risk w^T Sigma w - λ_turnover ||w - w_prev||_1 - estimated_cost(w,w_prev)`.
- Alpha is cross-sectionally standardized (winsorized z-score, clipped ±3), never raw returns; alpha units are standardized score units.
- Risk is annualized variance; λ_risk is a preference parameter, not an expected-return calibration. λ_turnover is in score units per unit L1 turnover.
- Cost model: commission rate with minimum, sell-side stamp duty, transfer fee, bps slippage, optional square-root impact `Y*sigma*sqrt(order/ADV)`.

## 8 methods
`equal_weight`, `alpha_rank_weight`, `inverse_volatility`, `minimum_variance`, `mean_variance`, `risk_parity` (convex log-barrier ERC, free scaling then rescale, capped water-fill fallback), `risk_constrained_alpha` (max vol/TE/style/industry constraints), `transaction_cost_aware`.

## Constraints
long_only, min/max stock weight, max industry weight, max industry deviation vs benchmark, max style exposure, max portfolio vol, max tracking error, max turnover (one-way `0.5*sum|w-w_prev|`), min/max positions, cash reserve, liquidity participation (ADV-based weight cap), frozen positions (fixed weights), suspended/non-tradeable holdings (locked at previous weight).
- Non-convex position counts handled explicitly by top-alpha preselection heuristic when `max_positions` set; min positions enforced through min weight/capacity prechecks and violation checks.
- Infeasible constraints are NEVER silently ignored: `infeasibility_precheck` detects capacity/cardinality/frozen/budget conflicts; solvers return explicit `status=fallback|infeasible`, `infeasibility_reasons`, `fallback_method`, and constraint diagnostics. Fallback can be disabled (`allow_fallback=False`).
- Continuous target weights vs actual fills: optimizer emits PIT per-signal-date `target_weight_panel`; engine executes with lots, limits, suspension, cash, T+1, min commission and real costs. Diagnostics report target-vs-actual status counts, fallback counts, violations, average positions/vol/turnover/target sum.

## Commands
`quantlab portfolio optimize --method <m> [--json]`; `quantlab portfolio analyze [--json]`; Group E script `scripts/phase35_run_matrix_e.py --methods ...`.
Tests: all 8 methods respect constraints, frozen weight preservation, explicit infeasible/fallback, risk-parity equal contributions, cost-aware turnover reduction.
