# Random Selection Research — Monte Carlo Distribution, Percentiles & Costs

Data version `dv_aa0f5ec7e4e8`; window 2016-01-01 .. 2025-12-31; data
`/Users/zhiyutian/quantlab/data`; artifacts
`/Users/zhiyutian/quantlab/artifacts/experiments/phase3_1/`. Research stage:
**exploratory** (2016–2025 was already viewed in Phase 2). All numbers below are
real warehouse results from the full Phase 2 portfolio engine; no number is
synthetic. **Not investment advice.**

## 1. Design

`random_selection` draws 30 stocks uniformly without replacement from the
point-in-time investable universe at every weekly rebalance (last trading day
of ISO week close → next trading day open). The RNG is deterministic per
`(random_seed, signal_date)` (SeedSequence → PCG64 permutation); the seed is
persisted in each result record and config. Every run uses the same shared
warehouse data version, trading calendar, universe rules, initial capital
(100万元), equal weights, weekly schedule, commission 0.03% (min 5元),
5 bps adverse slippage per side, historical stamp/transfer fees, board lots,
T+1, 1% cash reserve, theoretical limit model, delisting settlement at last
close, and the engine's full accounting.

Monte Carlo runs: seeds `0..N-1`; checkpoints 10 / 100 / 1000 (the same seed
prefix at each checkpoint). The 1000-run target was executed as four contiguous
resumable shards (seeds 0–249, 250–499, 500–749, 750–999) with independent
accounts and checkpoint/NAV files; summaries merge all 1000 seeds.

**Critical interpretation warning:** the 1000 runs share the *same* 2016–2025
market history, the same universe and the same cost model. They are 1000
random-selection draws on one historical path — **not** 1000 independent market
histories. Empirical distributions and p-values describe sampling variation of
random selection within this single realized path only.

Empirical percentile of an active strategy = `100 × #{MC ≤ active}/N` (higher =
better; for max drawdown "closer to zero" is better). Finite-sample-corrected
one-sided empirical p-values (exchangeability, finite-sample form): active-worse
tail `p_worse = (#{MC ≤ active}+1)/(N+1)` (small means the active statistic is
significantly *worse* than random); active-better tail
`p_better = (#{MC ≥ active}+1)/(N+1)` (small means significantly *better*);
two-sided = `min(1, 2×min(p_worse, p_better))`. The rank `#MC < active + 1`
ranks from worst (1 = worst).

## 2. Commands

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab experiment monte-carlo --runs 1000 --shards 4 --shard 0   # shards 0..3
uv run quantlab experiment monte-carlo --runs 1000 --summary-only --save-representatives
uv run quantlab experiment status --json
```

Artifacts: `monte_carlo_s{0..3}of4/` (results.jsonl, nav/*.npy, nav_dates.json,
status.json), `mc_summary_{10,100,1000}.json`, `mc_results{,_10,_100,_1000}.parquet`,
`mc_nav_quantiles_{10,100,1000}.parquet`, `mc_active_percentiles{,_10,_100,_1000}.json`,
`mc_representatives.json`, full artifacts `artifacts/backtests/p31_mc_seed*` for
best/worst/median/p05/p95 seeds (saved separately).

## 3. Distribution of weekly random selection (1000 runs)

| Statistic | Cumulative return | Final NAV (CNY) | Annualised return | Sharpe | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Mean | −57.69% | 423,051 | −8.80% | −0.274 | −75.01% |
| Median | −59.15% | 408,453 | −9.06% | −0.274 | −75.58% |
| Std | 10.73% | — | 2.39% | 0.116 | 5.02% |
| Min | −82.94% | — | — | −0.714 | −88.11% |
| Max | −19.75% | — | — | +0.025 | −58.51% |
| 5% quantile | −72.71% | 272,897 | — | −0.464 | −82.52% |
| 25% quantile | −65.21% | 347,933 | — | −0.348 | −78.67% |
| 50% quantile | −59.15% | 408,453 | — | −0.274 | −75.58% |
| 75% quantile | −50.99% | 490,088 | — | −0.191 | −71.79% |
| 95% quantile | −37.25% | 627,538 | — | −0.080 | −65.68% |

Probability statistics (1000 runs; finite-sample formula `(count+1)/(N+1)` for
p-values):

| Event | Probability / count |
|---|---:|
| Profitable after 10 years (final NAV > 1,000,000) | **0.00%** (0/1000) |
| Beat CSI500 price index | 0.00% (0/1000) |
| Beat gross equal-weight universe | 0.00% (0/1000) |
| Loss worse than 50% | **77.70%** (777/1000) |
| Loss worse than 90% | 0.00% (0/1000) |

Checkpoint convergence (same seed prefixes 0..N-1):

| N | Mean cumulative | Median cumulative | Mean final NAV | Profit probability | Loss > 50% |
|---:|---:|---:|---:|---:|---:|
| 10 | −57.10% | −60.56% | 429,019 | 0.00% | 90.00% |
| 100 | −57.46% | −60.13% | 425,354 | 0.00% | 78.00% |
| 1000 | −57.69% | −59.15% | 423,051 | 0.00% | 77.70% |

Smoke (10), basic validation (100) and formal target (1000) are consistent;
the spread narrows around a strongly negative mean as N grows.

## 4. Why is weekly random selection so negative?

The same random picks held with **buy-and-hold** (20 seeds, only initial trades
plus delisting settlement) earned **+3.35%** cumulative (mean; Sharpe +0.120,
max drawdown −48.09%, costs only 0.10% of average NAV, annualised turnover
0.12×), whereas weekly re-randomisation is −57.69% on average with annualised
turnover ≈95× and costs ≈128% of average NAV. Nearly all of the gap is the
mechanical cost and turnover of replacing almost the entire 30-name basket
every week: random picks overlap ~0.24 names on average between weeks, so
one-way turnover is ~99%, incurring commission (3 bps, min 5元), sell stamp duty
(10 bps before 2023-08-28, 5 bps after), transfer fee and 2×5 bps slippage on
almost the full portfolio every week: ≈13%/yr proportional cost plus minimum
commission/lot frictions. The gross equal-weight universe benchmark (K) earned
+55.85% cumulative at zero cost (Sharpe 0.311) over the same period — consistent
with random selection having approximately the same gross return as the broad
equal-weight market but bearing full rebalancing costs.

This is a design observation about high-turnover strategies, not evidence that
"random" is inherently bad or that any active strategy is good: buy-and-hold and
low-turnover active strategies also benefit.

## 5. Active strategy positions in the random distribution

(Main trading_days window; mean for multi-seed strategies; percentile higher =
better.)

| Strategy | Cumulative | Sharpe | Max DD | Cum. percentile | Sharpe pct | MDD pct | Excess vs random mean | p_worse (active 差于随机) | p_better (active 优于随机) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A Extreme Reversal | −87.14% | −0.623 | −90.41% | **0.0%** | 0.3% | 0.0% | −29.44 pp | 0.0010 | 1.0000 |
| B Extreme Momentum | −98.65% | −2.206 | −98.67% | **0.0%** | 0.0% | 0.0% | −40.96 pp | 0.0010 | 1.0000 |
| C Moderate Reversal 1 (rank 31–100, 10-seed mean) | −21.19% | +0.051 | −70.94% | **99.9%** | 100.0% | 78.9% | +36.50 pp | 0.9990 | 0.0020 |
| C_band moderate whole band (rank 31–100 EW) | −11.64% | +0.084 | −67.43% | 100.0% | 100.0% | 92.2% | +46.05 pp | 1.0000 | 0.0010 |
| D Moderate Reversal 2 (101–300) | −28.67% | −0.004 | −70.82% | 98.7% | 99.3% | 79.1% | +29.03 pp | 0.9870 | 0.0140 |
| D_band | −51.50% | −0.302 | −67.53% | 73.9% | 41.9% | 92.0% | +6.20 pp | 0.7393 | 0.2617 |
| E Moderate Reversal 3 (301–500) | −31.14% | −0.019 | −68.05% | 98.3% | 98.8% | 90.5% | +26.56 pp | 0.9830 | 0.0180 |
| E_band | −68.80% | −0.615 | −73.59% | 13.6% | 0.3% | 64.5% | −11.11 pp | 0.1369 | 0.8641 |
| F Low Volatility | −35.89% | −0.307 | −53.41% | 96.1% | 40.0% | 100.0% | +21.80 pp | 0.9610 | 0.0400 |
| G High Volatility | −97.17% | −1.341 | −97.46% | 0.0% | 0.0% | 0.0% | −39.48 pp | 0.0010 | 1.0000 |
| H Low Liquidity* | +318.73% | +0.798 | −46.10% | 100.0% | 100.0% | 100.0% | +376.42 pp | 1.0000 | 0.0010 |
| I High Liquidity | −79.13% | −0.584 | −82.40% | 0.6% | 0.7% | 5.5% | −21.44 pp | 0.0070 | 0.9940 |
| J Random Selection (seed 0) | −68.16% | −0.396 | −80.77% | 15.6% | 14.5% | 11.7% | −10.47 pp | 0.1568 | 0.8452 |
| M Random Buy & Hold (20-seed mean) | +3.35% | +0.120 | −48.09% | 100.0% | 100.0% | 100.0% | +61.05 pp | 1.0000 | 0.0010 |

\* H Low Liquidity has severe capacity/ST/microcap caveats (no market impact,
historical SH/BJ ST unknown, 90 of 991 selected symbols later delisted, many
current ST/*ST names; see `docs/NEGATIVE_ALPHA_RESEARCH.md` and report §18/20).
Its stress tests remain positive mechanically, but this is not real capacity.

Reading the table:

- The frozen Phase 2 extreme strategy (valid_observations −97.89%) and the
  uniform trading_days Extreme Reversal (−87.14%) and Extreme Momentum (−98.65%)
  are **below every one of the 1000 random draws** (percentile 0.0%, worst rank
  1/1000, p_worse = (0+1)/(1000+1) = 0.001). Their
  losses are not merely "random + costs": they are significantly worse than
  random selection in this historical path.
- High Volatility and High Liquidity are also significantly worse than random;
  they cluster in the extreme tail.
- Moderate reversal bands, Low Volatility and Random Buy-and-Hold are
  significantly **above** the random mean, despite many still losing money in
  absolute terms. This is because the random benchmark itself pays ~13%/yr of
  weekly full-turnover costs. Being "better than random" therefore does not
  imply profitability.
- Max drawdown percentile is close to 100% for low-volatility (its drawdown is
  much shallower than random) even though its cumulative return is negative;
  Sharpe and cumulative percentiles tell a different (and worse) story.
- Seed 0 (J) is 15.6th percentile: a single random seed can be unlucky; the
  distribution and percentiles, not one seed, are the proper benchmark.
- All p-values are within one shared market path; do not treat them as
  independent-sample significance tests.

## 6. Representative and extreme runs

Full orders, positions, NAV, trades and corporate actions are saved for seeds
selected from the 1000-run distribution: worst cumulative, 5th percentile,
median, 95th percentile and best cumulative (`mc_representatives.json`,
run ids `p31_mc_seed*_{worst,p05,median,p95,best}`, under
`artifacts/backtests/`). All 1000 runs retain compact NAV arrays
(`monte_carlo_s*of4/nav/mc_seed_XXXX.npy`) and a JSONL record with full
replayable config, config hash, data version and timing.

## 7. Random selection style exposure

(Computed from the representative seed-0 artifact at signal dates; see
`random_style_exposure.json` written by the regimes group and report §23.)

Random selection draws uniformly from the eligible universe, so its style
exposure tracks the universe composition (low-price, low-liquidity, small-cap
proxies are over-represented relative to a cap-weighted index simply because
they are numerous in the equal-weight eligible pool). Historical free-float
market cap and industry classification are unavailable, so size/industry
neutralisation and exact style attribution cannot be computed.

## 8. Limitations

- 1000 draws share one 2016–2025 path, one universe and one cost model;
  percentiles measure sampling variation, not multiple market regimes.
- No market-cap/industry history; no capacity/market-impact model.
- Board lots, minimum commission and 1% cash reserve cause random weekly
  portfolios to be under-invested and penalise small NAV; all strategies share
  those constraints.
- The equal-weight benchmark and random draw both trade at next open with
  theoretical price limits; recorded limit-pool history is unavailable.
- Exploratory only; not investment advice or a claim about future returns.
