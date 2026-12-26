# Low-Liquidity Alpha Falsification Study (Phase 3.2)

**Research stage:** exploratory. 2016–2025 (including 2023–2025) has already
been viewed in Phase 2/3/3.1, and 2026 bars are loaded in the warehouse; no
year is claimed as an independent holdout. Nothing in this document is
investment advice.

**Data:** warehouse `/Users/zhiyutian/quantlab/data`, data version
`dv_2718f96460ed` (extends base `dv_aa0f5ec7e4e8`; 17,408 legacy partitions
unchanged). Experiment artifacts: `artifacts/experiments/phase3_2/`.
All experiments share the same universe (SH+SZ research universe), cost model,
PIT filters and execution engine unless a dimension is explicitly varied.

**Framing.** Phase 3.1 found that a weekly low-liquidity strategy (bottom 30 by
trailing 20-observation average traded amount, equal weight, close signal →
next-open execution, 1M CNY) earned +318.73% cumulative / +16.01% annualised /
Sharpe 0.798 / MDD −46.10% over 2016–2025, versus −79.13% for high liquidity
and −57.69% mean for 1,000 full-market random seeds. Phase 3.2 treats this as a
**hypothesis to falsify**, not as validated alpha. Every experiment, including
negative results, is retained (`LOW_LIQUIDITY_RESEARCH.md`,
`MICRO_CAP_RESEARCH.md`, `EXECUTION_REALISM.md`, `STRATEGY_CAPACITY.md`).

---

## 1. Experiment 0 — exact reproduction

Frozen Phase 3.1 config re-run under Phase 3.2 code
(`p32_exp0_repro_low_liquidity_td`):

| Metric | Phase 3.1 artifact | Phase 3.2 reproduction | Abs diff | Config expected |
|---|---:|---:|---:|---:|
| Cumulative return | 318.72828866% | 318.72828866% | 0.0 | 318.73% |
| Annualized return | 16.01033561% | 16.01033561% | 0.0 | 16.01% |
| Annualized volatility | 21.53246127% | 21.53246127% | 0.0 | — |
| Sharpe | 0.798434717 | 0.798434717 | 0.0 | 0.798 |
| Max drawdown | −46.09833342% | −46.09833342% | 0.0 | −46.10% |
| Total costs (CNY) | 451,561.56 | 451,561.56 | 0.0 | — |
| Annualized turnover | 20.346× | 20.346× | 0.0 | — |

`match_flags` are all true; abs differences vs the Phase 3.1 artifact are 0.0
within 1e-9 (`exp0_reproduction.json`). The config hash differs from Phase
3.1 (`69dd840eb7ac633d` vs `0a5e2118dca5f2fb`) only because Phase 3.2 added
default-valued config fields (`execution_schedule`, `impact_model`, etc.);
trading semantics are identical. Legacy-data invariance was verified: 17,408
base partitions unchanged, 15,400 new reference partitions added.

All new experiments use new `p32_*` run IDs.

---

## 2. Experiment 1 — low liquidity vs size/price/turnover/volatility

Same engine, costs, constraints and timing; 13 strategies A–M (full table in
`MICRO_CAP_RESEARCH.md` §2; artifacts `exp1_decomposition.json`,
`exp1_strategies.parquet`, `exp1_style_exposures.json`):

| ID | Strategy | Cumulative | Annual | Sharpe | MDD | Turnover |
|---|---|---:|---:|---:|---:|---:|
| A | Low amount bottom 30 (baseline) | +318.73% | 16.01% | 0.798 | −46.10% | 20.3× |
| B | Small total market cap bottom 30 | −27.30% | −3.25% | 0.021 | −75.03% | 12.7× |
| C | Small float market cap bottom 30 | +756.57% | 24.95% | 0.898 | −48.34% | 11.0× |
| D | Small free-float cap | unavailable (data gap) | — | — | — | — |
| E | Lowest price bottom 30 | −81.08% | −15.86% | −0.626 | −90.30% | 7.2× |
| F | Lowest turnover bottom 30 | +132.31% | 9.13% | 0.694 | −21.20% | 11.9× |
| G | Highest Amihud illiquidity top 30 | −29.63% | −3.58% | −0.036 | −67.63% | 22.2× |
| H | Lowest volatility bottom 30 | −35.89% | −4.51% | −0.307 | −53.41% | 35.5× |
| I | Random 30 (seed 0) | −68.16% | −11.19% | −0.396 | −80.77% | 94.9× |
| J | Equal-weight universe (gross) | +55.85% | 4.71% | 0.311 | −49.81% | — |
| K | CSI 500 price index | −1.97% | −0.21% | 0.104 | −47.23% | — |
| L | CSI 1000 price index | −28.33% | −3.40% | −0.013 | −60.85% | — |
| M | CSI 2000 price index | −0.24% | −0.02% | 0.131 | −56.53% | — |

**Answers:**

- *Low liquidity or small cap?* Both matter but they are not the same thing:
  low-amount (A) and small-float-cap (C) earn positive, strongly correlated
  returns while small-total-cap (B) loses money; the extreme selections barely
  overlap (A–B Jaccard 0.08, A–C 0.03). Rank correlation of amount_mean_20 with
  market_cap is 0.636 (moderate), so A is *not* the smallest-cap portfolio
  (mean market-cap percentile 15.1%).
- *Low price?* No — E loses 81% with 158 delisting settlements; controlling
  price barely changes A (Exp 6 G/H).
- *Amihud illiquidity?* No — G loses 30% despite the −0.89 rank correlation
  with amount; Amihud mixes absolute return into the denominator.
- *Turnover/volatility?* Low-turnover (F) earns a modest risk-adjusted return
  with much lower drawdown but is an 89th-percentile large-cap portfolio; low
  volatility (H) loses.

---

## 3. Experiment 2 — double sorts (5×5 and 10×10)

Theory groups: adjusted open-to-open gross returns on the PIT eligible
universe, weekly schedule (`exp2/double_sort_theoretical_groups.parquet`,
500 rows = 4 pairs × (5×5 + 10×10)); full engine backtests for all 100 5×5
cells (`exp2/double_sort_engine.parquet`). Detailed matrices are in
`MICRO_CAP_RESEARCH.md` §4.

- **S1 market cap × amount** (annualized gross): within every cap quintile,
  lowest-amount bucket is best (23.2% / 16.7% / 10.9% / 9.8% / 5.2%); within
  every amount bucket, smaller cap is best. Controlling market cap does **not**
  remove the low-amount spread; controlling amount does **not** remove the
  size spread. The strongest corner is small-cap × low-amount (23.2%/yr gross;
  16.5%/yr and Sharpe 0.81 in the full engine, MDD −43.0%).
- **S2 amount × market cap**: transpose of S1, same conclusions (reported for
  completeness).
- **S3 price × amount**: within every price quintile, low amount earns
  13.7–20.8%/yr vs negative high-amount returns. Price adds only a modest
  gradient (20.8% → 13.7%) compared with amount (20.8% → −4.5%).
- **S4 volatility × amount**: within every volatility quintile, low amount
  dominates; high-vol × high-amount loses −18.1%/yr. The low-volatility premium
  is small and not a substitute for low amount.
- **Engine caveat**: broad cells (100–400 names at 1M CNY) carry lot-rounding
  and cash drag; engine returns are lower than gross theoretical returns
  everywhere, but the monotone amount ordering survives.

---

## 4. Experiment 3 — neutralisation and incremental predictability

*(see section 4.1/4.2 below — filled from `exp3/neutralization_with_engine.json`
and the complementary `amount_mean_20` neutralisation; per-date cross-sectional
regressions, no full-sample parameter fitting.)*

---

## 5. Experiment 4 — return attribution and concentration

Artifacts: `exp4_attribution.json`, `exp4_symbol_pnl.parquet`,
`exp4_exclusion_fixed.parquet`, `exp4_exclusion_rerun.parquet`.
Reconciliation: per-symbol P&L sum 3,187,282.89 CNY = final NAV − initial
capital (diff 1.4e-9).

- 983 distinct symbols were held or traded (607 with positive P&L, 376
  negative). 13,357 trades (7,104 buys, 6,253 sells); sell win rate 53.3%,
  average win 2,460 CNY, average loss −1,662 CNY, profit/loss ratio 1.48;
  maximum single-trade profit +126,870 CNY, loss −64,145 CNY.
- Concentration (share of *total* profit 3,187,283 CNY):

| Top-K symbols | Share of total P&L | Cumulative P&L (CNY) |
|---|---:|---:|
| Top 1 | 4.57% | 145,529 (688585) |
| Top 5 | 14.73% | 469,429 |
| Top 10 | 24.34% | 775,632 |
| Top 20 | 40.58% | 1,293,368 |
| Top 50 | 75.05% | 2,392,098 |
| Top 100 | 105.18% | 3,352,242 |

  HHI of positive P&L shares = 0.0056 (low; no single-stock dependence). The
  top symbol is only 4.6% of total profit; the top 50 (5.1% of traded symbols)
  produce 75% of total profit — a long right tail typical of a large
  cross-section, not a one-stock artifact.
- Post-hoc exclusion (uses future information; diagnostic only):

| Excluded top-K | Fixed P&L residual cum. | Fixed residual ann. | Rerun cumulative | Rerun annual | Rerun Sharpe |
|---|---:|---:|---:|---:|---:|
| 1 | +304.18% | 14.99% | +311.29% | 15.79% | 0.791 |
| 5 | +271.79% | 14.03% | +290.70% | 15.18% | 0.764 |
| 10 | +241.17% | 13.06% | +257.06% | 14.11% | 0.720 |
| 20 | +189.39% | 11.21% | +272.28% | 14.60% | 0.734 |
| 50 | +79.52% | 6.03% | +186.91% | 11.55% | 0.608 |

  Removing the 50 best symbols still leaves +187% cumulative (11.6%/yr) in a
  rerun; the result is broad-based and does not depend on a few extreme
  winners. Note the rerun fills the gaps with the next-ranked names, so it
  declines less than the fixed-P&L diagnostic.

---

## 6. Experiment 5 — yearly, rolling and event analysis

Artifact: `exp5_yearly.json`, `exp5_yearly.parquet`.

| Year | Start NAV | End NAV | Strategy | CSI 500 | CSI 1000 | CSI 2000 | EW universe | Excess vs EW | MDD | Sharpe | Cost ratio | Avg selected cap (100M) | Avg selected amount (M) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2016 | 926,864 | 1,354,041 | +35.40% | −17.78% | −20.01% | — | −9.67% | +45.08 pp | −20.89% | 1.368 | 3.36% | 72.9 | 29.7 |
| 2017 | 1,354,041 | 1,091,286 | −19.41% | −0.20% | −17.35% | −24.10% | −13.76% | −5.65 pp | −24.48% | −1.258 | 3.30% | 57.9 | 15.2 |
| 2018 | 1,091,286 | 941,248 | −13.75% | −33.32% | −36.87% | −33.34% | −29.56% | +15.81 pp | −30.75% | −0.671 | 3.40% | 29.4 | 5.5 |
| 2019 | 941,248 | 1,240,521 | +31.80% | +26.38% | +25.67% | +21.96% | +28.98% | +0.28 pp | −15.59% | 1.647 | 3.17% | 25.1 | 7.5 |
| 2020 | 1,240,521 | 1,347,947 | +8.66% | +20.87% | +19.39% | +15.39% | +18.79% | −10.13 pp | −11.67% | 0.536 | 2.56% | 20.1 | 6.5 |
| 2021 | 1,347,947 | 2,096,446 | +55.53% | +15.58% | +20.52% | +25.89% | +27.95% | +27.58 pp | −10.40% | 3.919 | 3.12% | 21.1 | 5.4 |
| 2022 | 2,096,446 | 1,987,468 | −5.20% | −20.31% | −21.58% | −14.77% | −8.39% | +3.20 pp | −28.46% | −0.225 | 2.51% | 22.4 | 6.4 |
| 2023 | 1,987,468 | 2,536,049 | +27.60% | −7.42% | −6.28% | +5.57% | +8.19% | +19.41 pp | −8.23% | 1.881 | 2.47% | 23.0 | 7.5 |
| 2024 | 2,536,049 | 2,539,765 | +0.15% | +5.46% | +1.20% | −2.14% | +5.11% | −4.97 pp | −32.92% | 0.004 | 1.92% | 18.2 | 8.3 |
| 2025 | 2,539,765 | 4,187,283 | +64.87% | +30.39% | +27.49% | +36.42% | +39.06% | +25.81 pp | −13.69% | 3.216 | 1.99% | 26.7 | 15.1 |

- The 2016 start NAV is 926,864 because the first rebalance fills at the
  2016-01-04 open during the circuit-breaker crash (2016 return is measured
  from the first daily NAV; the 2016 calendar-year P&L including the first-day
  loss is embedded in the 2015-12-31 signal → 2016-01-04 execution).
- **Return concentration by period is moderate, not one-regime**:
  2016–2020 compounded **+34.8%**; 2021–2025 compounded **+210.6%**. The three
  best years (2025 +64.9%, 2021 +55.5%, 2016 +35.4%) account for most of the
  gain; 2017, 2018 and 2022 are negative; 2024 is flat (+0.15%) with a −32.9%
  MDD. 2024: the Jan–Feb 2024 micro-cap liquidity crisis alone cost −32.6%
  (2024-01-02..2024-02-07); the 2024-02 rebound (+15.3%) and the Sep–Oct
  policy rally (+35.9%) only recovered to about flat for the year. 2025
  restored +64.9%.
- Event windows (public dates, `exp5_yearly.json` → `events`):
  2016 circuit breaker (2016-01-04..01-28): strategy −18.4% vs EW −26.0%;
  2018 bear (2018-01-24..12-28): −13.3% vs EW −30.1%; 2019 spring rebound:
  +29.8% vs +28.4%; 2021 small-cap year: +55.5% vs +27.9%;
  2024-01-02..02-07 micro-cap crisis: −32.6% vs EW −28.1% (CSI 2000 −33.3%);
  2024-02-06..02-23 rebound: +15.3% vs +21.3%; 2024-04-12..04-30 post
  "新国九条" small-cap adjustment: −1.8% vs +0.3%; 2024-09-24..10-08 policy
  rally: +35.9% vs +37.0%.
- 2024-01-02..2024-02-29 execution statistics (from orders): 30 positions
  maintained throughout, 4 rejected orders (3 missing bar, 1 insufficient
  cash), 5.6 trades/day, costs 5,827 CNY (slippage 2,488), strategy −20.3% in
  Jan–Feb 2024. Trading was not frozen; the loss was price-driven, not a
  liquidity lock-up, under the fixed-slippage open-full assumption.
- Rolling windows (`rolling` in `exp5_yearly.json`):
  worst 1 month −30.2% (2024-01-09..02-07), worst 3 months −34.0%
  (ending 2024-02-07), worst 6 months −45.9%, worst 12 months −37.9%
  (2017-09-29..2018-10-18), worst 24 months −39.6% (2016-09-20..2018-10-18),
  worst 36 months −17.0% (2016-12-21..2020-02-04). 12m rolling positive ratio
  72.6%, 24m 80.0%, 36m 90.0%. Max drawdown −46.10% (peak 2017-03-21, trough
  2018-10-18, recovered 2020-08-05 after 438 trading days); longest losing
  month streak 5 months; positive months 73/120.

---

## 7. Experiment 6 — ST, delisting and suspension risk

Artifacts: `exp6_risk.json`, `exp6_controls.parquet`,
`exp6_held_stock_flags.parquet` (983 held symbols).

Held-stock risk profile (post-hoc diagnostics):

| Metric | Observed |
|---|---:|
| Held position-days | 74,187 |
| Held days with BaoStock ST=true | 19,395 (26.1%) |
| Held days with legacy (SZ name-change) ST=true | 3 (0.004%) |
| Held days with ST status unknown under legacy | 56,292 (75.9%) |
| Held days with BaoStock ST unknown | 27,777 (37.4%) |
| Held days suspended (missing bar) | 2,379 (3.2%) |
| Symbols ever ST while held (BaoStock) | 104 |
| Symbols ever suspended while held | 83 |
| Symbols resumed while held | 58 |
| Symbols with ≥2-day limit-up streak | 181 |
| Symbols with ≥2-day limit-down streak | 120 |
| Symbols with ≥20-trading-day suspension run | 57 (max 289 days) |
| Symbols finally delisted (post-hoc) | 89 (9.05% of held) |

The frozen baseline used legacy SZ-only ST history; under BaoStock SH+SZ
coverage, **26% of held position-days were actually ST** — the original
strategy is heavily exposed to SH ST names that the legacy filter did not see.
It also held stocks on suspension/resumption days (3.2% of days).

Control runs (same engine/costs; each excludes one risk):

| Control | Overrides | Cumulative | Annual | Sharpe | MDD | Δ annual vs A |
|---|---|---:|---:|---:|---:|---:|
| A original | — | +318.73% | 16.01% | 0.798 | −46.10% | 0 |
| B exclude known ST (BaoStock/merged) | `st_data_source=merged` | +474.96% | 19.89% | 0.897 | −41.04% | +3.88 pp |
| B_bao exclude known ST (BaoStock only) | `st_data_source=bao` | +474.96% | 19.89% | 0.897 | −41.04% | +3.88 pp |
| C exclude ST-unknown stocks (merged) | +`filter_exclude_st_unknown` | +457.59% | 19.51% | 0.870 | −41.91% | +3.50 pp |
| C_legacy exclude ST-unknown (legacy, excludes all SH) | legacy | +358.23% | 17.10% | 0.771 | −42.10% | +1.09 pp |
| D exclude any missing bar in last 20d | `filter_exclude_recent_gap_days=20` | +318.73% | 16.01% | 0.798 | −46.10% | 0.00 |
| E exclude ≥20d suspension run within 60d | `filter_exclude_long_suspension_run=20` | +333.79% | 16.44% | 0.816 | −45.53% | +0.43 pp |
| F exclude resumed <20d | same as D | +318.73% | 16.01% | 0.798 | −46.10% | 0.00 |
| G exclude price < 2 CNY | `filter_exclude_price_below=2` | +346.53% | 16.79% | 0.818 | −46.09% | +0.78 pp |
| H exclude price < 5 CNY | `filter_exclude_price_below=5` | +306.81% | 15.66% | 0.754 | −44.16% | −0.35 pp |
| I min listing 500 trading days | `min_listing_days=500` | +451.86% | 19.38% | 0.930 | −46.73% | +3.37 pp |
| J min listing 750 trading days | `min_listing_days=750` | +399.57% | 18.15% | 0.883 | −46.60% | +2.14 pp |

**Delisting settlement stress** (26 settlement events while held; policy
settle at last close with haircut):

| Haircut | Cumulative | Annual | Sharpe | MDD | Delisting realized P&L (CNY) |
|---:|---:|---:|---:|---:|---:|
| 0% | +318.73% | 16.01% | 0.798 | −46.10% | −150,321 |
| 25% | +239.87% | 13.53% | 0.698 | −46.37% | −430,609 |
| 50% | +174.12% | 11.02% | 0.592 | −46.77% | −650,093 |
| 75% | +117.95% | 8.42% | 0.480 | −47.19% | −816,103 |
| 100% | +72.92% | 5.84% | 0.368 | −47.62% | −943,550 |

**Conclusions:**

- The strategy's returns do *not* come from mis-handled ST or suspension
  filters: excluding known ST (BaoStock SH+SZ) *improves* performance (+475% vs
  +319%) — the baseline left 26% of held days exposed to SH ST names; excluding
  ST-unknown names also improves (+458%). Excluding recent missing bars has no
  effect (D = A), long-suspension names slightly improve (+334%).
- The post-hoc PIT check confirms `delist_date` is never used to rank or
  exclude stocks before delisting (0 selections after a known delist date),
  and delisting settlement losses are bounded; however the haircut stress shows
  the edge is sensitive to how delisted stocks are settled: 50% haircut cuts
  cumulative return to +174%, 100% to +73%. At the frozen 0% haircut the
  strategy is not relying on a survivorship illusion, but realistic delisting
  losses materially reduce the result.
- The high ST exposure (26% of held days) and improvement after excluding ST
  is consistent with the strategy harvesting the low-liquidity / ST / shell
  corner — an economically fragile segment (see Exp 5 2024 drawdown and
  Exp 6B's 2024–2025 behaviour).

---

## 8. Experiment 7 — execution realism and slippage (summary)

Full tables and model descriptions are in `EXECUTION_REALISM.md`; artifacts
`exp7_execution.json`, `exp7_execution.parquet`.

- **Fixed slippage (M2, per side)**: 0/5/10/20/30/50/100/200 bps → cumulative
  +366.26%/ +318.73%/ +279.82%/ +208.75%/ +152.30%/ +66.43%/ −40.88%/
  −90.16%. Linear-interpolated **breakeven ≈ 80.95 bps per side** (cumulative)
  / 75.28 bps (annualized). At 50 bps/side the return falls to +66% (Sharpe
  0.35); at 100 bps it is negative.
- **ADV20 participation cap (M3)**: per-order cap = participation × trailing
  20-trading-day average amount known before the open. Order cap, fill rate,
  partial fills, reject rate and capacity results are reported in
  `EXECUTION_REALISM.md` §2.2 after the model fix described in
  `PHASE3_2_REVIEW.md` (the first implementation rejected orders of stocks
  with a prior suspension because trailing ADV was NaN; this was fixed to a
  zero-filled trailing 20-day average, so a suspended history reduces the
  tradable size instead of rejecting the order).
- **Square-root impact stress (M4)**: `impact = Y × sigma20 ×
  sqrt(order_value / ADV20)`; Y = 0/0.1/0.25/0.5/1/2 → cumulative
  +318.7%/+308.4%/+295.5%/+272.9%/+231.1%/+169.1% (at 1M CNY). Stress-test
  assumption only; no calibration data.
- **Conservative open (M5)**: prior-day volume cap 10%, theoretical limit-up
  buys / limit-down sells unfillable; essentially the baseline at 1M CNY
  (+330.8%) because orders are ≪10% of prior-day volume; no opening-auction
  volume data exists (gap).
- **Delay / split (M6)**: delay 1d / 2d / split 2 / 3 / 5 → +337.8% / +278.7% /
  +311.4% / +284.8% / +263.0%; splitting reduces returns by 7–56 pp and leaves
  2.3–2.7k expired residual orders.

---

## 9. Experiment 8 — capital capacity (summary)

Full tables in `STRATEGY_CAPACITY.md`; artifacts `exp8_capacity.json`,
`exp8_capacity.parquet`. Capitals 100k..1B CNY × 4 scenarios (ADV20 cap 10% /
1%, cap 10% + sqrt impact Y=0.25, cap 10% + 20 bps slippage), 52 runs.

- Order/ADV grows linearly with capital: ~0.04% at 100k, ~0.27% at 1M, ~2.2%
  at 10M, ~7.3% at 100M, ~9.5% at 1B (capped at 10%). Fill rate falls from
  ~76% (100k) to ~72% (1M) to ~28% (100M) to ~4% (1B).
- Return decays with capital as the cap binds; idle cash rises sharply above
  100M (e.g. 15% at 100M, 66% at 1B under 10% cap; 85–95% at 300M–1B under 1%
  cap). Sharpe can stay high because idle cash lowers volatility — this is
  **not** improved capacity; read annualized return per invested unit and cash
  weight together.
- All capacity numbers are model-conditional estimates, not real capacity;
  they inherit the fixed-slippage, no-opening-auction-volume and impact-stress
  assumptions.

---

## 10. Experiment 9 — holdings, frequency, buffers and turnover

Artifact: `exp9_grid.json`, `exp9_grid.parquet` (75 runs; full grid retained,
no best-only selection).

Positions × frequency (equal-weight, top-N low amount, 1M CNY; cumulative):

| Positions \ Freq | Daily | Weekly | Biweekly | Monthly | Quarterly | Semiannual | Annual |
|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | +72.5% | +227.6% | +186.9% | +174.9% | +108.0% | +113.6% | +92.3% |
| 20 | +236.6% | +306.5% | +265.2% | +316.7% | +420.9% | +339.7% | +202.1% |
| 30 | +287.4% | **+318.7%** | +334.6% | +300.6% | +498.5% | +321.4% | +194.8% |
| 50 | +296.9% | +347.5% | +331.6% | +296.2% | +386.2% | +327.5% | +230.5% |
| 100 | +310.8% | +275.1% | +287.4% | +245.6% | +272.8% | +297.4% | +168.6% |
| 150 | +293.9% | +284.1% | +290.5% | +244.1% | +249.4% | +236.6% | +148.7% |
| 200 | +281.7% | +257.1% | +265.2% | +216.5% | +221.7% | +212.3% | +128.1% |
| 300 | +272.8% | +267.6% | +261.8% | +217.8% | +198.1% | +183.1% | +105.7% |
| 500 | +197.1% | +205.8% | +213.1% | +163.7% | +159.6% | +143.0% | +85.0% |

(For reference, annualized return: pos30 weekly 16.0%; pos30 monthly 15.5%;
pos50 weekly 16.8%; pos100 weekly 14.7%; pos20 quarterly 18.7%; pos10 weekly
13.1%.) The surface is broad: weekly/biweekly/quarterly with 20–50 names all
fall in the 15–20% annualized range; daily rebalancing has high turnover
(25–37×) and lower Sharpe (0.76–0.78) without higher returns; annual
rebalancing loses most of the effect (6.6–13.2%). The quarterly 30-name cell
(+498.5%, Sharpe 0.916, turnover 5.0×) is the best single grid point but is a
single sample path — no cell is selected as "optimal"; the stability region is
weekly–quarterly × 20–50 names.

Controls (cumulative, annualized, Sharpe, turnover):

| Variant | Cumulative | Annual | Sharpe | MDD | Turnover | Avg hold (days) |
|---|---:|---:|---:|---:|---:|---:|
| Buffer 1.5× (hold 30, exit >45) | +329.0% | 16.30% | 0.805 | −46.2% | 16.4× | 349 |
| Buffer 2× (exit >60) | +321.9% | 16.10% | 0.798 | −45.2% | 14.5× | 381 |
| Buffer 3× (exit >90) | +312.5% | 15.83% | 0.786 | −44.8% | 12.0× | 412 |
| Min hold 20 days | +221.4% | 12.87% | 0.663 | −52.1% | 14.9× | 421 |
| Min hold 60 days | +267.5% | 14.45% | 0.735 | −45.0% | 7.4× | 616 |
| Min hold 120 days | +240.6% | 13.55% | 0.678 | −45.3% | 4.2× | 817 |
| Max turnover 10% / rebalance | +70.2% | 5.67% | 0.368 | −49.1% | 0.4× | 1231 |
| Max turnover 25% / rebalance | +192.8% | 11.78% | 0.629 | −50.2% | 6.4× | 459 |
| Max turnover 50% / rebalance | +321.9% | 16.10% | 0.802 | −46.0% | 20.3× | 291 |
| Top percentile 0.5% / 1% / 2% | +251.4% / +328.1% / +281.9% | 13.9% / 16.3% / 14.9% | 0.71 / 0.80 / 0.74 | — | 21.5× / 19.9× / 18.6× | — |

- **Lower turnover is possible without destroying the edge**: buffers 2×/3×
  cut turnover by 29%/41% and preserve annualized return (~16%) with slightly
  better MDD; turnover caps bind too hard and hurt (cap 10% → +70%).
- Minimum holding periods and hard turnover caps hurt more than buffers —
  consistent with the signal being short-horizon and the rebalancing ability
  to drop names promptly being part of the return.
- Position count 30–50 is the stable region; 500 names is diluted by top-100
  extension and cash drag (cash weight 27–36%).

---

## 11. Experiment 10 — matched random benchmarks

Artifacts: `exp10_matched_random.json`, `exp10_matched_random_runs.parquet`
(7 variants × 100 deterministic seeds = 700 engine runs; all 4 shards share
implementation fingerprint and data version — `summarize_exp10` refuses to mix
them). Matching uses only PIT variables at the weekly signal date; targets are
profiled into 5-quantile cells and peers are drawn from the same cells
(excluding the targets themselves; fallbacks recorded per run). The Phase 3.1
full-market random benchmark (1,000 seeds, mean −57.7%) is kept separate and
is **not** style-matched.

| Matching variables | Random mean cum. | Random median cum. | Low-liquidity cum. | Empirical percentile | Empirical p (one-sided) |
|---|---:|---:|---:|---:|---:|
| market_cap | −2.43% | −4.36% | +318.73% | 100% | 0.0099 |
| industry | −47.46% | −49.91% | +318.73% | 100% | 0.0099 |
| raw_close (price) | −45.74% | −48.29% | +318.73% | 100% | 0.0099 |
| market_cap + industry | +5.13% | +4.58% | +318.73% | 100% | 0.0099 |
| market_cap + volatility_20 | +41.26% | +35.60% | +318.73% | 100% | 0.0099 |
| amount_mean_20 (liquidity) | +57.09% | +56.59% | +318.73% | 100% | 0.0099 |
| turnover_mean_20 | −21.78% | −23.39% | +318.73% | 100% | 0.0099 |

- The low-liquidity strategy exceeded all 100 matched-random draws in every
  profile. Even among peers in the same bottom amount quintile, random
  selection averaged +57% cumulative vs +319% for the extreme low-amount tail.
- Empirical p = (1 + #{random ≥ strategy}) / (N + 1) = 1/101 = 0.0099 is the
  smallest attainable with 100 seeds; it is a finite-sample rank statistic on
  one shared market path, not an independent-sample significance test.
- Caveat: the match is on a 5-quantile profile (bottom 20% by amount), not an
  exact rank match; the extreme-tail dose-response is evidenced by Exp 2/3.
- Full-market random (Phase 3.1, 1,000 seeds) mean −57.69%, median −59.15%,
  95th percentile −37.25%, 0/1000 profitable — clearly distinct from
  style-matched random.

---

## 12. Hypothesis verdicts (pre-registered register in `FORWARD_VALIDATION.md`)

| ID | Hypothesis | Verdict from evidence |
|---|---|---|
| H1 | Low-liquidity premium is mainly small-cap (size) | **Not supported as sole explanation.** Total-cap bottom-30 loses −27%; low-amount retains a spread inside every cap quintile (Exp 2 S1); size and liquidity are distinct, moderately correlated exposures. |
| H2 | After controlling market cap, low liquidity still has independent predictive power | *(see Exp 3 section)* |
| H3 | Return is mainly a low-price effect | **Not supported.** Lowest-price bottom-30 loses −81%; price gradient in S3 is second-order; excluding <2 CNY improves A. |
| H4 | Return comes from shell value / restructuring / special events | **Partially supported / cannot be cleanly separated.** 26% of held days were SH ST names; excluding known ST improves returns; 2024–2025 drawdowns align with small-cap/ST stress; no event labels to quantify. |
| H5 | Return depends on a few extreme winners | **Not supported.** Top 1/5/10/20/50 contribute 4.6/14.7/24.3/40.6/75.1% of total P&L; HHI 0.0056; excluding top 50 still leaves +187% rerun. |
| H6 | Return concentrates in 2016–2020 | **Not supported.** 2016–2020 compounded +34.8%; 2021–2025 compounded +210.6%; 2017/2018/2022 are negative and 2024 flat. |
| H7 | ST/delisting/suspension data gaps or mishandling create fake returns | **Not supported as a source of fake returns** (exp0 exact, PIT delist check clean, excluding ST improves, D=A); but ST exposure is high (26% of days) and delisting haircut sensitivity is material (+174% at 50%). |
| H8 | Fixed slippage overstates tradable return; higher costs kill it | **Supported.** Breakeven ≈ 81 bps/side; at 50 bps cumulative falls to +66%, at 100 bps negative. |
| H9 | Capacity is limited; large capital decays | **Supported (model-conditional).** Fill rate collapses and cash rises beyond ~50–100M CNY; see `STRATEGY_CAPACITY.md`. |
| H10 | Lower turnover improves risk-adjusted return | **Partially supported.** Buffers (2×/3×) cut turnover ~30–40% with similar return and slightly better MDD; min-hold and turnover caps hurt. |
| H11 | Strategy beats style-matched random | **Supported within tested profiles.** Beats 100/100 seeds in all 7 matched profiles (empirical p 0.0099), including the liquidity-bucket profile. |

---

## 13. Known limitations

See §"Known limitations" in `PHASE3_2_RESULTS.md` and `MARKET_CAP_DATA.md`:
no historical free-float shares; CSRC quarterly industry snapshots; ST
coverage SH+SZ partial (BaoStock IP blacklist left 1,912 symbols unknown; BJ
unsupported); suspensions proxied by missing bars; no opening-auction volume;
impact model is a stress assumption; no delisting announcement dates or
shell/reorganization event labels; 2016–2025 is exploratory with no pristine
holdout; estimated total shares for 258 (mostly delisted) symbols.
