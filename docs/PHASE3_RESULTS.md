# Phase 3 Results — Real-Data Experiments & Verification

**Data version:** `dv_aa0f5ec7e4e8` (AKShare 1.20.94; 12,037,296 stock daily bars,
5,842 bar symbols, 5,925 reference symbols incl. delistings, 2015-01-05..2026-12-23).
**Warehouse:** `/Users/zhiyutian/quantlab/data` (read-only).
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`.
**Research disclaimer:** all results are historical research observations, not
investment advice. 2016–2025 (including 2023–2025) was already viewed in Phase
2; all Phase 3 experiments are labelled `exploratory` and no parameters were
tuned to improve returns. No number below is synthetic.

## 1. Engineering features delivered

- **Factor framework**: `FactorDefinition` / `FactorRegistry` (metadata,
  formula, hypothesis, inputs, parameters, lookback, min_observations,
  direction, version, implementation_hash, YAML load/export, aliases,
  disable/enable, parameter overrides) + 39 built-in factors across 6
  categories, backward compatible with the 8 Phase 2 factors.
- **Window definitions**: `valid_observations` and `trading_days` with
  `min_observations`, `max_calendar_span` (research auto cap
  `ceil(1.6*w)+20` days), `max_staleness`, `missing_policy` drop|carry and
  per-row diagnostics (`window_mode`, `window_start_date`, `window_span_days`,
  `stale_flag`).
- **FactorPreprocessor**: per-date winsorise (MAD/std/quantile), standardise
  (zscore/robust_zscore/rank/percentile_rank), missing drop/keep/median/
  industry_median, validity/coverage/constant/infinite checks, optional
  historical-exposure neutralisation (unavailable in this warehouse).
- **FactorStore**: Parquet + SQLite, raw/preprocessed layers, cache key includes
  factor id, implementation hash, parameters, window config, data version,
  preprocessing hash, universe hash, dependencies and date range; covering-range
  reuse, invalidation, status.
- **Forward returns**: 5 conventions × 3 samples
  (complete_case/delisting_adjusted/execution_aware), horizons 1–60,
  missing-reason codes and per-horizon/year missing analysis.
- **Analytics**: IC/RankIC with HAC Newey-West, non-overlap t, block bootstrap,
  rolling/cumulative/monthly/yearly; quantile 5/10/20/50/custom with
  non-overlapping NAV; extreme absolute/percentile cumulative & exclusive bands,
  Top-N curve, value bins, rank×year heatmap, nonlinearity/tail-failure;
  decay/autocorrelation/half-life; turnover & cost for daily/weekly/monthly/
  every_n; stability by time/board/exchange/age/price/amount/volatility/regime
  (market cap/industry unavailable); correlation/Pearson/Spearman/long-short/
  rolling/clusters/orthogonalisation/incremental; BH-FDR; purge/embargo splits;
  DSR; stepwise attribution helper.
- **Research experiment engine**: resumable (per-factor checkpoints),
  background runs, failure retention, hypothesis/config/metadata/hashes,
  top-level & per-factor Parquet frames, data_quality, summary.md, `report.html`
  (24 items) and interactive static `factor_library_overview.html`, manager
  list/show/compare/replay/search (replay and reports byte-identical).
- **CLI & Python API**: `quantlab factor ...` and `quantlab research ...` with
  `--json`; `scripts/example_factor_api.py`.
- **Skills**: `quant-research` (unified entry), `quant-diagnostics`, updated
  `quant-factor`, `quant-review`, `quant-report`.

## 2. Factor library (39 factors)

Full table with formulas, hypotheses, missing-value rules and limitations:
`docs/FACTOR_LIBRARY.md`. Categories: momentum & reversal (10), volatility (8),
volume (3), liquidity (5), price-volume relationship (6), technical (7).
All 39 pass independent formula tests and prefix-invariance (no look-ahead) in
both window modes.

## 3. Per-factor evaluation results (Experiment 6 — batch, 39 factors)

Batch run: `configs/research/factor_library.yaml` → research id
`res_factor_library_2016_2025` (SH+SZ, 2016-01-01..2025-12-31, `valid_observations`
with the research default calendar-span cap `ceil(1.6*w)+20` days, horizon 5,
complete_case close_to_close, min_obs 20, top_n 30, weekly turnover, quick
batch flags). IC/RankIC are raw factor-value correlations (negative IC for
`lower_is_better` factors means the low-value end predicts higher returns);
group/Top metrics are oriented to the favourable end (`score = factor` for
`higher_is_better`, `-factor` for `lower_is_better`). Because of the span cap
and SH+SZ universe, `reversal_20` here differs slightly from the uncapped
SH+SZ+BJ baseline (`res_reversal_20_baseline`). Full precision is in
`artifacts/research/res_factor_library_2016_2025/library_summary.parquet` and
`factor_summary.json`.

| factor | category | coverage | IC | RankIC | RankICIR | NW t | FDR q | 5组多空 | 10组多空 | 单调性 | Top年化 | Top最大回撤 | 换手 | 年化成本 | 峰值周期 | 年度正比 | 尾部失效(未启用) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `amihud_20` | liquidity | 99.04% | 0.0032 | 0.0385 | 0.266 | 6.96 | 0.0000 | -0.40% | -0.38% | -0.976 | -3.86% | -57.46% | 9.78% | 1.30% | 60 | 90.00% | - |
| `amount_mean_20` | liquidity | 99.10% | -0.0240 | -0.0713 | -0.503 | -13.20 | 0.0000 | -0.62% | -0.67% | -1.000 | -13.24% | -84.33% | 12.82% | 1.71% | 60 | 0.00% | - |
| `amount_mean_5` | liquidity | 99.81% | -0.0338 | -0.0857 | -0.610 | -15.98 | 0.0000 | -0.87% | -1.13% | -1.000 | -20.42% | -92.07% | 31.34% | 4.17% | 60 | 0.00% | - |
| `amount_mean_60` | liquidity | 97.26% | -0.0171 | -0.0554 | -0.396 | -10.40 | 0.0000 | -0.47% | -0.53% | -1.000 | -8.02% | -73.54% | 5.96% | 0.80% | 60 | 0.00% | - |
| `amplitude_20` | volatility | 99.05% | -0.0327 | -0.0764 | -0.411 | -11.05 | 0.0000 | 0.36% | 0.54% | 0.576 | 7.31% | -37.65% | 23.18% | 3.07% | 60 | 0.00% | - |
| `atr_14` | technical | 99.33% | -0.0043 | -0.0500 | -0.367 | -9.62 | 0.0000 | 0.35% | 0.31% | 0.952 | 13.16% | -37.33% | 11.93% | 1.59% | 60 | 0.00% | - |
| `bollinger_position_20` | technical | 99.10% | -0.0180 | -0.0400 | -0.305 | -8.70 | 0.0000 | -0.22% | -0.29% | -0.212 | -14.66% | -85.30% | 98.07% | 13.05% | 20 | 0.00% | - |
| `close_location_value` | price_volume | 99.64% | -0.0093 | -0.0155 | -0.146 | -7.04 | 0.0000 | -0.10% | -0.06% | -0.345 | -4.14% | -67.01% | 94.29% | 12.56% | 1 | 10.00% | - |
| `downside_volatility_20` | volatility | 99.05% | -0.0161 | -0.0450 | -0.233 | -6.27 | 0.0000 | 0.19% | 0.27% | 0.418 | 6.00% | -35.92% | 46.70% | 6.18% | 60 | 0.00% | - |
| `high_low_range_20` | technical | 99.10% | -0.0314 | -0.0752 | -0.401 | -10.78 | 0.0000 | 0.35% | 0.52% | 0.576 | 7.29% | -37.42% | 23.27% | 3.08% | 60 | 0.00% | - |
| `intraday_return` | price_volume | 100.00% | -0.0076 | -0.0247 | -0.198 | -9.70 | 0.0000 | -0.19% | -0.24% | -0.188 | -12.87% | -86.16% | 95.84% | 12.76% | 1 | 0.00% | - |
| `ma_bias_20` | technical | 99.10% | -0.0332 | -0.0526 | -0.357 | -10.08 | 0.0000 | -0.38% | -0.59% | -0.309 | -22.51% | -93.56% | 72.61% | 9.67% | 20 | 0.00% | - |
| `ma_bias_5` | technical | 99.81% | 0.0324 | -0.0310 | -0.233 | -7.81 | 0.0000 | -0.06% | 0.07% | -0.224 | -1.94% | -75.53% | 89.78% | 11.93% | 1 | 0.00% | - |
| `ma_bias_60` | technical | 97.26% | -0.0401 | -0.0631 | -0.386 | -10.40 | 0.0000 | -0.49% | -0.71% | -0.976 | -22.12% | -93.36% | 50.33% | 6.69% | 20 | 0.00% | - |
| `max_drawdown_20` | volatility | 99.10% | -0.0048 | -0.0203 | -0.117 | -3.12 | 0.0020 | 0.01% | 0.06% | -0.212 | 4.14% | -41.57% | 61.31% | 8.16% | 60 | 0.00% | - |
| `max_drawdown_60` | volatility | 97.26% | 0.0000 | -0.0184 | -0.099 | -2.64 | 0.0087 | -0.02% | -0.03% | -0.152 | 4.22% | -34.45% | 27.78% | 3.70% | 60 | 10.00% | - |
| `momentum_120` | momentum_reversal | 94.44% | -0.0240 | -0.0383 | -0.255 | -6.77 | 0.0000 | -0.29% | -0.43% | -0.976 | -11.78% | -79.48% | 26.78% | 3.59% | 20 | 10.00% | - |
| `momentum_12_1` | momentum_reversal | 88.26% | -0.0008 | -0.0027 | -0.019 | -0.50 | 0.6191 | 0.05% | 0.04% | 0.261 | 2.72% | -54.99% | 21.78% | 2.91% | 60 | 40.00% | - |
| `momentum_20` | momentum_reversal | 99.05% | -0.0372 | -0.0576 | -0.390 | -10.82 | 0.0000 | -0.45% | -0.69% | -0.455 | -24.52% | -94.82% | 54.43% | 7.26% | 20 | 0.00% | - |
| `momentum_250` | momentum_reversal | 88.26% | -0.0130 | -0.0261 | -0.178 | -4.68 | 0.0000 | -0.16% | -0.20% | -0.661 | -3.32% | -66.10% | 21.15% | 2.83% | 60 | 20.00% | - |
| `momentum_5` | momentum_reversal | 99.76% | 0.0249 | -0.0381 | -0.285 | -8.81 | 0.0000 | -0.18% | -0.18% | -0.309 | -9.27% | -81.79% | 87.31% | 11.61% | 1 | 0.00% | - |
| `momentum_60` | momentum_reversal | 97.19% | -0.0325 | -0.0515 | -0.328 | -8.78 | 0.0000 | -0.41% | -0.59% | -1.000 | -16.93% | -88.37% | 35.67% | 4.77% | 20 | 0.00% | - |
| `overnight_return` | price_volume | 99.95% | 0.1168 | 0.0291 | 0.429 | 19.07 | 0.0000 | 0.68% | 1.25% | 0.915 | 33.89% | -40.69% | 89.30% | 11.84% | 60 | 100.00% | - |
| `price_amount_corr_20` | price_volume | 99.10% | -0.0291 | -0.0587 | -0.620 | -17.13 | 0.0000 | -0.51% | -0.69% | -1.000 | -19.98% | -91.19% | 76.39% | 10.18% | 60 | 0.00% | - |
| `price_volume_corr_20` | price_volume | 99.10% | -0.0308 | -0.0574 | -0.630 | -17.34 | 0.0000 | -0.53% | -0.70% | -1.000 | -19.42% | -90.77% | 76.09% | 10.14% | 60 | 0.00% | - |
| `return_volume_corr_20` | price_volume | 99.05% | -0.0146 | -0.0336 | -0.404 | -11.11 | 0.0000 | -0.20% | -0.22% | -0.988 | -3.61% | -61.54% | 80.06% | 10.64% | 60 | 0.00% | - |
| `reversal_10` | momentum_reversal | 99.52% | 0.0057 | 0.0439 | 0.313 | 8.98 | 0.0000 | 0.27% | 0.42% | 0.103 | -2.64% | -64.57% | 77.99% | 10.38% | 20 | 100.00% | - |
| `reversal_20` | momentum_reversal | 99.05% | 0.0372 | 0.0576 | 0.390 | 10.82 | 0.0000 | 0.45% | 0.69% | 0.455 | 5.48% | -47.63% | 63.20% | 8.40% | 20 | 100.00% | - |
| `reversal_5` | momentum_reversal | 99.76% | -0.0249 | 0.0381 | 0.285 | 8.81 | 0.0000 | 0.18% | 0.18% | 0.309 | -5.88% | -72.09% | 92.65% | 12.34% | 1 | 100.00% | - |
| `reversal_60` | momentum_reversal | 97.19% | 0.0325 | 0.0515 | 0.328 | 8.78 | 0.0000 | 0.41% | 0.58% | 1.000 | 9.25% | -40.92% | 42.35% | 5.63% | 20 | 100.00% | - |
| `rsi_14` | technical | 99.33% | -0.0129 | -0.0374 | -0.283 | -7.86 | 0.0000 | -0.20% | -0.26% | -0.394 | -10.13% | -75.06% | 80.72% | 10.73% | 20 | 0.00% | - |
| `upside_volatility_20` | volatility | 99.04% | -0.0421 | -0.0835 | -0.570 | -15.51 | 0.0000 | 0.47% | 0.66% | 0.661 | 7.66% | -40.16% | 51.44% | 6.82% | 60 | 0.00% | - |
| `volatility_20` | volatility | 99.05% | -0.0335 | -0.0746 | -0.421 | -11.37 | 0.0000 | 0.39% | 0.55% | 0.624 | 7.85% | -37.37% | 35.88% | 4.74% | 60 | 0.00% | - |
| `volatility_5` | volatility | 99.76% | -0.0397 | -0.0680 | -0.474 | -12.98 | 0.0000 | 0.45% | 0.73% | 0.745 | 19.58% | -37.76% | 87.86% | 11.67% | 60 | 0.00% | - |
| `volatility_60` | volatility | 97.19% | -0.0263 | -0.0662 | -0.335 | -9.03 | 0.0000 | 0.34% | 0.44% | 0.745 | 9.42% | -34.55% | 14.19% | 1.87% | 60 | 0.00% | - |
| `volume_ratio_20` | volume | 99.05% | -0.0452 | -0.0382 | -0.423 | -12.63 | 0.0000 | -0.30% | -0.54% | -0.152 | -23.66% | -93.82% | 97.25% | 12.94% | 1 | 0.00% | - |
| `volume_ratio_5` | volume | 99.76% | -0.0226 | -0.0226 | -0.287 | -10.16 | 0.0000 | -0.15% | -0.21% | -0.152 | -10.23% | -82.66% | 98.77% | 13.14% | 1 | 0.00% | - |
| `volume_volatility_20` | volume | 99.10% | -0.0410 | -0.0525 | -0.751 | -20.00 | 0.0000 | 0.47% | 0.66% | 1.000 | 15.13% | -32.04% | 70.22% | 9.35% | 10 | 0.00% | - |
| `zero_volume_ratio_20` | liquidity | 99.10% | -0.0016 | -0.0039 | -0.216 | -1.71 | 0.0915 | -0.00% | 0.00% | -0.236 | 1.79% | -54.02% | 0.88% | 0.12% | 60 | 0.00% | - |

Factors: 39; FDR 5% significant (RankIC NW p, BH): 37.
Categories: liquidity 5, momentum_reversal 10, price_volume 6, technical 7,
volatility 8, volume 3. `尾部失效(未启用)` is `-` because the batch config sets
`include_extreme: false` for runtime; tail/non-linearity diagnostics are
available per factor via `quantlab factor analyze` and `research run` with full
config.

Reading the table (all values are exploratory, 2016–2025 was already viewed in
Phase 2; top-decile NAV is gross of costs, with estimated cost drag shown
separately):

- **Multiple-testing and sign strength.** 37/39 factors reject BH-FDR at 5% on
  the Newey-West RankIC p-value; the exceptions are `momentum_12_1`
  (RankIC −0.0027, NW t −0.50, q = 0.62) and `zero_volume_ratio_20` (RankIC
  −0.0039, NW t −1.71, q = 0.09). Largest raw |RankIC|: `amount_mean_5`
  −0.0857 (NW t −15.98), `upside_volatility_20` −0.0835 (−15.51),
  `amplitude_20` −0.0764 (−11.05), `high_low_range_20` −0.0752 (−10.78),
  `volatility_20` −0.0746 (−11.37), `amount_mean_20` −0.0713 (−13.20),
  `volatility_5` −0.0680 (−12.98), `volatility_60` −0.0662 (−9.03),
  `ma_bias_60` −0.0631 (−10.40), `price_amount_corr_20` −0.0587 (−17.13).
  The strongest positive raw RankIC factors are `reversal_20` +0.0576
  (NW t +10.82), `reversal_60` +0.0515 (+8.78), `reversal_10` +0.0439
  (+8.98), `amihud_20` +0.0385 (+6.96), `reversal_5` +0.0381 (+8.81) and
  `overnight_return` +0.0291 (+19.07).
- **Declared direction vs empirical sign.** 21/39 factors have a negative
  oriented 10-group spread: for most `momentum_*`, MA-bias, `amount_mean_*`,
  `amihud_20`, `price/return_volume_corr_*`, `close_location_value`,
  `intraday_return`, `rsi_14` and `bollinger_position_20` definitions the
  pre-registered direction was opposite to the observed 2016–2025
  cross-sectional sign (notably momentum/trend and high-liquidity factors
  underperformed, while short-term reversal and low-volatility factors earned
  positive oriented spreads; raw illiquidity `amihud_20` was positive despite
  its declared `lower_is_better` prior). Directions were not flipped after seeing
  results; both raw IC and oriented group metrics are reported so the sign is
  explicit and no post-hoc orientation is hidden.
- **Monotonicity and stability.** Oriented 10-group monotonicity is 1.000 for
  `reversal_60` and `volume_volatility_20`, 0.952 for `atr_14`, 0.915 for
  `overnight_return`, 0.745 for `volatility_5`/`volatility_60`, and 0.455 for
  `reversal_20` (non-monotone, consistent with its extreme-tail failure).
  Yearly raw RankIC is positive in all 10 years for `reversal_5/10/20/60` and
  `overnight_return`; volatility-family raw RankIC is negative in all 10 years
  (0% positive years, i.e. consistently negative rather than unstable).
  RankIC peaks at 60 days for 21 factors, 20 days for 10, 1 day for 7 and 10
  days for 1.
- **Turnover, cost and long-only top group.** Median one-way turnover is 54.4%
  per rebalance (range 0.9%–98.8%) and median estimated annualised cost drag
  is 7.26% (range 0.12%–13.14%). Gross oriented top-decile long-only NAV is
  positive for 16/39 factors; the highest gross annualised values are
  `overnight_return` +33.89% (max DD −40.69%, turnover 89.3%, cost drag 11.84%),
  `volatility_5` +19.58% (cost 11.67%), `volume_volatility_20` +15.13% (cost
  9.35%), `atr_14` +13.16% (cost 1.59%), `volatility_60` +9.42% (cost 1.87%),
  `reversal_60` +9.25% (cost 5.63%) and `reversal_20` +5.48% (cost 8.40%).
  These are gross research labels with no lot/cash/limit constraints; the
  Phase 2 engine on `reversal_20` remains deeply negative after costs, so
  these rankings are hypotheses for further testing, not tradable claims.

## 4. `reversal_20` extreme loss analysis (Experiment 1/2/4/7)

Details, tables and commands: `docs/REVERSAL_20_RESEARCH.md`. Summary:

- Overall IC is genuinely positive: daily IC +0.0324, Rank IC +0.0562
  (2016–2025; NW t = 10.76 lag 4; non-overlap t = 8.64); Phase 2 weekly sample
  IC +0.0301463585 / RankIC +0.0534283739 reproduced to 10 decimals.
  Spearman group monotonicity is only 0.370 (10 groups) / 0.300 (5 groups):
  non-monotone, with a broad improvement from Q1 to the middle and flattening
  at Q10.
- The relation is **inverted-U with extreme-tail failure**: Top 1–10 5-day mean
  −1.86%, Top 1–30 −0.77%, Rank 11–30 −0.24%, while broad ranks 101–300 /
  301–500 earn +0.29% / +0.29% and the top decile (daily complete-case) +0.19%
  (non-overlap annualised +4.07%, Sharpe 0.28, max DD −55.0%).
- Tail composition (post-hoc attribution only): baseline daily Top 1–10 vs
  Rest >1000 — future delisted 1.29% vs 0.0005%, future suspended at target
  2.95% vs 0.26%, missing bar in prior 20 days 33.1% vs 1.21%, ST true 13.93%
  vs 1.57%, ST unknown 38.49% vs 44.53%, median price 9.55 vs 11.67, vol20
  4.34% vs 2.68%, executable 99.05% vs 99.94%. SH+SZ weekly Top30 vs ranks
  >500 — ST true 10.35% vs 1.58%, ST unknown 38.8% vs 43.2%, future delisted
  0.53% vs 0.0006%, median price 23.55 vs 19.83, mean amount20 2.78e8 vs 1.96e8,
  mean vol20 3.03% vs 2.59%.
- Engine baseline is unchanged and reproduced exactly: cumulative −97.89%,
  annualised −32.99%, Sharpe −1.512, max DD −98.00%, final NAV 21,064.82;
  cost-0 reference −92.63% / −23.69% ann. Costs CNY 241,616.80 = 81.9% of avg
  NAV (commission 87,880, stamp 74,865, slippage 75,872, transfer 2,999);
  delisting realized P&L −CNY 238,212 (145 settlements); average 23.7/30
  positions and 27.9% cash weight due to lots/cash buffer/partial fills;
  rejections: missing_bar 1,069, insufficient_cash 726, limit_down 104,
  limit_up 19, delisted_no_bar 32, suspended 1.
- Window definition and suspension-related names matter: `trading_days`
  Top30 research portfolio −29.3% vs valid_observations −86.5%; engine
  backtest −87.14% vs −97.89% cumulative. `recent_gap20_filter` gives −38.4%
  vs base −97.1% in the research-level comparison; `long_suspension_resume_filter`
  −77.0%.
- Signal-to-execution overnight gap for frozen Top30 selections averaged
  −0.430% (open t+1 / close t − 1; 40.9% positive), so entering at next open
  avoids a negative overnight move relative to signal close (the
  next_open_to_close label also holds one fewer overnight interval).
- Risk filters (one variable at a time, PIT only): engine strict ST exclusion
  −78.71% vs reference −99.49%; min price ≥5 −78.61%; amount ≥100M −88.94%;
  research-level (SH+SZ weekly Top30, execution-aware 5d, final run)
  data-quality filter −38.8% / recent-gap −38.4%; price ≥5 −48.3%;
  amount ≥100M **+40.5%**, amount ≥50M +14.6%; high-vol filter −94.1%;
  long-suspension-resume filter −77.0%; known-ST exclude −88.5%; listing ≥250
  −96.5%. Listing-age filters alone do not help. Some research-level filters
  (amount, gap) turn the return positive in this equal-weight forward-return
  label, but the frozen engine vs strict filter remains negative; no tuning
  was done and these are exploratory. In SH+SZ weekly Top30 the extreme tail
  underperforms the broad top decile by ~0.19%/week (execution-aware:
  Top30 −0.555% vs top decile +0.19% mean forward; broad top-decile portfolio
  cumulative +7.4%).

## 5. IC positive vs extreme-portfolio loss — explanation

The positive IC is a broad cross-sectional statistic over all valid stocks:
group 1 (lowest reversal) earns −0.42%/5d, groups 3–9 earn +0.21%~+0.30%, and
group 10 +0.19%. The linear IC mostly measures the separation of the broad
bottom from the middle; the extreme right tail (top few ranks) flattens and
turns negative. Top30 holds only that tail. The loss is amplified by (a)
distressed/suspended-resume/cheap/high-volatility composition, (b) negative
next-open gap and execution constraints, (c) ~59% one-way weekly turnover and
cost drag (weekly cost estimate ~6.4%/yr proportional; engine 53× annual
turnover, 81.9% avg-NAV costs with minimum commission), (d) lot/cash
constraints reducing positions to ~24 and holding ~28% cash, (e) delisting
settlement losses. This is tail failure + frictions, not an accounting error.

## 6. Group returns (Experiment 2 & 4)

- Quantile groups (baseline daily, 10 groups, 5-day forward mean):
  Q1 −0.419%, Q2 +0.051%, Q3 +0.211%, Q4 +0.267%, Q5 +0.293%, Q6 +0.299%,
  Q7 +0.285%, Q8 +0.282%, Q9 +0.259%, Q10 +0.193%; 5-group: −0.184%, +0.239%,
  +0.296%, +0.283%, +0.226%. Spearman monotonicity 0.370 (10 groups) / 0.300
  (5 groups) — non-monotone: broad improvement from Q1 to the middle then
  flattening at Q10 (Pearson over group means was 0.614; rank correlation is
  the documented measure). Per-group non-overlapping rebalance turnover:
  Q1 44.2%, Q2 71.5%, Q3 78.2%, Q4 80.6%, Q5 81.7%, Q6 81.8%, Q7 81.1%,
  Q8 79.0%, Q9 73.7%, Q10 50.8% (middle quantiles churn far more than the
  extreme top/bottom deciles).
- Tail buckets SH+SZ weekly (execution-aware 5-day, table in
  `REVERSAL_20_RESEARCH.md` §3, post-review run): Top30 −0.555%/week
  (2019 −0.712%), Rank 31–100 +0.234% (2019 +0.467%), Rank 101–300 +0.117%
  (2019 +0.520%), Rank 301–500 +0.065%, Top 5% +0.084%, Top 10% +0.100%,
  Top 20% +0.076%, Rank 501+ −0.022%.

## 7. Holding-period / rebalance-frequency comparison (Experiment 3)

Engine backtests on the frozen strategy (SH+SZ, 2016–2025, same costs):

| Rebalance | Cumulative | Annualised | Sharpe | Max DD | Annualised turnover |
|---|---:|---:|---:|---:|---:|
| Daily | −99.67% | −44.79% | −2.618 | −99.67% | 120.4× |
| Weekly (frozen) | −97.89% | −32.99% | −1.512 | −98.00% | 53.3× |
| Biweekly (every 10 trading days) | −95.70% | −27.83% | −1.194 | −96.11% | 33.5× |
| Monthly | −82.84% | −16.71% | −0.550 | −88.91% | 19.8× |

Research-level turnover/cost vs holding period (baseline `factor_decay.parquet`):
one-way top-decile turnover 22.9% (1d) → 50.8% (5d) → 68.7% (10d) → 89.6%
(20d) → 89.0% (60d); estimated annualised cost drag 14.5% (1d) → 6.4% (5d) →
2.8% (20d) → 0.9% (60d). Slower rebalancing reduces losses/turnover but remains
negative; no holding period makes the extreme Top30 profitable.

## 8. Window definition (Experiment 5)

`res_reversal_20_trading_days` vs `res_reversal_20_baseline` and engine:

| Metric | valid_observations | trading_days |
|---|---:|---:|
| Common factor obs / Pearson / Spearman | 9,808,097 | 0.9970 / 0.9991 |
| extra observations | 67,639 | 105 |
| Daily IC / RankIC (complete, h=5) | 0.03287 / 0.05639 | 0.03707 / 0.05752 |
| NW t (RankIC) | 10.66 | 10.79 |
| Execution-aware IC / RankIC | 0.02668 / 0.04653 | 0.02949 / 0.04746 |
| Top decile mean 5d | +0.211% | +0.257% |
| Bottom decile mean 5d | −0.432% | −0.428% |
| Research Top30 (complete) cumulative | −91.39% | −31.85% |
| Research Top30 (execution-aware) cumulative | −86.53% | −29.30% |
| Engine backtest cumulative / ann / Sharpe | −97.89% / −32.99% / −1.512 | −87.14% / −19.16% / −0.623 |
| Engine max DD / turnover | −98.00% / 53.3× | −90.41% / 59.4× |

(Research Top30 numbers in this table use frozen PIT filters; see `exp5_window_definition.json`.)
The full `trading_days` research run (`res_reversal_20_trading_days`, SH+SZ+BJ,
daily, uncapped) gives daily IC 0.03650 / RankIC 0.05734 (NW t 10.89), top
decile non-overlap annualised +6.77%, Spearman 10-group monotonicity 0.455
(non-monotone), one-way turnover 63.9% and estimated annualised cost drag
8.49%; future-sample comparison (complete / delisting-adjusted /
execution-aware) RankIC 0.05734 / 0.05733 / 0.04709.

## 9. Factor correlation & redundancy (Experiment 6 correlation)

Correlation analysis (same run, daily cross-sectional correlations over the
window; `correlation.parquet`, `correlation_summary.json`):

- 41 factor pairs have |mean Pearson correlation| ≥ 0.7 and agglomerative
  clustering (distance 0.5) yields 15 clusters. The 39 definitions are far
  from orthogonal and should be treated as a small number of underlying
  families.
- Exact or near-exact equivalence: `reversal_5/20/60` vs `momentum_5/20/60`
  are −1.000 (same window, opposite sign); `amplitude_20` vs
  `high_low_range_20` is 0.999/1.000 (equivalent); `price_volume_corr_20` vs
  `price_amount_corr_20` is 0.986/0.988. Within-family correlations are high
  (`amount_mean` 5/20/60 0.87–0.94; volatility 20 vs upside/amplitude/
  high-low-range 0.89–0.92; MA-bias 20 vs RSI 14 0.80, vs Bollinger position
  0.79; reversal_10 vs ma_bias_20 −0.92).
- Cluster structure: C1 (10 short-horizon reversal/momentum/MA-bias/RSI/
  Bollinger factors), C2 (reversal_60/momentum_60/momentum_120), C3
  (momentum_250/momentum_12_1), C4 (8 volatility/range/drawdown factors),
  C5–C15 singleton or small families (volume ratios, amount means, amihud,
  zero-volume, price-volume correlations, close-location/intraday, overnight
  return, ATR). The effective number of independent families is much smaller
  than 39.
- Incremental orthogonalisation (per-date OLS residual, 60 rows) shows most
  high-correlation pairs add little residual IC; selected residual gains:
  `high_low_range_20` ⊥ `amplitude_20` residual IC +0.0385 (gain +0.0698),
  `momentum_12_1` ⊥ `momentum_250` +0.0307 (gain +0.0315), while
  `amplitude_20` ⊥ `high_low_range_20` is −0.0394 (gain −0.0067),
  `upside_volatility_20` ⊥ `high_low_range_20` −0.0266 (gain +0.0156).
  Because raw IC signs are negative for most volatility factors, the
  orthogonalised magnitudes remain exploratory.
- Style exposures (mean daily correlation): `reversal_20` is correlated with
  `log_amount` −0.286, `volatility_20` −0.315 and `price` −0.076; reversal
  factors are therefore entangled with size/liquidity and volatility, and
  size/industry neutralisation is unavailable in this warehouse (not
  backfilled), so clean alpha attribution is not possible.

### High-correlation pairs (|corr| >= 0.7)
- reversal_5 vs reversal_10: corr=0.706 spearman=0.627 [same_family_different_parameters]
- reversal_5 vs momentum_5: corr=-1.000 spearman=-1.000 [opposite_direction_equivalent]
- reversal_5 vs ma_bias_5: corr=-0.820 spearman=-0.763 [high_correlation]
- reversal_5 vs ma_bias_20: corr=-0.764 spearman=-0.688 [high_correlation]
- reversal_10 vs momentum_5: corr=-0.706 spearman=-0.627 [high_correlation]
- reversal_10 vs ma_bias_20: corr=-0.919 spearman=-0.884 [high_correlation]
- reversal_10 vs bollinger_position_20: corr=-0.714 spearman=-0.797 [high_correlation]
- reversal_20 vs momentum_20: corr=-1.000 spearman=-1.000 [opposite_direction_equivalent]
- reversal_20 vs ma_bias_20: corr=-0.813 spearman=-0.802 [high_correlation]
- reversal_20 vs ma_bias_60: corr=-0.837 spearman=-0.771 [high_correlation]
- reversal_60 vs momentum_60: corr=-1.000 spearman=-1.000 [opposite_direction_equivalent]
- reversal_60 vs ma_bias_60: corr=-0.799 spearman=-0.801 [high_correlation]
- momentum_5 vs ma_bias_5: corr=0.820 spearman=0.763 [high_correlation]
- momentum_5 vs ma_bias_20: corr=0.764 spearman=0.688 [high_correlation]
- momentum_20 vs ma_bias_20: corr=0.813 spearman=0.802 [high_correlation]
- momentum_20 vs ma_bias_60: corr=0.837 spearman=0.771 [high_correlation]
- momentum_60 vs ma_bias_60: corr=0.799 spearman=0.801 [high_correlation]
- momentum_250 vs momentum_12_1: corr=0.940 spearman=0.943 [high_correlation]
- volatility_20 vs volatility_60: corr=0.794 spearman=0.805 [same_family_different_parameters]
- volatility_20 vs downside_volatility_20: corr=0.833 spearman=0.837 [high_correlation]
- volatility_20 vs upside_volatility_20: corr=0.920 spearman=0.901 [high_correlation]
- volatility_20 vs amplitude_20: corr=0.892 spearman=0.899 [high_correlation]
- volatility_20 vs high_low_range_20: corr=0.890 spearman=0.898 [high_correlation]
- volatility_60 vs downside_volatility_20: corr=0.759 spearman=0.762 [high_correlation]
- volatility_60 vs amplitude_20: corr=0.808 spearman=0.814 [high_correlation]
- volatility_60 vs high_low_range_20: corr=0.813 spearman=0.817 [high_correlation]
- downside_volatility_20 vs amplitude_20: corr=0.743 spearman=0.752 [high_correlation]
- downside_volatility_20 vs max_drawdown_20: corr=0.853 spearman=0.841 [high_correlation]
- downside_volatility_20 vs high_low_range_20: corr=0.757 spearman=0.762 [high_correlation]
- upside_volatility_20 vs amplitude_20: corr=0.828 spearman=0.835 [high_correlation]
- upside_volatility_20 vs high_low_range_20: corr=0.817 spearman=0.826 [high_correlation]
- amplitude_20 vs high_low_range_20: corr=0.999 spearman=1.000 [identical_or_scaled]
- volume_ratio_5 vs volume_ratio_20: corr=0.794 spearman=0.699 [same_family_different_parameters]
- amount_mean_5 vs amount_mean_20: corr=0.938 spearman=0.946 [same_family_different_parameters]
- amount_mean_5 vs amount_mean_60: corr=0.869 spearman=0.879 [same_family_different_parameters]
- amount_mean_20 vs amount_mean_60: corr=0.938 spearman=0.936 [same_family_different_parameters]
- price_volume_corr_20 vs price_amount_corr_20: corr=0.986 spearman=0.988 [high_correlation]
- rsi_14 vs ma_bias_20: corr=0.796 spearman=0.860 [high_correlation]
- rsi_14 vs bollinger_position_20: corr=0.832 spearman=0.821 [high_correlation]
- ma_bias_20 vs ma_bias_60: corr=0.763 spearman=0.690 [same_family_different_parameters]
- ma_bias_20 vs bollinger_position_20: corr=0.790 spearman=0.881 [high_correlation]
### Clusters

- C1: reversal_5, momentum_5, ma_bias_5, reversal_10, ma_bias_20, rsi_14, bollinger_position_20, reversal_20, momentum_20, ma_bias_60
- C2: reversal_60, momentum_60, momentum_120
- C3: momentum_250, momentum_12_1
- C4: volatility_5, volatility_20, upside_volatility_20, amplitude_20, high_low_range_20, volatility_60, downside_volatility_20, max_drawdown_20
- C5: max_drawdown_60
- C6: volume_ratio_5, volume_ratio_20
- C7: volume_volatility_20
- C8: amount_mean_5, amount_mean_20, amount_mean_60
- C9: amihud_20
- C10: zero_volume_ratio_20
- C11: price_volume_corr_20, price_amount_corr_20
- C12: return_volume_corr_20
- C13: close_location_value, intraday_return
- C14: overnight_return
- C15: atr_14

Incremental orthogonalisation rows: 60; sample top by |residual_ic|:
- amplitude_20 ⊥ high_low_range_20: orig IC=-0.0327, residual IC=-0.0394, gain=-0.0067
- high_low_range_20 ⊥ amplitude_20: orig IC=-0.0313, residual IC=0.0385, gain=0.0698
- volatility_20 ⊥ downside_volatility_20: orig IC=-0.0335, residual IC=-0.0362, gain=-0.0028
- ma_bias_20 ⊥ rsi_14: orig IC=-0.0332, residual IC=-0.0347, gain=-0.0015
- volume_ratio_20 ⊥ volume_ratio_5: orig IC=-0.0452, residual IC=-0.0344, gain=0.0108
- momentum_250 ⊥ momentum_12_1: orig IC=-0.0130, residual IC=-0.0330, gain=-0.0200
- momentum_12_1 ⊥ momentum_250: orig IC=-0.0008, residual IC=0.0307, gain=0.0315
- amount_mean_5 ⊥ amount_mean_60: orig IC=-0.0298, residual IC=-0.0304, gain=-0.0006
- upside_volatility_20 ⊥ high_low_range_20: orig IC=-0.0421, residual IC=-0.0266, gain=0.0156
- upside_volatility_20 ⊥ amplitude_20: orig IC=-0.0421, residual IC=-0.0249, gain=0.0172

## 10. Tests, review & verification

- `uv run ruff check .` — All checks passed.
- `uv run pytest -o addopts="" -q` — **224 passed, 1 skipped** (live AKShare test
  not run by default; 135 original Phase 1/1.5/2 tests all still pass).
- Phase 2 independent reference check (`scripts/verify_phase2_reference.py`,
  run `p3_rev20_baseline`): all 11 checks pass (150 factor values, 25
  future-perturbation checks, 300 timing, 300 trade fee, 14,856 cash ledger,
  14,856 share ledger, 97 dividend/bonus, 145 delisting settlements, 230
  NAV/mark checks, 80 benchmark checks, 450 suspension/rejection checks).
- Research replay: `uv run quantlab research replay --id res_reversal_20_baseline
  --json` → `identical: true`, all 10 core artifacts (`ic`, `rank_ic`,
  `quantile_returns`, `factor_decay`, `extreme_groups`, `turnover`, `stability`,
  `library_summary`, `factor_summary.json`, `data_quality.json`) have identical
  SHA-256 hashes between original and replay.
- HTML report regeneration byte-identical across separate CLI processes for
  both baseline and 39-factor library (`report.html` and
  `factor_library_overview.html`; monthly aggregation uses deterministic
  `math.fsum`); browser check (headless Chrome) confirms charts render, Chinese
  text displays, layout/tables fit.
- Independent adversarial review (fresh agent context): 1 P0 (lower_is_better
  orientation in quantile/decay) and 7 P1 findings fixed with regression tests;
  selected P2 fixes; all real-data experiments/reports in this document were
  rerun after the fixes. Full findings/dispositions: `docs/PHASE3_REVIEW.md` §3.

## 11. Performance & resource consumption

See `docs/PERFORMANCE.md` (Phase 3 section): panel load ~4.1–4.6 s;
single-factor full research 146.5 s / 7.86 GB peak (`res_reversal_20_baseline`,
latest rerun; earlier 108–131 s / 5.25–5.54 GB) and 138.6 s / 7.66 GB
(`res_reversal_20_trading_days`); 39-factor batch
factor stage summed 945.7 s (15.8 min, ~20–30 s/factor with cached raw
panels); correlation stage 502.5 s (8.4 min, 741 pairs × 2,430 dates);
final run metadata elapsed 895.3 s / wall 897.6 s because 23 factor
checkpoints were reused (16 factors recomputed in 393 s + 502.5 s correlation
+ reports), cold estimate ~24.2 min; peak RSS 9.05 GB (8.43 GiB, within the
12 GB target). No unbounded concurrency; one shared panel per run. Factor
compute cold vs cache-hit: 9.62 s vs 5.93 s (incl. ~4.6 s panel load).

## 12. HTML research report paths

- `artifacts/research/res_reversal_20_baseline/report.html` (single-factor,
  24 items) and `factor_library_overview.html`
- `artifacts/research/res_reversal_20_trading_days/report.html`
- `artifacts/research/res_factor_library_2016_2025/factor_library_overview.html`
  (interactive overview of all 39 factors: search/filter/sort/detail)
- Regenerate: `uv run quantlab research report --id <id>` / `--overview`.

## 13. Data quality & research limitations

- No historical free-float market cap or industry classification → size/
  industry neutralisation unavailable; not backfilled.
- Historical ST only Shenzhen; SH/BJ unknown; strict mode excludes unknown.
- Historical limit-pool data only recent; execution-aware uses theoretical
  limit approximations (no min commission/lots — engine covers those).
- 2016–2025 viewed in Phase 2 → not pristine OOS for new hypotheses; all Phase
  3 runs exploratory; no tuning on OOS.
- Future delisting/ST ratios are post-hoc attribution only.
- Forward-return labels are evaluation outcomes; `execution_aware` is a return
  label with proportional costs, not a portfolio backtest; tradable claims use
  the Phase 2 engine.
- Research panels default to SH+SZ; baseline factor evaluation includes BJ to
  match Phase 2 diagnostics; differences disclosed.

## 14. Git commits

Phase 3 branch `siyu618/phase3-factor-research`: see `git log --oneline main..HEAD`
(feature commits for factor platform/library/analytics, research engine/CLI/
reports, tests & fixes, experiments/docs; each logical unit committed separately
and pushed to origin).

## 15. Phase 4 suggestions

1. Acquire historical SH/BJ ST status, full suspension history, historical
   limit-pool data and historical free-float market cap / industry
   classification; re-run neutralisation and strict ST experiments.
2. Model delisting risk ex-ante using only PIT data (e.g. ST / audit / price /
   liquidity histories), with a pre-registered holdout; never use future
   delisting.
3. Expand factor library with fundamentals and analyst data when available;
   evaluate combinations/orthogonalised alpha with incremental IC and portfolio
   construction; keep multiple-testing correction.
4. Add capacity/liquidity-aware portfolio construction (participation limits,
   turnover penalties, lot-aware optimization) and compare against the frozen
   baseline without tuning on OOS.
5. Strengthen execution modelling: historical limit-up/down and suspension
   data, dividend tax by holding period, auction/VWAP fills.
6. Extend ForwardReturnCalculator with an explicit post-horizon exit for
   blocked target days and report both mark-to-market and delayed-exit variants
   as sensitivity (documented, not hidden).
7. Add streaming/lazy factor computation for larger universes and a reserved
   holdout manager with access logging.
