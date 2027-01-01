# Acceptance A — A-share Low Volatility Research (Independent Agent Session)

**Research ID:** `acceptance_a_low_vol` (main study; companion studies:
`acceptance_a_low_vol_subperiods`, `acceptance_a_low_vol_controls`,
`acceptance_a_low_vol_walkforward`)
**Data version:** `dv_3d1780008440`
**Sample period:** 2016-01-01 .. 2025-12-31 (preferred period fully covered; warehouse
`stock_bars` 2015-01-05 .. 2026-12-31 used only for warm-up and forward-return labels)
**Research stage:** `EXPLORATORY` — 2016–2025 history was already viewed in earlier
platform phases; this is **not** an independent holdout / OOS / forward test.
**Platform code version:** `0.1.0+c93f117a394e`
**Protocol frozen:** 2027-01-01T12:50Z before any factor evaluation or backtest
(`artifacts/research/acceptance_a_low_vol/configs/protocol_frozen.md`)
**Report generated:** 2027-01-01 (UTC)
**Worktree-only artifacts:** all research writes are under `artifacts/research/` in this
worktree; production data dir was read-only; no platform source/skills/tests modified;
no Git commits/pushes.

---

## 1. Research question

Does the A-share low-volatility anomaly exist in 2016–2025, and does it survive
transaction costs, size exposure, and liquidity exposure?

## 2. Hypotheses (frozen before execution)

- **H1 (existence):** trailing 20-trading-day daily-return volatility (adjusted
  total-return basis) is negatively related to next 5-trading-day cross-sectional
  returns. Pre-registered primary test: full-sample weekly Rank IC of `vol_20` with
  HAC Newey–West t ≤ −2 (lower volatility → higher forward return).
- **H2 (exposure explanation):** the raw relation is substantially explained by PIT size
  and/or liquidity exposure. Tested with residual Rank IC after (a) total cap,
  (b) PIT industry, (c) liquidity, (d) joint cap + industry + liquidity neutralization;
  H2 supported if joint residual |HAC t| < 2.
- **H3 (tradability):** a weekly low-volatility Top30 equal-weight next-open portfolio
  with A-share costs does not reliably beat CSI500 and all-market equal-weight controls
  on net risk-adjusted return. Negative/null results are accepted as valid.

Primary factor `vol_20`, direction ascending, horizon 5 trading days, weekly signal
dates, 5 quantiles (10 quantiles in study analytics), Top30, full costs, full period.
Secondary/robustness: `vol_60`, `vol_120`; cap / float-cap / industry / liquidity / joint
neutralization; Top20/Top50; biweekly/monthly rebalance; cost 0×/1×/2×/3×; sub-periods;
walk-forward schedule; random / size-matched / liquidity-matched / high-volatility /
EW / CSI500 controls.

## 3. Factor mathematics and adjustment basis

Safe declarative factor expressions (no look-ahead, trailing windows only, dense
trading-day rows, missing/suspended days are NaN and never forward-filled):

| Factor | Expression | Definition |
|---|---|---|
| `vol_20` (primary) | `rolling_std(daily_return, 20)` | sample std (ddof = 1) of trailing 20 daily returns |
| `vol_60` | `rolling_std(daily_return, 60)` | sample std (ddof = 1) of trailing 60 daily returns |
| `vol_120` | `rolling_std(daily_return, 120)` | sample std (ddof = 1) of trailing 120 daily returns |

- **Return basis:** `daily_return` = simple daily return of the **adjusted total-return
  close** (corporate actions + cash dividends; `stock_bars` + `adj_factors` +
  `stock_dividends`). Raw/unadjusted OHLC are used for execution and valuation; adjusted
  closes are used only for the signal, so dividends are not double-counted.
- **Neutralization:** per-date cross-sectional rank-OLS residualization
  (`neutralize(x, controls, rank=true, min_names=50, scale=100)`):
  - `cap`: `log_market_cap` — ln(raw close × PIT total share capital);
  - `float_cap`: `log_float_market_cap` — PIT float shares (Tencent turnover-implied
    estimated overlay for 2016+ delisted SH/SZ names, never official);
  - `industry`: PIT CSRC level-1 industry dummies (`industry_csrc`, quarterly snapshots
    from 2015-01-30; unknown category kept as its own level);
  - `liquidity`: registered factor `amount_mean_20` (20-observation mean daily turnover
    amount, CNY, raw);
  - `joint`: `log_market_cap` + `industry` + `amount_mean_20`.
  Neutralization is fitted per date on the universe-eligible cross-section only; no
  full-sample fitting; missing controls drop the name for that date (never backfilled).
- **Expression hashes** (platform AST): `vol_20` `766dd0f415bdf4aa`, `vol_60`
  `abc0aca60690b21e`, `vol_120` `80f618f845e35ee7`; joint `vol_20`
  `0924abfdabc9a0cb`.
- **Look-ahead check:** truncation invariance passed for `vol_20`, `vol_60`, `vol_120`
  (recompute on panel truncated at midpoint `2020-12-29`; `vol_20` max abs diff
  1.46e-13, rows compared 1,485, NaN pattern mismatches 0, tolerance 1e-5).

## 4. Data source and coverage

- Read-only warehouse at data version `dv_3d1780008440` (`stock_bars`, `adj_factors`,
  `stock_dividends`, `share_capital`, `float_shares_daily`, `industry_csrc`,
  `stock_list`, `delistings`, `index_bars`, `trade_calendar`).
- `stock_bars`: 12,070,747 rows, 5,842 symbols, 2015-01-05 .. 2026-12-31, completeness
  97.69% within listed windows (284,238 missing listed-window days unclassified —
  historical suspension history unavailable); raw/unadjusted prices; missing bars are
  NaN/non-tradable, never forward-filled.
- Study panel: 2,725 daily rows, 5,565 symbols, warm-up from 2014-11-27 request (bars
  available from 2015-01-05), evaluation window 2,430 trading days (2016-01-04 ..
  2025-12-31). Universe-eligible stock-days 9,107,799.
- `vol_20` factor coverage: 8,968,064 valid factor stock-days / 9,107,799 eligible =
  **98.47%** coverage, missing ratio **1.53%**, 2,430 dates with ≥ min names, mean valid
  names per date 3,286.2 (3,685.5 at weekly signal dates). `vol_60` coverage 95.55%
  (missing 4.45%), `vol_120` 91.53% (missing 8.47%).
- `index_bars`: 6 indices, 2015-01-05 .. 2026-12-31, completeness 100%; CSI indices are
  **price indices** (exclude dividends); CSI500 = 000905.
- Recorded warehouse gaps relevant here (217 gaps / 298 issues in `data quality`):
  ST history legacy SZSE-only (SH/BJ unknown); historical suspension history incomplete
  (14 snapshots 2026-12-04..28); limit prices only recent 14 days (2026-12-04..23);
  delisted 341 names (258 with bars, 83 without; 75.66% coverage); free-float shares
  estimated overlay for delisted names; PIT industry CSRC starts 2015-01-30 (~49
  quarterly snapshots; early coverage limited); opening-auction volume, delisting
  announcement dates and calibrated market impact unavailable.

## 5. Cleaning and PIT universe

- Markets SH + SZ (BSE excluded; BSE delisting/ST history gaps and short history).
- PIT filters applied on each signal date: listing age ≥ 250 trading days (0 excluded
  at signal for `vol_20` because it itself requires 20 valid daily returns after
  listing); exclude ST with `st_mode=research` (SZSE known ST excluded — 168,976
  stock-days; SH/BJ ST status **UNKNOWN is kept** and disclosed); exclude suspended /
  zero-volume / non-positive price at signal (23 stock-days); missing bars NaN; names
  not yet listed / delisted / without a valid bar excluded from the panel window
  (4,246,152 raw stock-days), listing-age filter 651,092 stock-days excluded.
- Delisted names are included point-in-time while listed and settled by the engine
  (`settle_last_close`, haircut 0.0), not left trapped at last price. No current
  ST/suspension/limit/industry snapshot is backfilled into history.
- Historical limit prices are unavailable → the engine uses the platform theoretical
  limit model (disclosed; cannot model real limit-up/down fill constraints
  historically). Historical suspension completeness is UNKNOWN; missing bars block
  trading and carry the last close.

## 6. Method

1. **Frozen protocol** written before any run: question, hypotheses, universe, factor
   definitions, primary metric, strategy baseline, controls, robustness, evaluation and
   deliverables (`configs/protocol_frozen.md`).
2. **Data/PIT discovery:** `doctor`, `capabilities`, `tools list`, `data catalog`,
   `data describe`, `data quality`.
3. **Factor analysis** (`factor evaluate`, weekly signal dates, horizon 5, decay
   horizons 1/2/5/10/20/40/60, 5 quantiles, top-30 turnover, look-ahead check): raw
   `vol_20/60/120`, neutralized `vol_20` (cap, float_cap, industry, liquidity, joint,
   joint float-cap), neutralized `vol_60` (joint); `factor correlate` for
   vol20/60/120 vs `log_market_cap`, `amount_mean_20`, `turnover_mean_20`.
4. **Main strategy study** (`acceptance_a_low_vol`, 17 experiments): baseline weekly
   Top30 ascending `vol_20` equal-weight next-open with costs and 11 benchmarks; paired
   variations for neutralization, 60/120d windows, high-volatility (descending), Top20/
   Top50, biweekly/monthly, cost 0×/2×/3×. Study-level analytics include 10-group
   quantiles, BH-FDR multiple testing, attribution, capacity, 20-check quality gate.
5. **Sub-period robustness** (`acceptance_a_low_vol_subperiods`, 15 experiments):
   historical time-sample splits 2016–2018, 2019–2021, 2022–2025, 2016–2020,
   2021–2025 × (raw, joint-neutral, high-vol) — labelled historical time-sample, not OOS.
6. **Matched-random controls** (`acceptance_a_low_vol_controls`): dedicated run with
   unique benchmark seeds for randomized matched sampling on size (`market_cap`, seed
   11), liquidity (`amount_mean_20`, seed 12), and joint (seed 13).
7. **Walk-forward schedule** (`acceptance_a_low_vol_walkforward`, 28 experiments):
   purged/embargoed rolling schedule (train 3y, validation 6m, test 6m, step 6m,
   embargo 5d) yielding 14 overlapping test windows `wf_0..wf_13` (2019-01-01 ..
   2025-12-31, step 6 months) × (raw, joint-neutral) — historical time-sample only.
8. **Quality and reproducibility:** `lab quality validate|audit|bias-check`,
   `research reproduce --mode cache_verification` and `--mode full`, report
   `inspect/export/generate`; failed attempt recorded via `lab experiment fail`.

## 7. Backtest assumptions and constraints

- Weekly rebalance (signal at close t, execution next trading-day open t+1; last-day
  signal not filled), Top30 ascending equal weight, `max_weight=0.10`,
  `cash_buffer=0.01`, `initial_capital=1,000,000 CNY`.
- Long-only, no leverage, cash ≥ 0, 100-share board lots (STAR 200+1 etc. by engine),
  T+1, `fill_model=open_full`, `max_participation=0.1`, `lag_days=1`,
  `limit_price_model=theoretical`, `delisted_policy=settle_last_close`, haircut 0.0.
- Costs: commission 0.0003 (min 5 CNY), historical sell stamp duty, historical
  transfer fee, adverse slippage 5 bps, `cost_multiplier=1.0`; stress 0× / 2× / 3×.
- Benchmarks (main): theoretical equal-weight gross fractional (independent raw-Parquet
  cross-validation PASS: cumulative diff 0.0108, daily-return corr 0.999997), CSI500 and
  CSI300 price indices, random Top30 (seeds 0/1/2), deterministic nearest match and
  randomized matched sampling (see controls). `tradable_equal_weight` was computed but
  the platform's own benchmark audit flags it **FAIL** (annualized vol 0.57% vs market
  24.6% — idle-cash/lot-constraint artefact at 1M initial capital) and it is **not**
  interpreted as all-market EW; theoretical EW is used as the market EW benchmark.
- Annualization convention: platform analytics (252-day annualization; Sharpe/Sortino
  with risk-free 0.0 unless stated; Calmar = annualized return / |max drawdown|;
  excess vs EW table = weekly active return annualized, tracking error, IR, hit rate).

## 8. Core strategy metrics (main study, full 2016–2025, net of 1× costs unless noted)

| Experiment | Ann. ret | Ann. vol | Sharpe | Sortino | Max DD | Calmar | Cum. ret | Costs (CNY) | Ann. turnover | Trades |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **baseline** (vol_20 Top30 weekly) | −4.51% | 12.48% | −0.307 | −0.403 | −53.41% | −0.084 | −35.89% | 297,758 | 35.55× | 14,135 |
| vol20_cap | −2.07% | 17.60% | −0.030 | −0.038 | −57.71% | −0.036 | −18.24% | 394,427 | 43.82× | 16,147 |
| vol20_industry | −5.24% | 15.58% | −0.267 | −0.347 | −60.74% | −0.086 | −40.51% | 316,530 | 40.07× | 15,394 |
| vol20_liquidity | +0.25% | 14.36% | 0.089 | 0.125 | −41.41% | 0.006 | +2.42% | 279,974 | 24.47× | 12,063 |
| vol20_joint | −12.82% | 17.81% | −0.680 | −0.866 | −80.36% | −0.159 | −73.36% | 239,482 | 39.74× | 14,487 |
| vol60_raw | +3.10% | 12.45% | 0.307 | 0.425 | −33.08% | 0.094 | +34.20% | 205,812 | 15.15× | 10,397 |
| vol60_joint | −4.30% | 17.73% | −0.159 | −0.207 | −58.28% | −0.074 | −34.55% | 204,930 | 23.67× | 11,450 |
| vol120_raw | +4.32% | 12.33% | 0.405 | 0.561 | −24.05% | 0.180 | +50.40% | 142,847 | 8.43× | 9,591 |
| vol120_joint | −5.53% | 18.90% | −0.206 | −0.267 | −64.42% | −0.086 | −42.24% | 190,986 | 21.84× | 11,523 |
| high_vol20 (descending) | −30.91% | 25.17% | −1.341 | −1.697 | −97.46% | −0.317 | −97.17% | 108,316 | 35.22× | 9,108 |
| top20 | −4.54% | 12.15% | −0.322 | −0.425 | −56.41% | −0.081 | −36.14% | 306,296 | 36.37× | 10,092 |
| top50 | −2.59% | 12.82% | −0.140 | −0.184 | −44.64% | −0.058 | −22.33% | 331,727 | 34.18× | 21,366 |
| reb_biweekly | −2.50% | 12.97% | −0.130 | −0.173 | −49.52% | −0.051 | −21.69% | 207,986 | 24.70× | 9,006 |
| reb_monthly | −0.30% | 13.22% | 0.044 | 0.058 | −43.78% | −0.007 | −2.86% | 152,544 | 16.05× | 5,468 |
| cost_gross (0×) | +0.20% | 12.54% | 0.079 | 0.106 | −46.31% | 0.004 | +1.95% | 0 | 36.25× | 14,614 |
| cost_2x | −9.31% | 12.44% | −0.722 | −0.931 | −68.56% | −0.136 | −61.01% | 501,536 | 34.87× | 13,545 |
| cost_3x | −14.96% | 12.42% | −1.242 | −1.562 | −81.10% | −0.184 | −79.04% | 645,702 | 34.07× | 13,085 |

- Baseline vs **theoretical EW** (+4.78% ann, +56.93% cum, vol 24.64%, Sharpe 0.314,
  MDD −48.35%): annualized active return **−11.79%**, tracking error 17.95%, information
  ratio **−0.657**, hit rate 44.3%.
- Baseline vs **CSI500** (price index; −0.21% ann, −1.97% cum, vol 22.51%, Sharpe 0.104,
  MDD −43.13%): arithmetic annualized return difference **−4.30 pp**, cumulative
  difference **−33.92 pp**. vs **CSI300** (+2.28% ann, +24.27% cum, Sharpe 0.214): −6.79 pp
  annualized.
- Baseline volatility (12.48%) is roughly half the market EW volatility (24.64%), but
  its Sharpe is negative and worse than both EW and CSI500; drawdown (53.41%) is deeper
  than EW (48.35%).
- Best simple variants in the full study: `vol120_raw` (+4.32% ann, Sharpe 0.405,
  MDD −24.05%, turnover 8.43×) and `vol60_raw` (+3.10% ann, Sharpe 0.307, MDD −33.08%);
  both have lower turnover/costs than `vol_20` and roughly match EW Sharpe, but their
  cumulative returns (+50.40%, +34.20%) remain below theoretical EW +56.93%.
- Strategy-level neutralization made the long-only Top30 portfolio **worse** (joint:
  −12.82% ann, MDD −80.36%, vol 17.81%) despite strong residual factor IC (see §9):
  residualized signal selects high-residual-volatility, higher-turnover names.

## 9. Factor analysis — coverage, IC, Rank IC, ICIR, decay, correlation

Primary `vol_20` (weekly signal dates, 5-day forward returns, 510 dates):

- **Rank IC** mean **−0.0595**, HAC(4) t **−7.60** (p ≈ 3.0e−14), ICIR(weekly) **−0.342**,
  std Rank IC 0.1739, positive-rate 37.1%; Pearson IC mean −0.0174 (HAC t −2.58).
- **Yearly Rank IC** (all negative): 2016 −0.0547, 2017 −0.0610, 2018 −0.0359,
  2019 −0.0579, 2020 −0.0532, 2021 −0.0803, 2022 −0.0610, 2023 −0.0746, 2024 −0.0682,
  2025 −0.0432. (2015-12-31 warm-up first signal date −0.3277, n=1.)
- **IC decay** (mean Rank IC / HAC t / ICIR): 1d **+0.0141 / +1.66 / +0.078**;
  2d −0.0064 / −0.80; 5d **−0.0595 / −7.60 / −0.342**; 10d −0.0724 / −7.11 / −0.426;
  20d −0.0848 / −6.65 / −0.485; 40d −0.1059 / −8.13 / −0.678;
  60d −0.1168 / −9.61 / −0.835. The sign flips at 1 day (short-term reversal: high
  volatility → slightly higher next-day return) and becomes negative from 2 days onward,
  strengthening with horizon.
- **Top-30 weekly one-way turnover** (`vol_20`): mean **35.84%** per rebalance (median
  36.67%, 511 rebalances); `vol_60` 14.16%; `vol_120` 7.46%.

Neutralization (factor-evaluate path; 510 dates):

| Variant | Mean Rank IC | HAC t | ICIR | Coverage | Missing |
|---|---:|---:|---:|---:|---:|
| raw `vol_20` | −0.0595 | −7.60 | −0.342 | 98.47% | 1.53% |
| cap (log total cap) | −0.0623 | −8.54 | −0.389 | 98.47% | 1.53% |
| float cap | −0.0622 | −8.49 | −0.391 | 94.89% | 5.11% |
| industry (PIT CSRC) | −0.0594 | −7.71 | −0.347 | 98.42% | 1.58% |
| liquidity (`amount_mean_20`) | −0.0409 | −5.62 | −0.249 | 98.47% | 1.53% |
| joint cap + industry + liquidity | −0.0402 | −8.19 | −0.363 | 98.42% | 1.58% |
| joint float cap + industry + liquidity | −0.0366 | −7.80 | −0.344 | 94.86% | 5.14% |
| `vol_60` raw | −0.0538 | −6.21 | −0.276 | 95.55% | 4.45% |
| `vol_60` joint | −0.0343 | −5.75 | −0.252 | 95.51% | 4.49% |
| `vol_120` raw | −0.0475 | −5.22 | −0.232 | 91.53% | 8.47% |

- Size (`cap`/`float_cap`) and industry neutralization **do not** attenuate the relation
  (Rank IC −0.062/−0.062/−0.059 vs −0.060 raw). **Liquidity** neutralization attenuates
  the mean Rank IC by ~31% (−0.0409), and joint neutralization gives −0.0402; however
  the HAC t remains **−8.19** because residual dispersion falls (std Rank IC 0.111 vs
  0.174 raw). H2 (explained away by size/liquidity/industry) is therefore **not
  supported statistically**; liquidity explains part of the magnitude but a robust
  residual cross-sectional relation remains.
- Study-analytics path (report `factor_analysis.rank_ic_table`, 10-group quantiles,
  spec transformations with `min_names=50`) gives slightly different neutralized values
  (e.g. `vol_20_cap` −0.0628 t −8.59; `vol_20_industry` −0.0568 t −8.46;
  `vol_20_liquidity` −0.0410 t −5.65; `vol_20_joint` −0.0384 t −9.09;
  `vol_60_joint` −0.0326 t −6.28; `vol_120_joint` −0.0273 t −4.69), with the same
  qualitative conclusion. Differences arise from platform analysis paths
  (universe-eligible cross-section vs full panel; min_names); both are reported.
- **Factor correlations** (mean weekly cross-sectional rank correlation, 511 dates):
  `vol_20`–`vol_60` 0.803, `vol_20`–`vol_120` 0.699, `vol_60`–`vol_120` 0.881;
  `vol_20`–`log_market_cap` **−0.082** (rank), `vol_20`–`amount_mean_20` **+0.442**,
  `vol_20`–`turnover_mean_20` **+0.697**; `log_market_cap`–`amount_mean_20` +0.634,
  `amount_mean_20`–`turnover_mean_20` +0.418. High-volatility names are somewhat more
  liquid/higher-turnover but volatility is near-orthogonal to size in ranks.

## 10. Quantile portfolios and theoretical long-short

- **5-group factor evaluate** (`vol_20`, frictionless weekly theoretical portfolios,
  annualized group returns): Q1 (lowest vol) **+8.71%**, Q2 +12.62%, Q3 +11.43%,
  Q4 +8.05%, Q5 (highest vol) **−3.56%**; Q1−Q5 mean weekly +0.178%, HAC t 1.56
  (p≈0.118). `vol_60`: +10.14% / +11.62% / +10.13% / +6.47% / −1.28%, Q1−Q5 t 1.21.
  `vol_120`: +10.34% / +10.92% / +9.40% / +6.43% / +0.44%, Q1−Q5 t 0.90.
- **10-group study analytics** (`vol_20` theoretical frictionless, weekly): Q1 +7.22%,
  Q2 +10.13%, Q3 +12.95%, Q4 +12.25%, Q5 +11.72%, Q6 +11.10%, Q7 +9.83%, Q8 +6.27%,
  Q9 +2.44%, Q10 (highest vol) **−9.36%**; Q1−Q10 mean weekly +0.253%, HAC t **1.82**
  (p≈0.069); monotonicity positive-rate 0.492 (not monotonic — the relation is driven
  mainly by the poor high-volatility tail, not by an exceptionally strong lowest-vol
  bucket).
- **Theoretical long-short** Q1−Q10 is positive on average but statistically weak at
  conventional 5% (t 1.82) and is **theoretical, frictionless and not executable** in a
  long-only A-share market (no shorting, no costs, no lots).
- Key nuance: the linear/rank IC is strongly negative because high-volatility stocks
  underperform, but extreme low-volatility stocks are **not** the best-performing
  decile (Q2/Q3 are); the long-only extreme Top30 (≈Q1) therefore captures little of the
  cross-sectional predictability while paying the highest turnover.

## 11. NAV chart description and artifact references

- Sanitized chart: `docs/research/phase8_4_1/charts/acceptance_A_nav.svg` (normalized
  to first plotted date 2016-01-04 = 1.0; baseline strategy, gross 0× strategy,
  `vol_120` raw strategy, theoretical EW gross and CSI500 price index; no tickers or raw
  holdings). Source data: `artifacts/research/phase4_1/acceptance_a_low_vol/report/report.json`
  (`nav_series`, `benchmark_validity`).
- Trajectory: strategy NAV (normalized) rises to a peak **1.0936 on 2017-10-26**, falls
  through 2018 (2018 return −46.21%) and drifts down to a trough **0.5095 on 2024-01-22**
  (max drawdown −53.41% from the 2017-10-26 peak, still unrecovered by 2025-12-31),
  then rebounds strongly in 2024 (+28.60%, best month 2024-09 +18.48%) to end the
  normalized series at 0.6837. Headline final NAV is **0.6411** (−35.89% cumulative)
  because headline returns include the first execution day (2016-01-04, −6.24% relative
  to initial capital; the report's `nav_series` is normalized at the first plotted date).
  `max_drawdown` (−53.41%) is identical under this rescaling.
- Other charts: platform HTML report
  `artifacts/research/phase4_1/acceptance_a_low_vol/report/report.html` and exported
  copies `artifacts/research/acceptance_a_low_vol/reports/report.{html,md,summary.json}`.
- Full artifacts: workspace `artifacts/research/acceptance_a_low_vol/` (manifest,
  hypothesis.md, frozen protocol + specs in `configs/`, 18 experiment records in
  `experiments/`, JSON metrics in `metrics/`, run logs in `logs/`, exported reports in
  `reports/`; engine study artifacts under `artifacts/research/phase4_1/acceptance_a_low_vol/`).

## 12. Annual returns, monthly statistics and drawdown

Baseline yearly returns (net 1× costs): 2016 −4.30%, 2017 +2.21%, 2018 **−46.21%**,
2019 +7.45%, 2020 −4.40%, 2021 +3.47%, 2022 −7.67%, 2023 −4.80%, 2024 **+28.60%**,
2025 +1.42%. Gross (0× costs) yearly: 2016 −0.60%, 2017 +7.42%, 2018 −43.60%,
2019 +13.02%, 2020 +0.25%, 2021 +8.15%, 2022 −3.95%, 2023 +0.04%, 2024 +35.26%,
2025 +6.29%. `vol60_raw`: 2018 −27.36%, 2024 +36.06%; `vol120_raw`: 2018 −15.55%,
2024 +31.13%. `high_vol20` was negative every year (2016 −37.50% … 2025 −3.05%).

Monthly returns derived from the baseline `nav_series` (119 months, normalized base):
mean monthly −0.13%, median −0.19%, monthly std 4.13%, 58 positive / 61 negative
months; best month 2024-09 **+18.48%**, worst month 2018-06 **−18.16%**.

Max drawdown baseline **−53.41%** (peak 2017-10-26 → trough 2024-01-22, no recovery
through 2025-12-31); Sortino −0.403; Calmar −0.084. Gross max drawdown −46.31%.
`vol120_raw` max drawdown −24.05% (lowest among the main variants), `vol60_raw`
−33.08%. `high_vol20` max drawdown −97.46%.

## 13. Transaction-cost impact

- Baseline net cumulative −35.89% vs gross (0× costs) +1.95%: cost drag **37.84
  percentage points cumulative**, annualized net +0.20% vs −4.51% → **−4.71 pp/year**.
- Costs: total **297,758 CNY** on 1,000,000 initial capital (29.8% of initial),
  14,135 trades, annualized turnover 35.55× (weekly one-way turnover 35.84% → about
  17.9× one-way/year). Cost 2× → cumulative −61.01% (ann −9.31%), cost 3× → −79.04%
  (ann −14.96%); each additional cost multiple costs roughly 4.7 pp/year.
- Cost sensitivity by variant: `vol120_raw` 142,847 CNY / turnover 8.43×; `vol60_raw`
  205,812 CNY / 15.15×; `reb_monthly` 152,544 CNY / 16.05× (monthly rebalance cuts
  costs ~49% and improves cumulative from −35.89% to −2.86%); `reb_biweekly` 207,986
  CNY / 24.70× (cum −21.69%).
- The platform report's `trading_cost` section lists total costs/turnover/trade counts
  but component fields (commission, stamp duty, transfer fee, slippage) are **null**
  (not broken out); total costs are from engine ledger. Capacity diagnostics
  (model-conditional, not real capacity; no calibrated impact or auction volume):
  baseline average daily traded notional 92,383 CNY, max daily 1,195,253 CNY, average
  daily turnover ratio 0.142%, annualized one-way turnover ratio 342.8%.
- Gross return is still far below theoretical EW (+1.95% vs +56.93% cumulative): costs
  are a major but not sole explanation; selection/allocation also underperformed.

## 14. Controls (random, matched random, high-volatility, EW, CSI500)

All tradable controls use identical engine execution, costs, universe and schedule;
benchmark metrics cover 2016-01-04 .. 2025-12-31 (511 signal dates). `random_top_n`
and matched-random portfolios rebalance to a new random basket each signal date, so
their turnover (82–97× annualized) and costs (513k–732k CNY) are much higher than the
low-vol strategy (35.5×, 297.8k).

| Control | Ann. ret | Ann. vol | Sharpe | Max DD | Cum. ret | Costs (CNY) | Ann. turnover |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Low-vol Top30 baseline** | **−4.51%** | 12.48% | −0.307 | −53.41% | −35.89% | 297,758 | 35.55× |
| High-volatility Top30 (`high_vol20`) | −30.91% | 25.17% | −1.341 | −97.46% | −97.17% | 108,316 | 35.22× |
| Random Top30 seed 0 | −11.19% | 23.13% | −0.396 | −80.77% | −68.16% | 534,620 | 94.85× |
| Random Top30 seed 1 | −8.70% | 23.62% | −0.266 | −75.99% | −58.44% | 606,273 | 95.82× |
| Random Top30 seed 2 | −2.26% | 23.90% | 0.025 | −64.63% | −19.75% | 731,751 | 96.68× |
| Size-matched random (seed 11) | −11.47% | 20.88% | −0.478 | −81.67% | −69.11% | 513,433 | — |
| Liquidity-matched random (seed 12) | −6.03% | 24.68% | −0.127 | −72.97% | −45.11% | 590,521 | — |
| Joint matched random (seed 13) | −8.45% | 21.12% | −0.311 | −69.81% | −57.30% | 589,588 | — |
| Deterministic nearest (size) match | −7.34% | 20.23% | −0.275 | −65.02% | −52.05% | 611,066 | 82.66× |
| **All-market theoretical EW (gross)** | **+4.78%** | 24.64% | **0.314** | −48.35% | **+56.93%** | 0 (gross) | — |
| CSI500 price index | −0.21% | 22.51% | 0.104 | −43.13% | −1.97% | n/a | — |
| CSI300 price index | +2.28% | 18.99% | 0.214 | −45.60% | +24.27% | n/a | — |
| Tradable EW (flagged FAIL by platform audit) | −0.08% | 0.57% | −0.135 | −2.21% | −0.75% | 40,201 | 0.21× |

- Matched-random diagnostics: match rate 1.0 on all dates; mean date match error 0.118
  (size), 0.116 (liquidity), 0.157 (joint), 0.0004 (deterministic nearest);
  eligible pool means 1,392 / 1,507 / 939 names.
- The low-vol portfolio loses less than random and matched-random controls mostly
  because of **lower turnover/costs and lower volatility/drawdown**, not because of
  positive absolute selection: `cost_gross` (+1.95% cum) is still below all-market EW
  (+56.93%) and CSI500 is roughly flat. It has better net return than all matched-random
  seeds in this sample (e.g. −35.89% vs −45.11% to −69.11%), lower MDD than all matched
  controls, and its Sharpe (−0.307) is better than size-matched (−0.478) and joint
  (−0.311), slightly worse than liquidity-matched (−0.127); all are negative.
- High-volatility Top30 is catastrophic (−97.17% cumulative, −97.46% MDD; average
  position count only 19.6 because many high-vol names are suspended/untradable),
  consistent with the negative IC being driven by the high-volatility tail.
- `deterministic_nearest_match` matched size (`market_cap`) and `randomized_matched_
  sampling` seed 0 in the main run had an ambiguous match-variable configuration due to
  a benchmark name-collision (see §17); the unambiguous controls are seeds 11 (size),
  12 (liquidity), 13 (joint) from `acceptance_a_low_vol_controls`.

## 15. Robustness

**Windows.** `vol_20` −4.51% ann / Sharpe −0.307 / MDD −53.41% / turnover 35.55×;
`vol_60` +3.10% / 0.307 / −33.08% / 15.15×; `vol_120` +4.32% / 0.405 / −24.05% /
8.43×. Longer windows reduce turnover and improve realized performance, roughly matching
EW Sharpe (0.314) but not beating EW return (+4.78% ann / +56.93% cum). Factor Rank IC
is negative for all windows (−0.0595 / −0.0538 / −0.0475; t −7.60 / −6.21 / −5.22).

**Holdings and rebalance frequency.** Top20 −4.54% ann (Sharpe −0.322, MDD −56.41%);
Top30 −4.51%; Top50 −2.59% (Sharpe −0.140, MDD −44.64%, costs 331.7k). Weekly −4.51%;
biweekly −2.50%; monthly −0.30% (Sharpe 0.044, MDD −43.78%, turnover 16.05×).

**Transaction costs.** 0× +0.20% ann (+1.95% cum); 1× −4.51% (−35.89%); 2× −9.31%
(−61.01%); 3× −14.96% (−79.04%).

**Neutralized strategies.** cap −2.07% ann; industry −5.24%; liquidity +0.25% (best
strategy variant, but still below EW); joint −12.82%; vol60_joint −4.30%;
vol120_joint −5.53%. Residualization does not fix long-only tradability.

**Sub-periods** (historical time-sample splits; raw baseline / joint-neutral / high-vol,
net 1× costs; theoretical EW annualized in parentheses):

| Period | Baseline ann / Sharpe / MDD / cum | Joint-neutral ann / cum | High-vol ann / cum | EW ann (cum) |
|---|---|---|---|---|
| 2016–2018 | −19.86% / −1.693 / −49.17% / −47.39% | −32.13% / −67.51% | −51.03% / −87.40% | −18.69% (−45.13%) |
| 2019–2021 | +2.16% / 0.236 / −20.13% / +6.39% | +8.46% / +26.52% | −33.62% / −69.48% | +26.20% |
| 2022–2025 | +3.60% / 0.342 / −16.69% / +14.57% | −9.19% / −30.97% | −42.87% / −88.38% | +10.12% |
| 2016–2020 | −11.95% / −0.909 / −51.22% / −45.95% | −19.20% / −64.31% | −45.24% / −94.56% | −3.50% |
| 2021–2025 | +3.59% / 0.354 / −17.20% / +18.47% | −5.10% / −22.25% | −39.64% / −91.18% | +13.78% |

The full-period loss is dominated by 2016–2018 (especially 2018 −46.21%); in every
sub-period the baseline lags theoretical EW, and high-vol loses in every sub-period.
In 2016–2018 baseline (−47.39% cum) was close to EW (−45.13% cum) and better than
random_top_n (−29.76% ann); in 2019–2025 it lagged the bull/structural market.

**Walk-forward schedule** (historical time-sample only; 14 overlapping 12-month test
windows `wf_0` 2019-01-01..2019-12-31 through `wf_13` 2025-07-01..2025-12-31, step 6
months; train 3y / validation 6m / test 6m, purge + embargo 5d):
baseline positive in **7/14** windows, mean annualized **+2.58%**, median −0.68%, mean
Sharpe 0.137, range −13.05% (wf_1) to +30.59% (wf_10); joint-neutral positive in 6/14,
mean annualized −1.58%, median −3.62%, mean Sharpe 0.018. Windows overlap (step 6m,
12-month test), so observations are not independent; this is **not** live prospective OOS.

**Factor stability.** Rank IC is negative in every calendar year 2016–2025 (see §9),
including all sub-periods; the factor relation is stable even though the extreme
Top30 long-only portfolio lost money.

## 16. Biases, data limitations and what cannot be proven

Quality gate (`lab quality audit --id acceptance_a_low_vol`): **OVERALL FAIL** —
12 PASS, **2 FAIL**, 1 INCONCLUSIVE, 11 WARNING:
- **FAIL** `survivorship` (critical): PIT universe includes delisted names and settles
  under policy, but the gate marks FAIL due to delisting/data alignment limitations
  (only 258/341 delisted names have bars; 83 without bars; float shares for 2016+
  delisted names are estimated overlay, not official).
- **FAIL** `delisting` (noncritical): raw alignment failure not upgraded by settlement
  policy.
- **INCONCLUSIVE** `reproducibility`: the audit does not ingest reproduction records
  (platform limitation), so it stays INCONCLUSIVE even though `reproduce --mode
  cache_verification` was IDENTICAL (37 nodes cached, 0 computed) and `reproduce --mode
  full` recomputed 136 nodes with classification **NUMERICALLY_EQUIVALENT** (no numeric
  diffs, 367.8 s, peak 10.7 GB).
- **WARN**: `selection` (ST history SH/BJ unknown kept in research mode), `data_snooping`
  (2016–2025 viewed earlier → exploratory), `overfitting` (17 parameter variants kept,
  walk_forward=False in main), `train_test_leakage` (no train/test split; viewed
  history), `pit_availability`, `benchmark_validity` (tradable EW FAIL, CSI price
  indices exclude dividends), `liquidity` (no historical limit prices/liquidity
  filters), `capacity` (model-conditional, no calibrated impact), `missing_data`
  (historical suspensions unknown), `holdout_used_check` (not an independent holdout),
  `tradability` (non-PASS components limit_price_coverage, liquidity_constraints).
- PASS checks: look-ahead/truncation, label leakage, data_version consistency,
  transaction_cost model, corporate actions, multiple_testing evidence,
  target_vs_actual, failed_experiments_retained, synthetic_as_real, forward_tuning
  (sample ends ≤ 2025-12-31), split/OOS labelling.
- **Not proven / cannot be proven here:** true independent out-of-sample or live
  prospective validity; causal explanation of the residual low-vol relation; historical
  limit-up/down fill feasibility; all-market tradable EW at 1M capital; exact
  commission/stamp/slippage split; risk-model style exposures (report `style_exposure`
  is empty); sub-period CSI500 index metrics (empty in sub-period report); free-float
  official history; SH/BJ ST and complete suspension history. SH/SZ only (no BSE).
- **Confounding/selection caveats:** equal-weight Top30 of lowest-vol names is a
  small, concentrated basket (avg 30.3 positions, max_weight 10%, cash buffer 1%) with
  high turnover (35.5×/yr) and high idiosyncratic risk; it is not a factor-neutral or
  market-cap-weighted portfolio. Its volatility is roughly half EW but its MDD is
  worse (−53.41% vs −48.35%), driven by 2018 and the 2024-01 trough. Returns are
  sensitive to 2016-01-04 first-day execution (−6.24%) and to the 2018 crash.
- **Multiple-testing / significance limits:** 17 main experiments + 15 sub-period + 28
  walk-forward + 1 controls + 10 factor-evaluate variants + correlations were examined;
  the BH-FDR in the main study covers 13 selected tests (9 finite factor Rank-IC
  p-values, all q ≤ 0.05; 4 active-vs-EW p-values null). That FDR does **not** cover
  all robustness/parameter variations; p-values are HAC-adjusted for overlapping 5-day
  labels (lag 4) but exploratory selection across windows/holdings/frequencies/costs
  inflates false-positive risk. Primary H1 test was pre-registered and passed (t −7.60);
  H2 was not supported; H3 was supported (no reliable net outperformance). No
  post-hoc horizon cherry-picking: IC decay reported for all horizons 1–60.
- **Benchmark caveats:** theoretical EW is gross, fractional, weekly open rebalance
  with dividends, no costs/lots (independent raw-Parquet cross-validation PASS:
  cumulative diff 0.0108, daily corr 0.999997); CSI indices are price indices excluding
  dividends; the platform flags `tradable_equal_weight` as FAIL (idle cash/lots at 1M).
- **NAV series normalization:** report `nav_series` normalized at first plotted date
  2016-01-04 (series end 0.6837) vs headline cumulative −35.89% (final NAV 0.6411);
  difference is the first execution day return; drawdown identical.

## 17. Failed experiments, platform gaps and recoveries

- **Recorded failed attempt:** `main_spec_control_syntax_attempt_def2b73dd4`
  (`artifacts/research/acceptance_a_low_vol/experiments/main_spec_control_syntax_attempt_def2b73dd4.json`):
  `research validate` returned `E_INVALID_SPEC: spec.transformations[2..5].controls
  unknown control 'existing_factor(factor="amount_mean_20")'`. Recovered by using the
  registered factor name `amount_mean_20`; no backtest ran for the invalid spec.
- **CLI/tool failures (recovered, non-blocking):**
  1. `operator describe randomized_matched_sampling`, `deterministic_nearest_match`,
     `random_top_n` → `E_SPEC_NOT_FOUND: unknown operator` (benchmarks are not in the
     operator registry); recovered from `capabilities --json`, spec docs and
     `research validate`.
  2. `factor correlate ... --output <path>` → exit 2 “No such option: --output”;
     recovered by redirecting stdout to the metrics file.
  3. **Matched-random benchmark name collision:** in the main spec, three
     `randomized_matched_sampling` benchmarks with `seed: 0` and different
     `match_variables` produced only one object
     (`randomized_matched_sampling_seed0`; plus `deterministic_nearest_match`).
     Recovered via dedicated `acceptance_a_low_vol_controls` with unique seeds 11/12/13
     (all three preserved).
- **Platform gaps observed (not blocking; disclosed):** `trading_cost` component
  breakdown null; `style_exposure` empty; `attribution` approximate ridge contribution
  only; sub-period report index benchmark metrics empty; `tradable_equal_weight`
  flagged FAIL; `factor evaluate --neutralize` did not run `--check-lookahead` unless
  requested (primary expression was checked and passed); report `nav_series`
  normalization inconsistency with headline cumulative; `quality_gate` reproducibility
  INCONCLUSIVE until `reproduce --mode full` evidence.
- **Negative results retained:** `vol20_joint`, `vol60_joint`, `vol120_joint`,
  `high_vol20`, cost-stressed and sub-period losses are all preserved in experiment
  records/reports; no failed/negative variant was deleted.

## 18. Conclusions and uncertainty

1. **Existence (H1): yes in the cross-section, statistically — with nuance.** `vol_20`
   Rank IC is −0.0595 (HAC t −7.60) and negative in every year 2016–2025 and for
   `vol_60`/`vol_120`; the relation strengthens with horizon from 2 to 60 days (1-day
   sign is positive short-term reversal). However, the relation is driven largely by
   the **high-volatility tail** underperforming (Q10 −9.36% ann; high-vol Top30 −97.17%
   cumulative), not by the lowest-volatility stocks outperforming (Q1 +7.22%, Q2/Q3
   higher). The theoretical long-short Q1−Q10 is positive (+0.253%/week) but only
   marginal (t 1.82) and not executable.
2. **Size/liquidity/industry explanation (H2): not supported as a complete explanation.**
   Size and industry neutralization leave Rank IC essentially unchanged
   (−0.062/−0.059); liquidity neutralization attenuates magnitude by ~31% to −0.0409
   but residual HAC t remains −8.19 (joint) / −5.62 (liquidity alone). Factor rank
   correlation with `amount_mean_20` is +0.442 and with turnover +0.697, so liquidity
   is a real partial proxy but cannot explain the residual relation. Strategy-level
   neutralization actually worsens the long-only Top30 portfolio.
3. **Tradability/costs (H3): not supported / negative.** The pre-registered weekly
   low-vol Top30 equal-weight next-open strategy returns **−4.51% annualized
   (−35.89% cumulative, Sharpe −0.307, max drawdown −53.41%)** versus theoretical EW
   +4.78% ann (+56.93% cum, Sharpe 0.314) and CSI500 −0.21% ann (−1.97% cum); gross
   of costs it is only +0.20% ann (+1.95% cum). Costs (297,758 CNY, turnover 35.55×)
   subtract ~4.7 pp/year; 2× costs → −9.31% ann, 3× → −14.96% ann. `vol_60`/`vol_120`
   improve to +3.10%/+4.32% ann (Sharpe 0.307/0.405) with lower turnover and drawdown,
   but still trail EW return. The portfolio's main advantage over random/matched-random
   controls is lower turnover/costs and lower drawdown; it does not deliver reliable
   absolute or risk-adjusted excess return.
4. **Stability/uncertainty.** Rank IC stability is high across years and windows; the
   long-only strategy's performance is unstable across regimes (2016–2018 −19.86% ann;
   2019–2021 +2.16%; 2022–2025 +3.60%; walk-forward mean +2.58% ann, 7/14 positive,
   wide range). Because 2016–2025 history was viewed earlier, all results are
   EXPLORATORY; no independent OOS/prospective claim is made. Survivorship/delisting
   gate FAILs and incomplete historical limit/suspension/ST data remain material
   limitations. The most defensible statement: **a robust negative cross-sectional
   relation between trailing volatility and subsequent 5–60 day returns exists (mainly
   a high-volatility underperformance/lottery effect) that survives size, industry and
   partially liquidity controls, but it does not translate into a tradable long-only
   low-volatility Top30 portfolio net of A-share costs in 2016–2025, and its theoretical
   long-short spread is not statistically strong at 5%.**

## 19. Reproduction commands

All commands run from the worktree root with read-only production data and
worktree-local artifacts (`export QUANTLAB_DATA_DIR=<read-only warehouse>;
export QUANTLAB_ARTIFACTS_DIR=$PWD/artifacts`):

```bash
uv run quantlab doctor --json
uv run quantlab capabilities --json
uv run quantlab data catalog --json
uv run quantlab data describe --dataset stock_bars --json
uv run quantlab data quality --json

# workspace + frozen protocol
uv run quantlab lab workspace init --research-id acceptance_a_low_vol \
  --question "Does the A-share low-volatility anomaly exist in 2016-2025, and does it survive transaction costs, size exposure, and liquidity exposure?" \
  --hypothesis "H1 ...; H2 ...; H3 ..." --stage EXPLORATORY --json

# factor analysis
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 \
  --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 \
  --direction ascending --check-lookahead \
  --output artifacts/research/acceptance_a_low_vol/metrics/factor_vol20_eval.json --json
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 60)' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --check-lookahead --output artifacts/research/acceptance_a_low_vol/metrics/factor_vol60_eval.json --json
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 120)' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --check-lookahead --output artifacts/research/acceptance_a_low_vol/metrics/factor_vol120_eval.json --json
uv run quantlab factor evaluate --expression 'rolling_std(daily_return, 20)' --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20,40,60 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --neutralize cap --output artifacts/research/acceptance_a_low_vol/metrics/factor_vol20_neut_cap_eval.json --json
# (repeat --neutralize for: float_cap; industry; liquidity; cap,industry,liquidity; float_cap,industry,liquidity; and vol_60 joint)
uv run quantlab factor correlate --expressions 'rolling_std(daily_return, 20);rolling_std(daily_return, 60);rolling_std(daily_return, 120);log_market_cap;existing_factor(factor="amount_mean_20");existing_factor(factor="turnover_mean_20")' --start 2016-01-01 --end 2025-12-31 --frequency weekly --json > artifacts/research/acceptance_a_low_vol/metrics/factor_correlations.json

# main study, sub-periods, controls, walk-forward
uv run quantlab lab backtest run --config artifacts/research/acceptance_a_low_vol/configs/spec_main.yaml --research-id acceptance_a_low_vol --json
uv run quantlab lab backtest run --config artifacts/research/acceptance_a_low_vol/configs/spec_subperiods.yaml --research-id acceptance_a_low_vol_subperiods --json
uv run quantlab lab backtest run --config artifacts/research/acceptance_a_low_vol/configs/spec_controls.yaml --research-id acceptance_a_low_vol_controls --json
uv run quantlab lab backtest run --config artifacts/research/acceptance_a_low_vol/configs/spec_walkforward.yaml --research-id acceptance_a_low_vol_walkforward --json

# results, quality, reports, reproducibility
uv run quantlab lab backtest results --id acceptance_a_low_vol --json
uv run quantlab lab quality validate --id acceptance_a_low_vol --json
uv run quantlab lab quality audit --id acceptance_a_low_vol --json
uv run quantlab lab quality bias-check --id acceptance_a_low_vol --json
uv run quantlab lab report inspect --id acceptance_a_low_vol --json
uv run quantlab lab report export --id acceptance_a_low_vol --format all --json
uv run quantlab research reproduce --id acceptance_a_low_vol --mode cache_verification --json
uv run quantlab research reproduce --id acceptance_a_low_vol --mode full --json
uv run quantlab lab experiment fail --research-id acceptance_a_low_vol --name main_spec_control_syntax_attempt1 --error "..."
```

Report helper scripts (disclosed; read only worktree artifacts, no platform source):
`artifacts/research/acceptance_a_low_vol/code/summarize_artifacts.py` and
`artifacts/research/acceptance_a_low_vol/code/make_nav_chart.py`.

## 20. Run metadata and disclosure

- **Agent runtime / model:** Claude Code worker in Orca multi-agent IDE on macOS
  (darwin 23.2.0); dispatcher-configured model `deepseek-reasoner`, effort `medium`;
  fresh worktree, independent acceptance task A.
- **Elapsed time:** start 2027-01-01T12:47:41Z → end recorded in JSON `elapsed_s`
  (about 30 minutes; main study 191.95 s, sub-periods 181.34 s, controls 35.95 s,
  walk-forward 268.31 s, full reproduction 367.84 s).
- **Source reads:** **0 files under `src/quantlab`** (no platform source read). Read:
  `skills/quantlab/SKILL.md` + 6 reference skills; `docs/AGENT_RESEARCH_GUIDE.md`,
  `docs/FACTOR_EXPRESSION.md`, `docs/RESEARCH_SPEC_V2.md` (selected sections);
  example configs `configs/research/v2/example_low_vol.yaml` and
  `configs/research/v2/003_low_volatility.yaml` (schema reference); `CLAUDE.md` was
  auto-loaded into session context by the harness (not opened by me; baseline result
  files and other acceptance reports were not read).
- **Manual interventions / human input:** 0 (no coordinator answer or human edit
  during execution; all commands run by the agent). **Temp scripts:** 2 files
  (`code/summarize_artifacts.py`, `code/make_nav_chart.py`) plus read-only inline
  `python3 -I` JSON inspection commands (~40), all inside the worktree; no raw data
  modified. **Tool calls / failures / auto-recoveries** are enumerated in the JSON.
- **Token usage:** not exposed to the agent (`UNKNOWN`).
- **Reproducibility check:** `research reproduce --mode cache_verification` →
  classification **IDENTICAL** (1.13 s, 37 nodes cached, 0 computed); `--mode full`
  (full uncached recompute of 136 nodes) → classification **NUMERICALLY_EQUIVALENT**
  (no numeric diffs, 367.84 s, peak 10.72 GB), recorded in
  `artifacts/research/acceptance_a_low_vol/metrics/reproduce_full_main.json` and
  `logs/reproduce_full.*`.
- **Machine-readable summary:** `docs/research/phase8_4_1/acceptance_A_low_volatility.json`.
