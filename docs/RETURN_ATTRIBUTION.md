# Return Attribution & Cost Attribution (Phase 3.5)

Script: `scripts/phase35_run_attribution.py`; modules `risk/attribution.py`, `experiments/phase35_common.py`; artifacts `artifacts/experiments/phase3_5/attribution/{model}.json`, `attribution.json`.

## Models attributed
`B1_min_float_cap_remediated`, `C1_equal_weight`, `C3_family_equal_weight`, `C4_historical_ic_weight`, `D2_ridge`, `E1_equal_weight`, `E4_minimum_variance`, `E7_risk_constrained_alpha`, `E8_transaction_cost_aware` (selected main strategies).

## Decomposition
- **Factor return attribution**: uses actual daily position weights on weekly risk-exposure dates and the lightweight risk model factor returns: `w_t' X_t f_{t+1}` decomposed into `market` (intercept), style factors (market_beta, log caps, liquidity, volatility, downside vol, momentum, reversal, price, listing age), and industry dummies; **specific residual** = realized period return − factor return. Specific residual is explicitly NOT Alpha; it contains costs, timing, stock-specific and unexplained effects.
- **Reconciliation**: simple-sum realized, factor, specific and additivity error reported (`sum specific = realized − factor`); compounded vs simple-sum compounding interaction documented. Weekly period returns use NAV between consecutive exposure dates with actual positions.
- **CAPM beta vs EW** and active return / tracking error / IR vs gross equal-weight benchmark from daily NAV.
- **Cost attribution** from engine daily columns: commission, stamp duty, transfer fee, slippage cost; total costs CNY, cost-drag fraction (total/avg NAV), annualized cost drag.
- **Cash drag**: opportunity cost `sum(cash_weight_t * benchmark_ew_return_t)` (foregone benchmark return on uninvested cash).
- **Unfilled orders**: rejected order count/notional and next-trading-day-return opportunity proxy by side (diagnostic, not a counterfactual backtest).
- **Delisting loss**: engine delisted settlement realized P&L and settlement count.
- **Gross/Net Alpha**: net total return, EW benchmark total return, net alpha, estimated gross total return (net + cost drag), estimated gross alpha; IR/TE; factor exposure contribution.

## Waterfall & tables
The report renders per-model attribution table, factor contribution table (market/style/industry/specific), cost table, and a waterfall chart for the first attributed model. Attribution numbers are only meaningful conditional on the risk model's style/industry coverage (industry gap pre-2019 documented).
