# Operator Registry (Phase 4.1)

Single unified registry in `src/quantlab/engine/operators.py` (backed by the expression function registry in `src/quantlab/engine/expressions.py`, existing factor library, portfolio engine, benchmark, bias-audit, quality-gate and Phase 4 infrastructure). No duplicate registry.

- **Total operators**: 109 (94 available, 15 unavailable)
- **Available by category**: `{'data': 7, 'universe': 7, 'time_series': 15, 'cross_section': 11, 'arithmetic': 13, 'alpha': 1, 'portfolio': 6, 'execution': 7, 'analytics': 17, 'validation': 10}`
- Every entry carries: name, category, version, description, inputs/outputs schema, param schema, data deps, time deps, cache policy, resource estimate, reproducibility requirement, examples, `available` flag and reason when unavailable.
- Unimplemented or non-reachable capabilities are registered `available=false` with a reason; referencing one in a Spec fails compilation with `UNSUPPORTED_CAPABILITY` (never a fake/empty implementation).

## Unavailable operators (honest capability gaps)

| Operator | Category | Reason |
|---|---|---|
| elasticnet | alpha | no generic rolling elastic-net training pipeline implemented |
| equal_weight_factor | alpha | no dedicated Spec V2 alpha-combiner keyword; equivalent result is expressible in feature expressions via add(rank(f1), rank(f2)) (documented expression operators) |
| ic_weight | alpha | IC dynamic weighting requires per-window training pipeline; not wired as a generic operator (Phase 3.5 alpha pipeline has study-specific implementation) |
| icir_weight | alpha | ICIR dynamic weighting requires per-window training pipeline; not wired as a generic operator |
| lasso | alpha | no generic rolling lasso training pipeline implemented |
| lightgbm | alpha | implementation exists in quantlab.alpha.ml (Phase 3.5 pipeline); not yet adapted to the generic operator interface |
| linear_regression | alpha | generic rolling regression training pipeline not wired (Phase 3.5 ML pipeline is study-specific) |
| rank_weight | alpha | rank weighting is available as the composable expression operator rank(x); no separate signal-combiner keyword is wired |
| ridge | alpha | implementation exists in quantlab.alpha.ml for Phase 3.5 walk-forward pipeline; not yet adapted to the generic operator interface |
| cost_aware_optimization | portfolio | no integrated per-rebalance cost-aware optimizer; quantlab.optimization.turnover/cost_model are standalone helpers |
| industry_constraint | portfolio | portfolio engine has no industry-constrained weight optimizer; not implemented |
| inverse_volatility | portfolio | dynamic per-rebalance weighting not supported by the portfolio engine (only static custom weights exist) |
| mean_variance | portfolio | quantlab.optimization.mean_variance exists for static inputs; dynamic per-rebalance optimization not wired into execution |
| minimum_variance | portfolio | quantlab.optimization.minimum_variance accepts a static covariance estimate; no per-rebalance dynamic weight panel is wired into execution |
| risk_parity | portfolio | quantlab.optimization.risk_parity accepts a static covariance estimate; no per-rebalance dynamic weight panel is wired into execution |

## All registered operators

| Operator | Category | Ver | Available | Description | Data deps | Cache policy |
|---|---|---|---|---|---|---|
| elasticnet | alpha | 1 | NO | Elastic net regression predictor. | — | content_addressed |
| equal_weight_factor | alpha | 1 | NO | Equal-weight combination of cross-sectional ranked features via composable expressions. | — | content_addressed |
| existing_factor | alpha | 1 | yes | Registered factor library factor (39+ built-in factors with metadata + implementation hash) evaluated on the PIT panel. | stock_bars, adj_factors, stock_dividends, share_capital, float_shares_daily, industry_csrc | content_addressed |
| ic_weight | alpha | 1 | NO | IC-weighted factor combination (requires walk-forward training-window IC weights). | — | content_addressed |
| icir_weight | alpha | 1 | NO | ICIR-weighted factor combination (walk-forward training-window ICIR weights). | — | content_addressed |
| lasso | alpha | 1 | NO | Lasso regression predictor. | — | content_addressed |
| lightgbm | alpha | 1 | NO | LightGBM predictor (Phase 3.5 alpha.ml has a study-specific implementation). | — | content_addressed |
| linear_regression | alpha | 1 | NO | Cross-sectional / time-series linear regression predictor. | — | content_addressed |
| rank_weight | alpha | 1 | NO | Weights proportional to cross-sectional rank of each component signal. | — | content_addressed |
| ridge | alpha | 1 | NO | Ridge regression predictor (Phase 3.5 alpha.ml has a walk-forward implementation). | — | content_addressed |
| annual_return | analytics | 1 | yes | Annualized return from NAV (252 trading days/year). | — | content_addressed |
| attribution | analytics | 1 | yes | Style/industry/specific return attribution (ridge cross-sectional regression, approximate). | — | content_addressed |
| capacity | analytics | 1 | yes | Model-conditional capacity diagnostic (traded notional vs ADV / participation; NOT real capacity). | — | content_addressed |
| exposure | analytics | 1 | yes | Selection/holding style and industry exposure diagnostics (market cap percentile, industry weights). | — | content_addressed |
| hac_t | analytics | 1 | yes | Newey-West HAC t-statistic for a time series (default lag 4). | — | content_addressed |
| ic | analytics | 1 | yes | Weekly cross-sectional Pearson IC (factor vs execution-aware forward returns; label-valid dates only). | stock_bars, adj_factors, trade_calendar | content_addressed |
| icir | analytics | 1 | yes | ICIR = mean(IC)/std(IC) with t-stat and positive rate. | — | content_addressed |
| information_ratio | analytics | 1 | yes | Active return / tracking error vs benchmark (daily, annualized). | — | content_addressed |
| matched_random | analytics | 1 | yes | Matched random control selection: deterministic_nearest_match vs randomized_matched_sampling with match diagnostics. | — | content_addressed |
| max_drawdown | analytics | 1 | yes | Maximum peak-to-trough drawdown of NAV. | — | content_addressed |
| multiple_testing | analytics | 1 | yes | Benjamini-Hochberg FDR across the experiment family p-values. | — | content_addressed |
| quantile_analysis | analytics | 1 | yes | Cross-sectional quantile group forward returns, monotonicity and group1-minus-last HAC t. | — | content_addressed |
| rank_ic | analytics | 1 | yes | Weekly cross-sectional Spearman Rank IC with ICIR and Newey-West HAC t (lag 4). | — | content_addressed |
| rolling_metrics | analytics | 1 | yes | Rolling 12m/36m return/Sharpe/MDD summaries. | — | content_addressed |
| sharpe | analytics | 1 | yes | Annualized Sharpe ratio (daily excess mean/std * sqrt(252)). | — | content_addressed |
| sortino | analytics | 1 | yes | Annualized Sortino ratio (downside deviation). | — | content_addressed |
| turnover | analytics | 1 | yes | Annualized one-way turnover and trade counts from engine daily output. | — | content_addressed |
| abs | arithmetic | 1 | yes | Absolute value | — | content_addressed |
| add | arithmetic | 1 | yes | Elementwise sum (variadic). | — | content_addressed |
| clip | arithmetic | 1 | yes | Clip to [low, high] | — | content_addressed |
| conditional | arithmetic | 1 | yes | cond > 0 ? a : b | — | content_addressed |
| divide | arithmetic | 1 | yes | a / b; divide-by-zero -> NaN | — | content_addressed |
| log | arithmetic | 1 | yes | Natural log; x <= 0 -> NaN | — | content_addressed |
| maximum | arithmetic | 1 | yes | Elementwise max (nan-aware) | — | content_addressed |
| minimum | arithmetic | 1 | yes | Elementwise min (nan-aware) | — | content_addressed |
| multiply | arithmetic | 1 | yes | Elementwise product (variadic). | — | content_addressed |
| negate | arithmetic | 1 | yes | -a | — | content_addressed |
| power | arithmetic | 1 | yes | a ** b; non-finite -> NaN | — | content_addressed |
| sign | arithmetic | 1 | yes | Sign (-1/0/1; NaN stays NaN) | — | content_addressed |
| subtract | arithmetic | 1 | yes | a - b | — | content_addressed |
| group_rank | cross_section | 1 | yes | Percentile rank within date x group | — | content_addressed |
| industry_neutralize | cross_section | 1 | yes | neutralize(x, industry) | — | content_addressed |
| market_cap_neutralize | cross_section | 1 | yes | neutralize(x, log market cap) | — | content_addressed |
| neutralize | cross_section | 1 | yes | Per-date cross-sectional rank-OLS (default) residualisation on controls; include_industry adds PIT industry dummies | — | content_addressed |
| normalize | cross_section | 1 | yes | Alias of cross-sectional z-score | — | content_addressed |
| percentile | cross_section | 1 | yes | Cross-sectional percentile rank [0,100], average ties | — | content_addressed |
| quantile_group | cross_section | 1 | yes | Cross-sectional equal-count group id 1..groups (ascending) | — | content_addressed |
| rank | cross_section | 1 | yes | Cross-sectional percentile rank [0,1], average ties, finite values only | — | content_addressed |
| residualize | cross_section | 1 | yes | Alias of neutralize | — | content_addressed |
| winsorize | cross_section | 1 | yes | Cross-sectional quantile winsorisation | — | content_addressed |
| zscore | cross_section | 1 | yes | Cross-sectional z-score (population std, ddof=0) | — | content_addressed |
| data_audit | data | 1 | yes | Warehouse data audit (row counts, symbols, date range, gaps, data version). | stock_bars, trade_calendar, stock_list | content_addressed |
| data_coverage | data | 1 | yes | Warehouse dataset coverage/version summary without dumping raw OHLCV. | stock_bars, trade_calendar | content_addressed |
| load_adjusted_prices | data | 1 | yes | Total-return adjusted close/open (corporate actions + dividends) for features/signals; raw prices remain for execution. | stock_bars, adj_factors, stock_dividends | content_addressed |
| load_benchmark | data | 1 | yes | Benchmark series: theoretical EW (independent), CSI price indices, tradable EW, random, matched random, cash. | stock_bars, adj_factors, stock_dividends, index_bars, trade_calendar | content_addressed |
| load_industry | data | 1 | yes | PIT CSRC industry category snapshots (then-known snapshot in force on t). | industry_csrc | content_addressed |
| load_market_cap | data | 1 | yes | PIT total / float market capitalization from share reference (available_date join; float overlay labelled estimated). | stock_bars, share_capital, float_shares_daily | content_addressed |
| load_market_data | data | 1 | yes | Load daily PIT panel (bars, calendar, universe, ST, industry, share references) once per process. | stock_bars, trade_calendar, stock_list, delistings, st_status, industry_csrc, share_capital, float_shares_daily | process_local |
| delisting_settlement | execution | 1 | yes | Delisted holdings settled at last close with configurable haircut; never trapped at last price forever. | — | content_addressed |
| liquidity_constraint | execution | 1 | yes | Board lots (main/ChiNext 100, STAR 200+1, BSE 100+1), suspension/limit checks, fill model (open_full/prev_volume_cap/adv20_amount_cap). | — | content_addressed |
| market_impact | execution | 1 | yes | Optional sqrt market-impact stress model Y*sigma*sqrt(order/ADV20). | — | content_addressed |
| next_open_execution | execution | 1 | yes | Signal at close of signal day t, fill at next trading day open (lag_days=1); lag_days 2/3 map to delay_1/delay_2 schedules. | stock_bars, trade_calendar | content_addressed |
| rebalance | execution | 1 | yes | Rebalance schedule (daily/weekly/biweekly/monthly/quarterly/semiannual/annual) with signal at close t and execution next open. | trade_calendar | content_addressed |
| slippage | execution | 1 | yes | Adverse slippage in bps applied to fills. | — | content_addressed |
| transaction_cost | execution | 1 | yes | Commission (rate + min), historical stamp duty (sell side; 0 for ETF) and transfer fee, cost multiplier. | — | content_addressed |
| bottom_n | portfolio | 1 | yes | Long bottom-N names by signal order (opposite of top_n), equal weight. | — | content_addressed |
| cost_aware_optimization | portfolio | 1 | NO | Cost-aware optimization trading off alpha vs turnover/cost. | — | content_addressed |
| equal_weight | portfolio | 1 | yes | Equal-weight allocation with max position weight and cash buffer. | — | content_addressed |
| industry_constraint | portfolio | 1 | NO | Industry exposure constraint at rebalance. | — | content_addressed |
| inverse_volatility | portfolio | 1 | NO | Inverse-volatility weighting per rebalance. | — | content_addressed |
| mean_variance | portfolio | 1 | NO | Mean-variance optimized weights (optimization module exists for static inputs). | — | content_addressed |
| minimum_variance | portfolio | 1 | NO | Minimum-variance optimized weights (optimization module exists for static covariance). | — | content_addressed |
| position_limit | portfolio | 1 | yes | Max weight per position and max positions cap. | — | content_addressed |
| quantile_select | portfolio | 1 | yes | Select top fraction of eligible names (top_percentile). | — | content_addressed |
| risk_parity | portfolio | 1 | NO | Risk parity weights (optimization module exists for static covariance). | — | content_addressed |
| top_n | portfolio | 1 | yes | Long top-N names by signal order (direction applied), equal weight. | — | content_addressed |
| turnover_constraint | portfolio | 1 | yes | Minimum hold days / rank buffer / max turnover per rebalance constraints. | — | content_addressed |
| delta | time_series | 1 | yes | x_t - x_{t-n} | — | content_addressed |
| exponential_mean | time_series | 1 | yes | Exponential moving average alpha = 2/(window+1), ignoring missing values | — | content_addressed |
| lag | time_series | 1 | yes | x_{t-n} (trailing shift) | — | content_addressed |
| pct_change | time_series | 1 | yes | x_t / x_{t-n} - 1 | — | content_addressed |
| rolling_corr | time_series | 1 | yes | Trailing rolling Pearson correlation over valid pairs | — | content_addressed |
| rolling_cov | time_series | 1 | yes | Trailing rolling sample covariance over valid pairs | — | content_addressed |
| rolling_kurtosis | time_series | 1 | yes | Trailing rolling excess kurtosis (Fisher) | — | content_addressed |
| rolling_max | time_series | 1 | yes | Trailing rolling max | — | content_addressed |
| rolling_mean | time_series | 1 | yes | Trailing rolling mean (valid-observation count >= min_observations) | — | content_addressed |
| rolling_median | time_series | 1 | yes | Trailing rolling median | — | content_addressed |
| rolling_min | time_series | 1 | yes | Trailing rolling min | — | content_addressed |
| rolling_rank | time_series | 1 | yes | Percentile rank of the current value within its trailing window | — | content_addressed |
| rolling_skew | time_series | 1 | yes | Trailing rolling sample skewness (moment ratio) | — | content_addressed |
| rolling_std | time_series | 1 | yes | Trailing rolling sample std (ddof=1 default) | — | content_addressed |
| rolling_sum | time_series | 1 | yes | Trailing rolling sum | — | content_addressed |
| filter_liquidity | universe | 1 | yes | Minimum price and 20-day average traded amount filter (engine universe filter). | stock_bars | content_addressed |
| filter_listing_age | universe | 1 | yes | Minimum/maximum listing age in trading days (min_listing_days default 250). | stock_list, trade_calendar | content_addressed |
| filter_market | universe | 1 | yes | Filter universe by exchange market (SH/SZ) and optional board subset. | stock_list | content_addressed |
| filter_market_cap | universe | 1 | yes | Selection-layer market cap bounds applied to signal panel (PIT market cap; NaN outside bounds). | stock_bars, share_capital | content_addressed |
| filter_st | universe | 1 | yes | Exclude known ST names; st_mode=research keeps unknown ST (SH/BJ legacy gap), strict excludes unknown. | st_status, trading_status_history | content_addressed |
| filter_suspended | universe | 1 | yes | Exclude suspended / zero-volume names and non-positive price bars at signal/execution. | stock_bars | content_addressed |
| intersection | universe | 1 | yes | Intersection of universe masks / eligible sets in order. | — | content_addressed |
| benchmark_audit | validation | 1 | yes | Benchmark validity audit (cash ratio, volatility ratio, weight gap, capital utilization, date alignment, EW cross-validation). | — | content_addressed |
| bias_audit | validation | 1 | yes | Unified bias audit (survivorship, look-ahead, missing data, selection, delisting, corporate actions, universe, execution, data snooping, multiple testing). | — | content_addressed |
| bootstrap | validation | 1 | yes | Block bootstrap confidence interval / p-value for mean return or IC series. | — | content_addressed |
| embargo | validation | 1 | yes | Embargo trading days after each split boundary to prevent leakage. | — | content_addressed |
| permutation_test | validation | 1 | yes | Permutation test of paired return/IC difference (sign/label permutation with fixed seed). | — | content_addressed |
| purge | validation | 1 | yes | Purge labels overlapping the test boundary from the training window. | — | content_addressed |
| quality_gate | validation | 1 | yes | Phase 4 research quality gate (20 checks; FAIL on critical bias blocks formal Alpha; WARNING allows exploratory disclosure). | — | content_addressed |
| sensitivity_analysis | validation | 1 | yes | Parameter sensitivity experiments from spec.robustness / experiments.variations. | — | content_addressed |
| truncation_test | validation | 1 | yes | Anti-lookahead truncation test: recompute features on truncated panel and verify past signal values are unchanged. | — | content_addressed |
| walk_forward | validation | 1 | yes | Purged/embargoed rolling walk-forward split schedule (train/validation/test) with split metadata. | — | content_addressed |

## Discovery CLI

```bash
uv run quantlab operator list [--category C] [--available/--unavailable] --json
uv run quantlab operator describe <name> --json
uv run quantlab operator search <query> --json
uv run quantlab operator examples [name] --json
uv run quantlab capabilities --json
```

## Notes on reachability & metadata
- `existing_factor` is reachable through feature expressions (`existing_factor(factor="amount_mean_20")`); `equal_weight_factor` / `rank_weight` are reported unavailable as dedicated operators because equivalent combinations are expressible through composable feature expressions `add(rank(f1), rank(f2))` / `rank(x)`.
- Time-series/cross-section/arithmetic operators are implemented by `quantlab.engine.expressions.Evaluator`; transformations by `ResearchExecutor._apply_transform`; execution field mapping by `build_portfolio_config`; analytics/validation by `engine/analytics.py`, `engine/executor.py`, `agent/benchmark.py`, `validation/bias_audit.py`, `agent/quality_gate.py`.
- `walk_forward`/`purge`/`embargo` split generation lives in `quantlab.engine.expander:walk_forward_splits`; `spec.validation.walk_forward.enabled=true` requires `experiments.type: walk_forward`.
