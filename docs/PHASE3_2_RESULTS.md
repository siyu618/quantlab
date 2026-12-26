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
{{EXP7_TABLES}}

## 9. Experiment 8 — capital capacity

{{EXP8_SECTION}}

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

{{EXP11_SECTION}}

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

{{FINAL_ANSWERS}}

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
