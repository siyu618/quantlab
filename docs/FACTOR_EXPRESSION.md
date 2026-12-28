# Factor Expressions (Phase 4.1)

Safe, declarative, composable factor definitions with **no Python eval/exec**.
Implementation: `src/quantlab/engine/expressions.py`.

## Forms

Authoritative semantics are typed AST nodes (JSON-serializable, canonical hash). String sugar parses
to the same AST:

```yaml
features:
  vol_20: "rolling_std(daily_return, 20)"          # string expression
  amihud_20: "multiply(rolling_mean(divide(abs(daily_return), amount), 20), 1000000000)"
  vol_resid: {op: neutralize, input: vol_20, controls: [log_market_cap, industry]}   # structured AST
  amt: {expr: 'existing_factor(factor="amount_mean_20")', description: "registered factor"}
```

Grammar: identifiers, numbers, quoted string literals (keyword params only, e.g.
`existing_factor(factor="amount_mean_20")`), `+ - * / ^`, unary `+/-`, function calls with positional
arguments and literal keyword arguments. Positional mapping: `rolling_std(x, 20)` = `window=20`;
`lag/pct_change(x, n)`; `rolling_corr(x, y, w)`. Unknown functions/fields, bad ranges or
positional+keyword duplicates fail with `E_INVALID_EXPRESSION` / `UNSUPPORTED_CAPABILITY`; string
literals outside keyword params are rejected.

## Typed fields (`FIELDS`)

Every field has explicit dims (`stock_time` / stock_time_category), unit, adjustment, `available_at`,
missing policy, source and data dependencies:

| Field | Dims | Unit | Adjustment | Available at | Missing | Source deps |
|---|---|---|---|---|---|---|
| `close` / `adjusted_close` | stock_time | CNY (adj) | total-return (corp actions + dividends) | close of t | NaN when no valid bar | stock_bars, adj_factors, stock_dividends |
| `raw_close`, `open`, `high`, `low` | stock_time | CNY | raw | intraday/close t | NaN | stock_bars |
| `adj_open` | stock_time | CNY (adj) | total-return | open t | NaN | stock_bars, adj_factors |
| `volume` | stock_time | shares | raw | close t | NaN when no valid bar | stock_bars |
| `amount` | stock_time | CNY | raw | close t | NaN when no valid bar | stock_bars |
| `turnover_rate_pct` | stock_time | percent | raw | close t | NaN | stock_bars |
| `daily_return` | stock_time | fraction | total-return | close t | NaN when prior close missing | stock_bars, adj_factors, stock_dividends |
| `market_cap` / `log_market_cap` | stock_time | CNY / log(CNY) | raw price × PIT total shares | close t (PIT available_date join) | NaN if missing | stock_bars, share_capital |
| `float_market_cap` / `log_float_market_cap` | stock_time | CNY / log(CNY) | raw price × PIT float shares (overlay estimated for delisted where used) | close t | NaN if missing | stock_bars, float_shares_daily |
| `listing_age` | stock_time | trading days | n/a | close t | NaN before listing | stock_list, trade_calendar |
| `industry` | stock_time_category | category | n/a | PIT CSRC snapshot in force on t | unknown category kept as own level | industry_csrc |

## Operators (`FUNCTIONS`)

- Arithmetic: `add`, `subtract`, `multiply`, `divide`, `negate`, `log`, `abs`, `sign`, `clip(a, low=, high=)`,
  `power`, `conditional(cond, a, b)`, `maximum`, `minimum`.
- Time series (trailing only, dense trading-day rows `[n_days, n_syms]`): `lag(x, n)`, `delta(x, n)`,
  `pct_change(x, n)`, `rolling_mean/std/sum/min/max/median/rank/skew/kurtosis(x, window, min_observations=)`,
  `rolling_corr(x, y, window)`, `rolling_cov`, `exponential_mean(x, window)` (alpha=2/(window+1)).
- Cross-section (per date on finite valid-domain values): `rank` (average-tie percentile [0,1]),
  `percentile` ([0,100]), `zscore`/`normalize` (population std), `winsorize(lower=, upper=)`,
  `quantile_group(groups=)`, `group_rank(x, group)`, `neutralize(x, *controls, rank=True, min_names=50,
  scale=100, include_industry=False)`, `residualize` (alias), `industry_neutralize`,
  `market_cap_neutralize(field='log_market_cap')`.
- Factor library: `existing_factor(factor="name", min_observations=)` — registered factor computed with
  `trading_days` window mode on the panel (39+ built-in factors; factor metadata/implementation hash
  retained). Unavailable factors return no values (factor registry marks unavailable).

## Missing / numeric / look-ahead semantics

- Rolling operators use trailing windows only; no future rows. Missing/suspended days are NaN and are
  **not** forward-filled; `min_observations` (default = window) controls minimum finite observations in
  the window (`rolling_corr/cov` default `min_observations=3`; `rolling_std` default ddof=1;
  `rolling_skew/kurtosis` sample moment ratios, kurtosis Fisher excess).
- Divide-by-zero → NaN; `log(x<=0)` → NaN; non-finite results (inf) → NaN; cross-section ops act only
  on finite values and preserve NaN; tie ranking uses average ranks; neutralization uses per-date
  rank-OLS (default `rank=True`, residual × `scale`) with PIT controls and PIT level-1 CSRC industry
  dummies (unknown included as category).
- `existing_factor` uses the registered factor's trailing computation; truncation test recomputes
  features on a panel truncated at the midpoint and compares all past rows (tolerance 1e-5); results
  are stored in the `validation.truncation_test` artifact (passed for all studies).
- Labels (`forward returns`) are computed only in analytics (execution-aware next-open entry,
  last-valid-close marking; period-end cutoff) and never feed feature/signal evaluation.

## Examples (all executable)

```yaml
negate(pct_change(close, 20))
negate(rolling_std(daily_return, 20))
rolling_corr(daily_return, volume, 20)
rolling_std(amount, 20)
rolling_mean(divide(abs(daily_return), amount), 20)
neutralize(negate(pct_change(close, 20)), log(market_cap))
```
