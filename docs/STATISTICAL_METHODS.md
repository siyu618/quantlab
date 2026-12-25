# Statistical Methods — Exact Definitions

All statistics are computed by pure NumPy/Python code in
`src/quantlab/research/common.py`, `ic.py`, `quantile.py`, `extreme.py`,
`decay.py`, `correlation.py`, `robustness.py`. Unit tests cross-check against
independent reference formulas. No SciPy dependency.

## 1. Forward returns

Trading horizons `H ∈ {1,2,3,5,10,20,40,60}` use the exchange trading calendar
(loaded with warm-up + label buffer after the analysis end date; labels whose
exit date falls beyond the loaded calendar are recorded as missing).

Let `P^adj` be total-return adjusted close (`raw_close × signal_factor`,
dividend-adjusted) and `O^adj = raw_open × signal_factor`.

| return_mode | formula | valid when |
|---|---|---|
| `close_to_close` | `P^adj_{t+H}/P^adj_t − 1` | both closes exist |
| `next_open_to_open` | `O^adj_{t+1+H}/O^adj_{t+1} − 1` | opens at t+1 and t+1+H exist |
| `next_open_to_close` | `P^adj_{t+H}/O^adj_{t+1} − 1` | open at t+1, close at t+H exist |
| `excess_return` | `close_to_close − mean_cross-section(close_to_close)` | same date cross-section mean |
| `market_adjusted_return` | `close_to_close − (I_{t+H}/I_t − 1)` | benchmark index (default CSI 500 `000905`, price index, no dividends) |

Note `next_open_to_close` holds from the next open to the close of `t+H`; for
`H=5` that is one fewer overnight interval than `close_to_close` (Friday close →
Friday close). This difference is part of the signal-to-execution timing effect
and is explicitly attributed in Experiment 7.

Samples:

- **complete_case**: return exists only if the exit bar exists.
- **delisting_adjusted**: if the exit row has no bar and the symbol has no bars
  at/after the exit row (terminal / delisted), settle at the last valid close
  in `(t, exit]` multiplied by `(1 − delisted_haircut)`. If the symbol resumes
  trading after the exit row (suspension), the value stays missing and the
  reason is `suspended_or_missing_at_target`.
- **execution_aware**:
  - Entry: first row `e ∈ [t+1, t+min(max_entry_delay_days, H)]` (default
    delay 5, capped at the horizon so entry stays inside the H-day label) with
    a valid bar, `volume > 0` (tradable), `open > 0`, and opening price not at the
    theoretical limit-up price. Theoretical limits: main 10% (5% if known ST),
    ChiNext 10% before 2020-08-24 then 20%, STAR 20%, BSE 30%; stocks with fewer
    than 10 trading days since listing are exempt; ST unknown uses the board
    band (documented approximation; historical limit-pool data covers only
    recent dates). If no entry is possible → missing (reason
    `no_tradable_entry` / `entry_limit_up`).
  - Exit row = `e + H − 1` (close convention) or `e + H` (open convention).
    Mark at that row's adjusted close/open if a bar exists (even if the day is
    limit-down — we do not "sell earlier" using future information). If the
    exit bar is missing: terminal/delisting is classified **from the symbol's
    known `delist_date` metadata** (`delist_date <= exit date`), never from the
    absence of future bars in the loaded buffer (so labels do not change with
    future resumption or label-buffer length). If terminal and a last bar
    exists within `[e, exit]`, settle at last close × `(1 − haircut)`
    (`delisted_settled_at_last_close`); otherwise mark at the last known close
    (`exit_bar_missing_marked_last_close`). Complete/delisting-adjusted
    samples classify missing target bars the same way (`delisted_or_terminal`
    only when known delist date ≤ target; otherwise suspended/missing).
  - Net return: `(exit_price / entry_price) × (1 − sell_cost) / (1 + buy_cost) − 1`
    with `buy_cost = commission + historical transfer fee(entry date) + slippage`
    and `sell_cost = commission + historical transfer fee(exit date) +
    historical sell stamp duty(exit date) + slippage` (defaults: commission
    3 bps, slippage 5 bps each side; transfer 0.002% before 2022-04-29 then
    0.001%; sell stamp 0.10% before 2023-08-28 then 0.05%). No minimum
    commission, board lots or portfolio capital constraints — this is a return
    label, not a backtest; the engine decomposition shows those constraints
    separately.

## 2. IC and Rank IC

For each date `t` with at least `min_obs` (default 20) valid stocks:

- Pearson IC: `corr(F_t, R_t)` over `mask = finite(F_t) & finite(R_t)`.
- Spearman Rank IC: Pearson correlation of average ranks (ties averaged) of
  `F_t` and `R_t` computed on the **same joint mask**.

Summaries (over dates where IC is finite):

- `mean`, `std` (ddof=1), `ICIR = mean/std`.
- `t_stat = ICIR × sqrt(n)` (naive; overlapping labels overstate significance).
- `p_value` from two-sided Student-t with `df = n−1` (regularised incomplete
  beta function; tested against reference values).
- 95% CI: `mean ± 1.96·std/sqrt(n)`.
- `positive_pct`, `negative_pct`.
- **Newey-West (HAC)** t-stat with Bartlett kernel, default lag `L = H−1`
  (configurable): `Var(mean) = (γ0 + 2 Σ_{l=1..L}(1−l/(L+1))γ_l)/n`,
  `γ_l = (1/n)Σ d_t d_{t−l}`, `d_t = IC_t − mean`; `t = mean/sqrt(Var)`.
- **Non-overlapping** t-stat: take every `H`-th valid IC observation
  (`IC[::H]`), compute mean/std/t with `df = n_ov − 1`.
- **Block bootstrap** (optional, deterministic seed): circular block bootstrap
  of IC series with block size `H` (default), percentile CI.
- Annualisation: `ICIR_annualized_overlapping = ICIR × sqrt(252)`;
  `ICIR_annualized_non_overlapping = mean_ov/std_ov × sqrt(252/H)`.
- Monthly/yearly IC = mean of daily IC within calendar month/year; rolling IC
  columns = trailing mean over the last `w` valid IC observations (`w ∈
  {20,60,120,250}`); cumulative IC = cumulative sum.
- Paper reproduction: Phase 2 weekly-sample IC means (`quantlab factor
  analyze --sample weekly`) matched to 10 decimal places.

## 3. Quantile analysis

- Groups `G ∈ {5,10,20,50, custom}`. Scores are **oriented** so that the
  favourable end is always the top: `score = factor` for `higher_is_better`,
  `score = −factor` for `lower_is_better` (raw IC/RankIC still use raw factor
  values; their sign follows the factor's direction metadata). Per date, stocks
  with valid score are ranked ascending with deterministic tie-break by symbol;
  group `g = floor((rank−1)·G/n_valid)+1` (group 1 = least favourable, G = most
  favourable).
- Per group/date: mean & median forward return, count, missing returns,
  future-delisted ratio, ST ratio / ST-unknown ratio, mean/median price &
  amount, mean 20-day volatility, executable ratio (attribution only).
- **Cumulative NAV**: non-overlapping rebalances every `H` trading rows from
  the first window row; period return = group mean forward return on that date;
  `nav = ∏(1+r_p)`; annualised `nav^(252/(H·n_periods)) − 1`; volatility
  `std(r_p)·sqrt(252/H)`; Sharpe `mean/std·sqrt(252/H)`; max drawdown from the
  NAV path; win rate = fraction of positive periods. Overlapping daily group
  means are never compounded.
- `top_minus_bottom` mean forward return = mean over dates of
  `(group G mean − group 1 mean)` with HAC t-stat (lag H−1) and the same
  non-overlapping NAV (theoretical long-short, not a tradable portfolio).
- Long-only top = group G non-overlapping NAV & excess over equal-weight
  universe mean return.
- Monotonicity: Spearman correlation between group index and aggregate group
  mean returns (ranks computed on present groups); plus per-date Spearman
  mean/std (ranks computed among the present groups only, vectorised).

## 4. Extreme ranks & nonlinearity

Rank 1 = favourable end (highest value for `higher_is_better`; lowest for
`lower_is_better`), ascending ties broken by symbol. Families:

- `cumulative_absolute_rank`: Top 1-10, 1-30, 1-50, 1-100, 1-200, 1-300,
  1-500, 1-1000, Rest >1000 (overlapping).
- `exclusive_absolute_rank`: Rank 1-10, 11-30, 31-50, 51-100, 101-200, 201-300,
  301-500, 501-1000, >1000 (disjoint, sum = all valid obs).
- `cumulative_percentile`: Top 0.1%, 0.5%, 1%, 2%, 5%, 10%, 20%
  (`(rank−1)/n_valid < p`).
- `exclusive_percentile`: 0-0.1%, 0.1-0.5%, 0.5-1%, 1-2%, 2-5%, 5-10%,
  10-20%, Rest >20%.

Per band × horizon: n_obs, n_dates, mean/median/std, min/max, p1/p5/p95/p99,
P(loss), P(<−10%), P(<−20%), missing ratio, post-hoc future-delisted ratio,
ST true/unknown ratios, executable ratio, price/amount/volatility distribution.
Additional outputs: Top-N curve (`N=1,2,3,5,10,20,30,50,100,200,300,500,1000`),
50 value bins, rank-band × year heatmap, deterministic 20k scatter sample.

Nonlinearity classification per horizon using the 50-bin mean-return curve:
- Spearman ρ between bin index and mean return; linear R², quadratic R²,
  quadratic curvature.
- `monotone_increasing` / `monotone_decreasing` if |ρ| ≥ 0.8.
- `u_shape` (curvature > 0) / `inverted_u` (curvature < 0) when quadratic R² ≥
  0.5 and R²_quad − R²_lin ≥ 0.05.
- else `non_monotone`.
- `extreme_tail_failure = Top 1-10 mean < Rank 11-30 mean` (same horizon).

## 5. Decay

For horizons `1,2,3,5,10,20,40,60`: IC mean, Rank IC mean, top-minus-bottom
mean spread, factor autocorrelation `corr(F_t, F_{t+H})` (mean over dates),
rank autocorrelation `corr(rank(F_t), rank(F_{t+H}))` using full-cross-section
average ranks.

- Half-life (conditional): fit `log|IC_H| = a + b·H` on horizons sharing the
  sign of the shortest horizon, require ≥3 points, `b < 0`, R² ≥ 0.5; then
  `half_life = ln 2 / (−b)`; otherwise status `insufficient_horizons`,
  `no_consistent_sign`, `no_decay` or `poor_fit`.
- Turnover vs holding period: top-decile membership using the precomputed rank
  matrix at non-overlapping rebalance rows every `H` rows; one-way turnover =
  `1 − |prev ∩ curr| / max(|prev|,1)`; cost = turnover × round-trip rate;
  annualised cost = mean cost × 252/H.
- Peak horizon and half-life are in-sample exploratory diagnostics; not OOS
  validation.

## 6. Turnover & cost analysis

One-way turnover = `1 − |prev ∩ curr| / max(|prev|,1)` (fraction replaced).
Cost per rebalance ≈ one-way × (buy rate + sell rate) with buy = commission +
transfer + slippage; sell = commission + transfer + stamp + slippage
(historical schedules); annualised cost = mean cost × estimated rebalances per
year. Rebalance schedules: daily (all dates), weekly (first trading day of ISO
week), monthly (first trading day of month), `every_n` (every N trading rows).

## 7. Stability & regimes

Dimensions: year, quarter, month; exchange; board; listing age
(`unknown, <1y, 1-3y, 3-5y, 5-10y, >10y`); per-date cross-sectional quintiles
of price, 20-day average amount and 20-day realised volatility (PIT);
market-cap and industry **unavailable**.

Market environment (ex-post grouping, data ≤ t only):
- Trend: benchmark trailing 60-trading-day return > +5% → `up`; < −5% →
  `down`; else `sideways`; `unknown` before 60 days.
- Volatility: benchmark 20-day realised vol (annualised) above/below the
  trailing 250-day median; `unknown` until ≥60 observations.
- Within each bucket: Pearson IC, ICIR, t-stat, top-minus-bottom spread using
  global deciles restricted to the bucket, mean forward return, top-decile
  membership churn proxy, non-overlapping top-decile NAV (max drawdown /
  annualised).

## 8. Correlation & redundancy

- Pearson: mean daily cross-sectional Pearson correlation over common valid
  stocks. Spearman: mean daily Pearson correlation of average ranks.
- Long-short return correlation: Pearson correlation across dates of
  top-decile minus bottom-decile forward return series.
- Rolling correlation: trailing mean of daily pair correlation over `w` dates.
- Orthogonalisation: per-date OLS with intercept:
  `resid = y − mean(y) − (cov(x,y)/var(x))·(x − mean(x))`; residual IC is
  Pearson IC of the residual; incremental gain = residual IC − original IC.
- Clustering: average-linkage agglomerative clustering on distance
  `1 − |corr|` with configurable threshold (default 0.5).
- Classification of high-correlation pairs (|corr| ≥ 0.7): `opposite_direction_equivalent`
  (≤ −0.95), `identical_or_scaled` (≥ 0.999), `same_family_different_parameters`
  (shared name prefix), else `high_correlation`.
- Style exposures: mean daily cross-sectional correlation with provided proxies
  (`log(1+amount)`, `volatility_20`, `price`).

## 9. Multiple testing, splits, DSR

- Benjamini-Hochberg FDR: sort valid p-values ascending `p_(1)..p_(m)`;
  `q_(i) = min_{j≥i} (m·p_(j)/j)` clipped to [0,1]; reject if `q ≤ α` (0.05).
  Applied across factors using primary Rank IC Newey-West p-values; the
  p-value used is stored.
- Purge/embargo splits: purge removes training rows with `t + horizon ≥
  test_start`; embargo shifts the test start by `embargo_days` rows after the
  natural fold boundary. Modes: `in_sample_validation_oos`, `walk_forward` /
  `expanding`, `rolling_window`.
- Deflated Sharpe Ratio (Bailey & López de Prado 2014, normal approximation):
  per-period SR `= mean/std`; skewness/kurtosis adjusted PSR
  `Φ(SR·sqrt(n−1)/sqrt(1 − skew·SR + (kurt−1)/4·SR²))`; expected maximum
  per-period SR under `N` trials `≈ [(1−γ)Φ^{-1}(1−1/N) + γΦ^{-1}(1−1/(N e))]/sqrt(n−1)`
  (Gumbel quantile); DSR = PSR evaluated at the deflated threshold.
- Block bootstrap: circular blocks of size `max(1, min(block, n))`,
  deterministic `numpy.random.default_rng(seed)`.

## 10. Edge cases

- Constant factor / constant cross-section → IC NaN; standardisation yields
  null; constant dates counted in validity.
- Fewer than `min_obs` names or `min_obs` insufficient history → NaN, not
  zero; empty groups are skipped and group means with <2 valid groups give
  `monotonicity: insufficient`.
- Single stock, single date, all-NaN factor / forward returns, NaN/Inf inputs
  are covered by tests; observations with infinite values become missing and
  are counted.
