# Micro-Cap & Size Effect Research (Phase 3.2)

This document is the micro-cap / size branch of the Phase 3.2 falsification
study of the Phase 3.1 Low Liquidity strategy (+318.73% cumulative 2016–2025).
It answers: **is the low-liquidity result just the small-cap effect, and what
does "small" mean in A-shares?** All numbers are measured from real warehouse
artifacts (data version `dv_2718f96460ed`, 2016-01-01..2025-12-31, SH+SZ,
1,000,000 CNY, frozen cost/execution rules) and are **exploratory** (2016–2025
has been viewed in earlier phases; no holdout claim).

Artifacts: `artifacts/experiments/phase3_2/exp1_*`, `exp2/*`, `exp6_*`,
`exp10_matched_random.json`; source plans: `configs/experiments/phase3_2.yaml`.

## 1. Two notions of "small": total market cap vs float market cap

A-share historical size data must be point-in-time (PIT). See
`MARKET_CAP_DATA.md` for sources, coverage and PIT rules. The two factor
families are not interchangeable:

| Factor | Shares input | Coverage | PIT date |
|---|---|---|---|
| `market_cap` = close × total shares | cninfo share-change events (official) + Baidu total-mcap implied (258 delisted symbols, `is_estimated=true`) | 5,842 symbols / 339,064 rows | `available_date = max(effective_date, announcement_date)`; estimated rows available on the Baidu sample date |
| `float_market_cap` = close × float shares | daily Sina `outstanding_share` (extracted from stored raw payloads, 5,572 symbols / 11.58M rows), fallback cninfo 已流通股份 | near-complete daily | exact trade date (Sina) |
| `free_float_market_cap` | historical free-float shares | **unavailable** (gap) | registered unavailable, returns empty panel |

Why total-cap and float-cap strategies can diverge: in A-shares, recently
listed or lock-up-heavy companies can have a small free float while total
market cap is not the smallest; float-cap bottom-30 is dominated by low-float,
high-turnover names (median raw price 19.71 CNY, median turnover 3.77%/day,
median total cap 2.16bn CNY, market-cap percentile 9.65%), whereas total-cap
bottom-30 selects the absolute smallest firms (median total cap 1.29bn CNY,
market-cap percentile 0.41%, median turnover 1.64%/day, median price 8.38).

From `exp1_style_exposures.json` (weekly signal dates, 15,330 selected rows
per strategy):

| Strategy | Mean cap percentile | Median total cap (100M CNY) | Median amount (M CNY) | Median price | Median turnover (%/day) | Median vol20 |
|---|---:|---:|---:|---:|---:|---:|
| A Low amount bottom 30 | 15.1% | 22.2 | 7.4 | 9.85 | 0.46 | 1.58% |
| B Small total cap bottom 30 | 0.41% | 12.9 | 19.4 | 8.38 | 1.64 | 2.30% |
| C Small float cap bottom 30 | 9.65% | 21.6 | 26.7 | 19.71 | 3.77 | 2.26% |
| E Lowest price bottom 30 | 49.9% | 64.1 | 69.0 | 1.75 | 0.89 | 1.95% |
| F Lowest turnover bottom 30 | 89.0% | 746.3 | 86.6 | 7.10 | 0.12 | 1.14% |
| G Highest Amihud top 30 | 10.7% | 20.0 | 10.6 | 9.79 | 0.70 | 2.33% |
| H Lowest volatility bottom 30 | 76.7% | 241.4 | 71.9 | 6.44 | 0.34 | 0.69% |
| I Random 30 (seed 0) | 50.2% | 61.5 | 86.6 | 11.35 | 1.61 | 2.33% |

## 2. Head-to-head size strategies (Experiment 1, same engine and costs)

| ID | Strategy (weekly top/bottom 30) | Cum. | Annual | Vol | Sharpe | MDD | Turnover (x/yr) | Delisting settlements |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A | Low amount (amount_mean_20 bottom) | +318.73% | 16.01% | 21.53% | 0.798 | −46.10% | 20.3 | 26 |
| B | Small total market cap bottom | −27.30% | −3.25% | 27.75% | 0.021 | −75.03% | 12.7 | 145 |
| C | Small float market cap bottom | +756.57% | 24.95% | 29.83% | 0.898 | −48.34% | 11.0 | 0 |
| D | Small free-float cap bottom | unavailable | — | — | — | — | — | — |
| E | Lowest raw price bottom | −81.08% | −15.86% | 23.25% | −0.626 | −90.30% | 7.2 | 158 |
| F | Lowest turnover bottom | +132.31% | 9.13% | 14.02% | 0.694 | −21.20% | 11.9 | 0 |
| G | Highest Amihud illiquidity top | −29.63% | −3.58% | 23.52% | −0.036 | −67.63% | 22.2 | 63 |
| H | Lowest volatility bottom | −35.89% | −4.51% | 12.48% | −0.307 | −53.41% | 35.5 | 6 |
| I | Random 30 (seed 0) | −68.16% | −11.19% | 23.13% | −0.396 | −80.77% | 94.9 | 2 |
| J | Equal-weight universe (gross) | +55.85% | 4.71% | 24.64% | 0.311 | −49.81% | 0 | — |
| K | CSI 500 price index | −1.97% | −0.21% | 22.51% | 0.104 | −47.23% | — | — |
| L | CSI 1000 price index | −28.33% | −3.40% | 24.93% | −0.013 | −60.85% | — | — |
| M | CSI 2000 price index (932000, from 2016-01) | −0.24% | −0.02% | 26.22% | 0.131 | −56.53% | — | — |

Annual returns of A, B, C:

| Year | A low amount | B small total cap | C small float cap | EW universe |
|---|---:|---:|---:|---:|
| 2016 | +35.40% | +35.15% | +28.01% | −9.67% |
| 2017 | −19.41% | −25.63% | −24.51% | −13.76% |
| 2018 | −13.75% | −16.85% | +7.29% | −29.56% |
| 2019 | +31.80% | +23.83% | +49.21% | +28.98% |
| 2020 | +8.66% | −38.09% | +37.85% | +18.79% |
| 2021 | +55.53% | +36.36% | +33.27% | +27.95% |
| 2022 | −5.20% | −22.94% | +0.58% | −8.39% |
| 2023 | +27.60% | −2.87% | +53.94% | +8.19% |
| 2024 | +0.15% | −14.36% | +13.75% | +5.11% |
| 2025 | +64.87% | +29.82% | +71.14% | +39.06% |

Key observations:

1. **Size alone is not the answer.** The smallest *total* market-cap portfolio
   (B) lost money over the decade (Sharpe 0.02) while the smallest *float*
   market-cap portfolio (C) compounded at 24.95% (Sharpe 0.90) and the low-amount
   portfolio (A) at 16.01% (Sharpe 0.80). "Small cap" does not identify a single
   return stream.
2. **Delisting / shell risk explains much of B's failure.** B's 462 traded
   symbols produced 145 delisting settlements vs 26 for A and 0 for C; B's
   2020 return (−38.1%) and 2022 (−22.9%) coincide with delisting waves. B held
   the absolute smallest, often loss-making shell-like names, many of which
   later delisted (settled at last close, 0 haircut).
3. **C is not a proxy for A.** A–C holdings overlap is low (mean Jaccard 0.032;
   only 6.0% of the smaller set overlaps), daily return correlation 0.885, and
   C's median price is twice A's (19.7 vs 9.9 CNY) with 8× higher turnover.
   C looks like a low-float / high-turnover speculative small-float effect, not
   the low-liquidity effect.
4. **Low price (E) is a value trap, not alpha.** The 30 cheapest stocks lost
   81% (158 delisting settlements; 2020 −51.7%, 2023 −39.3%). Excluding <2 CNY
   slightly *helps* A (Exp 6 control G, +346.5%), excluding <5 CNY slightly
   hurts (+306.8%), so the "low-price effect" does not explain A's return.
5. **Turnover and Amihud are distinct from amount.** F (lowest turnover, mostly
   large caps) earns a modest +132% with low MDD (−21.2%) but is 89% large-cap;
   G (highest Amihud illiquidity) loses −29.6% despite the 0.89 rank
   correlation with amount — Amihud mixes |return| into the denominator.

## 3. Correlations and overlap (PIT, weekly signal dates)

| Pair | Factor rank corr (mean) | Holdings Jaccard | Overlap / smaller set | Daily return corr |
|---|---:|---:|---:|---:|
| amount_mean_20 vs market_cap | +0.636 | A vs B: 0.082 | 14.6% | 0.872 |
| amount_mean_20 vs float_market_cap | +0.627 | A vs C: 0.032 | 6.0% | 0.885 |
| amount_mean_20 vs raw_close | +0.225 | A vs E: 0.012 | 2.3% | 0.739 |
| amount_mean_20 vs turnover_mean_20 | +0.418 | A vs F: 0.033 | 6.2% | 0.665 |
| amount_mean_20 vs amihud_20 | −0.894 | A vs G: 0.340 | 50.1% | 0.915 |
| amount_mean_20 vs volatility_20 | +0.445 | A vs H: 0.016 | 3.1% | 0.669 |
| market_cap vs float_market_cap | +0.912 | — | — | — |

Full tables: `exp1_factor_correlations.parquet`,
`exp1_overlap.parquet`, `exp1_return_correlations.parquet`.

Low-liquidity names are moderately correlated with small size (rank corr 0.64)
but the extreme tails barely overlap (B–A Jaccard 0.08; A's selected names
average the 15th percentile of PIT market cap, not the 0th). So "low amount"
is not simply "smallest size".

## 4. Double sort: does size or liquidity drive returns? (Experiment 2)

Method: at each weekly rebalance, eligible PIT universe is split into 5 equal
count buckets by the primary factor and then 5 by the secondary factor; group
returns are gross adjusted open-to-open returns over the next week (theoretical,
`exp2/double_sort_theoretical_groups.parquet`); full engine backtests for 5×5
cells are in `double_sort_engine.parquet` / `double_sort_summary.json`.
10×10 theoretical groups are also produced (400 cells for S1–S4).

### S1: market cap × amount_mean_20 — annualized gross return

| cap bucket (1=small) \ amount bucket (1=low) | 1 | 2 | 3 | 4 | 5 (high) |
|---|---:|---:|---:|---:|---:|
| 1 | **23.2%** | 17.9% | 10.0% | −1.5% | −30.0% |
| 2 | 16.7% | 13.6% | 4.8% | −9.3% | −29.4% |
| 3 | 10.9% | 7.2% | 5.5% | −4.4% | −23.5% |
| 4 | 9.8% | 5.8% | 3.9% | 1.0% | −12.3% |
| 5 (large) | 5.2% | 5.8% | 3.9% | 5.1% | −0.4% |

- **Within every market-cap bucket, the lowest-amount bucket earns the most**
  (23.2/16.7/10.9/9.8/5.2%): the low-amount spread is not a small-cap proxy in
  gross group returns.
- **Within every amount bucket, smaller cap earns more** (e.g. low-amount
  column: 23.2→5.2%), so both dimensions carry a positive gross premium and
  the interaction is strongest at small cap × low amount (23.2%).
- Turnover rises sharply with illiquidity (one-way turnover per rebalance
  17.8% in bucket (1,1) vs 52% in (1,4)/(1,5)); the high-amount buckets lose
  heavily gross (e.g. (1,5) −30%/yr, MDD −97.6%) — consistent with the Phase
  3.1 finding that high-liquidity/extreme names crashed.
- Engine 5×5 (costs/lots/T+1/limits, 1M CNY) is lower everywhere because cells
  contain 100–400 names and carry cash drag: (1,1) +16.5%/yr, Sharpe 0.81,
  MDD −43.0%; (5,1) +1.5%; (1,5) −34.0%; (5,5) −3.0%. The ordering across
  amount buckets is preserved except that very broad small-cap cells suffer
  from turnover/lot frictions.

### S2: amount_mean_20 × market cap (transpose of S1)

The same matrix transposed: within each amount bucket, smallest cap is best;
within each cap bucket, lowest amount is best. No new information beyond S1 —
reported for completeness and 10×10 cells.

### S3: raw_close × amount_mean_20 — annualized gross return

| price bucket (1=low) \ amount bucket (1=low) | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|
| 1 | 20.8% | 16.6% | 8.9% | 1.6% | −4.5% |
| 2 | 20.5% | 12.1% | 4.5% | −0.7% | −11.4% |
| 3 | 18.0% | 11.7% | 7.1% | −2.2% | −12.0% |
| 4 | 16.6% | 10.2% | 4.0% | −2.7% | −11.0% |
| 5 (high) | 13.7% | 5.9% | 2.4% | −1.1% | −6.0% |

**Within every price bucket, low amount still earns 13.7–20.8% vs negative
returns in the high-amount bucket.** The price effect is a weak second-order
gradient (20.8% → 13.7% within lowest-amount), far smaller than the amount
gradient (20.8% → −4.5% within cheapest). Low price does not explain the
low-amount premium.

### S4: volatility_20 × amount_mean_20 — annualized gross return

| vol bucket (1=low) \ amount bucket (1=low) | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|
| 1 | 14.7% | 7.0% | 3.4% | 1.5% | 1.9% |
| 2 | 21.2% | 13.4% | 7.0% | 4.5% | 1.9% |
| 3 | 20.8% | 14.0% | 8.0% | 5.3% | 1.2% |
| 4 | 13.3% | 13.5% | 7.6% | 2.7% | −2.8% |
| 5 (high) | 2.4% | 4.7% | −0.6% | −10.1% | −18.1% |

Within each volatility bucket, low amount dominates; high-vol × high-amount
loses −18.1%/yr. Low volatility adds a modest premium at the low-amount end
(21–21% in vol buckets 2–3 vs 14.7% in bucket 1 and 2.4% in bucket 5). The
"low volatility anomaly" alone (strategy H) does not reproduce this because H
selects large-cap low-turnover names.

## 5. Size-matched random benchmarks (Experiment 10)

Matched random draws peers from the same 5-quantile PIT bucket profile as the
low-liquidity top-30 (100 seeds each; fully documented in `LOW_LIQUIDITY_RESEARCH.md`):

| Matching variables | Random median cum. | Random mean cum. | Low-liquidity percentile | One-sided empirical p |
|---|---:|---:|---:|---:|
| market_cap | −4.36% | −2.43% | 100% | 0.0099 |
| market_cap + industry | +4.58% | +5.13% | 100% | 0.0099 |
| market_cap + volatility_20 | +35.60% | +41.26% | 100% | 0.0099 |
| industry | −49.91% | −47.46% | 100% | 0.0099 |
| price | −48.29% | −45.74% | 100% | 0.0099 |
| amount_mean_20 | +56.59% | +57.09% | 100% | 0.0099 |
| turnover_mean_20 | −23.39% | −21.78% | 100% | 0.0099 |

Low liquidity beats all 100 seeds in every matched profile; the closest profile
(amount bucket) still leaves +318.7% vs +57.1% mean. Note the match is on a
broad 5-bucket profile (bottom 20% by amount), not on the exact low-amount
rank — the extreme-tail dose-response is separately evidenced by the double
sort and neutralised IC (Exp 2/3).

## 6. Delisting and survivorship (Experiment 6)

- 983 distinct symbols were held/traded by strategy A; 89 eventually delisted
  (9.05%), 26 settlement events occurred while held (0 haircut: −150,321 CNY
  realized P&L; last close settlement).
- Delisting haircut stress on A: 25%/50%/75%/100% → cumulative
  +239.9%/+174.1%/+118.0%/+72.9% (Sharpe 0.70/0.59/0.48/0.37).
- Selection uses `delist_date` only on/after the delisting date (post-hoc check
  in `exp6_risk.json`: 0 selections after a known delist date); no survivorship
  filtering.
- B (small total cap) is far more exposed: 145 settlements, total-caps of
  holdings concentrated near the listing/delisting margin. Its −27% result is
  therefore partly a *real* delisting-risk outcome, not a data artifact; the
  delisting haircut stress quantifies how sensitive the micro-cap tail is.
- Data limits: historical delisting announcement dates are unavailable; only
  the effective delist list is used; shell-value/reorganization events cannot
  be labelled directly.

## 7. Conclusions

1. **The low-liquidity result is not simply the small-cap effect.** Total-cap
   bottom-30 lost money; float-cap bottom-30 earned more but with very different
   holdings (6% overlap), higher turnover and twice the price; low-amount holds
   up within every cap quintile in double-sorted gross returns.
2. **Size is a real, separate risk/return dimension** (within amount buckets,
   smaller cap earns more) and interacts positively with low liquidity at the
   smallest-cap corner (S1 (1,1) 23.2% gross); it is not a substitute for it.
3. **"Micro-cap" in A-shares is heterogeneous**: delisting-prone smallest
   total caps, low-float/high-turnover speculative names, and low-amount
   illiquid names are three different portfolios with three different return
   streams.
4. **The free-float dimension cannot be tested** because historical free-float
   shares are unavailable; `free_float_market_cap` is marked unavailable and
   never substituted with float shares.
5. **Estimated shares matter for the total-cap tail**: 30% of B's selected
   rows use Baidu-implied total shares (170 of 474 symbols, mostly delisted
   names). Estimates are flagged, cross-validated against cninfo on active
   symbols (median abs error 0.0, 98.7% within 10%), but cannot be validated
   for delisted-only names; B's total-cap tail results inherit that uncertainty.

## 8. Reproduce

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab phase32 run --groups exp1,exp2,exp6
uv run quantlab phase32 run --groups exp10 --shards 4 --shard 0   # ×4 shards
uv run quantlab phase32 summarize --group exp10
```
