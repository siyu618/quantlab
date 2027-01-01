# Research Spec V2 Reference

A versioned, strict, typed YAML/JSON description of a research study:
`apiVersion: quantlab/v2`, `kind: Research`, `metadata`, `spec`.
Implemented in `src/quantlab/engine/spec_v2.py`. Unknown keys at every level are rejected; duplicate YAML/JSON keys are rejected; every computing field has an explicit type/range/default (or is required) and a consuming operator recorded in `FIELD_CONSUMERS` and emitted in the execution plan's parameter binding trace. Unsupported capability raises `UNSUPPORTED_CAPABILITY` (error code exact string), malformed spec raises `E_INVALID_SPEC`.

## Top-level structure

```yaml
apiVersion: quantlab/v2
kind: Research
metadata:
  id: slug                  # identity only — never used for dispatch
  name: str                 # required
  version: int >= 1         # required
  description: str
  tags: [str]
  parent_research: slug|null
  created_at: ISO date|null
spec:
  question, hypothesis, null_hypothesis, economic_rationale: non-empty str
  research_stage: EXPLORATORY | HISTORICAL_VALIDATION | PROSPECTIVE (PROSPECTIVE requires protocol; currently rejected)
  data: {...}
  universe: {...}
  features: {name: expression | {expr, description}}
  transformations: [...]
  signals: {primary: {feature, direction}, ...}
  portfolio: {...}
  execution: {...}
  costs: {...}
  benchmarks: [...]
  experiments: {...}
  validation: {...}
  statistics: [...]
  attribution: {...}
  robustness: [...]
  quality_gates: [...]
  acceptance_criteria: [...]
  rejection_criteria: [...]
  resources: {...}
  reporting: {...}
```

## Fields, defaults, ranges and consuming operators

Defaults are expanded into the execution plan (`expand_defaults` returns normalized copy). Ranges are validated at schema time; unknown keys rejected.

| Config field | Default / required | Type / range | Consuming operator |
|---|---|---|---|
| `metadata.id` | 'example_low_volatility' | see schema | registry.identity (not used for dispatch) |
| `spec.research_stage` | 'EXPLORATORY' | see schema | quality_gate, report |
| `spec.data.version` | 'dv_2718f96460ed' | see schema | load_market_data |
| `spec.data.start` | '2016-01-01' | see schema | load_market_data, next_open_execution |
| `spec.data.end` | '2025-12-31' | see schema | load_market_data, next_open_execution |
| `spec.data.warmup_days` | 400 | see schema | load_market_data |
| `spec.data.markets` | '["SH", "SZ"]' | see schema | filter_market |
| `spec.data.label_horizon` | 5 | see schema | ic, rank_ic, quantile_analysis |
| `spec.data.adjustment` | 'total_return' | see schema | load_adjusted_prices |
| `spec.data.float_shares_overlay` | True | see schema | load_market_cap |
| `spec.universe.markets` | '["SH", "SZ"]' | see schema | filter_market |
| `spec.universe.exclude_st` | True | see schema | filter_st |
| `spec.universe.st_mode` | 'research' | see schema | filter_st |
| `spec.universe.exclude_suspended` | True | see schema | filter_suspended |
| `spec.universe.exclude_zero_volume` | True | see schema | filter_suspended |
| `spec.universe.min_listing_days` | 250 | see schema | filter_listing_age |
| `spec.universe.max_listing_days` | 0 | see schema | filter_listing_age |
| `spec.universe.min_price` | 0.0 | see schema | filter_liquidity |
| `spec.universe.min_avg_amount_20` | 0.0 | see schema | filter_liquidity |
| `spec.universe.min_market_cap` | 0.0 | see schema | filter_market_cap |
| `spec.universe.max_market_cap` | 0.0 | see schema | filter_market_cap |
| `spec.universe.boards` | '[]' | see schema | filter_market |
| `spec.transformations[*]` | None | see schema | cross_section operators (neutralize/rank/zscore/...) |
| `spec.portfolio.method` | 'top_n' | see schema | portfolio selection operator |
| `spec.portfolio.top_n` | 30 | see schema | top_n / bottom_n |
| `spec.portfolio.quantile` | 0.1 | see schema | quantile_select |
| `spec.portfolio.weighting` | 'equal_weight' | see schema | equal_weight (others unavailable) |
| `spec.portfolio.rebalance` | 'weekly' | see schema | rebalance |
| `spec.portfolio.max_weight` | 0.1 | see schema | position_limit |
| `spec.portfolio.cash_buffer` | 0.01 | see schema | portfolio construction |
| `spec.portfolio.max_positions` | 0 | see schema | position_limit |
| `spec.portfolio.min_positions` | 0 | see schema | portfolio construction |
| `spec.portfolio.buffer_exit_rank` | 0 | see schema | turnover_constraint |
| `spec.portfolio.min_hold_days` | 0 | see schema | turnover_constraint |
| `spec.portfolio.max_turnover_per_rebalance` | 0.0 | see schema | turnover_constraint |
| `spec.execution.initial_capital` | 1000000.0 | see schema | portfolio construction |
| `spec.execution.price` | 'next_open' | see schema | next_open_execution |
| `spec.execution.lot_size` | 100 | see schema | board lot rules |
| `spec.execution.board_lot_rules` | True | see schema | board lot rules |
| `spec.execution.fill_model` | 'open_full' | see schema | liquidity_constraint |
| `spec.execution.max_participation` | 0.1 | see schema | liquidity_constraint |
| `spec.execution.lag_days` | 1 | see schema | next_open_execution (maps to execution_schedule) |
| `spec.execution.limit_price_model` | 'theoretical' | see schema | limit constraint |
| `spec.execution.delisted_policy` | 'settle_last_close' | see schema | delisting_settlement |
| `spec.execution.delisted_haircut` | 0.0 | see schema | delisting_settlement |
| `spec.execution.stale_valuation_days` | 0 | see schema | delisting_settlement |
| `spec.execution.stale_haircut` | 0.0 | see schema | delisting_settlement |
| `spec.costs.commission_rate` | 0.0003 | see schema | transaction_cost |
| `spec.costs.min_commission` | 5.0 | see schema | transaction_cost |
| `spec.costs.stamp_duty` | 'historical' | see schema | transaction_cost |
| `spec.costs.stamp_duty_rate` | 0.0005 | see schema | transaction_cost |
| `spec.costs.transfer_fee` | 'historical' | see schema | transaction_cost |
| `spec.costs.transfer_fee_rate` | 0.0 | see schema | transaction_cost |
| `spec.costs.slippage_bps` | 5.0 | see schema | slippage |
| `spec.costs.cost_multiplier` | 1.0 | see schema | transaction_cost |
| `spec.costs.dividend_tax_rate` | 0.0 | see schema | transaction_cost |
| `spec.costs.risk_free_rate` | 0.0 | see schema | sharpe / sortino |
| `spec.benchmarks` | '[{"name": "theoretical_equal_weight", "params": {}}, {"name": "csi500", "params"' | see schema | benchmark operators |
| `spec.experiments` | '{"type": "baseline", "baseline": {}, "variations": [], "periods": [{"name": "ful' | see schema | experiment expander |
| `spec.validation` | '{"walk_forward": {"enabled": false, "train_years": 3, "validation_months": 6, "t' | see schema | walk_forward / purge / embargo / truncation_test |
| `spec.statistics` | '["rank_ic", "icir", "hac_t", "quantile_analysis", "multiple_testing"]' | see schema | analytics operators |
| `spec.attribution` | '{"enabled": true, "style_controls": ["log_market_cap", "volatility_20", "momentu' | see schema | attribution |
| `spec.robustness` | '[]' | see schema | experiment expander (parameter_sensitivity) |
| `spec.quality_gates` | '["all"]' | see schema | quality_gate |
| `spec.acceptance_criteria` | '["Rank IC with |HAC t| >= 2 and direction favorable"]' | see schema | acceptance evaluator |
| `spec.rejection_criteria` | '["Residual IC |HAC t| < 2"]' | see schema | acceptance evaluator |
| `spec.resources.max_experiments` | 60 | see schema | experiment expander (budget) |
| `spec.resources.max_total_backtests` | 120 | see schema | experiment expander (budget) |
| `spec.resources.random_seed` | 0 | see schema | random_seed / matched random / seed_repetition |
| `spec.reporting` | '{"formats": ["html", "markdown", "json"], "title": null, "include_sections": "al' | see schema | report |

## Semantics highlights

- `data.version` must match warehouse `compute_data_version` at compile time (else `E_DATA_VERSION_MISMATCH`); `data.warmup_days` must cover the largest daily expression lookback (`ceil(1.6*lookback)+20`) or compile fails explicitly.
- `universe`: markets SH/SZ (BSE unsupported), `exclude_st` + `st_mode=research` keeps unknown ST (SH/BJ legacy gap) while labelling it; `st_mode=strict` excludes unknown. `min_listing_days`, `min_avg_amount_20`, `min_price` map to engine universe filters; `min_market_cap`/`max_market_cap` are selection-layer masks on the signal panel.
- `features`: safe structured/string expressions (see FACTOR_EXPRESSION.md); each must reference market fields/registered factors (`existing_factor(factor="name")`). Unused feature/transform definitions are rejected.
- `transformations`: `neutralize`/`residualize` (rank-OLS per date on PIT controls, controls may be features, fields or registered factors, `industry` adds PIT level-1 industry dummies), `industry_neutralize`, `market_cap_neutralize`, `rank`, `percentile`, `zscore`, `winsorize`, `quantile_group`, `clip`, `log`, `negate`, `abs`. Applied on the universe-eligible cross-section at signal dates; no full-sample fitting.
- `signals`: `direction: ascending` selects lowest signal values (e.g. low volatility/low amount), `descending` selects highest. `portfolio.method`: `top_n`, `bottom_n`, `quantile_select`, `equal_weight`; weighting supports `equal_weight` only (others explicitly `UNSUPPORTED_CAPABILITY`: unavailable operators risk_parity/minimum_variance/mean_variance/cost_aware_optimization/inverse_volatility). `portfolio.rebalance`: `daily|weekly|biweekly|monthly|quarterly|semiannual|annual|every_n`; `rebalance_every_n` (1..200, default 5) applies with `every_n`. Transformation/attribution controls accept field names, defined feature names, registered factor ids, or `existing_factor(factor="...")` for registered factors (normalized to the registered id); unknown controls fail with an allowed-syntax hint.
- `execution.price: next_open` only; `lag_days` 1=next open (default), 2=delay_1, 3=delay_2; board lots/T+1 always enforced; `lag_days` other values rejected. `delisted_policy`/`haircut`/stale valuation map to engine settlement; `random_seed` lives in `resources` and is passed to engine/random controls/experiments.
- `costs`: experiment metrics/report expose cost components (`total_commission`, `total_stamp_duty`, `total_transfer_fee`, `total_slippage_cost`, `total_fees`) plus legacy aliases in `trading_cost`, with `components_available`/`components_note` and a `trading_cost_policy` note; null means not tracked/not applicable and is never zero-filled.
- `benchmarks`: `theoretical_equal_weight`, `tradable_equal_weight`, `csi300`, `csi500`, `csi1000`, `csi2000`, `random_top_n`, `deterministic_nearest_match`, `randomized_matched_sampling`, `cash`. Matched-random modes are distinct (deterministic nearest ignores seed; randomized draws from eligible pool with seed). Exact duplicate benchmark definitions are rejected (`E_INVALID_SPEC`); distinct matched-random controls that share the same `mode+seed` report key are auto-disambiguated in report output (`benchmark_validity.matched_random_key_collisions`) instead of silently overwriting. Sub-period index benchmark metrics are stored per period under `benchmark_validity.indices` and exposed by `lab backtest results` as `by_period`.
- `experiments`: `type` baseline|grid|one_factor_at_a_time|paired_comparison|ablation|seed_repetition|parameter_sensitivity|walk_forward; `baseline` overrides; `variations` either `{parameter|path, values}` or named `{name, overrides}` or `{seeds}`; `periods` list `{name,start,end}` inside data window; `max_experiments` + `resources.max_experiments` / `max_total_backtests` budget; `resources.budget_policy=error|prioritize`. Expansion dedupes identical configs (stable content-hash experiment IDs), reports planned/unique/duplicates/cache-reusable, and never builds unbounded Cartesian products (hard cap 5000, budget check).
- `validation`: `walk_forward` split parameters, `purge`, `embargo_days`, `truncation_test` (anti-lookahead recomputation on truncated history).
- `statistics`: subset of supported analytics operators (rank_ic, ic, icir, hac_t, quantile_analysis, multiple_testing, bootstrap, permutation_test, truncation_test, bias_audit, capacity, ...). Unknown or unavailable -> `UNSUPPORTED_CAPABILITY`.
- `quality_gates`: `["all"]` or valid 20-check ids. `acceptance_criteria`/`rejection_criteria`: strings (recorded textual) or structured `{metric, op, value, period, description}` evaluated against results (`metric` path examples: `metrics.sharpe`, `analytics.vol_20_cap_industry.ic.rank_ic.hac_t`, `experiments.<name>.metrics.cumulative_return`, `periods.<p>.experiments.<name>.metrics.sharpe`).
- `resources`: `max_experiments` (default 60), `max_total_backtests` (default 120), `threads`, `memory_budget_mb`, `timeout_seconds`, `random_seed`, `budget_policy`. `reporting`: `formats` subset html|markdown|json, `title`, `include_sections`, `note`.

## Example

`configs/research/v2/example_low_vol.yaml` (validated & executed): 20d rolling volatility, cap+industry neutralisation, top30 weekly, next-open, theoretical EW + CSI500 benchmarks, truncation test, attribution. Also `configs/research/v2/001_low_amount_v2.yaml`, `002_single_vs_multifactor_v2.yaml`, `003_low_volatility.yaml`, `004_price_volume_corr.yaml`, `005_amihud.yaml`, `006_reversal_momentum.yaml`.
