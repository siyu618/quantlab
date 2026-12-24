# Strategy and Portfolio Development Guide

Source: `src/quantlab/strategies/registry.py`,
`src/quantlab/portfolio/config.py`, `src/quantlab/experiments/configs.py`,
`src/quantlab/portfolio/engine.py`; CLI:
`quantlab strategy list`, `quantlab backtest run --config <yaml>`.

## 1. Separation of layers

- **Strategy** (`strategies/registry.py`) only defines selection: which
  registered factor to rank (`top` or `bottom`), how many names
  (`default_top_n`), weighting mode (`factor_top_k`, `equal_weight_all`,
  `custom_weights`), and a version string. It never contains execution,
  costing or accounting logic.
- **Portfolio / engine** applies PIT universe filters, deterministic ranking,
  target weights, `max_weight`, `min_positions`, `max_positions`,
  `cash_buffer`, rebalance schedule and order generation at the next open.
- **Execution / accounting / analytics** are shared by every strategy.

Registered strategies (Phase 2): `reversal_20`, `cross_sectional_momentum`
(`momentum_20`), `cross_sectional_low_vol` (`volatility_20`, bottom),
`single_factor_top`, `single_factor_bottom` (any registered factor via config),
`equal_weight`, `custom_weights`. Aliases: `reversal`, `momentum`,
`xs_momentum`, `low_vol`, `low_volatility`, `equal_weight`, `equal`,
`factor_top`, `top_k`, `factor_bottom`, `bottom_k`, `custom`.

## 2. Strategy YAML configuration

`quantlab backtest run --config configs/strategies/reversal_20.yaml` maps the
YAML sections to `PortfolioConfig` (`experiments/configs.py`) and validates it
(`portfolio/config.py`). The frozen headline config is
`configs/strategies/reversal_20.yaml`; sensitivity variants live in
`configs/experiments/`.

```yaml
name: reversal_20            # strategy name (registry) or alias
initial_cash: 1000000
universe:
  markets: [SH, SZ]          # any of SH/SZ/BJ
  boards: []                 # optional subset of main, chinext, star, bse
  symbols: []                # optional custom symbol subset
  exclude_st: true           # tri-state; UNKNOWN ST not treated as clean
  exclude_suspended: true    # zero-volume bars are non-tradable
  exclude_zero_volume: true
  min_listing_days: 250      # trading days since list_date
  min_price: 0.0
  min_avg_amount_20: 0.0     # CNY; 20-observation trailing average amount
  mode: research             # research | strict (unknown status handling)
  st_covered_exchanges: [SZ]
factor:
  name: reversal             # factor alias or canonical name; window override
  window: 20
portfolio:
  top_k: 30                  # top_n
  weighting: equal           # equal | custom
  weights: {}                # symbol -> weight when weighting=custom (sum <= 1 - cash_reserve)
  max_weight: 0.10
  cash_reserve: 0.01         # cash_buffer
  min_positions: 0           # skip rebalance if fewer names selected
  max_positions: 0           # extra cap on selected names
rebalance:
  frequency: weekly          # daily | weekly | monthly | every_n
  every_n: 5
execution:
  signal: close              # only close signals supported (no same-close fill)
  trade: next_open           # only next-open execution supported
  enforce_t_plus_one: true
  enforce_price_limit: true
  limit_price_model: theoretical   # recorded | theoretical | off
  board_lot_rules: true
  fill_model: open_full      # open_full | prev_volume_cap
  max_participation: 0.10    # used when fill_model=prev_volume_cap (prior-day volume)
cost:
  commission_rate: 0.0003
  min_commission: 5
  slippage_bps: 5
  stamp_duty: historical     # historical | fixed | off
  transfer_fee: historical   # historical | fixed | off
  cost_multiplier: 1.0       # 0 = no costs; 2 = double costs for sensitivity
  lot_size: 100
  dividend_tax_rate: 0.0
backtest:
  start: "2016-01-01"
  end: "2025-12-31"
  benchmark: "000905"
sample:
  in_sample: {start: "2016-01-01", end: "2022-12-31"}
  out_of_sample: {start: "2023-01-01", end: "2025-12-31"}
delisted_policy: settle_last_close   # settle_last_close | haircut | frozen_last_close | zero_write_off
delisted_haircut: 0.0
stale_valuation_days: 0
stale_haircut: 0.0
```

Invalid combinations fail fast with `ValueError`/`BacktestError` (e.g. custom
weights summing above `1 − cash_buffer`, `weighting: custom` with a factor
strategy, `min_positions > max_positions`, unknown factor/strategy/board).

## 3. Portfolio construction rules

- **Equal weight**: `w = min(max_weight, (1 − cash_buffer) / n_selected)` per
  selected name. If `max_weight` binds, the remainder stays in cash.
- **Custom weights**: weights are applied as given (not scaled by `max_weight`);
  only PIT-eligible symbols in the weights map are bought; missing/unsellable
  symbols simply remain uninvested.
- **Top K / Bottom K**: factor descending / ascending, deterministic tie-break
  by ascending symbol code; `k = min(top_n, max_positions, eligible count)`.
- **min_positions**: if fewer names are selected than `min_positions`, the whole
  rebalance is skipped (existing holdings kept, no trades); the count is
  reported as `rebalances_skipped_min_positions`.
- **Sells then buys**: existing holdings not selected are fully sold; selected
  holdings are reduced or increased to target. Unsellable holdings (suspended,
  missing bar, limit-down, T+1, delisted) are kept and reported; the buy budget
  is constrained by actual available cash, so orders can be partially filled
  or rejected (`insufficient_cash`).
- **No-churn**: target shares are board-lot aligned; if the aligned target is
  unchanged no order is created (tested).
- **Repeated rebalances are deterministic**: same inputs → identical signals,
  orders, trades and NAV (`backtest replay`).

## 4. Adding a strategy

1. For a new single-factor variant: add a `StrategySpec` to `STRATEGY_SPECS`
   in `strategies/registry.py` (factor, direction, selection_mode,
   default_top_n/default_window, description). Add aliases if useful. No engine
   change is required.
2. For a new selection mode (e.g. multi-factor score): implement the selection
   branch in the engine's selection loop (or add a strategy-plugin hook),
   keeping the output contract `(sel_cols, sel_weights, selection_info,
   signal rows)`; add an info/notes entry and tests.
3. Add a YAML config under `configs/strategies/` (frozen parameters) and
   optional sensitivity variants under `configs/experiments/`.
4. Tests: unit test selection/weights/ties in
   `tests/unit/test_portfolio_engine.py`; run
   `uv run pytest -q`, `uv run ruff check .`; then run a staged real-data
   backtest (`configs/experiments/stage10_1y.yaml` style) before full market.
5. Record strategy version (`STRATEGY_IMPLEMENTATION_VERSION`) and document
   the rules here and in `PHASE2_RESULTS.md`.

## 5. Research discipline

- Freeze parameters and hypotheses **before** looking at out-of-sample results;
  do not tune parameters based on OOS performance. The formal `reversal_20`
  specification (top 30, weekly, equal weight, max_weight 0.10, cash reserve
  1%, min listing 250 days, excludes ST/suspended) was frozen in
  `configs/strategies/reversal_20.yaml` before the final runs.
- Results are reported as observed; profitability is not an acceptance
  criterion. Costs, delisting haircut and status coverage sensitivities are
  reported alongside the headline (`docs/PHASE2_RESULTS.md`).
- `universe_mode=research` runs are approximate status coverage, never
  labelled strict point-in-time; `strict` excludes unknown ST and unknown
  limit-status orders.

## 6. CLI quick reference

```bash
uv run quantlab strategy list [--json]
uv run quantlab backtest run --config configs/strategies/reversal_20.yaml [--no-report] [--json]
uv run quantlab backtest list|show --run-id ID|compare ID_A ID_B|replay --run-id ID [--json]
uv run quantlab report generate [--run-id ID] [--output PATH] [--json]
uv run quantlab universe list|show --date D|stats|audit [--json]
uv run quantlab factor list|compute --factor NAME|analyze --factor NAME [--json]
```
