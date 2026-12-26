# Phase 3.2 Results — Low Liquidity & Micro-Cap Alpha Research

**Research stage:** exploratory. 2016–2025 (including 2023–2025) has been
viewed in Phase 2/3/3.1 and 2026 bars are already loaded in the warehouse; no
historical interval is claimed as an independent holdout. Nothing here is
investment advice.

**Data:** warehouse `/Users/zhiyutian/quantlab/data`, data version
`dv_2718f96460ed` (extends base `dv_aa0f5ec7e4e8`, 17,408 legacy partitions
unchanged); experiments 2016-01-01..2025-12-31, SH+SZ research universe,
1,000,000 CNY initial capital, weekly rebalance, close signal → next-open
execution, top-30 equal weight, commission 3 bp (min 5 CNY), historical sell
stamp duty and transfer fee, board lots, T+1, cash ≥ 0, theoretical limit
prices, delisting settled at last close (0 haircut unless varied).
Experiment artifacts: `artifacts/experiments/phase3_2/`; commands and
reproduction in §16. Research discipline: `docs/RESEARCH_DISCIPLINE.md`;
review and fixes: `docs/PHASE3_2_REVIEW.md`.

> **Headline answer.** The frozen Phase 3.1 result reproduces exactly
> (+318.73% cumulative, +16.01% annualised, Sharpe 0.798, MDD −46.10%). Under
> realistic constraints it shrinks quickly: fixed slippage of 50 bps/side leaves
> +66% (breakeven ≈ 81 bps/side); 100 bps/side turns it negative; excluding the
> largest contributors or using matched-random peers still leaves positive
> returns; but the long-only *neutralised-residual* portfolio loses money once
> industry/price/volatility exposures are removed, level-based Fama-MacBeth
> loses significance after controlling market cap, and the extreme low-amount
> tail premium disappears after full exposure controls. The evidence supports a
> low-amount *screen* that harvests a bundle of exposures (small/illiquid/
> low-turnover/ST-prone names) at high turnover and meaningful delisting risk —
> not a robust, independent, easily tradable liquidity alpha.

## 1. Experiment 0 — exact reproduction

`p32_exp0_repro_low_liquidity_td`, frozen Phase 3.1 config, data version
`dv_2718f96460ed`:

| Metric | Phase 3.1 artifact | Phase 3.2 reproduction | Abs diff | Config expectation |
|---|---:|---:|---:|---:|
| Cumulative return | 318.72828866% | 318.72828866% | 0.0 | 318.73% |
| Annualized return | 16.01033561% | 16.01033561% | 0.0 | 16.01% |
| Annualized volatility | 21.53246127% | 21.53246127% | 0.0 | — |
| Sharpe | 0.798434717 | 0.798434717 | 0.0 | 0.798 |
| Max drawdown | −46.09833342% | −46.09833342% | 0.0 | −46.10% |
| Total costs (CNY) | 451,561.56 | 451,561.56 | 0.0 | — |
| Annualized turnover | 20.346× | 20.346× | 0.0 | — |
| Final NAV (CNY) | 4,187,282.89 | 4,187,282.89 | 0.0 | — |

All match flags true; `reference_exact_match=true` (abs diff ≤1e-9 vs the
Phase 3.1 artifact). The config hash `69dd840eb7ac633d` differs from Phase 3.1
only because Phase 3.2 added default-valued config fields; legacy-data
invariance verified (17,408 base partitions unchanged, 15,400 new reference
partitions). Full artifact: `artifacts/backtests/p32_exp0_repro_low_liquidity_td/`.

## 2. Experiment 1 — liquidity vs size / price / turnover / volatility

Same engine, costs, constraints and timing; details in
`MICRO_CAP_RESEARCH.md` §2. Strategy results:

| ID | Strategy | Cum. | Ann. | Sharpe | MDD | Turnover |
|---|---|---:|---:|---:|---:|---:|
| A | Low amount bottom 30 (baseline) | +318.73% | 16.01% | 0.798 | −46.10% | 20.3× |
| B | Small total market cap bottom 30 | −27.30% | −3.25% | 0.021 | −75.03% | 12.7× |
| C | Small float market cap bottom 30 | +756.57% | 24.95% | 0.898 | −48.34% | 11.0× |
| D | Small free-float cap bottom 30 | unavailable (no historical free-float shares) | | | | |
| E | Lowest price bottom 30 | −81.08% | −15.86% | −0.626 | −90.30% | 7.2× |
| F | Lowest turnover bottom 30 | +132.31% | 9.13% | 0.694 | −21.20% | 11.9× |
| G | Highest Amihud illiquidity top 30 | −29.63% | −3.58% | −0.036 | −67.63% | 22.2× |
| H | Lowest volatility bottom 30 | −35.89% | −4.51% | −0.307 | −53.41% | 35.5× |
| I | Random 30 (seed 0) | −68.16% | −11.19% | −0.396 | −80.77% | 94.9× |
| J | Equal-weight universe (gross) | +55.85% | 4.71% | 0.311 | −49.81% | 0 |
| K | CSI 500 price index | −1.97% | −0.21% | 0.104 | −47.23% | — |
| L | CSI 1000 price index | −28.33% | −3.40% | −0.013 | −60.85% | — |
| M | CSI 2000 price index | −0.24% | −0.02% | 0.131 | −56.53% | — |

PIT weekly rank correlation `amount_mean_20` vs `market_cap` = +0.636
(vs float cap +0.627, raw close +0.225, turnover +0.418, Amihud −0.894,
volatility +0.445). Holdings overlap with A: B Jaccard 0.082 (14.6% of
smaller set), C 0.032 (6.0%), E 0.012, F 0.033, G 0.340 (50.1%), H 0.016,
I 0.004. Daily return correlation with A: B 0.872, C 0.885, G 0.915, E 0.739,
F 0.665, H 0.669.

## 3. Experiment 2 — double sorts (5×5 and 10×10)

Theoretical gross annualised returns on the PIT universe (weekly adjusted
open-to-open; `exp2/double_sort_theoretical_groups.parquet`; full 5×5 engine
backtests in `exp2/double_sort_engine.parquet`; full matrices in
`MICRO_CAP_RESEARCH.md` §4):

- **S1 market cap × amount**: within every cap quintile, lowest-amount bucket
  is best (23.2%, 16.7%, 10.9%, 9.8%, 5.2% across cap buckets 1→5); within
  every amount bucket smaller cap is best. Strongest corner (1,1) 23.2%/yr
  gross (engine +16.5%/yr, Sharpe 0.807, MDD −43.0%); (1,5) −30.0% gross
  (engine −34.0%).
- **S2 amount × market cap**: transpose of S1, same conclusions.
- **S3 price × amount**: within every price quintile low amount earns
  13.7–20.8%/yr vs negative high-amount returns; price gradient much weaker
  than the amount gradient.
- **S4 volatility × amount**: within every volatility quintile low amount
  dominates; high-vol × high-amount −18.1%/yr. 10×10 cells (400) are included
  in the artifacts (`buckets=10`).

Theoretical net-cost columns were corrected in review to equal-weight one-way
traded turnover (mean sold/bought fraction) and 50.4 weekly periods/year; they
are approximations, not engine results.

## 4. Experiment 3 — neutralisation and incremental predictability

Full tables in `LOW_LIQUIDITY_RESEARCH.md` §4; artifacts `exp3/` (primary
`amount_mean_20`) and `exp3_alt/` (`amihud_20`).

**Primary `amount_mean_20` (2,430 dates; negative IC = low amount → higher
forward 5-day return):**

| Variant | OLS level Rank IC (HAC t) | Rank-OLS Rank IC (HAC t) | Huber Rank IC (HAC t) | Engine bottom-30 cum. |
|---|---:|---:|---:|---:|
| raw | −0.0572 (−10.27) | −0.0572 (−10.27) | −0.0572 (−10.27) | +318.73% |
| cap | −0.0242 (−4.23) | −0.0531 (−10.19) | −0.0390 (−7.83) | +26.38% |
| industry | −0.0388 (−11.85) | −0.0535 (−11.50) | −0.0481 (−11.22) | −9.63% |
| cap + industry | −0.0174 (−4.07) | −0.0482 (−12.65) | −0.0338 (−9.64) | −32.18% |
| cap + industry + price | −0.0149 (−3.42) | −0.0472 (−12.78) | −0.0321 (−9.42) | −25.46% |
| cap + industry + price + vol | +0.0179 (+5.01) | −0.0185 (−8.29) | −0.0014 (−0.68) | −70.51% |

Fama-MacBeth: level slope after cap is insignificant (−0.00032, t −1.42,
p=0.156) and turns positive/insignificant with vol control (+0.00011, t 0.91);
rank slope stays negative/significant after all controls (−0.00317, t −4.42).
Mean VIF ≤ 1.69. Extreme raw bottom-30 residual +0.45%/5d (t 3.45) →
0.00%/5d (t 0.04) after full controls. **Conclusion:** a weak ordinal
low-amount effect survives controls in rank-based methods, but level OLS/
Huber and the long-only residual portfolios do not corroborate an independent
tradable premium; the raw return largely depends on the exposure bundle.

**Complementary `amihud_20`:** positive IC/FM relation that survives all
controls and estimators (raw rank IC +0.0341, HAC t 6.01; cap+industry+price+vol
rank IC +0.0128, t 5.96; FM rank slope +0.00179, t 2.82), **but the top-30
long-only portfolio loses money in every variant** (raw = strategy G −29.63%,
neutralised variants −20% to −31%, turnover 22–28×, costs 2.4–3.2× initial
capital). Statistically significant IC does not translate into a tradable
long-only portfolio (full table `LOW_LIQUIDITY_RESEARCH.md` §4.2).

## 5. Experiment 4 — return attribution and concentration

Reconciliation: per-symbol P&L sum 3,187,282.89 CNY = final NAV − initial
(diff 1.4e-9). 983 distinct symbols (607 positive, 376 negative); 13,357
trades (7,104 buys, 6,253 sells); sell win rate 53.3%; average win 2,460 CNY,
average loss −1,662 CNY, P/L ratio 1.48; max single trade +126,870 / −64,145.

| Top-K symbols | Share of total P&L | Cumulative P&L (CNY) |
|---|---:|---:|
| Top 1 (688585) | 4.57% | 145,529 |
| Top 5 | 14.73% | 469,429 |
| Top 10 | 24.34% | 775,632 |
| Top 20 | 40.58% | 1,293,368 |
| Top 50 | 75.05% | 2,392,098 |
| Top 100 | 105.18% | 3,352,242 |

Positive-P&L HHI = 0.0056.

| Excluded top-K (post-hoc; not tradable) | Fixed P&L residual cum. | Rerun cum. | Rerun ann. | Rerun Sharpe |
|---|---:|---:|---:|---:|
| 1 | +304.18% | +311.29% | 15.79% | 0.791 |
| 5 | +271.79% | +290.70% | 15.18% | 0.764 |
| 10 | +241.17% | +257.06% | 14.11% | 0.720 |
| 20 | +189.39% | +272.28% | 14.60% | 0.734 |
| 50 | +79.52% | +186.91% | 11.55% | 0.608 |

## 6. Experiment 5 — years, regimes, rolling windows

| Year | Strategy | CSI 500 | CSI 1000 | CSI 2000 | EW universe | Excess vs EW | MDD | Sharpe | Avg sel. cap (100M) | Avg sel. amount (M) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2016 | +35.40% | −17.78% | −20.01% | — | −9.67% | +45.08 pp | −20.89% | 1.368 | 72.9 | 29.7 |
| 2017 | −19.41% | −0.20% | −17.35% | −24.10% | −13.76% | −5.65 pp | −24.48% | −1.258 | 57.9 | 15.2 |
| 2018 | −13.75% | −33.32% | −36.87% | −33.34% | −29.56% | +15.81 pp | −30.75% | −0.671 | 29.4 | 5.5 |
| 2019 | +31.80% | +26.38% | +25.67% | +21.96% | +28.98% | +0.28 pp | −15.59% | 1.647 | 25.1 | 7.5 |
| 2020 | +8.66% | +20.87% | +19.39% | +15.39% | +18.79% | −10.13 pp | −11.67% | 0.536 | 20.1 | 6.5 |
| 2021 | +55.53% | +15.58% | +20.52% | +25.89% | +27.95% | +27.58 pp | −10.40% | 3.919 | 21.1 | 5.4 |
| 2022 | −5.20% | −20.31% | −21.58% | −14.77% | −8.39% | +3.20 pp | −28.46% | −0.225 | 22.4 | 6.4 |
| 2023 | +27.60% | −7.42% | −6.28% | +5.57% | +8.19% | +19.41 pp | −8.23% | 1.881 | 23.0 | 7.5 |
| 2024 | +0.15% | +5.46% | +1.20% | −2.14% | +5.11% | −4.97 pp | −32.92% | 0.004 | 18.2 | 8.3 |
| 2025 | +64.87% | +30.39% | +27.49% | +36.42% | +39.06% | +25.81 pp | −13.69% | 3.216 | 26.7 | 15.1 |

2016–2020 compounded +34.8%; 2021–2025 +210.6%. Rolling worst: 1m −30.2%
(2024-01-09..02-07), 3m −34.0%, 6m −45.9%, 12m −37.9%
(2017-09-29..2018-10-18), 24m −39.6%, 36m −17.0%; positive rolling ratios:
12m 72.6%, 24m 80.0%, 36m 90.0%. Max drawdown −46.10% (peak 2017-03-21,
trough 2018-10-18, recovered 2020-08-05 after 438 trading days). Longest
losing month streak 5; positive months 73/120.

Event windows (public dates): 2016 circuit breaker −18.4% vs EW −26.0%;
2018 bear −13.3% vs EW −30.1%; 2019 spring +29.8% vs +28.4%; 2021 +55.5% vs
+27.9%; 2024-01-02..02-07 micro-cap crisis −32.6% vs EW −28.1% (CSI 2000
−33.3%); 2024-02-06..02-23 rebound +15.3% vs +21.3%; 2024-04-12..04-30
post-新国九条 −1.8% vs +0.3%; 2024-09-24..10-08 policy rally +35.9% vs +37.0%.
2024 Jan–Feb execution: 30 positions maintained, 4 rejected orders, 5.6
trades/day, costs 5,827 CNY (slippage 2,488), return −20.3% (Jan–Feb).

## 7. Experiment 6 — ST, delisting and suspension risk

Held-stock risk profile (983 symbols, 74,187 held days): BaoStock ST=true
26.1% of held days (legacy SZ name-change ST 0.004%); ST unknown under legacy
75.9% (BaoStock 37.4%); suspended 3.2%; 104 symbols ever ST while held; 83
suspended; 58 resumed; 181 with ≥2-day limit-up streak; 120 with ≥2-day
limit-down streak; 57 with ≥20-day suspension run (max 289); 89 eventually
delisted (9.05%).

| Control | Overrides | Cum. | Ann. | Sharpe | MDD |
|---|---|---:|---:|---:|---:|
| A original | — | +318.73% | 16.01% | 0.798 | −46.10% |
| B exclude known ST (BaoStock/merged) | `st_data_source=merged` | +474.96% | 19.89% | 0.897 | −41.04% |
| C exclude ST-unknown (merged) | +`filter_exclude_st_unknown` | +457.59% | 19.51% | 0.870 | −41.91% |
| C_legacy exclude ST-unknown (legacy; excludes all SH) | legacy | +358.23% | 17.10% | 0.771 | −42.10% |
| D exclude any missing bar in last 20d | `filter_exclude_recent_gap_days=20` | +318.73% | 16.01% | 0.798 | −46.10% |
| E exclude ≥20d suspension run within 60d | `filter_exclude_long_suspension_run=20` | +333.79% | 16.44% | 0.816 | −45.53% |
| F exclude resumed <20d | same as D | +318.73% | 16.01% | 0.798 | −46.10% |
| G exclude price < 2 CNY | `filter_exclude_price_below=2` | +346.53% | 16.79% | 0.818 | −46.09% |
| H exclude price < 5 CNY | `filter_exclude_price_below=5` | +306.81% | 15.66% | 0.754 | −44.16% |
| I min listing 500 days | `min_listing_days=500` | +451.86% | 19.38% | 0.930 | −46.73% |
| J min listing 750 days | `min_listing_days=750` | +399.57% | 18.15% | 0.883 | −46.60% |

Delisting haircut stress (26 settlements while held): 0%/25%/50%/75%/100% →
cumulative +318.73%/+239.87%/+174.12%/+117.95%/+72.92% (ann 16.01%/13.53%/
11.02%/8.42%/5.84%; Sharpe 0.798/0.698/0.592/0.480/0.368; realized delisting
P&L −150k/−431k/−650k/−816k/−944k). PIT check: 0 selections after a known
delist date. Coverage-failure bias: BaoStock IP-blacklist failures are the
code-prefix tail 601:191, 603:625, 605:113, 688:622, 689:1, 920:360 (1,912
symbols), so control C systematically drops STAR/late-SH names (recorded as
`bao_failed_prefix_bias` in `exp6_risk.json`).

## 8. Experiment 7 — execution realism and slippage

Full tables in `EXECUTION_REALISM.md`; artifacts `exp7_execution.json`,
`exp7_execution.parquet` (32 runs).

| Scenario | Cum. | Ann. | Sharpe | MDD |
|---|---:|---:|---:|---:|
| M2 0 bps | +366.26% | 17.31% | 0.850 | −44.98% |
| M1/M2 5 bps (baseline) | +318.73% | 16.01% | 0.798 | −46.10% |
| M2 10 bps | +279.82% | 14.84% | 0.751 | −46.92% |
| M2 20 bps | +208.75% | 12.40% | 0.652 | −48.95% |
| M2 30 bps | +152.30% | 10.07% | 0.555 | −51.09% |
| M2 50 bps | +66.43% | 5.42% | 0.354 | −55.16% |
| M2 100 bps | −40.88% | −5.30% | −0.146 | −71.79% |
| M2 200 bps | −90.16% | −21.38% | −1.220 | −92.35% |

Breakeven additional fixed slippage ≈ **80.95 bps/side** (cumulative) /
75.28 bps (annualized), bracket 50–100 bps. M3 ADV20 participation cap, M4
square-root impact stress, M5 conservative open and M6 delay/split:
### M3 — 基于过去 20 日日均成交额的参与率上限（ADV20 amount cap）

| 参与率上限 | 累计 | 年化 | Sharpe | 最大回撤 | 成交率(股数) | 部分成交率 | 拒单率 | 平均订单/ADV | 平均现金权重 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.1% | 252.18% | 13.95% | 0.829 | -39.46% | 28.01% | 63.20% | 5.20% | 0.0008 | 20.90% |
| 0.5% | 442.46% | 19.17% | 0.931 | -46.10% | 66.61% | 22.96% | 5.85% | 0.0021 | 3.37% |
| 1% | 397.17% | 18.09% | 0.881 | -46.01% | 80.83% | 5.36% | 6.72% | 0.0027 | 1.49% |
| 2% | 357.26% | 17.07% | 0.840 | -45.87% | 83.02% | 1.77% | 6.80% | 0.0027 | 1.24% |
| 5% | 342.36% | 16.67% | 0.824 | -45.97% | 83.21% | 1.63% | 7.07% | 0.0027 | 1.23% |
| 10% | 333.11% | 16.42% | 0.814 | -46.04% | 83.06% | 1.60% | 6.92% | 0.0027 | 1.25% |

### M4 — 平方根市场冲击压力模型（impact = Y × σ × sqrt(order_value / ADV20)）

| Y | 累计 | 年化 | Sharpe | 最大回撤 | 平均订单/ADV | 冲击成本合计(元) | 平均现金权重 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 318.73% | 16.01% | 0.798 | -46.10% | — | 0 | 1.26% |
| 0.1 | 308.27% | 15.71% | 0.786 | -46.20% | 0.0032 | 44,437 | 1.26% |
| 0.25 | 294.57% | 15.30% | 0.770 | -46.40% | 0.0031 | 107,849 | 1.26% |
| 0.5 | 271.71% | 14.59% | 0.741 | -46.78% | 0.0030 | 204,163 | 1.28% |
| 1.0 | 228.80% | 13.14% | 0.683 | -47.67% | 0.0029 | 365,250 | 1.32% |
| 2.0 | 165.56% | 10.66% | 0.580 | -49.29% | 0.0026 | 604,668 | 1.36% |

### M5 — 保守开盘成交模型（涨停不可买 / 跌停不可卖 / 无有效开盘价不可成交 / 无集合竞价量不假设全天量为开盘可成交量）

| 变体 | 累计 | 年化 | Sharpe | 最大回撤 | 保守受限订单数 | 成交率(股数) | 拒单率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| conservative_open + open_full | 330.80% | 16.35% | 0.812 | -46.10% | 10 | 83.44% | 7.06% |
| conservative_open + ADV20 10% | 337.91% | 16.55% | 0.820 | -46.04% | 12 | 83.23% | 6.89% |

### M6 — 延迟执行及分批执行

| 变体 | 平均执行滞后(交易日) | 累计 | 年化 | Sharpe | 最大回撤 | 成交率(股数) | 部分成交率 | 拒单率 | 平均现金权重 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 延迟 1 个交易日 | 2.00 | 337.78% | 16.55% | 0.820 | -47.88% | 88.55% | 1.15% | 5.95% | 1.46% |
| 延迟 2 个交易日 | 3.00 | 278.67% | 14.81% | 0.752 | -50.14% | 88.80% | 1.23% | 5.59% | 1.58% |
| 分 2 日成交 | 1.48 | 311.42% | 15.80% | 0.793 | -47.18% | 81.07% | 1.47% | 7.73% | 1.31% |
| 分 3 日成交 | 1.96 | 284.80% | 15.00% | 0.762 | -48.42% | 77.74% | 1.39% | 8.42% | 1.36% |
| 分 5 日成交 | 2.91 | 263.01% | 14.31% | 0.735 | -49.69% | 74.70% | 1.38% | 9.68% | 1.26% |

模型假设说明（JSON `notes`）：Model 1: original fixed 5bps adverse slippage, full open fill. Model 2: fixed adverse slippage per side (0..200bps + extra points to locate breakeven). Model 3: participation cap on trailing 20-day average amount known before the open (adv20 cap). Model 4: sqrt impact = Y * sigma20 * sqrt(order_value / ADV20): STRESS-TEST ASSUMPTION, not a calibrated market-impact estimate. Model 5: conservative open — opening-auction volume is unavailable, so full-day volume/amount is never treated as open capacity; buys at theoretical limit-up / sells at limit-down are unfillable. Model 6: delay 1/2 trading days and split into 2/3/5 daily tranches; later signals supersede unfinished tranches; unfilled residuals at expiry are recorded.


## 9. Experiment 8 — capital capacity

### 情景定义

- `adv20_cap_0.1`: ADV20 participation cap 10%（fill_model=adv20_amount_cap, impact=none, Y=0.0, slippage=5.0 bps, max_participation=0.1）
- `adv20_cap_0.01`: ADV20 participation cap 1%（fill_model=adv20_amount_cap, impact=none, Y=0.0, slippage=5.0 bps, max_participation=0.01）
- `adv20_cap_0.1_impact_y0.25`: ADV20 cap 10% + sqrt impact stress Y=0.25（fill_model=adv20_amount_cap, impact=sqrt, Y=0.25, slippage=5.0 bps, max_participation=0.1）
- `adv20_cap_0.1_slip20bps`: ADV20 cap 10% + 20bps fixed slippage（fill_model=adv20_amount_cap, impact=none, Y=0.0, slippage=20.0 bps, max_participation=0.1）

### 主情景：ADV20 参与率上限 10% + 双边 5 bps 滑点（全资金规模）

| 初始资金 | 累计 | 年化 | Sharpe | 最大回撤 | 平均持仓数 | 平均现金权重 | 成交率(股数) | 平均订单/ADV | 流动性受限订单 | 冲击成本(元) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10万 | 235.0% | 13.36% | 0.774 | -43.27% | 29.3 | 13.86% | 85.23% | 0.0372% | 1 | 0 |
| 30万 | 295.5% | 15.33% | 0.783 | -45.81% | 30.8 | 3.07% | 84.49% | 0.1010% | 2 | 0 |
| 50万 | 320.1% | 16.05% | 0.805 | -45.91% | 30.7 | 1.96% | 83.75% | 0.1547% | 2 | 0 |
| 100万 | 333.1% | 16.42% | 0.814 | -46.04% | 30.5 | 1.25% | 83.06% | 0.2714% | 5 | 0 |
| 300万 | 343.9% | 16.72% | 0.822 | -46.47% | 30.5 | 0.82% | 82.78% | 0.6942% | 16 | 0 |
| 500万 | 357.5% | 17.08% | 0.836 | -46.49% | 30.5 | 0.75% | 82.52% | 1.1186% | 28 | 0 |
| 1000万 | 399.5% | 18.15% | 0.878 | -46.52% | 30.8 | 0.94% | 80.33% | 2.1450% | 565 | 0 |
| 3000万 | 430.8% | 18.90% | 0.928 | -45.55% | 34.7 | 4.78% | 55.27% | 4.5606% | 5914 | 0 |
| 5000万 | 354.0% | 16.99% | 0.876 | -44.50% | 36.9 | 8.68% | 43.16% | 5.8003% | 8961 | 0 |
| 1亿 | 271.8% | 14.59% | 0.833 | -40.62% | 40.1 | 17.99% | 28.23% | 7.3358% | 13607 | 0 |
| 3亿 | 180.2% | 11.27% | 0.844 | -30.28% | 44.1 | 40.62% | 11.93% | 8.9729% | 19636 | 0 |
| 5亿 | 143.4% | 9.66% | 0.883 | -25.16% | 45.2 | 52.97% | 7.58% | 9.3346% | 21359 | 0 |
| 10亿 | 92.4% | 7.02% | 0.961 | -15.95% | 45.8 | 70.04% | 3.99% | 9.5300% | 22367 | 0 |

### 关键资金规模 × 参与率 / 滑点 / 冲击情景对比

| 情景 | 资金 | 累计 | 年化 | 年化/投入单位(近似) | Sharpe | 最大回撤 | 平均现金权重 | 成交率(股数) | 平均订单/ADV | 冲击成本(元) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ADV20 participation cap 10% | 10万 | 235.0% | 13.36% | 15.5% | 0.774 | -43.27% | 13.86% | 85.23% | 0.0372% | 0 |
| ADV20 participation cap 10% | 100万 | 333.1% | 16.42% | 16.6% | 0.814 | -46.04% | 1.25% | 83.06% | 0.2714% | 0 |
| ADV20 participation cap 10% | 1000万 | 399.5% | 18.15% | 18.3% | 0.878 | -46.52% | 0.94% | 80.33% | 2.1450% | 0 |
| ADV20 participation cap 10% | 1亿 | 271.8% | 14.59% | 17.8% | 0.833 | -40.62% | 17.99% | 28.23% | 7.3358% | 0 |
| ADV20 participation cap 10% | 10亿 | 92.4% | 7.02% | 23.4% | 0.961 | -15.95% | 70.04% | 3.99% | 9.5300% | 0 |
| ADV20 participation cap 1% | 10万 | 239.4% | 13.51% | 15.6% | 0.779 | -43.43% | 13.61% | 84.83% | 0.0359% | 0 |
| ADV20 participation cap 1% | 100万 | 397.2% | 18.09% | 18.4% | 0.881 | -46.01% | 1.49% | 80.83% | 0.2657% | 0 |
| ADV20 participation cap 1% | 1000万 | 271.1% | 14.57% | 17.8% | 0.833 | -40.49% | 18.14% | 28.21% | 0.7395% | 0 |
| ADV20 participation cap 1% | 1亿 | 92.3% | 7.01% | 23.5% | 0.962 | -15.86% | 70.15% | 3.98% | 0.9493% | 0 |
| ADV20 participation cap 1% | 10亿 | 10.2% | 1.01% | 23.9% | 1.000 | -2.34% | 95.76% | 0.50% | 0.9538% | 0 |
| ADV20 cap 10% + sqrt impact stress Y=0.25 | 10万 | 229.3% | 13.16% | 15.3% | 0.766 | -43.32% | 13.95% | 85.26% | 0.0371% | 2,440 |
| ADV20 cap 10% + sqrt impact stress Y=0.25 | 100万 | 305.6% | 15.63% | 15.8% | 0.783 | -46.51% | 1.25% | 83.03% | 0.2639% | 111,476 |
| ADV20 cap 10% + sqrt impact stress Y=0.25 | 1000万 | 298.1% | 15.40% | 15.5% | 0.769 | -47.90% | 0.80% | 80.96% | 1.9523% | 3,318,776 |
| ADV20 cap 10% + sqrt impact stress Y=0.25 | 1亿 | 222.4% | 12.91% | 15.4% | 0.740 | -42.82% | 16.11% | 30.73% | 7.1258% | 26,339,632 |
| ADV20 cap 10% + sqrt impact stress Y=0.25 | 10亿 | 86.5% | 6.67% | 21.9% | 0.905 | -16.59% | 69.51% | 4.09% | 9.5286% | 55,438,454 |
| ADV20 cap 10% + 20bps fixed slippage | 10万 | 122.0% | 8.62% | 10.5% | 0.566 | -47.70% | 17.52% | 85.21% | 0.0316% | 0 |
| ADV20 cap 10% + 20bps fixed slippage | 100万 | 217.8% | 12.74% | 12.9% | 0.666 | -49.01% | 1.33% | 82.98% | 0.2327% | 0 |
| ADV20 cap 10% + 20bps fixed slippage | 1000万 | 253.0% | 13.97% | 14.1% | 0.711 | -49.47% | 0.75% | 81.27% | 1.8140% | 0 |
| ADV20 cap 10% + 20bps fixed slippage | 1亿 | 221.5% | 12.87% | 15.3% | 0.738 | -43.19% | 15.99% | 30.89% | 7.1144% | 0 |
| ADV20 cap 10% + 20bps fixed slippage | 10亿 | 87.2% | 6.72% | 22.1% | 0.912 | -16.60% | 69.58% | 4.08% | 9.5293% | 0 |

模型说明（JSON `notes`）：All capacity results are model-conditional estimates, NOT real capacity. Initial capital is applied to the full strategy NAV; cash left idle is included in the return denominator. capital_utilization = average position weight (1 - cash weight); annualized_return_per_invested_unit_approx = annualized return / avg position weight (linear approximation, not a separate portfolio). ADV20 participation cap limits each order to max_participation x trailing 20-day average amount known before the open; unfilled residual remains as order rejection / reduced fill and is tracked. Sqrt impact is a stress-test assumption: impact = Y * sigma20 * sqrt(order_value / ADV20), not calibrated.


## 10. Experiment 9 — positions, frequency, buffers, turnover

Full grid (75 runs) in `exp9_grid.json`; table in `LOW_LIQUIDITY_RESEARCH.md`
§10. Selected cells:

| Positions | Daily | Weekly | Monthly | Quarterly | Annual |
|---|---:|---:|---:|---:|---:|
| 10 | +72.5% | +227.6% | +174.9% | +108.0% | +92.3% |
| 20 | +236.6% | +306.5% | +316.7% | +420.9% | +202.1% |
| 30 | +287.4% | +318.7% | +300.6% | +498.5% | +194.8% |
| 50 | +296.9% | +347.5% | +296.2% | +386.2% | +230.5% |
| 100 | +310.8% | +275.1% | +245.6% | +272.8% | +168.6% |
| 200 | +281.7% | +257.1% | +216.5% | +221.7% | +128.1% |
| 500 | +197.1% | +205.8% | +163.7% | +159.6% | +85.0% |

Stable region: weekly–quarterly × 20–50 names (15–20% annualised). Daily
rebalancing adds turnover without return; annual rebalancing loses most of the
effect. Buffers 1.5×/2×/3×: +329.0%/+321.9%/+312.5% with turnover
16.4×/14.5×/12.0× and MDD −46.2%/−45.2%/−44.8%. Min-hold 20/60/120d:
+221.4%/+267.5%/+240.6%. Turnover caps 10%/25%/50%:
+70.2%/+192.8%/+321.9%.

## 11. Experiment 10 — matched random benchmarks

700 runs (7 variants × 100 seeds; 4 shards validated by
`summarize_exp10`); artifacts `exp10_matched_random.json`,
`exp10_matched_random_runs.parquet`.

| Matching variables | Random mean cum. | Random median cum. | Low-liq percentile | p (one-sided) |
|---|---:|---:|---:|---:|
| market_cap | −2.43% | −4.36% | 100% | 0.0099 |
| industry | −47.46% | −49.91% | 100% | 0.0099 |
| raw_close | −45.74% | −48.29% | 100% | 0.0099 |
| market_cap + industry | +5.13% | +4.58% | 100% | 0.0099 |
| market_cap + volatility_20 | +41.26% | +35.60% | 100% | 0.0099 |
| amount_mean_20 | +57.09% | +56.59% | 100% | 0.0099 |
| turnover_mean_20 | −21.78% | −23.39% | 100% | 0.0099 |

Low liquidity (+318.73%) exceeded all 100 matched-random draws in every
profile (empirical p = 1/101 = 0.0099, the smallest attainable with 100 seeds).
Full-market random (Phase 3.1, 1,000 seeds): mean −57.69%, median −59.15%,
0/1000 profitable. Caveat: matching is on 5-quantile buckets; the liquidity
variant draws peers from the rest of the bottom-20% amount bucket, so the
contrast partly measures the extreme-tail dose-response.

## 12. Experiment 11 — governance, sample audit and shadow portfolio

- **研究阶段**：`exploratory`（探索性）；`no_pristine_holdout_claim=True`。已查看区间登记：`[{"end": "2025-12-31", "source": "Phase 2/3/3.1 (exploratory; not holdout)", "start": "2015-01-01"}]`；无法确认纯净的区间：`["2016-2025", "2026 (data loaded in warehouse; coverage reports only)"]`。
- **前瞻验证起点**：最新仓库行情日 `2026-12-23`；下一交易日 `2026-12-24` 起作为真正前瞻验证。Independent prospective validation starts from the next forward trading day whose data is not yet in the warehouse; historical shadow replay is labelled historical_replay and is not independent out-of-sample evidence.
- **数据使用审计**：仓库数据版本 `dv_2718f96460ed`，最新股票日线 `2026-12-23`，2026 年行情行数 `1302618`、覆盖股票 `5611` 只、2026 相关产物文件 `31` 个。2016-2025 has been viewed repeatedly in Phase 2/3/3.1 and is exploratory only. 2026 bars are already present in the warehouse (and coverage reports exist); loading data availability does not make 2026 a certified pristine holdout. No past interval is claimed as untouched out-of-sample.
- **冻结参数**：config_hash `69dd840eb7ac633d`、experiment_config_hash `ba3444abd9dac20b`、data_version `dv_2718f96460ed`、factor=`amount_mean_20`、window_mode=`trading_days`、初始资金 `1000000.0`、区间 `2016-01-01..2025-12-31`、基准 `000905`。

### 研究假设登记（事前）

| 编号 | 研究假设 | 检验实验 | 预设方向 |
|---|---|---|---|
| H1 | 低流动性溢价主要来自小市值（规模效应） | exp1, exp2, exp3 | 未预设 |
| H2 | 控制市值后低流动性仍有独立预测能力 | exp2, exp3 | 未预设 |
| H3 | 收益主要来自低价股效应 | exp1, exp2, exp3 | 未预设 |
| H4 | 收益主要来自历史壳价值/重组等特殊事件 | exp4, exp5, exp6 | 未预设 |
| H5 | 收益集中于少数极端盈利股票 | exp4 | 未预设 |
| H6 | 收益集中于特定年份（2016-2020） | exp5 | 未预设 |
| H7 | ST/退市/停牌数据缺失或处理错误造成虚假收益 | exp6 | 未预设 |
| H8 | 固定滑点高估可成交收益，提高成本后策略失效 | exp7, exp8 | 未预设 |
| H9 | 资金容量受限，大资金下收益显著衰减 | exp8 | 未预设 |
| H10 | 降低换手/延长持有可改善风险调整收益 | exp9 | 未预设 |
| H11 | 策略可跑赢同市值等风格匹配随机组合 | exp10 | 未预设 |

### Shadow Portfolio（本地模拟前瞻）

- 预测账本：`2431` 条（`historical_replay`=2430，`prospective_snapshot`=1），signal 日期 `2016-01-04..2026-12-23`，最近 target 日期 `2026-12-24`；已验证 `2430` 条，待验证 `1` 条。
- 历史回放验证：`2016-01-05..2026-01-05`，平均目标股数 `30.0`、平均有价目标 `30.0`，日均单边换手 `11.44%`，单边成本假设 `0.11%`，平均日超额 `0.0556%`（t=3.98），与等权基准日收益相关 `0.906`，年化跟踪误差 `10.93%`，相对等权胜率 `53.54%`。
- 与引擎信号一致性：共享信号日 `510` 个，精确一致 `510` 个（`100.00%`）；Engine weekly signals vs shadow daily predictions on the same signal dates; 2015-12-31 engine signal is outside the 2016-2025 shadow replay range.
- 预测记录写入后不可覆盖（write-once；内容相同重复生成幂等，内容冲突抛出错误）；历史回放仅用于账本与引擎一致性校验，不作为独立样本外证据。


## 13. Known limitations

- **No pristine holdout.** 2016–2025 (incl. 2023–2025) has been viewed in
  earlier phases; 2026 bars are loaded in the warehouse. All results are
  exploratory; forward validation starts with data after 2026-12-23.
- **Historical free-float shares unavailable** → `free_float_market_cap`
  registered unavailable (empty panel), never substituted with float shares.
- **Estimated total shares:** 258 symbols (87,904 rows; mostly delisted) use
  Baidu-implied total shares flagged `is_estimated=true`; 30.1% of B's selected
  rows rely on estimates vs 12.6% for A and 0% for C; intra-period share
  changes are not captured for these symbols. Accuracy vs cninfo on 40 active
  symbols: median abs error 0.0, p90 0.0002, 98.7% within 10%.
- **ST coverage:** legacy = SZ name-change only; BaoStock per-symbol SH+SZ
  `isST` covers 3,930 symbols, 1,912 failed (code-prefix tail
  601/603/605/688/689/920) → UNKNOWN, never FALSE; BJ unsupported.
- **Industry** = CSRC quarterly snapshots (as-of carry; changes lagged);
  SW history stored but not primary.
- **Index constituents** not fully PIT (current-membership backfill risk; CSI
  2000 current only) → not used for selection/benchmark construction.
- **Suspensions** proxied by BaoStock `tradestatus` and missing bars; no full
  historical suspension announcements. **Limit prices** theoretical (no
  historical pools). **Delisting** effective dates only; no announcement date;
  settlement at last close × (1 − haircut).
- **No opening-auction volume, tick/order-book or calibrated market-impact
  data** → conservative open proxies capacity with prior-day volume; sqrt
  impact and capacity results are stress-test assumptions, not real capacity.
- **No shell-value / restructuring event labels** → cannot attribute returns
  directly to shell value (indirect evidence: 26% ST exposure, delisting-risk
  stress).
- **Research panel listing age** uses the panel calendar (400-day warmup); for
  the 250-day baseline and 2016–2025 window it coincides with the engine's
  full-calendar age for all relevant names.

## 14. Final answers to the 20 questions

1. **原始 318.73% 收益是否可以精确复现？** 是。冻结 Phase 3.1 配置在真实仓库上复现：累计 +318.72828866%、年化 +16.01033561%、Sharpe 0.798434717、最大回撤 −46.09833342%，与 Phase 3.1 artifact 逐项绝对差 0.0（`reference_exact_match=true`）；legacy 17,408 个分区未变，exp4 逐股票 P&L 与期末净值对账差 1.4e-9 CNY。
2. **低流动性与小市值的相关性有多大？** PIT 周频截面 Rank 相关 `amount_mean_20` vs 总市值 +0.636（vs 流通市值 +0.627、股价 +0.225、换手 +0.418、Amihud −0.894、波动率 +0.445）；低成交额策略 A 与最小总市值策略 B 持仓平均 Jaccard 0.082（占较小组合 14.6%），与最小流通市值 C 仅 0.032（6.0%）；A 选中股票平均处于市值 15.1% 分位（非最小尾部）。
3. **收益来自低流动性还是小市值？** 不是单一来源。最小总市值 B 累计 −27.3%（145 次退市结算、2020 年 −38.1%、30% 选中行依赖估算股本），最小流通市值 C 累计 +756.6%，低成交额 A +318.7%——三者持仓重合很低、经济含义不同。双重排序（S1）：每个市值分位内最低成交额组年化毛收益 23.2%/16.7%/10.9%/9.8%/5.2%，每个成交额分位内越小市值越好；A 的收益同时包含规模/流动性暴露与极端尾部选股，但中性化后的纯残差组合几乎全部亏损（cap 中性仅 +26.4%，cap+行业 −32.2%，cap+行业+价格+波动率 −70.5%）。
4. **控制市值后是否存在独立预测能力？** 证据混合、不稳健。控制市值后 Rank IC 仍显著为负（−0.0242 OLS-level，HAC t −4.23；−0.0531 rank-OLS，t −10.19；Huber −0.0390，t −7.83）；但水平 Fama-MacBeth 斜率加市值后不显著（−0.00032，t −1.42，p=0.156）。联合控制市值+行业+价格+波动率后：rank-OLS Rank IC −0.0185（t −8.29）与 FM rank 斜率 −0.00317（t −4.42）仍显著为负，但 OLS 水平 IC 反号 +0.0179（t +5.01）、Huber 不显著（−0.0014，t −0.68），极端 bottom-30 残差 5 日收益 0.00%（t 0.04）。结论：至多存在弱且方法依赖的秩次残差效应，不足以认定为稳健的独立可交易溢价。
5. **过去十年哪些年份贡献了主要收益？** 2016–2020 复利 +34.8%，2021–2025 复利 +210.6%。最佳年份：2025 +64.9%、2021 +55.5%、2016 +35.4%、2019 +31.8%、2023 +27.6%；最差：2017 −19.4%、2018 −13.8%、2022 −5.2%。2024 全年 +0.15% 但最大回撤 −32.9%（1–2 月小微盘流动性危机期间 −32.6%）。
6. **收益是否依赖少数股票？** 否。983 只不同股票（607 盈 / 376 亏）；Top1/5/10/20/50/100 占正 P&L 的 2.64%/8.53%/14.10%/23.51%/43.48%/60.93%（占全部利润的 4.57%/14.73%/24.34%/40.58%/75.05%/105.18%）；正收益 HHI 0.0056；13,357 笔交易，卖出胜率 53.3%，盈亏比 1.48。
7. **去除极端盈利股票后表现如何？** 事后固定损益剔除 Top1/5/10/20/50 后累计残差 +304.2%/+271.8%/+241.2%/+189.4%/+79.5%；排除相关股票重跑回测 +311.3%/+290.7%/+257.1%/+272.3%/+186.9%。剔除 50 只最佳股票后仍保留显著正收益，收益不依赖少数极端股票（两种排除均使用未来信息，仅作事后诊断）。
8. **排除历史 ST 和停复牌风险后表现如何？** 原策略持仓期间 26.1% 交易日实际为 BaoStock ST（legacy 仅覆盖 SZ，ST 未知占 75.9%）；排除已知 ST（BaoStock/merged）反而提升至 +475.0%（年化 19.9%、Sharpe 0.897）；排除 ST 未知（偏向 601/603/605/688/689/920 代码段）+457.6%；排除近 20 日缺失/停牌（D）与 A 完全相同 +318.7%；排除长期停牌（E）+333.8%；<2 元（G）+346.5%、<5 元（H）+306.8%；上市≥500 日（I）+451.9%、≥750 日（J）+399.6%。退市折价 25%/50%/75%/100% → 累计 +239.9%/+174.1%/+118.0%/+72.9%；89 只持仓股票最终退市（9.05%），26 次退市结算。ST/退市风险不造成虚假高收益，但 0% 折价假设与 ST 暴露是脆弱点。
9. **滑点提高到 10、20、50、100 bps 后表现如何？** 固定每边不利滑点：0/5/10/20/30/50/100/200 bps 累计 +366.3%/+318.7%/+279.8%/+208.8%/+152.3%/+66.4%/−40.9%/−90.2%；年化 17.3%/16.0%/14.8%/12.4%/10.1%/5.4%/−5.3%/−21.4%；Sharpe 0.85/0.80/0.75/0.65/0.55/0.35/−0.15/−1.22。
10. **盈利临界交易成本是多少？** 额外固定滑点盈亏平衡约 **81.0 bps/边**（累计口径线性插值，区间 50–100 bps），年化口径约 75.3 bps/边。50 bps 时年化仍有 5.4%，100 bps 转为负收益。这是固定滑点情景临界值，不等同真实市场冲击或容量。
11. **100 万元、500 万元、1000 万元分别表现如何？** ADV20 参与率上限 10%、5bps 滑点情景下：100万: 累计 333.11%、年化 16.42%、Sharpe 0.814、成交率 83.06%、平均现金权重 1.25%；500万: 累计 357.46%、年化 17.08%、Sharpe 0.836、成交率 82.52%、平均现金权重 0.75%；1000万: 累计 399.47%、年化 18.15%、Sharpe 0.878、成交率 80.33%、平均现金权重 0.94%。所有容量结果均为模型条件下估计，不代表真实容量；不同参与率/冲击/滑点情景见第18节。
12. **每周和每月调仓有什么差异？** 30 只等权：周频累计 +318.7%、年化 16.0%、Sharpe 0.798、换手 20.3×、成本 45.2 万元；月频 +300.6%、年化 15.5%、Sharpe 0.758、换手 12.0×；日频 +287.4%、Sharpe 0.761、换手 30.8×；季度 +498.5%（仅单一样本路径，不作为最优参数选定）。月频降换手但风险调整略逊，周频–季频 × 20–50 只形成稳定区域。
13. **持有 30 只、50 只和 100 只有什么差异？** 周频等权：30 只 +318.7%/年化 16.0%/Sharpe 0.798/MDD −46.1%/换手 20.3×；50 只 +347.5%/16.8%/0.819/−43.5%/19.3×；100 只 +275.1%/14.7%/0.736/−40.4%/17.7×。30–50 只是稳定区域，100 只以上收益与换手同时下降。
14. **是否能够跑赢同市值匹配随机组合？** 在测试的 7 种风格匹配画像下均跑赢 100/100 个随机种子（单侧经验 p=0.0099，为 100 次下的最小值）：同市值匹配随机中位数累计 −4.36%（均值 −2.43%）、同市值+行业 +4.58%、同市值+波动率 +35.60%、同行业 −49.91%、同价格 −48.29%、同成交额分位 +56.59%、同换手 −23.39%，低流动性 +318.73%。注意匹配按 5 分位桶（如成交额最低 20%），目标为桶内最低 30 名，因此对照也度量了“极端尾部”效应；全市场随机（Phase 3.1，1000 次）均值 −57.69% 单独列示、不混淆。
15. **是否发现任何回测逻辑错误？** 未发现导致原始 +318.73% 虚增的前视/会计/撮合/幸存者错误（exp0 与 Phase 3.1 artifact 逐项一致；PIT 退市检查 0 次提前选股；exp4 对账 1.4e-9；前视/截断测试通过）。独立审查发现并已修复一批 Phase 3.2 新路径缺陷：共享因子缓存键未含 override 面板内容哈希（exp3 中性化回测可能全部复用 raw 结果）、exp3 残差面板遗漏窗口前首个信号日、研究层股票年龄/退市/ST 边界与引擎不一致、exp10 汇总未校验实现指纹/数据版本/完整性、ADV20 参与率上限对近期有停牌的股票误拒单（缺失日按零成交额计入均值）、shadow 写入不可覆盖与代码指纹变化冲突。全部修复、加回归测试并在最终指纹下重跑全部实验（`docs/PHASE3_2_REVIEW.md`）。仍存在的是模型假设：固定滑点、无开盘集合竞价量、冲击模型未校准。
16. **哪些收益来源可以得到证据支持？** (1) 横截面低成交额本身与未来 5 日收益负相关（raw rank IC −0.057，HAC t −10.3），且低成交额策略显著跑赢等权、指数与 7 类风格匹配随机；(2) 但回归与中性化残差组合显示收益主要来自“规模+行业+价格+波动率+ST/微盘”暴露组合：联合中性化后水平 IC 反号、极端尾部溢价归零、残差组合亏损（仅 cap 中性 +26%）；(3) 短周期周频–季频调仓是必要的（年度调仓收益大幅衰减），50 bps 以内成本仍可存活（临界约 81 bps/边）；(4) Amihud 高非流动性有显著正 IC/FM 斜率但 top-30 多头组合在原始与全部中性化变体均亏损（IC 与可交易组合脱节）。(5) 不支持：低价股效应（E −81%）、单年集中、少数股票依赖。结论：支持“低成交额/微盘暴露组合在低成本下存在样本内收益”，不支持“独立于暴露、对成本与容量稳健的可交易流动性 Alpha”。
17. **哪些问题由于历史数据缺口无法验证？** 历史自由流通股本/自由流通市值（unavailable，不可用流通股本替代）；历史行业逐日分类（仅 CSRC 季度快照 as-of）；历史指数成分股完整 PIT（hs300/zz500 可能当前成分回溯、CSI2000 仅当前快照 → 未用于选股）；BJ 交易所 ST/状态（BaoStock 不支持）；历史停复牌公告全量（以 BaoStock tradestatus + 缺 bar 代理）；历史涨跌停价/涨跌停池（仅理论模型）；无开盘集合竞价成交量/逐笔数据；无校准市场冲击数据；无退市公告精确披露日、壳价值/重组事件标识；258 只（多为已退市）股票总股本为 Baidu 反推估算（`is_estimated=true`）；SH 部分股票 ST 覆盖因 BaoStock 黑名单失败为未知（1912 只，集中在 601/603/605/688/689/920）；2016–2025 已反复研究、2026 行情已入库，无法声称任何历史区间为未查看保留集。
18. **哪些研究方向值得进入 Phase 3.5？** (a) 把低成交额/微盘作为风险暴露与执行成本维度纳入多因子组合，而不是独立信号；在规模/行业/价格/波动率中性化的多因子框架中检验残差秩效应的经济价值；(b) 执行微观结构：真实开盘集合竞价量、逐笔/高频校准冲击与分批成交成本（数据若可得）；(c) 事件研究：ST/摘帽、退市整理、重组/壳价值事件的历史 PIT 标注；(d) 数据补齐后重做中性化/容量（自由流通股本、逐日行业、退市公告）；(e) 继续本地 Shadow 前瞻验证（下一未入库交易日起），不做实盘。
19. **哪些研究假设应该放弃？** 放弃“低流动性是独立于市值/行业/价格/波动率、可承受现实成本与大资金且稳健的可交易 Alpha”这一假设：联合中性化后水平 IC 反号、极端尾部溢价消失、残差多头组合亏损、固定滑点临界约 81 bps/边、容量随资金显著衰减、26% 持仓日为 ST 且退市折价敏感（50% 折价累计降至 +174%）。保留“低成交额/微盘暴露是重要的风险与执行成本维度、在低成本小资金下存在样本内收益”的定位；任何后续确认性结论必须依赖 2026-12-23 之后的新数据前瞻验证。
20. **是否具备开展独立前瞻模拟验证的条件？** 具备本地模拟条件：Shadow 模块实现写入不可覆盖的每日 PIT 预测（保存当时信号、股票池快照、data_version、代码/实现指纹与模式），已保存 2,431 条预测并完成 2,430 条历史回放验证（仅作为预测账本校验，非独立样本）；当前仓库最新行情 2026-12-23，下一交易日 2026-12-24 的预测已保存待验证（pending=1）。限制：仅本地模拟、不接券商、不实盘、不创建外部定时任务；2026 已有行情入库，不构成未查看保留集；真正独立前瞻证据需从 2026-12-23 之后持续积累新数据。

## 15. Reproduce

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab phase32 status --json
uv run quantlab phase32 run --config configs/experiments/phase3_2.yaml --force
uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0 --force   # shards 0..3
uv run quantlab phase32 summarize --group exp10
uv run quantlab phase32 report            # artifacts/experiments/phase3_2/report.html + summary.md
uv run pytest -q && uv run ruff check .
```
