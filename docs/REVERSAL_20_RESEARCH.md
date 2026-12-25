# Formal Research Topic — Why is `reversal_20` IC positive while the Top30 portfolio loses ~98%?

All numbers below are real warehouse results (`dv_aa0f5ec7e4e8`, 2016-01-01 ..
2025-12-31, unless stated). Commands, research ids and artifact paths are listed
at the end. **Research only; not investment advice. No parameters were tuned.**

## 1. Executive summary

`reversal_20` has a statistically strong *positive* cross-sectional Rank IC
(+0.056 daily 2016–2025; +0.0534 on the Phase 2 weekly sample, reproduced to 10
decimals), and the broad top decile (Q10) has a positive non-overlapping NAV
(+4.07% annualised, Sharpe 0.28). Yet the frozen Top30 equal-weight weekly
portfolio lost **−97.89%** (annualised −32.99%, Sharpe −1.51, max drawdown
−98.00%) including costs and **−92.63%** even with zero costs.

The loss is **not** an engine/accounting error (independent reference
verification passed all checks, §8). It is the combination of:

1. **Extreme-tail nonlinearity / inverted-U**: the most extreme reversal
   decile/top-N is *not* the best part of the cross-section. Top 1–10 lose
   **−1.86%** per 5-day week, Top 1–30 lose **−0.77%**, while Rank 11–30 lose
   only **−0.24%** and broad ranks 101–300 / 301–500 earn **+0.29% / +0.29%**.
   The factor is monotone in the broad middle (Q1 −0.42% → Q5/Q6 +0.29%,
   Q10 +0.19%) but bends down at the extreme right tail (`inverted_u`,
   `extreme_tail_failure = true` at 1/5/10/20-day horizons). A linear IC hides
   this tail reversal.
2. **Distressed-tail composition**: the extreme tail is dominated by cheap,
   volatile, ST/unknown and subsequently-delisting names. Baseline daily
   complete-case 5-day attribution (Top 1–10 vs Rest >1000; future outcomes are
   **post-hoc only**, never used for selection): future-delisted 1.29% vs
   0.0005%, future-suspended-at-target 2.95% vs 0.26%, any missing bar in the
   prior 20 trading days 33.1% vs 1.21%, ST true 13.93% vs 1.57%, ST unknown
   38.49% vs 44.53%, median price CNY 9.55 vs 11.67, 20-day volatility 4.34%
   vs 2.68%, executable 99.05% vs 99.94%. Top 1–30 has 0.53% future-delisted,
   10.12% ST true, 22.1% recent-gap; in the SH+SZ weekly Top30 bucket ST true
   10.35%, ST unknown 38.8%, future-delisted 0.53% vs 0.0006% for ranks >500.
   Baseline daily Top 1–10 average 5-day return −1.86% vs −0.77% for Top 1–30,
   +0.24% for Top 1–1000 and +0.21% for Rest >1000.
3. **Window / suspension effect**: under the `valid_observations` window, a
   stock that resumes after a long suspension is scored on its last 20 *valid*
   bars, often producing extreme reversal scores for recently suspended /
   crashing names. In `trading_days` mode (exact 20-trading-day bar required)
   those names have no factor value; the Top30 simulation improves from
   −86.5% to −29.3% cum (2016–2025, research-level execution-aware) and the
   full engine backtest improves from −97.89% to −87.14% (still deeply
   negative). `recent_gap20_filter` / `long_suspension_resume_filter`
   independently improve results (§4).
4. **Signal-to-execution / holding convention**: the selected tail stocks
   continue to gap down at the next open (mean raw overnight gap of frozen
   Top30 selections `open(t+1)/close(t) - 1 = −0.43%`, 40.9% positive).
   Entering at the next open instead of the signal close therefore avoids a
   negative overnight move; the `next_open_to_close` label holds one fewer
   overnight interval than `close_to_close`. In real trading this timing helps
   only relative to the same bad tail; it does not fix the tail.
5. **Turnover & costs, and lot/cash constraints**: weekly full replacement has
   59.3% one-way turnover (31×/yr; Phase 2 engine 53.3×/yr) and an estimated
   ~7.9%/yr proportional cost drag (engine actual costs CNY 241,617 over the
   run = 81.9% of average NAV, with minimum commission amplifying cost as NAV
   shrinks: commission 87,880 + stamp 74,865 + slippage 75,872 + transfer 2,999).
   Delisting settlements realised −CNY 238,212 PnL on 145 events. Board lots
   (100 shares), `max_weight`/cash buffer and insufficient-cash rejections
   (726) kept average holdings at 23.7 of 30 names with 27.9% average cash
   weight, and the fixed minimum commission becomes punitive as NAV falls.
   Trading more frequently (daily) makes it worse (−99.67%); monthly reduces
   losses but remains negative (−82.84%).
6. **Sample-selection bias in diagnostics**: complete-case forward returns drop
   delisting/suspension names (missing ratio 0.29% for 5-day horizon across all
   observations, but concentrated in the tiny Top-N tail); `delisting_adjusted`
   adds settlements (Rank IC 0.0561 vs 0.0562 complete), and `execution_aware`
   (with fees, entry constraints, mark-to-market, settlement) lowers IC to
   0.0462. Phase 2's diagnostic dropped missing observations entirely, making
   Q5 look better than a tradable long-only portfolio.

**Answer**: the positive IC describes a broad, mostly monotone relation across
the *middle* of the cross-section (excluding the most extreme right tail and
conditioned on the available sample). The Top30 strategy does not hold the
factor; it holds the **extreme right tail**, where the relation reverses and
where distressed/delisting/low-liquidity/high-volatility names concentrate.
This is an inverted-U / tail-failure problem amplified by turnover, costs,
suspension-window artifacts and lot/cash constraints — not a contradiction of
the IC, and not an accounting bug.

## 2. Baseline replication (Experiment 1)

| Item | Phase 2 artifact | Phase 3 rerun | Match |
|---|---:|---:|---|
| Legacy weekly factor diagnostic (`factor analyze --sample weekly --horizon 5 --quantiles 5`) | IC +0.0301463585, RankIC +0.0534283739, 509 dates, 2,106,852 obs, Q1..Q5 = −0.129%, +0.250%, +0.307%, +0.294%, +0.244%, spread +0.373% | identical to 10 dp (`p3_replicate_phase2`) | exact |
| Portfolio backtest `configs/strategies/reversal_20.yaml` | cum −97.8935%, ann −32.9889%, Sharpe −1.5116, maxDD −97.9963%, final NAV 21,064.82, costs 241,616.80 | identical (`p3_rev20_baseline`) | exact |
| Cost 0 reference (`pf_rev_cost0`, reused) | cum −92.6253%, ann −23.6901%, Sharpe −0.8964, maxDD −94.7571% | — | Phase 2 artifact |
| Phase 3 daily full-universe research (`res_reversal_20_baseline`, SH+SZ+BJ, valid_observations uncapped, horizon 5) | — | IC +0.032364, RankIC +0.056186 (n=2430 daily dates), ICIR 0.263, RankIC NW t=10.765 (lag 4), non-overlap t=8.639 (n=486), RankIC+ 64.8%, RankIC 95% CI [0.0504, 0.0609] (bootstrap [0.0461, 0.0698]) | new |

All differences between the weekly Phase 2 diagnostic and the daily Phase 3
research are explained: sample frequency (509 weekly vs 2430 daily dates),
universe (Phase 2 diagnostic all reference symbols incl. BJ; daily run also
SH+SZ+BJ), warm-up/label buffer (Phase 3 loads 420 calendar days warm-up and a
label buffer beyond 2025-12-31; Phase 2 dropped the last weekly dates whose
t+5 exceeded 2025-12-31), and window cap (baseline disables the cap with
`max_calendar_span: -1` to replicate Phase 2).

## 3. Factor distribution and group returns (Experiments 1–2)

10-group daily results (2016–2025, `res_reversal_20_baseline`, horizon 5,
complete_case, ascending factor = group 1 lowest reversal … group 10 highest):

| Group | Mean 5d fwd | Median | Ann. NAV (non-overlap) | Max DD | Sharpe | Missing | ST true | Median price |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | −0.419% | −1.220% | −22.9% | — | — | — | 2.20% | 28.73 |
| 2 | +0.051% | −0.463% | −1.1% | — | — | — | 1.80% | 22.56 |
| 3 | +0.211% | −0.189% | +7.6% | — | — | — | 1.52% | 19.33 |
| 4 | +0.267% | 0.000% | +11.6% | — | — | — | 1.35% | 17.50 |
| 5 | +0.293% | 0.000% | +10.9% | — | — | — | 1.24% | 16.50 |
| 6 | +0.299% | 0.000% | +11.2% | — | — | — | 1.18% | 16.21 |
| 7 | +0.285% | 0.000% | +11.3% | — | — | — | 1.17% | 16.54 |
| 8 | +0.282% | 0.000% | +10.6% | — | — | — | 1.26% | 17.57 |
| 9 | +0.259% | 0.000% | +8.8% | — | — | — | 1.43% | 19.61 |
| 10 | +0.193% | −0.130% | +4.1% | −55.0% | 0.28 | — | 2.82% | 23.51 |

Monotonicity Spearman(group index, mean return) = **0.370** (10 groups; 5-group
0.300) — **non-monotone** (broad improvement from Q1 to the middle, flattening
at Q10; the Pearson correlation over group means is 0.614, which overstates
rank monotonicity); per-date Spearman mean 0.086 (std 0.667) shows weak daily
monotonicity. Theoretical
top-minus-bottom mean forward return +0.613%/5d (NW t 5.82, p 6.8e-9),
non-overlapping NAV annualised +32.6% / maxDD −30.1% / Sharpe 1.50 — a
theoretical long-short, not tradable.

### Extreme rank bands (Experiment 2, SH+SZ, weekly signals, same fee basis)

`mean_forward_return` per weekly signal (5-day horizon), all names with a valid
factor and bar (no optional filters), same data version:

| Bucket | Complete-case close-to-close | Execution-aware (fees included) | 2019 execution-aware | NW t (cc) | Future delisted (post-hoc) | ST true | ST unknown | Median price | Mean amount20 | Mean vol20 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Top30 (rank 1–30) | −0.751% | −0.555% | −0.712% | −2.59 | 0.53% | 10.35% | 38.81% | 23.55 | 2.78e8 | 3.03% |
| Top100 (cumulative) | +0.021% | −0.002% | +0.114% | +0.06 | 0.16% | 6.00% | 39.63% | 25.17 | 2.81e8 | 3.07% |
| Top300 (cumulative) | +0.216% | +0.078% | +0.385% | +1.07 | 0.06% | 3.45% | 39.98% | 24.32 | 2.47e8 | 2.89% |
| Top500 (cumulative) | +0.248% | +0.072% | +0.429% | +1.28 | 0.03% | 2.72% | 40.35% | 23.21 | 2.26e8 | 2.76% |
| Rank 31–100 (exclusive) | +0.345% | +0.234% | +0.467% | +1.62 | 0.006% | 4.13% | 39.99% | 25.86 | 2.82e8 | 3.09% |
| Rank 101–300 | +0.313% | +0.117% | +0.520% | +1.63 | 0.002% | 2.17% | 40.15% | 23.90 | 2.31e8 | 2.80% |
| Rank 301–500 | +0.296% | +0.065% | +0.495% | +1.61 | 0.0% | 1.62% | 40.92% | 21.55 | 1.95e8 | 2.57% |
| Rank 501+ | +0.237% | −0.022% | +0.162% | +1.22 | 0.0006% | 1.58% | 43.20% | 19.83 | 1.96e8 | 2.59% |
| Top 5% (cumulative) | +0.200% | +0.084% | +0.248% | +0.73 | 0.08% | 4.29% | 40.69% | 25.58 | 2.72e8 | 3.00% |
| Top 10% (cumulative) | +0.274% | +0.100% | +0.402% | +1.19 | 0.04% | 3.08% | 40.79% | 24.32 | 2.44e8 | 2.83% |
| Top 20% (cumulative) | +0.289% | +0.076% | +0.413% | +1.36 | 0.02% | 2.29% | 41.30% | 22.27 | 2.11e8 | 2.64% |

(2019 complete-case buckets: Top30 −0.95%, Rank 31–100 +0.71%, Rank 101–300
+0.84%, matching the direction and magnitude of the Phase 2 2019 observation
−0.705% / +0.555% / +0.880% on a different universe/sample-date definition.)

The extreme Top30 underperforms both the next band and the broad top decile;
the cumulative Top 1–10 is worse than Top 1–30 (−1.86% vs −0.77% daily
complete-case, baseline daily table). This is the core evidence that the
problem is **tail concentration**, not a sign error in the factor.

## 4. Risk filters one variable at a time (Experiment 4)

All filters use signal-date information only; no future delisting/ST rule.

### Engine backtests (frozen Phase 2 strategy; `configs/strategies/reversal_20.yaml`;
reference = no optional filters; 2016–2025)

| Variant | Cumulative | Annualised | Sharpe | Max DD | Annualised turnover |
|---|---:|---:|---:|---:|---:|
| No optional filters (reference) | −99.49% | −42.12% | −2.195 | −99.52% | 52.0× |
| + historical ST exclude (research mode: known SZ ST) | −97.60% | −32.07% | −1.458 | −97.74% | 53.6× |
| + historical ST exclude (strict mode: unknown SH/BJ also excluded) | **−78.71%** | **−14.82%** | −0.408 | −90.26% | 56.8× |
| + suspended filter | −99.49% | −42.12% | −2.195 | −99.52% | 52.0× |
| + zero-volume filter | −99.49% | −42.12% | −2.195 | −99.52% | 52.0× |
| + min price ≥ 2 | −94.27% | −25.66% | −1.050 | −95.68% | 52.5× |
| + min price ≥ 5 | **−78.61%** | **−14.78%** | −0.472 | −87.67% | 55.4× |
| + min avg amount20 ≥ 50M | −96.66% | −29.71% | −1.291 | −96.91% | 53.5× |
| + min avg amount20 ≥ 100M | −88.94% | −20.42% | −0.743 | −92.15% | 56.2× |
| + min listing days ≥ 250 | −99.53% | −42.68% | −2.220 | −99.56% | 51.4× |
| + min listing days ≥ 500 | −99.54% | −42.72% | −2.217 | −99.56% | 51.0× |
| Frozen Phase 2 baseline (combined) | −97.89% | −32.99% | −1.512 | −98.00% | 53.3× |

In the engine, strict ST handling and price floors ≥5 produce the largest
improvements (still heavy losses); listing-age filters alone do not help;
suspension/zero-volume toggles have negligible effect in the engine because
they already require a tradable bar at execution (the reference still requires
a signal-date bar).

### Research-level one-variable filters (SH+SZ weekly Top30, execution-aware 5d,
same 2016–2025 window; missing/unexecutable weights held as cash)

| Filter relative to base (no optional filters) | Cumulative | Annualised | Avg return coverage | Δ cumulative vs base |
|---|---:|---:|---:|---:|
| Base (no optional filters) | −97.10% | −29.47% | 99.35% | 0.0 pp |
| ST exclude (known) | −88.55% | −19.24% | 99.57% | +8.55 pp |
| Price ≥ 2 | −77.34% | −13.62% | 99.69% | +19.75 pp |
| Price ≥ 5 | −48.32% | −6.30% | 99.81% | +48.77 pp |
| Amount20 ≥ 50M | **+14.61%** | +1.35% | 99.75% | +111.71 pp |
| Amount20 ≥ 100M | **+40.46%** | +3.41% | 99.84% | +137.56 pp |
| Listing ≥ 250 | −96.50% | −28.16% | 99.31% | +0.60 pp |
| Listing ≥ 500 | −95.49% | −26.34% | 99.28% | +1.61 pp |
| High-volatility filter (exclude top 20% vol20 cross-section) | −94.06% | −24.30% | 99.45% | +3.04 pp |
| Recent gap filter (no missing bar in last 20 days) | −38.41% | −4.69% | 99.46% | +58.69 pp |
| Long-suspension-resume filter (≥5 missing run in last 60d & bar today) | −76.95% | −13.48% | 99.51% | +20.15 pp |
| Data-quality filter (gap20 & span≤52 & not stale) | −38.85% | −4.76% | 99.47% | +58.25 pp |
| Frozen baseline filters (ST + listing250 + tradable/missing bar) | −86.53% | −17.94% | 99.54% | +10.57 pp |

Most filters improve returns and reduce losses, consistent with the distressed
tail mechanism. In this research-level equal-weight forward-return label the
amount20 floors (≥50M / ≥100M) and gap/data-quality filters even turn the
cumulative label positive (+14.6% / +40.5% / −38.4% / −38.8%), while in the
frozen full engine backtest single filters remain deeply negative (best:
strict ST −78.71%, price ≥5 −78.61%); the research label lacks minimum
commission, board lots, cash drag, partial fills and has overlapping/next-open
conventions differences. These are exploratory one-variable comparisons, not
tuned recommendations.

## 5. Window definition: `trading_days` vs `valid_observations` (Experiment 5)

- Factor values: 9,808,097 common observations on SH+SZ 2016–2025; Pearson
  correlation 0.9970, Spearman rank correlation 0.9991, mean abs difference
  0.00048. `valid_observations` has 67,639 extra observations where the exact
  20-trading-day bar is missing (suspension/gap) but 20 valid bars exist;
  `trading_days` (drop policy) has only 105 extra.
- Daily IC (h=5, complete-case): valid IC 0.03287 / RankIC 0.05639 / NW t
  10.66; trading_days IC 0.03707 / RankIC 0.05752 / NW t 10.79.
  Execution-aware: IC 0.02668 / RankIC 0.04653 vs 0.02949 / 0.04746.
- Top/bottom decile mean 5d return: valid top +0.211%, bottom −0.432%;
  trading_days top +0.257%, bottom −0.428%.
- Research weekly Top30 portfolios (SH+SZ, frozen filters, weekly signals):
  complete-case valid −91.4% vs trading_days −31.8%; execution-aware valid
  −86.5% vs trading_days −29.3%.
- Engine backtest (`p3_rev20_trading_days` vs `p3_rev20_baseline`): cumulative
  −87.14% vs −97.89%; annualised −19.16% vs −32.99%; Sharpe −0.623 vs −1.512;
  max DD −90.41% vs −98.00%; turnover 59.4× vs 53.3×.
- Full `trading_days` research run: `res_reversal_20_trading_days`.

Interpretation: the trading-day convention removes recently-suspended /
long-gap names from the reversal tail (they have no exact 20-day-ago bar),
which materially reduces the extreme-tail loss; it is not a cosmetic change.
The auto `max_calendar_span` cap in the research default further flags/blocks
long valid-observation stretches without blocking normal trading calendars.

## 6. Return attribution (Experiment 7)

Stepwise research attribution (SH+SZ weekly Top30, missing/unexecutable as
cash; ordered — increments are **order-dependent**, not additive):

| Step | Mean 5d period return | Cumulative | Annualised | Sharpe |
|---|---:|---:|---:|---:|
| 1. Base selection, complete-case close-to-close, no filters | −0.734% | −98.92% | −36.04% | −0.953 |
| 2. + PIT universe filters (known ST, listing ≥250, tradable/bar) | −0.348% | −91.39% | −21.48% | −0.479 |
| 3. + delisting-adjusted settlement | −0.353% | −91.61% | −21.68% | −0.486 |
| 4. Next-open-to-close timing only (complete case) | +0.042% | −34.13% | −4.03% | +0.060 |
| 5. Execution constraints (entry/limit/suspension/settlement), zero cost | −0.016% | −51.61% | −6.91% | −0.022 |
| 6. + commission 3 bps | −0.076% | −64.33% | −9.67% | −0.106 |
| 7. + historical transfer fee | −0.079% | −64.92% | −9.82% | −0.111 |
| 8. + historical sell stamp duty | −0.167% | −77.59% | −13.72% | −0.233 |
| 9. + 5 bps slippage each side (full execution-aware) | −0.266% | −86.53% | −17.94% | −0.373 |
| Reference: broad top decile instead of Top30 (execution-aware full cost) | +0.186% | +7.36% | +0.70% | +0.167 |

Signal-to-execution overnight gap for frozen Top30 selections: mean **−0.430%**
(median 0, 40.9% positive, n=15,187), which explains why entering at the next
open improves the label relative to close-to-close (the selected extreme
losers tend to gap down further at the next open; step 4 also holds one fewer
overnight interval).

Engine decomposition of the frozen baseline (`p3_rev20_baseline`):
- Costs total CNY 241,616.80 (81.9% of average NAV): commission 87,879.83
  (36.4%), stamp duty 74,865.29 (31.0%), slippage 75,872.35 (31.4%), transfer
  2,999.33 (1.2%).
- Delisting: 145 settlements, proceeds CNY 404,333.12, realised P&L
  −CNY 238,212.17 (settle at last close, 0% haircut).
- Cash dividends gross CNY 414,436.15 (not a loss; included in total return).
- Order rejections: missing_bar 1,069; insufficient_cash 521; insufficient_cash
  reduced 205; limit_down 104; delisted_no_bar 32; limit_up 19;
  suspended_zero_volume 1.
- Lot/capital: target 30 names, average actual 23.73 positions, average
  position weight 72.1%, average cash weight 27.9%.
- Annualised turnover 53.35×; average holding period 227.7 calendar days per
  FIFO closed trade (long tails from delisted/partial holdings).

Interactions and order dependence: filters change membership and therefore
turnover and costs; execution constraints change both entry and exit prices;
the delisting adjustment interacts with filters (names that delist were often
in the unfiltered tail). The table is a controlled sequence, not an additive
decomposition. The residual gap between the research attribution (−86.5%
cumulative with proportional costs) and the engine (−97.9%) is explained by
the engine's minimum commission (5 CNY per order, punitive at low NAV), board
lots/odd-lot rules, cash buffer/max weight, partial fills, rejected orders,
and slight signal-date/schedule differences — not by a different factor or
accounting error.

## 7. Decay, turnover & stability (baseline research)

| Horizon (days) | IC mean | RankIC mean | Top−Bottom spread | Rank autocorr | One-way turnover | Annualised cost drag |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.0057 | 0.0393 | +0.059% | 0.928 | 22.9% | 14.5% |
| 2 | 0.0162 | 0.0444 | +0.201% | 0.860 | 32.7% | 10.3% |
| 3 | 0.0234 | 0.0491 | +0.342% | 0.797 | 39.9% | 8.4% |
| 5 | 0.0324 | 0.0562 | +0.613% | 0.679 | 50.8% | 6.4% |
| 10 | 0.0408 | 0.0627 | +1.017% | 0.416 | 68.7% | 4.4% |
| 20 | 0.0491 | 0.0695 | +1.650% | −0.068 | 89.6% | 2.8% |
| 40 | 0.0464 | 0.0639 | +2.046% | −0.018 | 87.7% | 1.4% |
| 60 | 0.0439 | 0.0552 | +2.112% | −0.005 | 89.0% | 0.9% |

IC keeps rising to ~20 days and the Rank IC autocorrelation turns negative
around 20 days (flip), so no exponential decay half-life is estimated
(`no_decay`). Turnover is extremely high at short horizons; cost drag declines
with holding period but the factor does not have a monotone decay to zero in
this sample.

Stability highlights: by year, daily IC mean is positive in 9 of 10 years
(2020 slightly negative at −0.0014; 2016 best Rank IC 0.0839, 2021 weakest
positive ~0.030). Market regime (ex-post grouping): down-market IC 0.0562 /
spread +1.15%; high-volatility environment IC 0.0472 / spread +0.96% vs
low-volatility IC 0.0146 / spread +0.19%. Board/age/price/amount/volatility
breakdowns are in `stability.parquet`; market cap/industry are marked
unavailable.

## 8. Correctness cross-checks

- `scripts/verify_phase2_reference.py --run-id p3_rev20_baseline` re-implements
  raw/adj factor values, next-open timing, fees, cash/share ledgers, dividends,
  bonus shares, delisting settlement, mark-to-market, NAV identity, benchmark
  and suspension rules independently (no engine imports): **all 11 checks
  passed** (150 factor values, 25 no-lookahead perturbations, 300 trade fee
  checks, 14,856 cash/share ledger events, 97 dividend/bonus events, 145
  delisting settlements, 230 NAV/position marks, 80 benchmark checks, 450
  rejection/fill checks). See `docs/PHASE3_REVIEW.md`.
- Factor prefix invariance tested for all 39 factors in both window modes.
- Replay of `res_reversal_20_baseline` reproduces core artifacts
  byte-identically; HTML report regenerates byte-identically.

## 9. Commands & artifacts

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
# baseline research (daily + full analyses)
uv run quantlab research run --config configs/research/reversal_20_baseline.yaml --json
# trading_days research
uv run quantlab research run --config configs/research/reversal_20_trading_days.yaml --json
# exact Phase 2 legacy weekly diagnostic
uv run quantlab factor analyze --factor reversal_20 --start 2016-01-01 --end 2025-12-31 \
  --horizon 5 --sample weekly --quantiles 5 --run-id p3_replicate_phase2 --json
# Phase 2 strategy replication / trading-day engine backtest (via runner kwargs)
uv run quantlab backtest run --config configs/strategies/reversal_20.yaml --run-id p3_rev20_baseline --json
uv run quantlab backtest show --run-id p3_rev20_baseline --json
# experiments 2/4/5/7 and engine variants 3/4/5
uv run python scripts/run_phase3_research_experiments.py
uv run python scripts/run_phase3_portfolio_variants.py
```

Artifacts:
- `artifacts/research/res_reversal_20_baseline/` — report.html, factor_summary.json, all parquet frames
- `artifacts/research/res_reversal_20_trading_days/`
- `artifacts/research/experiments/exp2_tail_buckets.{json,parquet}`, `exp4_filters.json`, `exp5_window_definition.json`, `exp7_attribution.json`, `portfolio_variants.json`
- `artifacts/backtests/p3_rev20_baseline/`, `p3_rev20_trading_days/`, `p3_exp3_*`, `p3_exp4_*`
- `artifacts/research/review/phase2_reference_check.json`

## 10. Limitations

- Historical free-float market cap and industry classification are unavailable;
  no size/industry neutralisation was possible, so the "small/cheap" mechanism
  is evidenced by proxies (price, amount, volatility, ST, future delisting),
  not by true size/industry exposures.
- Historical ST is reconstructed only for Shenzhen; SH/BJ ST status is UNKNOWN
  (research mode keeps them; strict-mode filter shows large improvement).
- Limit-pool history covers only recent dates; execution-aware uses theoretical
  limit approximations, no minimum commission, no board lots (engine handles
  those separately).
- 2016–2025 was already viewed in Phase 2; all Phase 3 experiments are
  exploratory, not pristine out-of-sample validation.
- Delisting/future-ST ratios in extreme tables are post-hoc attribution only.
