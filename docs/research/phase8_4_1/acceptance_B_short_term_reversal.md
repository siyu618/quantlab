# Acceptance B — Short-Term Reversal Research (20 trading days), 2016–2025

**Research id:** `accept_b_reversal`  
**Data version:** `dv_3d1780008440`  
**Code version:** `0.1.0+c93f117a394e` (Phase 8.4.1 checkpoint, fresh worktree)  
**Analysis period:** 2016-01-01..2025-12-31 (actual trading panel 2016-01-04..2025-12-31, 2,430 trading days; 400-day warm-up loaded from 2014-11-27)  
**Research stage:** **EXPLORATORY** — 2016–2025 history was already viewed in earlier project phases; this is not a true holdout and not prospective validation. No 2026 live/forward data was used.  
**Protocol:** frozen before any factor evaluation or backtest in `artifacts/research/accept_b_reversal/protocol.md` and `hypothesis.md`.

---

## 1. Question

Does the 20-trading-day short-term reversal factor (negated trailing 20-day total return) have cross-sectional predictive power and a tradable long-only net edge in the SH/SZ A-share point-in-time (PIT) universe over 2016-01-01..2025-12-31? How does any edge vary with rebalance frequency and transaction costs, and does it survive random, size/liquidity-matched, volatility, and CSI500 controls?

## 2. Hypothesis (frozen before execution)

- **H1 (predictive):** `reversal_20 = -(adj_close_t / adj_close_{t-20} - 1)` (equivalently `negate(pct_change(close, 20))`, where `close` is the total-return adjusted price field) has positive cross-sectional Rank IC with subsequent returns; pre-registered primary metric `|HAC t| >= 2` at 20-day horizon on weekly signal dates.
- **H2 (tradability):** Long-only Top30 equal-weight reversal, next-open execution, SH/SZ PIT universe, earns positive net cumulative return and positive excess over CSI500 and theoretical EW after A-share costs; net performance depends on rebalance frequency through gross signal decay vs turnover/cost drag.
- **H3 (controls):** Performance is not reproduced by random Top30, size/liquidity/industry-matched random portfolios, or all-market EW/CSI500; high- and low-volatility Top30 portfolios are compared.
- **H4 (robustness):** Direction/significance is consistent across sub-periods, lookbacks (5/10/20/60d), holding counts (Top10/30/50/100), cost multipliers (0/0.5/1/2/3x), PIT neutralization (cap/industry/liquidity where available), and rolling historical time-sample walk-forward segments.
- **Rejection rule:** reject the predictive claim if Rank IC HAC t < 2; reject the tradable-edge claim if baseline net excess return over CSI500/theoretical EW is non-positive or disappears under costs. Report all variants and failures without cherry-picking.

## 3. Factor mathematics and signal convention

- Primary feature: `rev_20 = negate(pct_change(close, 20)) = -(adj_close_t / adj_close_{t-20} - 1)`.
- Robustness lookbacks: `rev_5`, `rev_10`, `rev_60` (same formula, window 5/10/60).
- `close` in the expression layer is the **total-return adjusted close** (raw prices × adjustment factors + cash dividends/bonus events); `daily_return` is total-return. Raw/unadjusted open prices are used only for execution, cash, costs and valuation. Dividends are credited as cash on ex-date; adjusted prices are never used for execution.
- Sign convention: higher `rev_20` = larger past 20-trading-day decline. In backtests `direction: descending` selects the highest factor values (largest declines). In factor analytics, group 1 = lowest factor value (past winners), highest group = largest past declines.
- Expression hash for `negate(pct_change(close, 20))`: `a21ccf111e79f215`.

## 4. Data source and coverage

- Read-only warehouse `QUANTLAB_DATA_DIR` (data version `dv_3d1780008440`), artifacts isolated in the worktree.
- `stock_bars`: 12,070,747 rows, 5,842 symbols, date range 2015-01-05..2026-12-31 (raw unadjusted OHLCV; columns include open/high/low/close/volume/amount/turnover_rate_pct). Supporting datasets: `adj_factors` (72,693 rows, 5,924 symbols), `stock_dividends` (57,694 rows), `stock_list` (5,584 current), `delistings` (341), `st_status` (893 intervals, SZSE only), `suspensions` (14 records, incomplete), `limit_status` (971 rows, 14 recent dates only), `share_capital` (339,064), `float_shares_daily` (11,575,590), `industry_csrc` (205,948 rows, monthly snapshots 2015+), `trading_status_history` (13,603).
- Analysis panel: `n_days=2,430` in-window trading days (2016-01-04..2025-12-31), `n_symbols=5,565` loaded, total stock-days in window 13,522,950; eligible stock-days after PIT filters 9,107,799 (mean 3,748 eligible names/day; min 2,302, max 4,963). Exclusion counts: not listed/delisted/no valid bar 4,246,152; listing age <250d 651,092; ST excluded 168,976; suspended/zero-volume 23; market/board 0.
- Factor coverage (`negate(pct_change(close, 20))`): coverage ratio **99.311%** (missing 0.69%), 9,045,050 valid factor stock-days / 9,107,799 eligible stock-days, 2,430 dates with >=30 names; weekly IC sample mean names ~3,710 per date. Neutralized factor coverage 98.42% (controls missing on ~1.6pp of stock-days dropped, never backfilled).
- Known dataset gaps (see `data quality` / `data describe`): ST history legacy SZSE-only (SH/BJ unknown); historical suspension history incomplete (missing = unknown/non-tradable); historical limit prices unavailable for 2016–2025 (limit_status only recent ~14 days); float shares for 2016+ delisted SH/SZ are Tencent turnover-implied estimates (overlay, never official); PIT CSRC industry snapshots start 2015-01-30 with limited early coverage; CSI indices are price indices excluding dividends; delisting announcement dates/opening-auction volume/calibrated impact unavailable.

## 5. PIT cleaning and anti-look-ahead

- Universe: markets SH, SZ (BSE unsupported by the generic Spec V2 engine); `exclude_st=true`, `st_mode=research` (known SZ ST excluded; SH/BJ ST UNKNOWN kept and flagged); `exclude_suspended=true`; `exclude_zero_volume=true`; `min_listing_days=250`; no price/amount floor in baseline (liquidity sensitivity: `min_avg_amount_20` 20M/50M CNY).
- Signals use data ≤ close of t only; execution at next trading day open (lag 1). Last-day signal is never filled. Missing bars block trading and carry last close; no forward filling of missing prices.
- Corporate actions/dividends reconciled by engine; delisted holdings settled at last close with 0% haircut default; no backfill of current ST/suspension/limit/industry snapshots.
- Limit model is **theoretical** (±10% main, ±20% ChiNext/STAR, ±5% known ST; buy rejected at limit-up open, sell at limit-down open) because historical limit-status coverage for 2016–2025 is unavailable; ST unknown on SH/BJ uses normal board band and is flagged. This is a model approximation, not recorded historical limit status.
- Anti-look-ahead verification:
  - `factor evaluate --check-lookahead`: PASS, cutoff 2020-12-29, `max_abs_diff=0.0`, `nan_pattern_mismatch=0`, 1,485 rows compared (all tested expressions and neutralized variant).
  - Spec quality gate `look_ahead`: PASS, truncation test on all five features `max_abs_diff=0.0`, cutoff 2020-12-29, 1,485 rows.

## 6. Method and executed studies

Three linked workspaces were run with the generic Research Spec V2 engine (no per-study Python, no platform source/skills/tests modified):

1. **`accept_b_reversal`** (main, 24 experiments + 1 recorded failed attempt): baseline `rev_20` Top30 equal-weight weekly; frequency variants daily/weekly/biweekly/monthly/quarterly; cost multipliers 0/0.5/1/2/3x; holding counts Top10/30/50/100; lookbacks 5/10/20/60; neutralized `rev_20` (cap+industry, cap+industry+liquidity); volatility controls (low-vol / high-vol Top30); liquidity floors 20M/50M; frequency × zero-cost variants (daily/biweekly/monthly).
2. **`accept_b_reversal_subperiods`** (3 experiments): frozen baseline over 2016–2019, 2020–2022, 2023–2025.
3. **`accept_b_reversal_walkforward`** (7 experiments): fixed-rule Spec V2 `walk_forward` expansion, no parameter re-fitting, 3-year lead-in (2016–2018) and non-overlapping 1-year test windows 2019–2025 (`train_years=3, validation_months=0, test_months=12, step_months=12, embargo_days=5`). **EXPLORATORY historical time-sample OOS**, not true out-of-sample/holdout; train windows were not used to fit any parameter.

Platform commands used (`factor evaluate`, `factor neutralize`, `factor correlate`, `lab backtest run`, `lab report inspect/export/generate`, `lab quality validate/audit/bias-check`, `lab experiment reproduce`, `research reproduce`) write all JSON artifacts under `artifacts/research/<id>/` and `artifacts/research/phase4_1/<id>/`.

## 7. Backtest assumptions (common configuration)

- Initial capital 1,000,000 CNY; long-only, no leverage, cash ≥ 0; next-open execution; board-lot rules (main/ChiNext 100, STAR 200+1, BSE 100+1); T+1; `max_weight=0.10`, `cash_buffer=0.01`; equal weight; `fill_model=open_full`, `max_participation=0.10`; `limit_price_model=theoretical`; `delisted_policy=settle_last_close`, `delisted_haircut=0.0`; `price=next_open`, `lag_days=1`.
- Costs: commission 0.0003 (min 5 CNY, both sides); sell-side stamp duty historical schedule (0.10% before 2023-08-28, 0.05% from 2023-08-28); transfer fee historical (0.002% before 2022-04-29, 0.001% after); adverse slippage 5 bps; `cost_multiplier=1.0` baseline.
- Benchmarks/controls: `theoretical_equal_weight` (gross fractional-share EW, weekly open rebalance, no costs/lots; method documented in report.json), `csi500` (000905 price index, excludes dividends), `random_top_n` Top30 seeds 0–4, `deterministic_nearest_match` and `randomized_matched_sampling` seeds 0–2 matched on [market_cap, industry, amount_mean_20] with target `rev_20`, max_distance 0.25, Top30.
- Capacity/turnover: platform `capacity` statistic is model-conditional (no calibrated market impact/auction volume); it is not real capacity.
- 2016–2025 results are **EXPLORATORY** historical simulations; no broker/live orders, no formal Alpha, no true prospective shadow records (latest warehouse bar 2026-12-23/31; true prospective shadow count = 0).

## 8. Core backtest metrics

### 8.1 Baseline (rev_20, Top30, weekly, full 2016–2025, base costs)

| Metric | Value |
|---|---:|
| Cumulative return | **-87.14%** |
| Annualized return | **-19.16%** |
| Annualized volatility | 27.85% |
| Sharpe (rf=0) | **-0.623** |
| Sortino | -0.825 |
| Max drawdown | **-90.41%** |
| Calmar | -0.212 |
| Final NAV (1.0 = 1,000,000 CNY) | 0.12863 |
| Total costs (CNY) | 406,960.67 (40.70% of initial capital) |
| Annualized turnover (x) | 59.38 |
| Trade count | 20,133 |
| Avg position count / avg cash weight | 29.08 / 10.59% |
| Dividends received (CNY) | 16,233.12 |
| Excess annualized vs theoretical EW | -25.03% (TE 15.72%, IR -1.592, hit rate 0.424) |
| The market controls | theoretical EW **+56.93%** cum; CSI500 **-1.97%** cum |

All 24 main experiments are in the table below (all computed by the platform; no numbers estimated).

| Experiment | Cum | Ann | Vol | Sharpe | Sortino | MaxDD | Calmar | Costs (CNY) | Turnover (x/y) | Trades |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (rev20 T30 weekly) | -87.14% | -19.16% | 27.85% | -0.623 | -0.825 | -90.41% | -0.212 | 406,961 | 59.38 | 20,133 |
| freq_daily | -98.62% | -35.88% | 24.86% | -1.661 | -2.112 | -98.62% | -0.364 | 698,869 | 140.36 | 42,791 |
| freq_biweekly | -84.69% | -17.69% | 27.42% | -0.572 | -0.761 | -89.61% | -0.197 | 246,563 | 36.04 | 11,569 |
| freq_monthly | -70.29% | -11.83% | 28.29% | -0.302 | -0.403 | -83.41% | -0.142 | 126,957 | 20.69 | 6,413 |
| freq_quarterly | -66.40% | -10.69% | 26.59% | -0.291 | -0.383 | -84.89% | -0.126 | 39,489 | 7.08 | 2,163 |
| cost_0x | -72.05% | -12.38% | 29.04% | -0.309 | -0.416 | -84.00% | -0.147 | 0 | 60.43 | 21,182 |
| cost_0_5x | -79.88% | -15.32% | 28.43% | -0.442 | -0.590 | -87.19% | -0.176 | 227,711 | 59.81 | 20,694 |
| cost_2x | -95.93% | -28.26% | 26.22% | -1.134 | -1.467 | -96.21% | -0.294 | 650,127 | 58.68 | 18,232 |
| cost_3x | -98.75% | -36.55% | 24.56% | -1.727 | -2.172 | -98.80% | -0.370 | 791,481 | 58.68 | 15,613 |
| top10 | -99.37% | -40.90% | 30.21% | -1.586 | -1.998 | -99.49% | -0.411 | 265,055 | 57.99 | 5,972 |
| top50 | -71.25% | -12.13% | 26.22% | -0.361 | -0.480 | -80.37% | -0.151 | 463,324 | 57.20 | 32,420 |
| top100 | -44.43% | -5.91% | 24.52% | -0.125 | -0.166 | -71.06% | -0.083 | 615,344 | 52.66 | 59,860 |
| lookback_5 | -99.22% | -39.56% | 21.11% | -2.276 | -2.740 | -99.22% | -0.399 | 243,848 | 81.56 | 15,849 |
| lookback_10 | -98.10% | -33.71% | 23.93% | -1.596 | -2.015 | -98.14% | -0.344 | 282,544 | 70.78 | 18,364 |
| lookback_60 | -72.09% | -12.39% | 29.33% | -0.304 | -0.410 | -86.81% | -0.143 | 348,508 | 41.85 | 16,615 |
| rev20_cap_ind | -71.08% | -12.07% | 26.26% | -0.358 | -0.471 | -83.78% | -0.144 | 489,880 | 65.08 | 22,031 |
| rev20_cap_ind_liq | -73.85% | -12.99% | 27.31% | -0.372 | -0.489 | -85.07% | -0.153 | 418,340 | 63.46 | 21,717 |
| low_vol_top30 | -35.89% | -4.51% | 12.48% | -0.307 | -0.403 | -53.41% | -0.084 | 297,758 | 35.55 | 14,135 |
| high_vol_top30 | -97.17% | -30.91% | 25.17% | -1.341 | -1.697 | -97.46% | -0.317 | 108,316 | 35.22 | 9,108 |
| liq20m | -77.90% | -14.49% | 28.73% | -0.400 | -0.539 | -85.03% | -0.170 | 439,473 | 60.53 | 20,863 |
| liq50m | -72.86% | -12.65% | 28.63% | -0.328 | -0.439 | -83.04% | -0.152 | 432,768 | 61.76 | 21,037 |
| freq_daily_cost0 | -78.46% | -14.72% | 28.93% | -0.405 | -0.541 | -89.26% | -0.165 | 0 | 143.10 | 58,691 |
| freq_biweekly_cost0 | -75.63% | -13.62% | 28.04% | -0.381 | -0.512 | -85.20% | -0.160 | 0 | 36.61 | 11,885 |
| freq_monthly_cost0 | -58.44% | -8.70% | 28.81% | -0.171 | -0.230 | -78.81% | -0.110 | 0 | 20.88 | 6,517 |

## 9. IC / Rank IC / ICIR / decay / turnover / correlations

### 9.1 Reversal 20 IC and decay (`factor evaluate --expression 'negate(pct_change(close, 20))'`, 2016–2025)

Primary configuration: weekly signal dates, horizon 20, quantiles 5, check-lookahead PASS, coverage 99.311%.

| Horizon (trading days) | Rank IC mean | Rank IC HAC t | ICIR (weekly) | Positive rate | N dates | Pearson IC mean | Pearson HAC t |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | -0.00638 | -0.967 | -0.042 | 0.513 | 511 | -0.03670 | -5.908 |
| 2 | 0.02634 | 4.179 | 0.173 | 0.579 | 511 | 0.00049 | 0.085 |
| 5 | 0.05163 | 7.778 | 0.350 | 0.618 | 510 | 0.03447 | 5.852 |
| 10 | 0.05918 | 7.234 | 0.411 | 0.642 | 509 | 0.04402 | 6.041 |
| **20** | **0.06556** | **6.747** | **0.458** | **0.661** | **507** | **0.04903** | **5.672** |
| 40 | 0.05884 | 5.819 | 0.446 | 0.650 | 503 | 0.04262 | 4.887 |
| 60 | 0.05220 | 5.451 | 0.421 | 0.643 | 499 | 0.03997 | 4.911 |

Notes: weekly signal dates; horizon-20 forward labels overlap across weekly dates (HAC lag 4 used by platform). Secondary runs: horizon 5 weekly primary `mean Rank IC = 0.05163`, `HAC t = 7.778`, `ICIR = 0.350`, positive 61.8%, n=510; daily signal dates horizon 20 `mean Rank IC = 0.06538`, `HAC t = 10.794`, `ICIR = 0.455`, positive 66.6%, n=2,410 — **overlap caveat**: daily 20-day forward returns overlap ~20 lags while HAC lag is 4, so the daily HAC t is inflated and is treated as descriptive only.

**Turnover diagnostic:** weekly Top30 descending mean one-way turnover per rebalance **65.14%** (median 66.67%, 511 rebalances); daily diagnostic 32.90% per rebalance across 2,430 dates. Factor stats: mean -0.00746, std 0.1451, p01 -0.464, p50 0.0054, p99 0.279 (n=9,808,202 valid observations).

### 9.2 PIT neutralization (`factor neutralize --controls cap,industry,liquidity`)

Residual expression: `neutralize(negate(pct_change(close, 20)), log_market_cap, industry, existing_factor(factor="amount_mean_20"))` (rank-OLS per date; PIT controls; missing control rows dropped per date, never backfilled; coverage 98.42%, mean names 3,676).

| Setting | Mean Rank IC | HAC t | ICIR | Positive rate | N dates |
|---|---:|---:|---:|---:|---:|
| Raw — weekly horizon 20 | 0.06556 | 6.747 | 0.458 | 0.661 | 507 |
| Raw — weekly horizon 5 | 0.05163 | 7.778 | 0.350 | 0.618 | 510 |
| Cap+industry+liquidity — weekly horizon 20 | **0.05087** | **6.431** | **0.426** | **0.669** | 507 |
| Cap+industry+liquidity — weekly horizon 5 | **0.04526** | **7.784** | **0.359** | **0.629** | 510 |

PIT data gaps: `float_cap` neutralization was not run as a separate robustness because delisted float shares are estimated overlay (disclosed); PIT industry coverage is limited before 2019; controls missing for some stock-days reduce coverage by ~0.9pp (h20). After cap/industry/liquidity controls the residual Rank IC remains positive and significant (0.0509, t 6.43 at h20; 0.0453, t 7.78 at h5), so the statistical relation is not solely size, industry or liquidity exposure — though tradability is tested separately below.

### 9.3 Cross-sectional factor correlations (weekly, 2016–2025, mean cross-sectional Pearson / rank correlation)

| Pair with reversal_20 | Pearson mean | Rank mean |
|---|---:|---:|
| momentum_20 | **-1.000** | -1.000 |
| reversal_10 | 0.693 | 0.627 |
| reversal_5 | 0.485 | 0.413 |
| reversal_60 | 0.561 | 0.486 |
| volatility_20 | -0.313 | -0.182 |
| turnover_mean_20 | -0.225 | -0.115 |
| amount_mean_20 | -0.143 | -0.126 |
| log_market_cap | -0.073 | -0.064 |
| log_float_market_cap | -0.069 | -0.062 |

`reversal_20` is almost orthogonal to size/liquidity, negatively correlated with volatility/turnover, and moderately correlated with other reversal horizons. `momentum_20` is exactly the negative of `reversal_20` (identity); attribution with both momentum and reversal controls is therefore collinear and approximate.

## 10. Quantiles and theoretical long-short (not executable)

Platform factor quantiles (equal-count groups; theoretical frictionless equal-weight weekly portfolios using execution-aware next-open forward returns; no costs/lots; **not executable returns**):

- **5-quantile, weekly, horizon 20** (`rev_20`): group mean forward returns (ascending factor, group 1 = lowest factor = past winners): `[-0.000427, 0.008893, 0.011129, 0.011947, 0.011461]`; group 1 − group 5 mean = **-1.189%/week**, HAC t **-4.089** (p≈4.3e-5), i.e. group 5 (largest past declines) outperforms group 1 by ~1.19%/week in this frictionless spread. Platform annualized group returns: `[-13.89%, +41.36%, +58.25%, +63.05%, +54.88%]` (not executable, overlapping labels).
- **5-quantile, weekly, horizon 5**: group mean forward returns `[-0.001071, 0.002341, 0.002791, 0.002749, 0.002996]`; group 1 − group 5 = **-0.407%/week**, HAC t **-4.183**; platform annualized group returns `[-8.43%, +9.74%, +12.24%, +11.65%, +12.29%]`.
- **10-quantile, weekly, horizon 20** (report `factor_analysis.quantiles.rev_20`): group mean weekly returns `[-0.005115, 0.004253, 0.007927, 0.009861, 0.010874, 0.011384, 0.011957, 0.011937, 0.011812, 0.011108]`; group 1 − group 10 = **-1.622%/week**, HAC t **-4.546**; platform group Sharpe `[-0.498, 0.456, 0.856, 1.058, 1.161, 1.202, 1.223, 1.180, 1.120, 0.967]`; monotonicity positive rate 0.592, mean Spearman 0.113 (broadly increasing with a plateau/peak around groups 7–8, not strictly monotone). **Theoretical long-short (frictionless, gross) is positive but is NOT an executable portfolio return** (no costs/lots/shorting, and extreme-tail concentration is severe).
- **Exploratory tail diagnostic** (post-hoc, 20 quantiles, weekly h20): top 5% group (≈185 names) mean forward return +0.977%/week (platform annualized +38.3%); this is broad-group evidence and does not represent the narrow Top30 long-only extreme, which is much worse even at 0x costs (see §8/§13).

## 11. NAV artifact and chart

- Platform report with NAV chart / tables: `artifacts/research/accept_b_reversal/reports/report.html` (and `report.md`, `report.summary.json`); full report JSON: `artifacts/research/phase4_1/accept_b_reversal/report/report.json` (contains `nav_series` for all 24 experiments, `yearly_returns`, `max_drawdown`, `rolling_sharpe`, `excess_return`, `benchmark_validity`, `capacity`, `attribution`).
- Baseline NAV milestone table (compounded from platform `yearly_returns`; initial NAV 1.0):

| Year-end | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Annual return | -2.20% | -12.73% | -29.73% | +6.81% | -38.88% | -14.74% | -25.88% | -24.04% | -25.91% | -7.63% |
| NAV (x) | 0.9780 | 0.8535 | 0.5997 | 0.6406 | 0.3915 | 0.3338 | 0.2474 | 0.1879 | 0.1392 | 0.1286 |

- Monthly return summary (computed from report `nav_series` baseline, 120 months): 44 positive / 76 negative; mean -1.21%/month, median -1.81%; best 2019-02 +37.97%, 2016-03 +29.97%, 2024-02 +25.93%; worst 2024-05 -27.57%, 2024-06 -20.43%, 2022-04 -19.22%.

## 12. Annual and drawdown behavior

- Baseline annualized return -19.16%, annualized volatility 27.85%, Sharpe -0.623, Sortino -0.825, **max drawdown -90.41%**, Calmar -0.212. Only 2019 was positive (+6.81%); every other calendar year was negative, with the worst year 2020 (-38.88%) and 2018 (-29.73%).
- Rolling 12m Sharpe (report `rolling_sharpe`): median -0.863, positive-time share 13.7%; rolling 36m metrics also negative (median annualized return -22.5%, median Sharpe -0.789).
- Excess return vs theoretical EW (platform `active_plus`): baseline excess annualized **-25.03%**, tracking error 15.72%, IR **-1.592**, hit rate 0.424.
- vs CSI500 price index: baseline cumulative -87.14% vs CSI500 -1.97%; baseline annualized -19.16% vs CSI500 -0.21% (difference approximately -18.95pp annualized; CSI500 excludes dividends and is a price index).

## 13. Transaction-cost impact and frequency/cost trade-off

Base cost model: commission 3 bps (min 5 CNY), historical sell stamp duty, historical transfer fee, 5 bps adverse slippage; `cost_multiplier` scales all cost components together. Platform report publishes aggregate `total_costs` only; itemized commission/slippage/stamp/transfer fields in the report JSON were `null` (capability/reporting gap, disclosed) so cost-contribution analysis uses aggregate costs and 0x/0.5x/1x/2x/3x scaling.

### 13.1 Cost multiplier (baseline weekly Top30)

| Multiplier | Cum | Ann | Sharpe | MaxDD | Total costs (CNY) | Turnover (x/y) |
|---:|---:|---:|---:|---:|---:|---:|
| 0.0x | -72.05% | -12.38% | -0.309 | -84.00% | 0 | 60.43 |
| 0.5x | -79.88% | -15.32% | -0.442 | -87.19% | 227,711 | 59.81 |
| **1.0x** | **-87.14%** | **-19.16%** | **-0.623** | **-90.41%** | **406,961** | **59.38** |
| 2.0x | -95.93% | -28.26% | -1.134 | -96.21% | 650,127 | 58.68 |
| 3.0x | -98.75% | -36.55% | -1.727 | -98.80% | 791,481 | 58.68 |

Costs are material: 406,960.67 CNY = 40.70% of initial capital, ~6.8pp annualized return drag (gross -12.38% → net -19.16%). Importantly, **gross cost_0x is already -72.05% cumulative**, so transaction costs amplify but do not create the negative result.

### 13.2 Frequency comparison (net 1x and gross 0x; all Top30 `rev_20`)

| Frequency | Net cum | Net ann | Net Sharpe | Net MaxDD | Net costs (CNY) | Net turnover (x/y) | Gross (0x) cum | Gross (0x) ann | Gross turnover (x/y) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Daily | -98.62% | -35.88% | -1.661 | -98.62% | 698,869 | 140.36 | -78.46% | -14.72% | 143.10 |
| Weekly (baseline) | -87.14% | -19.16% | -0.623 | -90.41% | 406,961 | 59.38 | -72.05% | -12.38% | 60.43 |
| Biweekly | -84.69% | -17.69% | -0.572 | -89.61% | 246,563 | 36.04 | -75.63% | -13.62% | 36.61 |
| Monthly | -70.29% | -11.83% | -0.302 | -83.41% | 126,957 | 20.69 | -58.44% | -8.70% | 20.88 |
| Quarterly | -66.40% | -10.69% | -0.291 | -84.89% | 39,489 | 7.08 | n/a | n/a | n/a |

- Turnover and costs fall monotonically as frequency slows: costs 698,869 (daily) → 406,961 (weekly) → 246,563 (biweekly) → 126,957 (monthly) → 39,489 (quarterly); vs weekly, quarterly saves 90.3% of costs, monthly 68.8%, biweekly 39.4%; daily costs 71.7% higher.
- Net performance improves monotonically as frequency slows (daily -98.62% → weekly -87.14% → biweekly -84.69% → monthly -70.29% → quarterly -66.40%), but **every frequency is negative**, including at 0x costs (monthly gross best at -58.44%, daily gross worst at -78.46%). The frequency/cost trade-off is real (slower reduces frictions) but does not rescue a non-positive gross signal in this Top30 long-only implementation.
- The Spec V2 schema accepts only `daily/weekly/biweekly/monthly/quarterly/semiannual/annual`; an attempted `every_5`/`every_n_trading_days` frequency was rejected (`E_INVALID_SPEC`, recorded as failed attempt `attempt_every_5_frequency_ec5c7c13fe`). `rebalance_every_n` exists in the normalized config but the supported enum does not expose arbitrary N-trading-day schedules; this is a platform capability gap.

## 14. Controls

All control values below are platform-computed under the same execution/cost assumptions where applicable (CSV-free compact table).

| Control | Cum | Ann | Vol | Sharpe | MaxDD | Costs (CNY) | Turnover (x/y) | Notes |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Strategy baseline** | -87.14% | -19.16% | 27.85% | -0.623 | -90.41% | 406,961 | 59.38 | rev20 Top30 weekly |
| Theoretical EW (all-market, gross) | +56.93% | +4.78% | 24.64% | 0.314 | -48.35% | 0 | ~0.02 | independent raw-data EW; cross-validation PASS (diff 0.0108, corr 0.999997) |
| CSI500 (000905 price index) | -1.97% | -0.21% | 22.51% | 0.104 | -43.13% | n/a | n/a | excludes dividends |
| random_top_n seed 0 | -68.16% | -11.19% | 23.13% | -0.396 | -80.77% | 534,620 | 94.85 | Top30 |
| random_top_n seed 1 | -58.44% | -8.70% | 23.62% | -0.266 | -75.99% | 606,273 | 95.83 | Top30 |
| random_top_n seed 2 | -19.75% | -2.26% | 23.90% | +0.025 | -64.63% | 731,751 | 96.68 | Top30 |
| random_top_n seed 3 | -51.55% | -7.24% | 23.63% | -0.199 | -73.27% | 571,371 | 94.66 | Top30 |
| random_top_n seed 4 | -62.79% | -9.74% | 23.53% | -0.317 | -76.11% | 530,710 | 95.27 | Top30 |
| deterministic_nearest_match | -82.71% | -16.64% | 26.15% | -0.564 | -89.20% | 376,318 | 77.17 | 98.45% matched; 237 unmatched; mean err 0.047; 33 industry mismatches; 0 effective independent draws |
| randomized_matched_sampling seed 0 | -69.68% | -11.64% | 25.43% | -0.358 | -82.87% | 497,364 | 90.63 | 98.49% matched; mean err 0.158; 14,782 effective draws |
| randomized_matched_sampling seed 1 | -71.64% | -12.25% | 25.51% | -0.383 | -80.03% | 515,219 | 90.72 | 98.51% matched; mean err 0.157; 14,778 effective draws |
| randomized_matched_sampling seed 2 | -81.99% | -16.29% | 24.60% | -0.598 | -87.03% | 479,520 | 89.77 | 98.51% matched; mean err 0.157; 14,778 effective draws |
| low_vol_top30 (vol20 ascending) | -35.89% | -4.51% | 12.48% | -0.307 | -53.41% | 297,758 | 35.55 | volatility control; best long-only strategy tested |
| high_vol_top30 (vol20 descending) | -97.17% | -30.91% | 25.17% | -1.341 | -97.46% | 108,316 | 35.22 | volatility control |

- The baseline reversal strategy is **worse than all 5 random_top_n seeds** and **worse than all 3 randomized matched-random seeds** (and worse than deterministic nearest match by ~4.4pp cumulative), so H3 (not matched by random/matched-random) is **not supported**.
- Random/matched portfolios also lose heavily because their weekly-rebalance turnover is 77–97×/yr and costs are 376k–732k CNY; their gross economics (theoretical EW +56.93%) are eroded by the same A-share cost friction, and the reversal strategy is additionally hurt by negative gross selection in the extreme Top30 tail.
- Volatility controls are informative: `volatility_20` Rank IC is -0.0847 (HAC t -6.65), and low-vol Top30 (-35.89%) is far less negative than high-vol Top30 (-97.17%) and baseline reversal (-87.14%). Reversal Top30 behaves closer to a high-volatility/high-turnover portfolio than a low-volatility one; its correlation with volatility_20 is -0.313.
- Turnover/liquidity control: `liq20m` -77.90% (ann -14.49%) and `liq50m` -72.86% (ann -12.65%) remain negative; moving to more liquid names improves return vs baseline slightly but does not create a positive edge.
- `rev20_cap_ind` (-71.08%) and `rev20_cap_ind_liq` (-73.85%) are less negative than raw baseline (-87.14%) but remain deeply negative.

## 15. Robustness

### 15.1 Sub-periods (frozen baseline, platform report `accept_b_reversal_subperiods`)

| Period | Cum | Ann | Sharpe | MaxDD | Vol | Costs (CNY) | Turnover (x/y) | EW cum | Random seed0 cum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2016–2019 | -35.94% | -10.87% | -0.228 | -51.55% | 30.21% | 266,606 | 61.56 | -29.20% | -63.34% |
| 2020–2022 | -62.77% | -28.97% | -1.161 | -67.53% | 26.43% | 135,473 | 58.78 | +38.90% | -17.89% |
| 2023–2025 | -46.58% | -19.53% | -0.525 | -63.71% | 31.74% | 140,714 | 66.54 | +58.51% | +20.95% |

All three sub-periods are negative; the strategy underperforms theoretical EW in all three, beats random_top_n only in 2016–2019, and loses to random in 2020–2022 and 2023–2025.

### 15.2 Holding count, lookback, neutralization, liquidity

- Holding count: Top10 -99.37% / Top30 -87.14% / Top50 -71.25% / Top100 -44.43% cumulative. Narrowing to the most extreme names worsens losses monotonically and even Top100 remains negative.
- Lookback: 5d -99.22%, 10d -98.10%, 20d -87.14%, 60d -72.09%. Short lookbacks lose more; 20d is not uniquely profitable in long-only implementation.
- PIT neutralization: cap+industry -71.08%; cap+industry+liquidity -73.85% (both improve over raw -87.14%, both negative); residual factor Rank IC remains significant (0.0509, t 6.43 at h20; 0.0453, t 7.78 at h5).
- Liquidity floor: 20M -77.90% (ann -14.49%); 50M -72.86% (ann -12.65%); all negative. Capacity baseline model-conditional: average daily traded notional 116,618 CNY (max 1,709,025 CNY) at 1M capital, annualized one-way turnover 59.38×/yr (capacity field `annualized_one_way_turnover_ratio` 572.6 over full period), total costs 406,961 CNY; not real capacity (no calibrated impact/auction volume).

### 15.3 Walk-forward historical time-sample OOS (fixed rule; 3-year lead-in, yearly non-overlapping test windows)

Spec V2 `walk_forward` expansion ran 7 test windows (no parameter re-fitting; train windows not used to tune anything). **EXPLORATORY historical time-sample OOS**, not true holdout/prospective.

| Window | Period | Cum | Ann | Sharpe | MaxDD | Costs (CNY) | EW cum | Random seed0 cum |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| wf_0 | 2019 | +5.77% | +5.96% | 0.348 | -35.76% | 93,097 | +28.69% | +3.20% |
| wf_1 | 2020 | -38.40% | -39.49% | -1.586 | -42.83% | 59,653 | +18.17% | -1.04% |
| wf_2 | 2021 | -4.66% | -4.82% | -0.060 | -21.34% | 76,300 | +27.97% | +3.03% |
| wf_3 | 2022 | -26.56% | -27.49% | -1.003 | -34.05% | 66,966 | -8.64% | -19.09% |
| wf_4 | 2023 | -26.99% | -27.93% | -1.540 | -37.43% | 61,146 | +8.30% | -9.09% |
| wf_5 | 2024 | -27.52% | -28.48% | -0.548 | -51.34% | 55,967 | +5.09% | +5.28% |
| wf_6 | 2025 | +6.97% | +7.24% | 0.392 | -27.80% | 75,145 | +39.26% | +25.32% |

2/7 windows positive; underperforms theoretical EW in all 7 windows; loses to random_top_n seed 0 in 6/7 windows (beats it only in 2019). The strategy's positive 2019/2025 pockets do not reverse the negative full-period result.

### 15.4 Factor-level robustness

- Horizon decay: Rank IC negative at 1d (-0.0064, t -0.97), positive from 2d (0.0263, t 4.18) through 60d (0.0522, t 5.45), peaking at 20d (0.0656, t 6.75). This is consistent with short-horizon reversal emerging after the 1-day continuation zone, but the tradable long-only Top30 still loses.
- Signal direction and raw-vs-neutralized: residual IC survives cap+industry+liquidity (0.0509, t 6.43 h20; 0.0453, t 7.78 h5).
- Correlation structure: reversal_20 is exactly -1 with momentum_20, 0.693 with reversal_10, 0.485 with reversal_5, 0.561 with reversal_60, -0.313 with volatility_20, -0.143 with amount_mean_20, -0.073 with log_market_cap.

## 16. Biases, quality gate and data limitations

- **Quality gate: FAIL** (`overall_status=FAIL`; `formal_alpha_allowed=false`; `exploratory_allowed=false`). Critical failure: `survivorship`; non-critical failure: `delisting`; warnings: selection, data_snooping, overfitting, train_test_leakage, pit_availability, liquidity, capacity, missing_data, holdout_used_check, tradability. `look_ahead` PASS (truncation test). `delisting`: raw data alignment FAIL (data=FAIL, policy=PASS for settle_last_close/0% haircut); delisted symbols missing float shares are reported in the survivorship evidence. This is a real data/quality-gate limitation and is **not hidden**; the engine's pre-registered metric acceptance (`ACCEPTED` on RankIC HAC t >= 2) is not equivalent to a tradable or formal Alpha result.
- `lab quality audit --id accept_b_reversal`: PASS 13 / FAIL 2 / INCONCLUSIVE 1 / WARN 10. `lab quality bias-check`: PASS 7 / FAIL 2 / INCONCLUSIVE 1 / WARN 6. `lab quality validate`: valid (0 errors/warnings). Reproducibility check externally: report regeneration is byte-identical (sha256 match before/after); `lab experiment reproduce accept_b_reversal__baseline` IDENTICAL; `research reproduce --id accept_b_reversal --mode cache_verification` IDENTICAL; `research reproduce --id accept_b_reversal --mode full` => **NUMERICALLY_EQUIVALENT** (full uncached recompute, 98 nodes computed, no numeric diffs, 596.5 s). The audit's own `reproducibility` finding remains INCONCLUSIVE within the embedded quality gate because independent recompute evidence is not automatically attached to the gate by default; disclose both.
- PIT/status limitations affecting interpretation: ST known only for SZSE (SH/BJ unknown kept in research mode); historical suspensions incomplete; limit_status available only ~14 recent days → 2016–2025 uses **theoretical** ±board limit model, not recorded limit events; delisting announcement dates unavailable; delisted float shares estimated overlay; PIT industry starts 2015-01-30 with limited early coverage; BSE not supported by Spec V2 markets (SH/SZ only); CSI500 is a price index excluding dividends; capacity numbers are model-conditional; 2016–2025 is viewed historical data (EXPLORATORY), not a holdout or prospective sample; true prospective shadow records = 0.
- Look-ahead/accounting: signal at close t → next-open execution, board lots/T+1, long-only/cash≥0, dividends credited on ex-date, delisted settled at last close; no double-counting of adjusted returns; raw prices for fills. Attribution `rev_20` is approximate and collinear with momentum_20 (identical opposite factor), so style attribution contributions (amount -1.903, momentum +1.246, reversal +1.246, cap +0.174, float cap -0.269, industry -0.162, specific +0.044) should not be interpreted as causal alpha.

## 17. Failed experiments, negative results and capability gaps

1. **Unsupported arbitrary N-trading-day frequency:** capability probes `--rebalance every_5` and `--rebalance every_n_trading_days` returned `E_INVALID_SPEC: spec.portfolio.rebalance: must be one of ['daily','weekly','biweekly','monthly','quarterly','semiannual','annual']`. Recorded as failed experiment `attempt_every_5_frequency_ec5c7c13fe` in `artifacts/research/accept_b_reversal/experiments/`. Nearest supported frequencies daily/weekly/biweekly/monthly/quarterly were executed.
2. **Walk-forward config probe failure (recovered):** initial probe with unused features/transformations returned `E_INVALID_SPEC: unused feature definition(s)...`; corrected before execution (recovery logged in configs; final validated spec succeeded). Also adjusted `validation_months` from 6 to 0 to obtain the pre-registered non-overlapping 1-year test windows.
3. **All 24 pre-registered main strategy variants have negative cumulative return**, including the zero-cost variant (-72.05%). H2 (positive net edge) and H3 (beats random/matched controls) are rejected; H4 consistency is rejected in the sense that sign is consistently **negative** net of costs (statistical IC sign is consistently positive).
4. **Matched-random control limitation:** deterministic nearest match has 0 effective independent draws (forced/duplicate nearest picks) and 237 unmatched targets; randomized matched sampling has ~14.8k effective independent draws but 229–232 unmatched and mean match error ~0.157; industry mismatch 33 in all. Matching is approximate, not exact.
5. **Itemized cost breakdown unavailable in report artifacts:** `trading_cost` fields for commission/slippage/stamp_duty/transfer_fee are `null` while aggregate `total_costs` and `turnover_annualized` are present; cost attribution therefore relies on aggregate costs and cost-multiplier experiments. Disclosed capability gap, no fabricated breakdown.
6. **Theoretical long-short is not executable:** quantile spreads are frictionless equal-weight theoretical portfolios without costs/lots/shorting; extreme long-only Top30 results diverge strongly from broad top-decile theory (negative gross).
7. **Factor daily-frequency HAC overlap caveat:** daily 20d-forward IC HAC t 10.79 uses HAC lag 4 while labels overlap 20 trading days; not used as primary evidence.
8. **Attribution collinearity:** style controls include both momentum_20 and reversal_20 (exact -1 correlation); contributions split arbitrarily/ridge-stabilized and are not independent causal effects.

## 18. Significance and multiple-testing caveats

- Primary factor evidence: Rank IC 20d weekly mean 0.06556, HAC t 6.747 (lag 4), ICIR 0.458, positive 66.1% of 507 dates; block bootstrap (block=8, 500 resamples) RankIC SE 0.00977, t 6.713, two-sided p 0.0; Pearson IC 0.04903, HAC t 5.672.
- Residual after cap/industry/liquidity: Rank IC 0.05087, HAC t 6.431, ICIR 0.426, positive 66.9% of 507 dates; 5d residual 0.04526, t 7.784.
- Platform BH-FDR (`multiple_testing`, alpha 0.05): 12 labels (7 finite rank_ic tests + 5 active-vs-EW with null p-values); **7/7 finite tests significant** after BH-FDR (q-values: 3.4e-14, 4.3e-12, 2.6e-11, 3.8e-11, 3.8e-11, 2.1e-11, 1.7e-07); the 5 active-vs-EW tests have no finite p-values and were not counted. This multiplicity correction covers factor IC tests, **not** the ~24 strategy variants + subperiod/walk-forward variants explored here; all are exploratory, so the positive IC should not be over-interpreted as a discovered independent alpha after the broad search.
- Tradable tests are uniformly negative and not rescued by costs/frequency/neutralization: gross cost_0x -72.05%, base -87.14%, all frequencies negative, all holding counts negative, all subperiods negative, walk-forward 5/7 negative and underperform EW 7/7. No statistical claim of a positive net long-only edge is supported.
- Platform pre-registered metric acceptance is `ACCEPTED` only because the single structured criterion `analytics.rev_20.ic.rank_ic.hac_t >= 2` passed (observed 6.7467); the secondary textual criteria are `recorded`, and the quality gate is FAIL (`formal_alpha_allowed=false`). Report both without conflating them.

## 19. Conclusion and uncertainty

- **H1 (statistical predictive relation): supported in broad cross-section.** `reversal_20` has positive Rank IC at 2–60 day horizons (peak ~0.0656 at 20d, HAC t 6.75), survives PIT cap/industry/liquidity neutralization (0.0509, t 6.43), and produces positive frictionless theoretical quantile spreads (top-minus-bottom ~1.19%/week at h20 quintiles; ~1.62%/week at deciles).
- **H2 (tradable long-only net edge): rejected.** Pre-registered Top30 equal-weight weekly reversal loses -87.14% cumulative (-19.16% annualized, Sharpe -0.623, max drawdown -90.41%) vs theoretical EW +56.93% and CSI500 -1.97%. Even with zero costs it loses -72.05%; costs add ~6.8pp annualized drag (40.70% of initial capital). Slower rebalance (monthly/quarterly) cuts turnover and costs materially (costs 126,957 / 39,489 CNY vs 406,961 weekly) and improves net return (-70.29% / -66.40%), but every frequency remains negative net and gross.
- **H3 (controls): rejected.** The strategy underperforms all 5 random Top30 seeds, all 3 randomized size/liquidity/industry-matched seeds, and deterministic nearest match; only low-volatility Top30 is less negative (-35.89%) among controls, showing the reversal Top30 portfolio is closer to a high-volatility/high-turnover extreme-tail portfolio than to a low-volatility edge.
- **H4 (robustness of a positive edge): not supported.** Direction/significance of the statistical IC is robust, but every economic variant is negative: lookbacks 5/10/20/60, Top10/30/50/100, cost 0–3x, cap/industry/liquidity neutralization, liquidity floors, all three sub-periods, and 5/7 walk-forward years; walk-forward underperforms EW in 7/7 windows. Holding-count monotonicity (Top10 -99.4% → Top100 -44.4%) and the contrast between positive broad deciles and negative extreme Top30 indicate severe extreme-tail/concentration and non-linearity; linear rank-IC tests do not translate into an executable long-only portfolio.
- **Uncertainty and limitations:** EXPLORATORY 2016–2025 viewed data; quality gate FAIL (survivorship/delisting data gaps); ST SH/BJ unknown; suspension/limit history incomplete; delisted float estimated; PIT industry early coverage limited; costs only aggregate; capacity model-conditional; theoretical long-short not executable; many variants tried; no true prospective shadow records. No claim of formal Alpha, investable strategy, or out-of-sample validation is made.
- **Next steps (not executed here):** diagnose/trim extreme-tail names with a pre-registered winsorization/clip or executable-universe rule; test whether a broader portfolio (e.g., Top100/decile) or cost-aware turnover control can preserve the gross factor spread after realistic costs; pre-register a true prospective shadow evaluation for any candidate before claiming forward evidence; never backfill prospective status.

## 20. Reproduction commands and artifacts

All commands run from the fresh worktree with isolated artifacts and read-only data:
```bash
export QUANTLAB_DATA_DIR=<read-only warehouse path>   # data_version dv_3d1780008440
export QUANTLAB_ARTIFACTS_DIR="$PWD/artifacts"            # worktree-isolated artifacts

uv run quantlab doctor --json
uv run quantlab lab workspace init --research-id accept_b_reversal --question '...' --hypothesis '...' --stage EXPLORATORY --json

# Factor analysis (outputs in artifacts/research/accept_b_reversal/metrics/)
uv run quantlab factor evaluate --expression 'negate(pct_change(close, 20))' --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction descending --check-lookahead --output artifacts/research/accept_b_reversal/metrics/factor_eval_rev20_h20_weekly.json --json
uv run quantlab factor evaluate --expression 'negate(pct_change(close, 20))' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction descending --check-lookahead --output artifacts/research/accept_b_reversal/metrics/factor_eval_rev20_h5_weekly.json --json
uv run quantlab factor evaluate --expression 'negate(pct_change(close, 20))' --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency daily --top-n 30 --direction descending --check-lookahead --output artifacts/research/accept_b_reversal/metrics/factor_eval_rev20_h20_daily.json --json
uv run quantlab factor neutralize --expression 'negate(pct_change(close, 20))' --controls cap,industry,liquidity --start 2016-01-01 --end 2025-12-31 --horizon 20 --frequency weekly --min-names 30 --evaluate --check-lookahead --json > artifacts/research/accept_b_reversal/metrics/factor_neutralize_h20_weekly_cap_ind_liq.json
uv run quantlab factor neutralize --expression 'negate(pct_change(close, 20))' --controls cap,industry,liquidity --start 2016-01-01 --end 2025-12-31 --horizon 5 --frequency weekly --min-names 30 --evaluate --check-lookahead --json > artifacts/research/accept_b_reversal/metrics/factor_neutralize_h5_weekly_cap_ind_liq.json
uv run quantlab factor correlate --factors reversal_20,reversal_5,reversal_10,reversal_60,momentum_20,volatility_20,amount_mean_20,turnover_mean_20,log_market_cap,log_float_market_cap --start 2016-01-01 --end 2025-12-31 --frequency weekly --min-names 30 --json > artifacts/research/accept_b_reversal/metrics/factor_correlate_reversal.json
# Exploratory tail diagnostic (post-hoc, 20 quantiles)
uv run quantlab factor evaluate --expression 'negate(pct_change(close, 20))' --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons none --quantiles 20 --frequency weekly --top-n 30 --direction descending --output artifacts/research/accept_b_reversal/metrics/factor_eval_rev20_q20_exploratory.json --json

# Backtests (frozen configs in artifacts/research/accept_b_reversal/configs/)
uv run quantlab research validate --config artifacts/research/accept_b_reversal/configs/accept_b_reversal_main.yaml --json
uv run quantlab lab backtest run --config artifacts/research/accept_b_reversal/configs/accept_b_reversal_main.yaml --research-id accept_b_reversal --json
uv run quantlab lab backtest run --config artifacts/research/accept_b_reversal/configs/accept_b_reversal_subperiods.yaml --research-id accept_b_reversal_subperiods --json
uv run quantlab lab backtest run --config artifacts/research/accept_b_reversal/configs/accept_b_reversal_walkforward.yaml --research-id accept_b_reversal_walkforward --json
uv run quantlab lab backtest results --id accept_b_reversal --json
uv run quantlab lab report inspect --id accept_b_reversal --json
uv run quantlab lab report export --id accept_b_reversal --format all --json
uv run quantlab lab report generate --id accept_b_reversal --json
uv run quantlab lab quality validate --id accept_b_reversal --json
uv run quantlab lab quality audit --id accept_b_reversal --json
uv run quantlab lab quality bias-check --id accept_b_reversal --json
uv run quantlab lab experiment fail --research-id accept_b_reversal --name attempt_every_5_frequency --error "E_INVALID_SPEC: ..." --json
uv run quantlab lab experiment reproduce accept_b_reversal__baseline --mode cache_verification --json
uv run quantlab research reproduce --id accept_b_reversal --mode cache_verification --json
# full reproduction (recomputes study and compares metrics)
uv run quantlab research reproduce --id accept_b_reversal --mode full --json
```

Key artifacts (relative to worktree):
- Protocol/workspace: `artifacts/research/accept_b_reversal/{protocol.md,hypothesis.md,manifest.json,configs/spec_v2.yaml}`
- Factor metrics: `artifacts/research/accept_b_reversal/metrics/factor_*.json`
- Main study experiments: `artifacts/research/accept_b_reversal/experiments/accept_b_reversal__*.json` (24 succeeded) + `attempt_every_5_frequency_ec5c7c13fe.json` (failed attempt retained)
- Main report: `artifacts/research/accept_b_reversal/reports/report.{md,html,summary.json}`; full report `artifacts/research/phase4_1/accept_b_reversal/report/report.{json,md,html}` (26 sections, NAV/quantile/cost/benchmark/audit sections)
- Sub-period report: `artifacts/research/phase4_1/accept_b_reversal_subperiods/report/report.json`; workspace `artifacts/research/accept_b_reversal_subperiods/`
- Walk-forward report: `artifacts/research/phase4_1/accept_b_reversal_walkforward/report/report.json`; workspace `artifacts/research/accept_b_reversal_walkforward/`
- Reproductions: `artifacts/research/phase4_1/reproductions/accept_b_reversal/` (cache/full)
- Report hashes verified byte-identical after regeneration: report.json `1a17887f09d281097312cdd45c7966153a7ef458b07c28395a75bf690137d7d5`, report.md `372394b5b9f87b3905a92695eabac6242aa5d9f663290a25fabe35b107c67bf4`, report.html `1657d7fc06de8e7f8154fa064a84cebdce9a0fd6788e45131ea8f6b2fb814abb`.
