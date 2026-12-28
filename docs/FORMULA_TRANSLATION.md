# Formula Translation & Reference Validation (Phase 5.4)

**Code**: `src/quantlab/papers/formula_translation.py`; expressions in `src/quantlab/engine/expressions.py`; generic methods in `src/quantlab/engine/paper_methods.py`.
**CLI**: `paper analyze --config ... [--validate-on-panel]`, `paper formula --paper-id ID`.

## Pipeline
Original Equation (evidence-linked) → Variable mapping (units, definition, `available_at`, adjustment) → Math representation → Typed AST (`normalize_expression`, strict parser, no eval) → QuantLab operators/expression → **Independent reference** (`reference_eval`, pure numpy, separate from `Evaluator`) → Hand-checkable example → Numerical consistency (engine vs reference; NaN pattern + max abs diff) → Truncation (appending future rows must not change past) → Spec V2 or explicit capability gap / generic method operator.

## Variable map conventions (`VARIABLE_GUIDE`)
| paper variable | QuantLab field | units / notes |
|---|---|---|
| price | `close` (total-return adjusted) / `raw_close` for raw levels | signals use adjusted close; execution uses raw prices |
| return | `daily_return` | decimal fraction; divide paper percent by 100 |
| amount | `amount` | CNY turnover; NOT share volume |
| volume | `volume` | shares; never interchange with amount |
| total market cap | `market_cap` | raw close × PIT share capital (available_date join) |
| float market cap | `float_market_cap` | PIT float shares; delisted overlay estimated, never official |
| market factor proxy | `market_return` | equal-weight cross-sectional mean daily return (Phase 5 local proxy; NOT Fama-French MKT) |
| fundamentals (B/M, earnings) | — | unavailable → capability/data gap |
| VIX / FF SMB/HML | — | unavailable → capability/data gap |

## Unit/timing audit (explicit, never silent)
Every translation emits `unit_timing_audit` flags: raw vs adjusted price use; amount vs volume both used; percent vs decimal; trailing trading-day windows vs calendar months; total-return `daily_return`; same-day close availability.

## Tests per core formula
- `hand_example` (expected vs independent reference; tiny hand-checkable series);
- `reference_vs_engine_numeric` (synthetic or real panel; tolerance 1e-6; NaN pattern exact match);
- `reference_truncation` (prefix invariance);
- engine truncation test runs in every Spec V2 study.
- Failures are reported as FAIL; missing evidence → INVALID_EVIDENCE; unsupported field/operator → CAPABILITY_GAP with reason (never altered formula).

## Generic method operators (not fake single expressions)
`overlapping_long_short` / `overlapping_portfolios`, `formation_period`, `holding_period`, `momentum_excluding_last_month`, `monthly_aggregation`, `month_end_rebalance`, `quantile_portfolios`, `cap_weight`, `theoretical_long_short`, `long_short_spread`, `univariate_sort`, `bivariate_sort` (independent/conditional), `cross_sectional_regression`, `fama_macbeth`, `newey_west_hac`, `portfolio_return_significance`, `monotonicity`, `rolling_stability`, `subperiod_analysis` live in `src/quantlab/engine/paper_methods.py` and are registered as available operators. They are driven by generic methodology YAML (`paper run/paper method`), never by paper id/DOI/title.

## First-batch real formula validation (real panel, data version dv_2718f96460ed)
| paper | formula | expression | hand example | reference vs engine | truncation |
|---|---|---|---|---|---|
| JT 1993 | momentum 12-1 formation | `pct_change(lag(close, 21), n=252)` | PASS | PASS (max abs diff 0.0) | reference + formula engine truncation PASS |
| JT 1993 | overlapping decile long-short | generic `overlapping_analysis` (capability gap as single expression, implemented generically) | n/a | n/a | study-level Spec V2 truncation PASS (formula-level n/a) |
| Amihud revisit | ILLIQ 21-day rolling proxy | `multiply(rolling_mean(divide(abs(daily_return), amount), 21), 1000000000)` | PASS | PASS (max abs diff 4.4e-11) | reference + formula engine truncation PASS |
| Amihud revisit | IML double-sort | generic `bivariate_sort`/cap-weight portfolios (gap as single expression) | n/a | n/a | study-level Spec V2 truncation PASS (formula-level n/a) |
| Ang et al. | total vol 21d | `rolling_std(daily_return, 21)` | PASS | PASS | reference + formula engine truncation PASS |
| Ang et al. | IVOL FF-3 proxy | `rolling_residual_std(daily_return, market_return, window=21)` | PASS | PASS (1-factor market model; FF-3 declared gap) | reference + formula engine truncation PASS |
| Jegadeesh 1990 | S0 multi-lag forecast regression | capability gap (rolling forecast not expressible; Fama-MacBeth tests run generically) | n/a | n/a | study-level Spec V2 truncation PASS (formula-level n/a) |
| Jegadeesh 1990 | S1 one-month reversal | `negate(pct_change(close, n=21))` | PASS | PASS (max abs diff 0.0) | reference + formula engine truncation PASS |
| Jegadeesh 1990 | S12 twelve-month lag | `pct_change(close, n=252)` | PASS | PASS (max abs diff 0.0) | reference + formula engine truncation PASS |

(Exact numbers are stored per paper under `artifacts/papers/formulas/<paper_id>/*.json`.)
