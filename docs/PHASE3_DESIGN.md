# Phase 3 Design — Factor Research Platform

Status: implemented on branch `siyu618/phase3-factor-research` (base `main` @ `1dfc923`).
Phase 1 (data infrastructure, ETF MA20 single-asset backtest, report) and Phase 2
(universe, portfolio engine, execution/accounting, experiments, report) remain
backward compatible; all 135 Phase 1/1.5/2 tests still pass unchanged.

This document is the architecture reference. Companions:
- `docs/FACTOR_RESEARCH.md` — usage guide (CLI, Python API, experiments)
- `docs/FACTOR_LIBRARY.md` — 39 built-in factors: formulas, hypotheses, limits
- `docs/FACTOR_PREPROCESSING.md` — cross-sectional preprocessing & availability
- `docs/STATISTICAL_METHODS.md` — exact statistical definitions & formulas
- `docs/RESEARCH_DISCIPLINE.md` — anti-overfit / leakage / holdout rules
- `docs/REVERSAL_20_RESEARCH.md` — first formal research topic & findings
- `docs/PHASE3_RESULTS.md` — real-data experiments 1–7 & numbers
- `docs/PHASE3_REVIEW.md` — independent correctness review & fixes
- `docs/PHASE3_PROGRESS.md` — progress log used across sessions/compactions

## 1. Goals & non-goals

Goals:

- Professional, extensible, reproducible factor research infrastructure for
  A-share daily data (~12M bars, ~5,900 historical symbols since 2015).
- Decouple factor *implementation* (what to compute) from factor *evaluation*
  (IC, quantiles, extreme tails, decay, stability, redundancy) and from
  *portfolio backtesting* (reuse the Phase 2 engine unchanged).
- Agent-friendly: deterministic Python API + CLI with `--json`, persisted
  artifacts, resumable experiments, research memory search, skills.
- Honest statistics: overlap-aware inference (HAC / non-overlap / block
  bootstrap), three forward-return samples (complete_case, delisting_adjusted,
  execution_aware), explicit data gaps (no fabricated industry/market-cap
  history, no current-status backfill, no future-delist filters).
- Config-driven, vectorised, incremental/cached, versioned across factor
  implementation, parameters, data version, preprocessing, universe, and dates.

Non-goals:

- Live trading, broker connectivity, intraday/minute bars, distributed compute,
  ML alpha models, or a web server (the overview report is a static HTML file).
- Using an LLM to compute metrics: all numbers come from deterministic
  Python/Polars/NumPy code; an LLM only plans, generates code, interprets and
  reviews.

## 2. Module map

```
src/quantlab/
  factors/
    base.py            FactorDefinition, FactorWindowConfig, FactorRegistry,
                       resolve_definition, default_max_calendar_span
    registry.py        Phase 2 legacy FactorSpec registry (8 factors) kept intact
                       + list_all_factors / factor_definition / normalize_factor
                       covering all Phase 3 & custom factors
    library/           39 built-in definitions in 6 category modules
      momentum.py      reversal_5/10/20/60, momentum_5/20/60/120/250, momentum_12_1
      volatility.py    volatility_5/20/60, downside/upside_volatility_20,
                       amplitude_20, max_drawdown_20/60
      volume.py        volume_ratio_5/20, volume_volatility_20
      liquidity.py     amount_mean_5/20/60, amihud_20, zero_volume_ratio_20
      price_volume.py  price/return/price_amount corr, CLV, overnight, intraday
      technical.py     rsi_14, ma_bias_5/20/60, bollinger_position_20, atr_14,
                       high_low_range_20
    compute_engine.py  two window modes + diagnostics columns + all handlers
    compute.py         Phase 2 API kept; delegates to compute_engine for Phase 3
                       factors / non-default window config / diagnostics
    cache.py           FactorStore (Parquet + SQLite index, raw/preprocessed
                       layers, covering-range reuse, invalidation, status)
    preprocessing.py   FactorPreprocessor (winsorize / standardize / missing /
                       per-date OLS neutralisation when historical aux supplied)
  research/
    common.py          rank_rows, Pearson/Spearman rows, t p-values via
                       incomplete beta, Newey-West, non-overlap t, block
                       bootstrap, BH FDR
    panel.py           ResearchPanel: one-shot warehouse load, dense [T x S]
                       matrices, metadata, PIT masks, tri-state ST, benchmark
    forward_returns.py ForwardReturnCalculator: 5 return modes x 3 samples,
                       dense float32 matrices, reason codes, missing analysis
    ic.py              IC/RankIC time series, summary, rolling, cumulative,
                       monthly/yearly
    quantile.py        quantile groups, non-overlapping NAV, monotonicity
    extreme.py         cumulative/exclusive rank & percentile bands, Top-N
                       curve, value bins, heatmap, nonlinearity classification
    decay.py           horizon decay, autocorrelation, half-life, turnover/cost
    stability.py       time/board/age/price/amount/vol/regime breakdowns
    correlation.py     cross-sectional & return correlations, clusters,
                       orthogonalisation, incremental prediction
    turnover.py        rebalance schedules, one-way turnover, cost drag
    neutralization.py  exposure availability (unavailable by default)
    attribution.py     stepwise order-dependent attribution helper
    robustness.py      purge/embargo splits, BH FDR, DSR
    diagnostics.py     single-factor pipeline orchestration & data quality
    engine.py          ResearchConfig, resumable experiment runner, artifacts,
                       library summary + FDR, correlation, reports
    manager.py         list/show/compare/replay/search
    report_html.py     report.html (24 sections) + factor_library_overview.html
    quick.py           lightweight helpers behind CLI subcommands
  portfolio/engine.py  + optional kwargs factor_window_mode /
                       factor_max_calendar_span (defaults unchanged) so the
                       Phase 2 backtest engine can run the trading_days window
```

Core abstractions:

| Abstraction | Implementation |
|---|---|
| Factor | `factors.base.FactorDefinition` (metadata + hash), computed by handlers in `compute_engine` |
| FactorDefinition / FactorRegistry | `factors.base`; YAML load/export, aliases, disable/enable, parameter overrides |
| FactorPanel | long `(symbol, date, factor_value, window_mode, window_start_date, window_span_days, stale_flag)`; dense matrix via `ResearchPanel.matrix_from_long` |
| FactorStore | `factors.cache.FactorStore` |
| FactorPreprocessor | `factors.preprocessing.PreprocessConfig` + `preprocess_panel` |
| ForwardReturnCalculator | `research.forward_returns.ForwardReturnCalculator` |
| FactorAnalyzer | `research.diagnostics.run_factor_analysis` (also used by `ic/quantile/extreme/decay/stability`) |
| FactorResearchEngine | `research.engine.run_research` |
| ResearchExperiment | `artifacts/research/<research_id>/` + metadata/checkpoints |
| ResearchReport | `research.report_html.generate_factor_report` / `generate_factor_library_overview` |

## 3. Factor computation: two window conventions

`FactorWindowConfig` (defaults preserve Phase 2 semantics):

| Field | `valid_observations` (default) | `trading_days` |
|---|---|---|
| lag | last `w` valid bar rows per symbol | exact `t-w` rows on the exchange trading calendar |
| missing bars | do not consume observations | null; lag factor becomes NaN unless `missing_policy=carry` |
| `missing_policy` | n/a (`drop`) | `drop` or `carry` (use last bar at/before target row if stale ≤ `max_staleness` trading rows; flagged `stale_flag`) |
| `max_calendar_span` | optional cap on `(date_t - date_source)` in calendar days | same |
| `min_observations` | minimum valid window observations for rolling stats | minimum non-null observations inside the calendar window |
| output diagnostics | `window_start_date`, `window_span_days`, `stale_flag` | same + staleness via carry |

Research default (when `max_calendar_span` is omitted): `ceil(1.6*w)+20`
calendar days (e.g. 52 days for w=20, 420 for w=250) so a stock resuming after
a half-year suspension cannot silently use a stale price as a "20-trading-day"
lookback. `max_calendar_span: -1` disables the cap (used for Phase 2
replication in `configs/research/reversal_20_baseline.yaml`). The legacy
`compute_factor_panel` API never applies a cap unless asked.

Every output row carries `window_mode`, `window_start_date`, `window_span_days`,
`stale_flag`. Tests verify prefix invariance (no look-ahead) for all 39
factors in both modes, exact independent formulas, and the gap/staleness edge
cases.

## 4. Data panel & forward returns

`ResearchPanel` loads once from the versioned warehouse (read-only):
prepared bars (calendar/listing-window filtered, OHLC-hygienic, raw prices for
execution + total-return `adj_close` for factors/returns), reference metadata
(exchange, board, list/delist dates), tri-state ST matrix (1 true, 0 false
[Shenzhen name-change coverage], -1 unknown), benchmark index closes, and a
trading calendar covering warm-up + analysis window + label buffer (default
120 calendar days after `end_date` so forward labels at the end of the window
can be observed; the buffer is recorded, and missing ratios by horizon/year are
reported).

Forward returns are evaluation outcomes only and never enter factor inputs or
universe construction. Return conventions: `close_to_close`, `next_open_to_open`,
`next_open_to_close`, `excess_return` (minus equal-weight cross-sectional
mean), `market_adjusted_return` (minus benchmark index return). Samples:

1. `complete_case` — exit bar must exist (selection bias documented).
2. `delisting_adjusted` — terminal delistings settled at last close within the
   horizon (configurable haircut); suspensions that resume later stay missing.
3. `execution_aware` — enter at first tradable open in `t+1..t+max_entry_delay_days`
   (not suspended/zero-volume, not theoretical limit-up), mark at the target
   close/open (or last known close if the target bar is missing; delisted names
   settled at last close with haircut) and deduct round-trip commission,
   historical transfer fee, historical sell stamp duty and slippage. The exit is
   a mark-to-market: we never look backward to "sell earlier" on a limit-down
   or suspended day (that would use future information). This is an
   implementation-aware *return label*, not a portfolio backtest.

Reason codes and per-horizon/year missing ratios are stored in the analysis
JSON/Parquet outputs.

## 5. Preprocessing, neutralisation, caching

- Cross-sectional operations are strictly per date (`over("date")` or
  per-date OLS): winsorise (MAD / std / quantile), standardise (z-score,
  robust z-score, rank, percentile rank), missing policies (drop, keep, median,
  industry median with historical aux), validity checks (infinite values,
  constant cross-sections, min valid count, coverage).
- Market-cap / industry neutralisation requires historical exposures. The
  warehouse has only current snapshots, so `exposure_availability` reports both
  unavailable and `preprocess_panel` / `neutralize` refuse to backfill; if a
  caller supplies an explicit historical `date, symbol, market_cap|industry`
  frame, per-date cross-sectional OLS residualisation is applied.
- Raw and preprocessed factor panels are stored in separate FactorStore layers.
  Cache key: factor_id, implementation_hash, parameters, window_config,
  data_version, preprocessing hash, universe hash, dependency fields; path also
  records date range; `load_covering` slices a cached covering range for
  incremental use; different data version/implementation/preprocessing/universe
  produces a miss; `factor cache status|clear` inspects/invalidates.

## 6. Research experiment lifecycle

`quantlab research run --config <yaml>` (or `run_research`) writes:

```
artifacts/research/<research_id>/
  hypothesis.md, config.yaml, metadata.json, factor_summary.json,
  ic.parquet, rank_ic.parquet, quantile_returns.parquet, factor_decay.parquet,
  extreme_groups.parquet, turnover.parquet, stability.parquet,
  correlation.parquet (+ matrix/long_short/rolling/incremental/style),
  library_summary.parquet, data_quality.json, report.html,
  factor_library_overview.html, summary.md,
  factors/<factor_id>/frames/*.parquet, summary.json, data_quality.json,
  checkpoints/<factor_id>.json
```

- `research_id` defaults to a deterministic slug+config-hash; `--research-id`
  overrides. A completed run with the same config hash resumes immediately
  (`resumed: true`); per-factor checkpoints allow resuming a partially failed
  run. Failed runs keep `status: "failed"`, error text and traceback.
- `--background` spawns a detached subprocess and returns `pid` / `log_path`.
- `research list/show/compare/replay/report/overview/search/export`; replay re-runs the
  saved config into a separate artifacts root and compares core artifacts
  byte-for-byte; search queries hypothesis/title/factors across past runs.
- Batch evaluation applies BH-FDR across factors on the primary Rank IC
  Newey-West p-values and records the p-values used.
- Quantile/decay/extreme/turnover/stability orient the score by factor
  `direction` so "Top"/group G is always the favourable end (raw IC/RankIC keep
  raw-factor sign and the report states this for `lower_is_better`).
- Config `holdout` + `research_stage`: confirmatory runs require a reserved
  holdout, analysis must end before it, and the label buffer is capped at the
  holdout start. Resume guards check data version + implementation hash +
  checkpoint data version/implementation hash.

## 7. HTML reports

- `report.html`: self-contained Chinese Plotly report with the 24 required
  sections: summary/cards, definition/formula, coverage, IC/RankIC series,
  cumulative IC, histogram, monthly IC heatmap, quantile bars + non-overlapping
  NAV, theoretical long-short, decay, extreme ranks (cumulative & exclusive
  absolute/percentile), Top-N curve, rank×year heatmap, factor-vs-return bins
  and scatter, nonlinearity, yearly performance & stability/regimes, turnover,
  costs, correlation heatmap, missing-return/delisting bias, conclusions,
  limitations, next steps, reproducibility.
- `factor_library_overview.html`: static interactive table (search, category
  filter, FDR filter, tail-failure/monotonic filters, sortable columns, row
  detail with definition + 10-group bar chart rendered in inline SVG/divs).
- Both are built only from saved artifacts and regenerate byte-identically
  (deterministic Plotly `div_id`, sorted JSON).

## 8. Backward compatibility

- Phase 2 CLI commands, config schema, hashes, artifacts and tests unchanged.
- `compute_factor_panel` keeps its exact legacy computation for the 8 Phase 2
  factors under default arguments and delegates to the Phase 3 engine for new
  factors / window options / diagnostic output.
- `list_factors()` still returns the 8 legacy factors; `list_all_factors()` /
  `quantlab factor list` return all 39+custom factors.
- The portfolio engine gained optional keyword arguments
  (`factor_window_mode`, `factor_max_calendar_span`) defaulting to Phase 2
  behaviour; `PortfolioConfig` and its hash are unchanged.
