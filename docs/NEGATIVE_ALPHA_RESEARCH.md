# Negative Alpha Research — Extreme Ranks, Moderate Reversal, Low Volatility, Liquidity & Risk Filters

Data version `dv_aa0f5ec7e4e8`; window 2016-01-01 .. 2025-12-31; real warehouse
`/Users/zhiyutian/quantlab/data`; artifacts
`/Users/zhiyutian/quantlab/artifacts/experiments/phase3_1/`. Research stage:
**exploratory** (2016–2025 already viewed in Phase 2). All numbers are real
engine/research outputs; no synthetic values. **Not investment advice.**

## 1. Research questions

1. Does the 20-trading-day return ranking have a nonlinear relation to future
   returns (inverted-U / U / extreme-tail failure / intermediate advantage)?
2. Do extreme losers keep falling (negative alpha) and do extreme gainers
   continue (momentum) or reverse?
3. Do moderate losers (rank 31–100 / 101–300 / 301–500) show better reversal
   returns than the extreme tail?
4. Can extremes/quality filters act as point-in-time negative-alpha risk
   filters for random, low-vol, momentum, moderate-reversal and equal-weight
   portfolios, and is the effect stable across years?

All hypotheses were pre-registered in `configs/experiments/phase3_1.yaml` with
no directional prior.

## 2. Rank–return relation (research layer)

Signal: trailing 20-trading-day return (rank 1 = largest past decline, rank N =
largest past gain); `reversal_20` is the negative of that return. Research
layer uses SH+SZ, frozen PIT universe filters (listing ≥250, known ST excluded,
tradable/missing-bar excluded, factor valid), 5-day horizon unless stated.
`execution_aware` labels enter at the next open, exit at close t+h, charge
proportional costs and mark untradable exits at the target/last close; they are
evaluation labels, not portfolio backtests. `complete_case` drops missing
outcomes; missing-as-cash puts 0 return for missing/untradable positions.

**Convention warning (important, quantified in `EXECUTION_GAP_ANALYSIS.md`):**
the ISO-weekly research label (Friday signal → Monday open entry → Friday close
exit, h=5) has **no weekend overnight exposure**. Extreme losers tend to gap
down from Friday close to Monday open (mean −0.43%/week for Phase 2 Top30).
Therefore weekly-label mean returns are systematically optimistic for extreme
losers; the non-overlapping stride schedule in these tables (every 5 trading
days starting at the first window day, i.e. Monday signals → Tuesday open →
next Monday close) does include one weekend gap per holding period and is shown
as the annualised portfolio column. Both are reported; full-engine numbers
(section 5) are the tradable reference.

### 2.1 Decile/quantile group curves (5-day horizon, trading_days)

10 equal-count groups, group 1 = largest 20-day losers, group 10 = largest
20-day gainers; mean execution-aware return (finite observations), non-overlap
stride annualised return and Sharpe:

| Group | Mean 5d exec | Stride annualised | Stride Sharpe | Max drawdown |
|---:|---:|---:|---:|---:|
| 1 (跌最大) | +0.158% | −0.99% | 0.112 | −58.8% |
| 2 | +0.075% | −1.69% | 0.075 | −74.7% |
| 3 | +0.083% | +0.03% | 0.134 | −79.2% |
| 4 | +0.095% | +0.17% | 0.136 | −81.7% |
| 5 | +0.086% | +0.55% | 0.149 | −82.7% |
| 6 | +0.108% | +0.74% | 0.156 | −82.3% |
| 7 | +0.070% | +1.81% | 0.197 | −83.2% |
| 8 | +0.038% | −1.12% | 0.078 | −83.1% |
| 9 | −0.096% | −7.27% | −0.177 | −82.0% |
| 10 (涨最大) | −0.527% | −24.47% | −0.870 | −81.8% |

Shape across group counts (Spearman group-index vs mean return, trading_days,
h=5): 10 groups **−0.770**; 20 groups **−0.764**; 50 groups **−0.701**; 100
groups **−0.689** (valid_observations: −0.794 / −0.741 / −0.652 / −0.618).
Classification: **mostly monotonic down with a gainer-tail crash** (peak group
1, trough last group at every group count). Broadly, past losers outperformed
past gainers over 2016–2025 — the same broad reversal sign as the positive
`reversal_20` IC — but the relation is **not linear at the extreme tails**:

- The strongest negative is at the **biggest-gainer extreme** (group 10:
  −0.53%/5d; Top 10 gainers: −1.28%/5d).
- Within the loser extreme, the **very top 10 losers fail** (next table), even
  though the whole loser decile (ranks 1–~370) is the best decile on average.
- The broad middle (groups 3–8) is mildly positive (+0.04% to +0.11%/5d), i.e.
  a fine-band **inverted-U relative to the two extreme Top-N tails**, but not
  a middle-peak inversion relative to the loser decile.
- U-shaped extreme behaviour: both Top 10 losers and Top 10 gainers have
  **negative** 5-day forward returns while ranks 100–500 losers are positive.
- Window sensitivity: with the Phase 3.1 research default calendar-span cap
  (`ceil(1.6×20)+20 = 52` days) `valid_observations` is very close to
  `trading_days`: Top 10 losers −0.391%/5d vs −0.372%, Top 30 +0.057% vs
  +0.050%, Top 100 +0.162% vs +0.166%, Top 10 gainers −1.217% vs −1.284%;
  future-delisted ratio Top 10 losers 0.391% in both. The **uncapped** legacy
  `valid_observations` semantics (kept only for the frozen Phase 2 replication)
  admitted suspended/resumed names with stale pre-suspension windows into the
  tail (Phase 3: Top 10 losers −1.09%, future-delisted 1.27%), which motivated
  the span-cap fix in the independent review.

### 2.2 Extreme Top-N bands (research layer, trading_days, 5-day horizon)

| Band | Mean 5d exec (finite) | Mean 5d (missing as cash) | Stride annualised | Sharpe | Max DD | Vol | Future delisted (post-hoc) | Future no-bar | 1-way turnover | Est. annual cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 跌幅最大 Top10 | **−0.372%** | −0.370% | −25.49% | −0.556 | −97.2% | 39.2% | 0.391% | 2.27% | 67.2% | 8.49% |
| Top30 | +0.050% | +0.049% | −11.62% | −0.192 | −86.3% | 34.2% | 0.150% | 1.30% | 66.2% | 8.37% |
| Top50 | +0.145% | +0.145% | −6.54% | −0.040 | −75.7% | 33.1% | 0.090% | 1.00% | 65.4% | 8.27% |
| Top100 | +0.166% | +0.166% | −2.85% | +0.064 | −71.6% | 31.5% | 0.045% | 0.70% | 62.4% | 7.89% |
| Top200 | +0.148% | +0.148% | −1.13% | +0.111 | −66.0% | 30.1% | 0.024% | 0.52% | 57.6% | 7.28% |
| Top300 | +0.145% | +0.145% | −1.54% | +0.094 | −66.3% | 29.5% | 0.016% | 0.45% | 53.7% | 6.78% |
| Top500 | +0.113% | +0.113% | −1.28% | +0.098 | −65.0% | 28.8% | 0.010% | 0.41% | 47.8% | 6.03% |
| 涨幅最大 Top10 | **−1.284%** | −1.276% | −58.70% | −1.351 | −100.0% | 54.1% | 0.000% | 1.49% | 60.4% | 7.67% |
| Top30 | −1.280% | −1.274% | −51.16% | −1.517 | −99.9% | 41.2% | 0.000% | 0.96% | 56.1% | 7.12% |
| Top50 | −1.110% | −1.107% | −45.75% | −1.453 | −99.8% | 37.1% | 0.004% | 0.77% | 54.6% | 6.93% |
| Top100 | −0.938% | −0.935% | −39.25% | −1.348 | −99.3% | 32.8% | 0.004% | 0.68% | 52.1% | 6.61% |
| Top200 | −0.735% | −0.733% | −31.90% | −1.145 | −97.9% | 29.6% | 0.003% | 0.62% | 48.5% | 6.14% |
| Top300 | −0.607% | −0.605% | −27.01% | −0.965 | −95.9% | 28.3% | 0.002% | 0.57% | 45.8% | 5.80% |
| Top500 | −0.455% | −0.454% | −21.22% | −0.748 | −91.5% | 27.0% | 0.002% | 0.52% | 41.6% | 5.25% |

Observations:

- **Extreme losers (Top 10) keep falling** at 5/10/20 days: mean 5d −0.37%,
  10d −0.57%, 20d −0.86% (exec finite); the loser tail is dominated by cheap,
  volatile, ST-unknown/delisting/suspension names (future delisted 0.391% for
  Top10 vs 0.010% for Top500; future no-bar 2.27% vs 0.41%). The annualised
  stride −25% and engine −99% show that even a positive weekly mean at Top30
  is illusory once weekend gaps, missing exits and costs are included.
- **Extreme gainers (Top 10) show 1-day intraday continuation (+0.985%) but
  strong reversal at 5/10/20 days** (−1.28% / −2.23% / −3.42%); annualised
  stride −58.7%. There is **no weekly/monthly momentum** in the extreme gainer
  tail over 2016–2025; chasing the biggest 20-day gainers lost heavily in the
  full engine (−98.65% cumulative, Top10 −99.51%).
- **Moderate loser bands (Top100–Top500) are the least bad research bands**
  (5-day +0.11% to +0.17%; stride Sharpe ≈ 0.06–0.11), but after full engine
  costs/lots none of the bands is profitable at 1M (section 5). Note the
  research-layer estimated cost drag (6–8%/yr) is still optimistic relative to
  the engine's minimum commission and lot/cash drag.
- **Horizon term structure of extreme gainers** (trading_days, exec finite):
  Top10 1d +0.985% → 5d −1.284% → 10d −2.229% → 20d −3.415%; Top30 1d +0.740%
  → 5d −1.280% → 10d −2.025% → 20d −2.658%. Extreme losers Top10: 1d +0.052% →
  5d −0.372% → 10d −0.574% → 20d −0.858%. Losers Top100: 1d −0.011% → 5d
  +0.166% → 10d +0.349% → 20d +0.738%. So negative alpha is horizon-dependent:
  extreme losers fail at longer horizons; extreme gainers mean-revert strongly
  after day 1.
- valid_observations sensitivity (5d, span cap 52): losers Top10 −0.391%
  (delist 0.391%, nobar 2.29%) vs trading_days −0.372% (0.391%, 2.27%);
  losers Top30 +0.057% vs +0.050%; gainers Top10 −1.217% vs −1.284%. Uncapped
  legacy valid_observations (frozen Phase 2 replication only) had a much worse
  tail (Top10 −1.09%, delist 1.27%) due to stale resumption windows. Full curves
  are in `rank_research.parquet` / report §14–15.

### 2.3 Nonlinearity summary

`nonlinearity.json`: for every group count (10/20/50/100) and window mode the
5-day shape is `mostly_monotonic_down_gainer_tail_crash` with Spearman
−0.62..−0.79, peak group 1–3 and trough last group. The fine-grained extreme
bands reveal the non-monotonic tails: extreme losers Top10 and extreme gainers
Top10–Top30 are negative while broad middle/loser bands are mildly positive.
The previous Phase 3 description ("inverted-U") was based on `valid_observations`
+ extreme-tail analysis; the corrected full-rank curves here show that the
dominant pattern is **broad reversal with gainer-tail crash and loser-extreme
failure**, not a middle-peaked inverted U across deciles.

## 3. Main strategy comparison (full engine, trading_days)

All strategies: SH+SZ, listing ≥250, 30 equal weight, weekly, 100万元, costs as
in §统一条件 of the report; 10 seeds for moderate bands and 20 seeds for random
buy-and-hold; see `strategies_summary.json` for full metrics/seed ranges.

| ID | Strategy | Cum | Ann | Sharpe | Max DD | Cost/avg NAV | Turnover | Random pct |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A | Extreme Reversal | −87.14% | −19.16% | −0.623 | −90.41% | 82.2% | 59.4× | 0.0% |
| B | Extreme Momentum | −98.65% | −36.02% | −2.206 | −98.67% | 84.5% | 48.0× | 0.0% |
| C | Moderate Reversal 1 (rank 31–100, random 30, 10 seeds) | −21.19% | −2.63% | +0.051 | −70.94% | 108.1% | 87.4× | 99.9% |
| C_band | rank 31–100 whole band EW | −11.64% | −1.28% | +0.084 | −67.43% | 104.1% | 71.0× | 100.0% |
| D | Moderate Reversal 2 (101–300, random 30) | −28.67% | −3.69% | −0.004 | −70.82% | 115.4% | 92.9× | 98.7% |
| E | Moderate Reversal 3 (301–500, random 30) | −31.14% | −3.88% | −0.019 | −68.05% | 117.1% | 95.2× | 98.3% |
| F | Low Volatility | −35.89% | −4.51% | −0.307 | −53.41% | 45.5% | 35.6× | 96.1% |
| G | High Volatility | −97.17% | −30.91% | −1.341 | −97.46% | 61.3% | 35.2× | 0.0% |
| H | Low Liquidity | +318.73% | +16.01% | +0.798 | −46.10% | 26.0% | 20.3× | 100.0% |
| I | High Liquidity | −79.13% | −15.00% | −0.584 | −82.40% | 21.5% | 13.8× | 0.6% |
| J | Random Selection (seed 0) | −68.16% | −11.19% | −0.396 | −80.77% | 127.6% | 94.9× | 15.6% |
| K | Equal Weight Universe (gross) | +55.85% | +4.71% | +0.311 | −49.81% | 0 | — | — |
| L | CSI500 Price Index | −1.97% | −0.21% | +0.104 | −47.23% | 0 | — | — |
| M | Random Buy & Hold (20 seeds mean) | +3.35% | +0.26% | +0.120 | −48.09% | 0.1% | 0.12× | 100.0% |

Key readings:

- Extreme Reversal: only 2019 was positive (1/10 years); cumulative −87.14%
  (frozen valid_observations −97.89%); average 29.1 positions and 10.6% cash;
  costs 82.2% of average NAV; 60 delisting settlements; 1,888 rejected orders
  (1,067 missing-bar sells, 130 limit-down sells, 595 insufficient-cash buys).
- Extreme Momentum: 0/10 positive years, average only 12.8 positions and 63.4%
  cash as NAV collapses; −98.65%.
- Moderate reversal 1 (rank 31–100): best active reversal-risk profile
  (Sharpe +0.051, 5.3/10 positive years, 10-seed cumulative range
  −48.79%…+5.70%), and whole-band equal weight −11.64% with Sharpe 0.084;
  D/E slightly worse; whole bands with 160–200 names suffer 34–38% cash drag
  and 150–182% cost/avg NAV at 1M (board lots + minimum commission).
- Low Volatility F: 5/10 positive years, max drawdown −53.41% (best risk of
  the non-liquidity strategies), but cumulative −35.89% (Sharpe −0.307). It
  does not provide positive absolute alpha in 2016–2025 with full costs, though
  it strongly reduces drawdowns and beats random selection's Sharpe
  distribution (Sharpe percentile 40%, drawdown percentile 100%).
- Random buy-and-hold M: +3.35% mean over 20 seeds (+11.16% seed 0), Sharpe
  +0.120, confirming that the weekly random loss is dominated by turnover/cost,
  not by stock selection.
- H Low Liquidity is the only active strategy with large positive cumulative
  return, but it is a microcap/illiquidity/ST-proxy strategy with severe
  capacity caveats (section 4).
- Window sensitivity: under the Phase 3.1 span cap (52 days) valid_observations
  is close to trading_days: A −86.38% vs −87.14%, B −98.65% vs −98.65%,
  C −17.08% vs −21.19%, C_band −17.76% vs −11.64%, D −22.70% vs −28.67%,
  E −34.52% vs −31.14%, F −35.96% vs −35.89%, G −97.20% vs −97.17%,
  H +320.56% vs +318.73%, I −80.00% vs −79.13%; J/M/K/L identical (no factor
  window). The frozen Phase 2 replication keeps the legacy uncapped
  valid_observations and stays −97.89%; the uncapped window's extra loss was
  concentrated in names with long missing/stale bars in the loser tail (§2.2).

### 3.1 Low Liquidity (H) composition and capacity stress tests

H selects the 30 lowest trailing-20-day average-amount names each week. In the
full artifact: average selected daily amount ≈10.7M CNY (median 7.2M, min
0.04M), median price 9.85 (range 0.12–87.2); 991 distinct symbols selected;
90 of them later delisted; 51 currently named ST/*ST; board mix 616 main/163
ChiNext/122 STAR. Yearly returns: 2016 +35.4%, 2017 −19.4%, 2018 −13.7%,
2019 +31.8%, 2020 +8.7%, 2021 +55.5%, 2022 −5.2%, 2023 +27.6%, 2024 +0.1%,
2025 +64.9% (7/10 positive). Delisting settlements 26, realized P&L −150,321
CNY, proceeds 1,384,607 CNY. Engine costs 451,562 CNY (26.0% of avg NAV),
turnover 20.3×/yr.

Supplemental stress tests (`low_liquidity_supplemental.json`, all trading_days,
2016–2025, single-variable changes; exploratory):

| Variant | Cum | Ann | Sharpe | Max DD | Avg pos | Avg cash | Liq reduced/rejected orders |
|---|---:|---:|---:|---:|---:|---:|---:|
| Base (open_full) | +318.73% | +16.01% | +0.798 | −46.10% | 30.5 | 1.3% | 0 / 0 |
| Exclude price < 2 | +346.53% | +16.79% | +0.818 | — | 30.4 | 1.4% | 0 / 0 |
| Exclude price < 5 | +306.81% | +15.66% | +0.754 | — | 30.4 | 1.5% | 0 / 0 |
| Strict ST (unknown excluded → SZ-covered only) | +358.23% | +17.10% | +0.771 | — | 30.4 | 1.7% | 0 / 0 |
| Exclude bottom 5% liquidity first | +114.63% | +8.24% | +0.450 | — | 30.4 | 1.7% | 0 / 0 |
| Exclude recent gap 20d | +318.73% | +16.01% | +0.798 | — | 30.5 | 1.3% | 0 / 0 (trading_days requires 20 bars) |
| Prior-day volume 10% cap, 1M | +330.80% | +16.35% | +0.812 | −46.10% | 30.5 | 1.3% | 10 / 0 |
| Prior-day volume 1% cap, 1M | +393.74% | +18.01% | +0.882 | — | 31.0 | 2.5% | 1,205 / 0 |
| 100M + 10% volume cap | +267.40% | +14.45% | +0.843 | −37.62% | 39.2 | 20.9% | 13,375 / 0 |
| 100M + 1% volume cap | +90.33% | +6.90% | +0.966 | — | 44.6 | 70.1% | 21,852 / 1 |

Interpretation: the low-liquidity/small-cap segment earned a large in-sample
return over 2016–2025 (also under mechanical price/ST/liquidity filters). It is
not a clean, capacity-validated alpha: (1) many selected names are illiquid
microcaps / ST / shell-like; (2) historical SH/BJ ST status is unavailable, so
"ST exposure" cannot be controlled cleanly in research mode (strict mode shrinks
to SZ-covered names and is still positive); (3) the engine uses fixed 5 bps
slippage and a prior-day-volume participation cap, **not** market impact,
bid-ask spread widening or order-book depth; even 1% participation at 100M
leaves 70% cash and only +6.9%/yr; (4) 90 selected symbols later delisted and
delisting settlement is at last close (0% haircut); (5) 2016–2025 is exploratory
and A-share microcap/ST regimes can change. Treat H as a hypothesis for Phase
3.5 (capacity/impact model, historical SH/BJ ST, price-limit/spread data), not
as an investable result.

## 4. Other style families

- **Low volatility**: cumulative −35.89% but smallest drawdown among main
  strategies (−53.4%) and 5/10 positive years; regime analysis (report §9/§20
  and `regimes.json`) separates PIT bull/bear/high-vol/low-vol months. Its
  relative advantage is risk reduction (random drawdown percentile 100%),
  not positive alpha; it does not beat the gross equal-weight benchmark K
  (+55.85%).
- **High volatility**: −97.17% (0/10 positive years), average 19.6 positions
  and 43% cash; high-volatility stocks are not rewarded and compound drawdowns
  are catastrophic.
- **Liquidity**: Low Liquidity H positive (section 3.1); High Liquidity I
  −79.13% (0.6th random percentile). Illiquidity is a large in-sample return
  dimension; high-liquidity large caps lagged equal-weight/small caps over
  2016–2025.
- **Random selection / buy-and-hold**: see `RANDOM_SELECTION_RESEARCH.md`.

## 5. Full engine rank–return validation

Full engine portfolios for all 10/20/50/100 groups and Top-N loser/gainer bands
(both window modes; 388 runs, `rank_engine.parquet`). Because 1M capital cannot
efficiently hold 100–500 names under 100-share lots and minimum commission,
these engine group portfolios are heavily affected by cash drag and cost ratios;
they are **investability/friction checks**, not a clean ranking signal. For
trading_days:

| Band (losers) | Cum | Ann | Sharpe | Avg pos | Turnover | Total costs | Delist settlements |
|---|---:|---:|---:|---:|---:|---:|---:|
| Top10 | −99.37% | −40.90% | −1.586 | 9.0 | 58.0× | 265,055 | 51 |
| Top30 | −87.14% | −19.16% | −0.623 | 29.1 | 59.4× | 406,961 | 60 |
| Top50 | −71.25% | −12.13% | −0.361 | 48.2 | 57.2× | 463,324 | 63 |
| Top100 | −44.34% | −5.90% | −0.124 | 93.5 | 52.7× | 615,468 | 66 |
| Top200 | −38.18% | −4.86% | −0.140 | 168.1 | 41.7× | 746,542 | 72 |
| Top300 | −45.31% | −6.07% | −0.279 | 216.8 | 33.2× | 789,206 | 76 |
| Top500 | −48.22% | −6.60% | −0.491 | 269.6 | 21.7× | 783,698 | 79 |

| Band (gainers) | Cum | Ann | Sharpe | Avg pos | Turnover | Total costs | Delist |
|---|---:|---:|---:|---:|---:|---:|---:|
| Top10 | −99.51% | −42.42% | −1.816 | 4.5 | 55.8× | 65,543 | 1 |
| Top30 | −98.65% | −36.02% | −2.206 | 12.8 | 48.0× | 91,187 | 1 |
| Top100 | −95.40% | −27.33% | −2.211 | 41.2 | 32.2× | 168,864 | 2 |
| Top300 | −84.92% | −17.81% | −1.979 | 107.0 | 18.1× | 315,933 | 5 |
| Top500 | −74.96% | −13.38% | −1.921 | 148.3 | 12.6× | 385,206 | 7 |

10-group engine portfolios: group 1 (biggest losers decile) best at −49.34%
(Sharpe −0.354, 220 positions), groups 2–9 −74.7% to −83.2%, group 10 −81.8%
(Sharpe −1.798); 20/50/100-group portfolios are similarly negative because
weekly trading of 150–370 names at 1M incurs min commission and cash drag.
Engine and research-layer directions agree in the gross ordering (loser decile
better than gainer decile; extreme gainers worst; extreme loser Top10 worst in
loser family), but full-engine *absolute* returns are dominated by frictions;
tradable conclusions must use the engine, while research-layer curves diagnose
the ranking shape.

## 6. Risk filters (Group 4)

Paired design: random / moderate-reversal strategies use 5 paired fixed seeds and the same seeded permutation (filter = restriction of the same random order); deterministic strategies are single-pair. All filters are PIT signal-date information only; no future delisting/ST. The full 13-filter × 6-strategy tables are in `filters_runs.parquet` / `filters_summary.parquet` / report §20. Key results (trading_days; EW universe is gross benchmark):

| 策略 | 过滤器 | 基准年化 | 过滤后年化 | Δ年化 | 基准Sharpe | 过滤后Sharpe | ΔSharpe | Δ最大回撤 | 基准平均可选 | 过滤后平均可选 | 过滤后平均持仓 | 过滤后换手 | 退市结算 | 种子改善数 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| random_selection | F2 | -7.83% | -7.79% | 0.04% | -0.231 | -0.230 | 0.001 | -0.19% | 3749 | 3719 | 29.9 | 95.5 | 0.8 | 3/5 |
| random_selection | F5 | -7.83% | -8.09% | -0.26% | -0.231 | -0.247 | -0.017 | -0.52% | 3749 | 3564 | 29.9 | 95.5 | 1.0 | 1/5 |
| random_selection | F6 | -7.83% | -8.48% | -0.65% | -0.231 | -0.269 | -0.039 | -1.09% | 3749 | 3377 | 29.9 | 95.5 | 1.0 | 1/5 |
| random_selection | R1 | -7.83% | -7.01% | 0.81% | -0.231 | -0.193 | 0.038 | 1.83% | 3749 | 3695 | 30.0 | 95.7 | 0.2 | 5/5 |
| random_selection | R2 | -7.83% | -6.84% | 0.98% | -0.231 | -0.185 | 0.046 | 2.26% | 3749 | 3647 | 29.9 | 96.1 | 0.2 | 5/5 |
| random_selection | R5 | -7.83% | -7.85% | -0.02% | -0.231 | -0.230 | 0.001 | 0.20% | 3749 | 3718 | 29.9 | 95.4 | 0.0 | 2/5 |
| random_selection | R6 | -7.83% | -9.03% | -1.21% | -0.231 | -0.287 | -0.057 | -1.05% | 3749 | 3176 | 29.8 | 94.1 | 0.0 | 0/5 |
| random_selection | R7 | -7.83% | -8.57% | -0.74% | -0.231 | -0.269 | -0.039 | -1.35% | 3749 | 3726 | 29.9 | 95.3 | 0.6 | 0/5 |
| low_volatility | F2 | -4.51% | -4.03% | 0.47% | -0.307 | -0.266 | 0.040 | 1.63% | 3749 | 3719 | 30.3 | 35.6 | 0.0 | 1/1 |
| low_volatility | F5 | -4.51% | -4.23% | 0.28% | -0.307 | -0.279 | 0.028 | 1.63% | 3749 | 3564 | 30.2 | 36.0 | 0.0 | 1/1 |
| low_volatility | F6 | -4.51% | -4.33% | 0.18% | -0.307 | -0.282 | 0.025 | 2.74% | 3749 | 3377 | 30.2 | 36.9 | 0.0 | 1/1 |
| low_volatility | R1 | -4.51% | -4.51% | 0.00% | -0.307 | -0.307 | 0.000 | 0.00% | 3749 | 3695 | 30.3 | 35.5 | 6.0 | 0/1 |
| low_volatility | R2 | -4.51% | -3.63% | 0.88% | -0.307 | -0.233 | 0.073 | 4.28% | 3749 | 3647 | 30.4 | 35.6 | 4.0 | 1/1 |
| low_volatility | R5 | -4.51% | -4.18% | 0.33% | -0.307 | -0.279 | 0.028 | 1.32% | 3749 | 3718 | 30.3 | 35.6 | 0.0 | 1/1 |
| low_volatility | R6 | -4.51% | -3.11% | 1.39% | -0.307 | -0.178 | 0.128 | 1.58% | 3749 | 3176 | 30.3 | 37.4 | 0.0 | 1/1 |
| low_volatility | R7 | -4.51% | -4.06% | 0.45% | -0.307 | -0.269 | 0.038 | 1.73% | 3749 | 3726 | 30.3 | 35.6 | 0.0 | 1/1 |
| extreme_momentum | F2 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3719 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | F5 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3564 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | F6 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3377 | 12.8 | 48.0 | 1.0 | 0/1 |
| extreme_momentum | R1 | -36.02% | -35.95% | 0.07% | -2.206 | -2.256 | -0.049 | 0.01% | 3749 | 3695 | 12.7 | 47.7 | 1.0 | 1/1 |
| extreme_momentum | R2 | -36.02% | -36.00% | 0.02% | -2.206 | -2.213 | -0.007 | -0.00% | 3749 | 3647 | 13.1 | 46.7 | 0.0 | 1/1 |
| extreme_momentum | R5 | -36.02% | -36.02% | -0.00% | -2.206 | -2.213 | -0.007 | -0.00% | 3749 | 3718 | 12.7 | 48.0 | 0.0 | 0/1 |
| extreme_momentum | R6 | -36.02% | -35.11% | 0.91% | -2.206 | -2.210 | -0.004 | 0.21% | 3749 | 3176 | 11.9 | 47.4 | 0.0 | 1/1 |
| extreme_momentum | R7 | -36.02% | -36.02% | 0.00% | -2.206 | -2.206 | 0.000 | 0.00% | 3749 | 3726 | 12.8 | 48.0 | 1.0 | 0/1 |
| moderate_reversal | F2 | -1.74% | -1.74% | 0.00% | 0.084 | 0.084 | 0.000 | 0.00% | 3749 | 3719 | 30.1 | 87.6 | 3.8 | 0/5 |
| moderate_reversal | F5 | -1.74% | 0.00% | 1.74% | 0.084 | 0.000 | -0.084 | 69.91% | 3749 | 3564 | 0.0 | 0.0 | 0.0 | 4/5 |
| moderate_reversal | F6 | -1.74% | 0.00% | 1.74% | 0.084 | 0.000 | -0.084 | 69.91% | 3749 | 3377 | 0.0 | 0.0 | 0.0 | 4/5 |
| moderate_reversal | R1 | -1.74% | -1.23% | 0.50% | 0.084 | 0.102 | 0.018 | 1.07% | 3749 | 3695 | 30.2 | 87.6 | 3.8 | 5/5 |
| moderate_reversal | R2 | -1.74% | -1.65% | 0.09% | 0.084 | 0.087 | 0.003 | 1.34% | 3749 | 3647 | 30.1 | 87.1 | 3.8 | 2/5 |
| moderate_reversal | R5 | -1.74% | -0.18% | 1.56% | 0.084 | 0.139 | 0.056 | 3.31% | 3749 | 3718 | 30.1 | 88.1 | 1.2 | 5/5 |
| moderate_reversal | R6 | -1.74% | -0.01% | 1.73% | 0.084 | 0.146 | 0.062 | 4.72% | 3749 | 3176 | 29.9 | 86.6 | 0.0 | 5/5 |
| moderate_reversal | R7 | -1.74% | -7.34% | -5.61% | 0.084 | -0.152 | -0.236 | -5.41% | 3749 | 3726 | 29.0 | 84.7 | 3.6 | 0/5 |
| equal_weight_universe | F2 | 4.71% | 4.74% | 0.03% | 0.311 | 0.313 | 0.001 | -0.24% | 3749 | 3719 | - | - | 50.0 | 1/1 |
| equal_weight_universe | F5 | 4.71% | 4.45% | -0.25% | 0.311 | 0.302 | -0.010 | -0.79% | 3749 | 3564 | - | - | 49.0 | 0/1 |
| equal_weight_universe | F6 | 4.71% | 4.14% | -0.57% | 0.311 | 0.290 | -0.022 | -1.19% | 3749 | 3377 | - | - | 48.0 | 0/1 |
| equal_weight_universe | R1 | 4.71% | 5.21% | 0.50% | 0.311 | 0.331 | 0.019 | 1.51% | 3749 | 3695 | - | - | 26.0 | 1/1 |
| equal_weight_universe | R2 | 4.71% | 5.15% | 0.45% | 0.311 | 0.329 | 0.017 | 1.57% | 3749 | 3647 | - | - | 0.0 | 1/1 |
| equal_weight_universe | R5 | 4.71% | 4.78% | 0.07% | 0.311 | 0.314 | 0.003 | 0.00% | 3749 | 3718 | - | - | 3.0 | 1/1 |
| equal_weight_universe | R6 | 4.71% | 3.93% | -0.77% | 0.311 | 0.281 | -0.031 | -0.66% | 3749 | 3176 | - | - | 0.0 | 0/1 |
| equal_weight_universe | R7 | 4.71% | 4.00% | -0.71% | 0.311 | 0.284 | -0.027 | -1.54% | 3749 | 3726 | - | - | 52.0 | 0/1 |
| extreme_reversal | F2 | -19.16% | -0.17% | 18.99% | -0.623 | 0.139 | 0.762 | 23.66% | 3749 | 3719 | 30.1 | 83.9 | 3.0 | 1/1 |
| extreme_reversal | F5 | -19.16% | -1.35% | 17.81% | -0.623 | 0.088 | 0.711 | 24.47% | 3749 | 3564 | 30.2 | 93.6 | 1.0 | 1/1 |
| extreme_reversal | F6 | -19.16% | -3.55% | 15.61% | -0.623 | -0.002 | 0.621 | 23.09% | 3749 | 3377 | 30.1 | 95.7 | 1.0 | 1/1 |
| extreme_reversal | R1 | -19.16% | -12.53% | 6.62% | -0.623 | -0.320 | 0.303 | 8.91% | 3749 | 3695 | 29.9 | 60.8 | 55.0 | 1/1 |
| extreme_reversal | R2 | -19.16% | -17.55% | 1.61% | -0.623 | -0.541 | 0.082 | 2.35% | 3749 | 3647 | 29.4 | 60.0 | 25.0 | 1/1 |
| extreme_reversal | R5 | -19.16% | -10.62% | 8.54% | -0.623 | -0.233 | 0.390 | 9.07% | 3749 | 3718 | 29.7 | 62.0 | 1.0 | 1/1 |
| extreme_reversal | R6 | -19.16% | -5.94% | 13.22% | -0.623 | -0.060 | 0.563 | 17.21% | 3749 | 3176 | 29.5 | 63.7 | 0.0 | 1/1 |
| extreme_reversal | R7 | -19.16% | -7.41% | 11.75% | -0.623 | -0.127 | 0.497 | 18.06% | 3749 | 3726 | 30.0 | 71.1 | 16.0 | 1/1 |

Year-by-year stability of annual-return delta vs BASE (number of years with positive mean delta / 10; mean delta):

| 策略 | 过滤器 | 改善年数 | 平均年化差 |
|---|---|---|---|
| random_selection | F2 | 5/10 | 0.08% |
| random_selection | F5 | 6/10 | -0.21% |
| random_selection | R1 | 9/10 | 0.77% |
| random_selection | R2 | 9/10 | 0.87% |
| random_selection | R4 | 10/10 | 2.58% |
| random_selection | R6 | 1/10 | -1.21% |
| random_selection | R7 | 3/10 | -0.69% |
| low_volatility | F2 | 8/10 | 0.59% |
| low_volatility | F5 | 7/10 | 0.36% |
| low_volatility | R1 | 0/10 | 0.00% |
| low_volatility | R2 | 6/10 | 0.69% |
| low_volatility | R4 | 0/10 | 0.00% |
| low_volatility | R6 | 7/10 | 1.68% |
| low_volatility | R7 | 7/10 | 0.55% |
| extreme_momentum | F2 | 0/10 | 0.00% |
| extreme_momentum | F5 | 0/10 | 0.00% |
| extreme_momentum | R1 | 7/10 | -0.13% |
| extreme_momentum | R2 | 5/10 | -0.40% |
| extreme_momentum | R4 | 4/10 | -2.07% |
| extreme_momentum | R6 | 5/10 | 1.03% |
| extreme_momentum | R7 | 0/10 | 0.00% |
| moderate_reversal | F2 | 0/10 | 0.00% |
| moderate_reversal | F5 | 4/10 | -1.02% |
| moderate_reversal | R1 | 7/10 | 0.46% |
| moderate_reversal | R2 | 6/10 | 0.03% |
| moderate_reversal | R4 | 7/10 | 1.78% |
| moderate_reversal | R6 | 7/10 | 1.27% |
| moderate_reversal | R7 | 2/10 | -5.71% |
| equal_weight_universe | F2 | 7/10 | 0.05% |
| equal_weight_universe | F5 | 4/10 | -0.23% |
| equal_weight_universe | R1 | 9/10 | 0.42% |
| equal_weight_universe | R2 | 8/10 | 0.36% |
| equal_weight_universe | R4 | 10/10 | 1.76% |
| equal_weight_universe | R6 | 5/10 | -0.61% |
| equal_weight_universe | R7 | 4/10 | -0.64% |
| extreme_reversal | F2 | 9/10 | 20.11% |
| extreme_reversal | F5 | 7/10 | 18.77% |
| extreme_reversal | R1 | 8/10 | 6.59% |
| extreme_reversal | R2 | 5/10 | 1.36% |
| extreme_reversal | R4 | 9/10 | 5.77% |
| extreme_reversal | R6 | 8/10 | 13.32% |
| extreme_reversal | R7 | 9/10 | 11.88% |

**Reading the filter results (honest, no cherry-picking):**
- F1–F6 (excluding largest 20d losers) have almost no effect on Random Selection (Δ年化 −0.65pp to +0.25pp; F6 −0.65pp) because random picks rarely fall in the extreme-loser tail; on Extreme Momentum they are exactly zero (momentum picks gainers).
- For Random Selection the largest single-variable improvements come from excluding the highest-volatility 5% (R4: Δannualised +2.60pp, ΔSharpe +0.116, ΔMDD +5.5pp) and recent missing-bar/resume filters (R1 +0.81pp, R2 +0.98pp); excluding price<5 (R6: −1.21pp) or decline>30% (R7: −0.74pp) hurts random because cheap/high-beta losers had higher subsequent returns in this sample. R5 (price≥2) ≈0.
- Low Volatility improves modestly with R6 (price≥5: +1.39pp ann, +0.128 Sharpe), R2 (+0.88pp), F2/F1/F7 (+0.45–0.47pp), R5 (+0.33pp); R3 low-liquidity exclusion −0.37pp; R1/R4 are inert because low-vol holdings rarely have gaps or top-5% volatility.
- Moderate Reversal (rank 31–100) is unchanged by F1/F2; F3/F5/F6 remove the whole band (filtered avg positions=0, strategy holds cash: Δannualised +1.74pp vs base is a **degenerate cash result, not alpha**; Sharpe worsens by −0.084). R5 +1.56pp, R4 +1.56pp, R6 +1.73pp, R3 +0.70pp, R1 +0.50pp; R7 (exclude decline>30% within 31–100) −5.61pp (it removes the strongest reversal names in the band).
- Equal-Weight Universe: R4 (exclude top 5% vol) +1.80pp ann, R1 recent-gap +0.50pp, R2 recent-resume +0.45pp; F5/F6/R6/R7 −0.25 to −0.77pp; F1/F2/F4/R5 ≈0.
- Extreme Reversal (supplemental): excluding the top 10–100 / 1–10% losers, price<5 or recent-gap lifts annualised from −19.16% to roughly −0.2%~−6.0% (Δ +6.6 to +19.0pp; Sharpe +0.30 to +0.76; e.g. F2 −0.17% ann, F5 −1.35%, R6 −5.94%), i.e. the original loss was concentrated in the most extreme, often suspended/cheap tail; this is effectively tilting toward moderate reversal and is not a free improvement (turnover rises 15–36×; combinations exploratory).
- Multi-filter combinations (C1 top5%+gap20+highvol5%, C2 top5%+gap20+price≥2+decline>30%; exploratory, all attempts recorded): Random C1 +2.57pp ann (5/5 seeds) but C2 −0.19pp; EW C1 +2.10pp, C2 −0.42pp; Extreme Reversal C1 +19.35pp, C2 +16.97pp; Low Vol +0.28/+0.26pp; Moderate Reversal C1/C2 again remove the whole band (cash, degenerate); Extreme Momentum ≈0. Combos are not validated out-of-sample.
- Year-by-year stability (`filter_yearly.parquet`, 780 strategy×filter×year rows; summary `filter_yearly_summary.json` / report §20): signs vary across years; no single filter improves every year for every strategy. **No filter combination should be tuned on 2016–2025; treat as Phase 3.5 hypotheses.**

All filters use signal-date information only; no future delisting/ST. Random and
moderate-reversal comparisons use paired fixed seeds and the same seeded
permutation (filter = restriction of the same random order). Filters are applied
after base universe construction/ranking, so rank bands keep fixed boundaries
and R5/R6 price filters are paired like all other filters (independent-review
P1-1 fix). Multi-filter combinations C1/C2 are exploratory only and all attempts
are recorded. Full per-seed results: `filters_paired_seeds.parquet`,
`filters_runs.parquet`; summary: `filters_summary.parquet`.

