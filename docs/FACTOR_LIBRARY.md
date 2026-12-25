# Factor Library — 39 Built-in Price/Volume Factors

Source: `src/quantlab/factors/library/` + `compute_engine.py`.
Registry: `quantlab factor list --json` / `quantlab factor show <id> --json` or
`quantlab.factors.get_default_registry()`.
All factors are daily, computed at close *t* from data ≤ *t*, strictly
backward-looking per symbol (`shift`/`rolling_*` with `over("symbol")`).
`adjusted_close` is the total-return adjusted close (`raw_close × signal_factor`
as-of date; dividends never double counted). Prices in level/ratio formulas use
adjusted prices; volume/amount are raw shares / CNY.

## 1. Conventions

- `window`: number of observations / trading days (see
  `docs/PHASE3_DESIGN.md` §3 for `valid_observations` vs `trading_days`).
- `lookback`: number of rows before the current row needed (e.g. reversal_20
  needs row t−20 so lookback=20; volatility_20 needs 20 returns → 21 prices, so
  lookback=21).
- `min_observations`: default = window (rolling factors require a full window
  unless overridden).
- `direction`: `higher_is_better` / `lower_is_better`; evaluation always orients
  to the favourable end when ranking ("Top" = best).
- `implementation_hash`: sha256 of factor_id + version + formula + handler +
  parameters + lookback + min_observations; changes invalidate FactorStore
  cache keys.
- Parameters can be overridden per study (`parameters`, `window`,
  `min_observations`) without redefining the factor. Different parameter
  versions (e.g. momentum_5/20/60/120/250) are the **same formula family** and
  must not be counted as independent alpha sources (see correlation analysis).

## 2. Table (all 39 factors)

| # | factor_id | category | formula | direction | window / lookback | min_obs | implementation_hash |
|---:|---|---|---|---|---|---:|---|
| 1 | `amihud_20` | liquidity | `mean(\|r_t\| / amount_t, window=20) * 1e9` | lower_is_better | 20 / 21 | 20 | `d2a5fe6b170b14a2` |
| 2 | `amount_mean_20` | liquidity | `mean(amount, window=20)` | higher_is_better | 20 / 20 | 20 | `83406a16e9428f56` |
| 3 | `amount_mean_5` | liquidity | `mean(amount, window=5)` | higher_is_better | 5 / 5 | 5 | `12519d0e64abd57e` |
| 4 | `amount_mean_60` | liquidity | `mean(amount, window=60)` | higher_is_better | 60 / 60 | 60 | `46c44aa6634be4c3` |
| 5 | `amplitude_20` | volatility | `mean((adj_high_t - adj_low_t) / adj_close_(t-1), window=20)` | lower_is_better | 20 / 21 | 20 | `ab46fad7c0d1d620` |
| 6 | `atr_14` | technical | `mean(TR_t, 14), TR = max(H-L, |H-C_(t-1)|, |L-C_(t-1)|)` | lower_is_better | 14 / 15 | 14 | `adaa4bd6c683efbb` |
| 7 | `bollinger_position_20` | technical | `(adj_close_t - MA20) / (2 * std20)` | higher_is_better | 20 / 20 | 20 | `fe303b88ecc7a2f2` |
| 8 | `close_location_value` | price_volume | `((close_t - low_t) - (high_t - close_t)) / (high_t - low_t)` | higher_is_better | 1 / 1 | 1 | `2c9627b21c9bc543` |
| 9 | `downside_volatility_20` | volatility | `sqrt(sum(min(r_t, 0)^2, window=20) / (n - 1))` | lower_is_better | 20 / 21 | 20 | `db4f73a75d4a50fd` |
| 10 | `high_low_range_20` | technical | `mean((adj_high_t - adj_low_t) / adj_close_t, window=20)` | lower_is_better | 20 / 20 | 20 | `dfb8557fb4839392` |
| 11 | `intraday_return` | price_volume | `close_t / open_t - 1` | higher_is_better | 1 / 1 | 1 | `72b6232d02fbd535` |
| 12 | `ma_bias_20` | technical | `adj_close_t / rolling_mean(adj_close, 20) - 1` | higher_is_better | 20 / 20 | 20 | `4a86c8f2eab99e3e` |
| 13 | `ma_bias_5` | technical | `adj_close_t / rolling_mean(adj_close, 5) - 1` | higher_is_better | 5 / 5 | 5 | `4a10f38455487768` |
| 14 | `ma_bias_60` | technical | `adj_close_t / rolling_mean(adj_close, 60) - 1` | higher_is_better | 60 / 60 | 60 | `6ecddc48472480c3` |
| 15 | `max_drawdown_20` | volatility | `max_{i<=j in last 20 closes} (1 - P_j / P_i)` | lower_is_better | 20 / 20 | 20 | `6a0725b8c4310447` |
| 16 | `max_drawdown_60` | volatility | `max_{i<=j in last 60 closes} (1 - P_j / P_i)` | lower_is_better | 60 / 60 | 60 | `3462aac83ae27167` |
| 17 | `momentum_120` | momentum_reversal | `adj_close_t / adj_close_(t-120) - 1` | higher_is_better | 120 / 120 | 120 | `5af423f7be9d7aeb` |
| 18 | `momentum_12_1` | momentum_reversal | `adj_close_(t-20) / adj_close_(t-250) - 1` | higher_is_better | 250 / 250 | 250 | `727f7ffbcded07c7` |
| 19 | `momentum_20` | momentum_reversal | `adj_close_t / adj_close_(t-20) - 1` | higher_is_better | 20 / 20 | 20 | `1fc338060118bd43` |
| 20 | `momentum_250` | momentum_reversal | `adj_close_t / adj_close_(t-250) - 1` | higher_is_better | 250 / 250 | 250 | `10968b63a3a48d60` |
| 21 | `momentum_5` | momentum_reversal | `adj_close_t / adj_close_(t-5) - 1` | higher_is_better | 5 / 5 | 5 | `719e9d11c5afcbec` |
| 22 | `momentum_60` | momentum_reversal | `adj_close_t / adj_close_(t-60) - 1` | higher_is_better | 60 / 60 | 60 | `7c3ded1d80c0761a` |
| 23 | `overnight_return` | price_volume | `adj_open_t / adj_close_(t-1) - 1` | higher_is_better | 1 / 1 | 1 | `e784fc2005a7ef84` |
| 24 | `price_amount_corr_20` | price_volume | `corr(adj_close, amount, window=20)` | higher_is_better | 20 / 20 | 20 | `8ec9c7ec0325fc54` |
| 25 | `price_volume_corr_20` | price_volume | `corr(adj_close, volume, window=20)` | higher_is_better | 20 / 20 | 20 | `69593766f6c07c80` |
| 26 | `return_volume_corr_20` | price_volume | `corr(r_t, volume_t, window=20)` | higher_is_better | 20 / 21 | 20 | `feb841595b627bbb` |
| 27 | `reversal_10` | momentum_reversal | `-(adj_close_t / adj_close_(t-10) - 1)` | higher_is_better | 10 / 10 | 10 | `0cc0b84a263059ff` |
| 28 | `reversal_20` | momentum_reversal | `-(adj_close_t / adj_close_(t-20) - 1)` | higher_is_better | 20 / 20 | 20 | `a4627389062b7b9d` |
| 29 | `reversal_5` | momentum_reversal | `-(adj_close_t / adj_close_(t-5) - 1)` | higher_is_better | 5 / 5 | 5 | `6f8bfe1a0d2db289` |
| 30 | `reversal_60` | momentum_reversal | `-(adj_close_t / adj_close_(t-60) - 1)` | higher_is_better | 60 / 60 | 60 | `e58170c57b7daf61` |
| 31 | `rsi_14` | technical | `100 * mean(max(diff,0),14) / (mean(max(diff,0),14) + mean(max(-diff,0),14))` | higher_is_better | 14 / 15 | 14 | `5d0c8ee5292b0484` |
| 32 | `upside_volatility_20` | volatility | `sqrt(sum(max(r_t, 0)^2, window=20) / (n - 1))` | lower_is_better | 20 / 21 | 20 | `c06bed2b60f2b03d` |
| 33 | `volatility_20` | volatility | `rolling_std(adj_close_t / adj_close_(t-1) - 1, window=20, ddof=1)` | lower_is_better | 20 / 21 | 20 | `794028aca78dfa2a` |
| 34 | `volatility_5` | volatility | `rolling_std(adj_close_t / adj_close_(t-1) - 1, window=5, ddof=1)` | lower_is_better | 5 / 6 | 5 | `29d8d11343441396` |
| 35 | `volatility_60` | volatility | `rolling_std(adj_close_t / adj_close_(t-1) - 1, window=60, ddof=1)` | lower_is_better | 60 / 61 | 60 | `86535a9227185709` |
| 36 | `volume_ratio_20` | volume | `volume_t / mean(volume_(t-20)..volume_(t-1))` | higher_is_better | 20 / 21 | 20 | `d94f1d8d2ea0a0dd` |
| 37 | `volume_ratio_5` | volume | `volume_t / mean(volume_(t-5)..volume_(t-1))` | higher_is_better | 5 / 6 | 5 | `cf8bbabba342f7bd` |
| 38 | `volume_volatility_20` | volume | `rolling_std(volume, 20, ddof=1) / rolling_mean(volume, 20)` | lower_is_better | 20 / 20 | 20 | `f5699ad95a8058b7` |
| 39 | `zero_volume_ratio_20` | liquidity | `mean(1[volume_t <= 0], window=20)` | lower_is_better | 20 / 20 | 20 | `a6279b965bcb5747` |

## 3. Formulas, hypotheses, missing-value rules and limitations by family

### A. Momentum & reversal (`momentum_reversal`)
- `reversal_w = -(adj_close_t / adj_close_(t-w) - 1)` for w ∈ {5,10,20,60}.
- `momentum_w = adj_close_t / adj_close_(t-w) - 1` for w ∈ {5,20,60,120,250}.
- `momentum_12_1 = adj_close_(t-20) / adj_close_(t-250) - 1` (skip most recent
  20 trading observations; needs 251 rows).
- Observations: need the exact lag row (t−w in observations/trading days); if
  missing, the value is NaN. `min_observations` does not shorten the exact lag.
- Hypothesis: short-horizon overreaction / liquidity provision (reversal) vs
  underreaction / trend continuation (momentum). `reversal_w` is exactly
  `-momentum_w` for the same window — a direction-consistency test asserts it.
- Limit: extreme reversal scores are concentrated in distressed, low-price,
  high-volatility names; linear IC and extreme top-N portfolios can disagree.

### B. Volatility (`volatility`)
- `volatility_w`: sample std (ddof=1) of daily returns over w observations;
  requires w returns (lookback w+1). Windows 5/20/60.
- `downside_volatility_20` / `upside_volatility_20`:
  `sqrt(Σ min(r,0)² / (n−1))` / `sqrt(Σ max(r,0)² / (n−1))` over 20 returns.
- `amplitude_20`: mean `(adj_high_t − adj_low_t) / adj_close_(t−1)` over 20
  observations (lookback 21).
- `max_drawdown_w`: exact max peak-to-trough magnitude over trailing w closes:
  `max_{i≤j} (1 − P_j / P_i)` (non-negative; 0 if monotone up). Windows 20/60;
  computed with a sliding window (numpy) rather than a rolling max shortcut.
- Missing: any NULL return in a dense `trading_days` window reduces the count;
  min_observations controls minimum valid count.
- Hypothesis: low-volatility / downside-risk anomalies; limit: volatility is
  persistent and correlated with liquidity/size; max drawdown is path-dependent
  and sensitive to window length.

### C. Volume & liquidity (`volume`, `liquidity`)
- `volume_ratio_w` (w=5,20): `volume_t / mean(volume_{t-w..t-1})` (previous w
  observations excluding today, lookback w+1); null if average ≤ 0 or volume
  missing.
- `volume_volatility_20`: `std(volume, 20, ddof=1) / mean(volume, 20)`.
- `amount_mean_w` (w=5,20,60): mean raw CNY turnover amount over w observations
  (liquidity / size proxy).
- `amihud_20`: `mean(|r_t| / amount_t, 20) × 1e9` (price impact per CNY; amount
  must be >0; missing return skipped).
- `zero_volume_ratio_20`: fraction of last 20 valid observations with
  `volume <= 0` (suspension / carried-close rows; zero-volume rows remain valid
  bars in the prepared panel).
- Hypothesis: liquidity premium / attention; limitation: amount and volume are
  correlated with market cap and board; no historical free-float market cap is
  available for true size neutralisation.

### D. Price-volume relationship (`price_volume`)
- `price_volume_corr_20`: rolling Pearson corr(adjusted close, volume) over 20.
- `return_volume_corr_20`: rolling Pearson corr(daily return, volume) over 20
  returns (lookback 21).
- `price_amount_corr_20`: rolling Pearson corr(adjusted close, amount) over 20.
- `close_location_value`: `((close − low) − (high − close)) / (high − low)`,
  in [−1,1]; null if high == low (single bar).
- `overnight_return`: `adj_open_t / adj_close_(t−1) − 1` (single bar, lag 1).
- `intraday_return`: `close_t / open_t − 1` (scale-invariant; single bar).
- Missing: rolling correlations require at least `min_observations` (20) pairs
  with non-null values and non-zero variance; constant series → null.
- Hypothesis: volume-confirmed moves / intraday strength; limitation: single-bar
  factors (CLV/overnight/intraday) are noisy and high-turnover.

### E. Technical indicators (`technical`)
- `rsi_14`: Cutler's RSI using 14-period simple averages:
  `100·avg_gain/(avg_gain+avg_loss)` (50 if no movement); lookback 15;
  explicitly **not** Wilder's recursive smoothing (formula is exact and tested).
- `ma_bias_w` (5/20/60): `adj_close / mean(adj_close, w) − 1`.
- `bollinger_position_20`: `(adj_close − MA20) / (2·std20(ddof=1))` (0 at middle
  band, ±1 at bands); null if std=0.
- `atr_14`: mean true range over 14 observations on adjusted prices:
  `TR_t = max(adj_high − adj_low, |adj_high − prev_adj_close|,
  |adj_low − prev_adj_close|)`; lookback 15.
- `high_low_range_20`: mean `(adj_high − adj_low) / adj_close` over 20.
- Hypothesis: mean-reversion / risk / volatility proxies; limitation: technical
  indicators are transformations of momentum/volatility and highly correlated
  with those families (see correlation experiment).

## 4. Independent verification & tests

- Every one of the 39 factors is compared against an independent pure-Python
  reference implementation on synthetic OHLCV series
  (`tests/unit/test_factors_v3.py`), with exact date sets and values.
- Prefix invariance (no look-ahead) is tested for all 39 factors in both
  `valid_observations` and `trading_days` modes.
- Edge cases covered: empty frame, single symbol, constant prices (return
  factors 0, volatility 0, zero-variance correlations null), min_observations
  bounds, missing bars, stale windows.
- Window semantics tests: gap after suspension, `max_calendar_span`,
  `missing_policy=carry` + `max_staleness`, rolling window null handling,
  calendar requirement (`tests/unit/test_windows_preprocessing_v3.py`).

## 5. Limitations common to the library

- Only price/volume inputs are available; no fundamentals, historical market
  cap, industry classification, analyst data or intraday microstructure.
- ST status is historically covered only for Shenzhen in this warehouse; SH/BJ
  ST status is UNKNOWN (research mode keeps them, strict mode excludes them).
- Historical limit-pool data covers only recent dates; theoretical limit
  approximations are used in execution-aware returns.
- Parameter variants of one formula family are not independent alpha sources.
