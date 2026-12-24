# Factor Development Guide

Source: `src/quantlab/factors/registry.py`, `src/quantlab/factors/compute.py`;
CLI: `quantlab factor list | compute | analyze`.

## 1. Framework

- **Registry**: `FACTOR_SPECS` maps canonical names to `FactorSpec(name, kind,
  window, description, higher_is_better, formula, version)`.
  `FACTOR_IMPLEMENTATION_VERSION = "1"`.
- **Panel computation**: `compute_factor_panel(bars, factor, window=None,
  min_observations=None)` takes a frame with `symbol, date, adj_close` (plus
  `amount` / `volume` where needed), sorts by `(symbol, date)` and computes a
  trailing value per `(symbol, date)` using Polars window expressions. Rows
  with null/non-finite factor values are removed. Returns
  `(symbol, date, factor_value)`.
- **Observation window**: factors use **trailing valid-bar observations** per
  symbol (`shift(w).over("symbol")`, `rolling_*().over("symbol")`), not calendar
  trading-day counts. Missing bars (suspended/data gaps) do not consume
  observations. This is recorded in every run's
  `info.observation_window`; it can differ from a calendar-day window when a
  stock has missing bars.
- **No look-ahead rules** (enforced by tests in `tests/unit/test_factors.py`):
  no future data, no centred windows, no negative shift / back-fill. Truncating
  bars after a cutoff leaves all earlier factor values identical (prefix
  invariance tested for every registered factor).
- **Parameters**: `window` overrides the spec default for generic strategies
  (`single_factor_top`/`single_factor_bottom`); `min_observations` controls the
  minimum valid observations for rolling-stat factors (volatility, amount mean,
  volume ratio). Momentum/reversal use the exact lag `w` (a 5-observation
  lookback needs 6 observations); `min_observations` does not shorten their lag.
- **Cross-sectional ranking**: done by the portfolio engine
  (`np.lexsort` on factor value, symbol for deterministic ties). No ranking state
  is stored in factor panels.
- **Missing values**: removed from the panel; a symbol with insufficient
  observations simply has no factor value and cannot be selected.
- **Versioning**: `factor_version_id(factor, window, data_version,
  input_hash)` → `fv_<16 hex>`; the panel cache path is
  `artifacts/factors/cache/<factor>_w<window>_<fv>.parquet`; exported panels
  carry `factor_version`. Combined with `config_hash`, `input_hash` and
  `data_version`, identical inputs reproduce identical factor values.
- **Export**: `quantlab factor compute --factor <name> --start .. --end ..
  [--min-observations N] [--no-cache] [--json]` writes
  `artifacts/factors/<run_id>/factor.parquet|csv`, `metrics.json` (summary &
  cache info), `config.json`, and reuses the cache when present.
- **Diagnostics (minimal Phase 2)**: `quantlab factor analyze` computes
  forward-return IC, RankIC (Spearman), quantile bucket forward returns, and a
  top-minus-bottom spread on weekly/monthly sample dates with horizon H trading
  days, using total-return adjusted closes, with evaluation outcome only
  (never used for trading). Full IC/RankIC/ICIR time series, neutralisation and
  factor-combination research are Phase 3.

## 2. Registered factors (Phase 2)

Let `P_t = adj_close_t`. All values computed at close *t* use data ≤ *t*.

| Name | Formula | Default window | Higher better |
|---|---|---|---|
| `reversal_5` | `-(P_t / P_{t-5} - 1)` | 5 | yes |
| `reversal_10` | `-(P_t / P_{t-10} - 1)` | 10 | yes |
| `reversal_20` | `-(P_t / P_{t-20} - 1)` | 20 | yes |
| `momentum_20` | `P_t / P_{t-20} - 1` | 20 | yes |
| `momentum_60` | `P_t / P_{t-60} - 1` | 60 | yes |
| `volatility_20` | `rolling_std(P_t/P_{t-1} - 1, 20, ddof=1)` | 20 | no |
| `amount_mean_20` | `rolling_mean(amount, 20)` (raw CNY turnover) | 20 | yes |
| `volume_ratio_20` | `volume_t / mean(volume_{t-20..t-1})` (previous 20 obs excluding today) | 20 | yes |

Aliases: `reversal`→`reversal_20`, `momentum`/`mom`→`momentum_20`,
`low_vol`/`volatility`/`vol`→`volatility_20`, `amount_mean`→`amount_mean_20`,
`volume_ratio`→`volume_ratio_20`.

All lagged prices are total-return adjusted closes (`raw_close × hfq_factor`
as-of date; fallback causal dividend factor when no varying adj-factor table),
so ex-dividend price drops do not create spurious reversal signals or suppress
momentum.

## 3. Adding a new factor

1. Add a `FactorSpec` entry to `FACTOR_SPECS` in `factors/registry.py` (choose
   an existing `kind` or add a new kind; document the formula and
   `higher_is_better`; bump the version when changing a formula).
2. If a new `kind` is needed, add its computation branch in
   `compute_factor_panel` using `over("symbol")` trailing expressions only;
   add the required input columns to `needed`.
3. Optionally add aliases in `FACTOR_ALIASES` and defaults for generic
   strategies (no engine change is needed — the engine reads the registry).
4. Add a unit test in `tests/unit/test_factors.py` with a hand-computed formula
   check and include the factor in the prefix-invariance (no look-ahead) test
   (it iterates `FACTOR_SPECS` automatically).
5. Optionally add a convenience strategy entry in `strategies/registry.py`
   (e.g. `reversal_20`).
6. Run `uv run quantlab factor list`, `factor compute --factor <name>`,
   `factor analyze --factor <name>`, and `uv run pytest -q`.

Acceptance checklist:

- [ ] Formula matches hand calculation on a small synthetic series.
- [ ] Truncating future bars leaves past factor values unchanged.
- [ ] Missing observations handled (no forward fill, minimum count respected).
- [ ] `factor_version` changes when window/data/input hash changes and caching
      reuses the same version only.
- [ ] `ruff check .` and full test suite pass.
