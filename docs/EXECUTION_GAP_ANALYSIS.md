# Execution Gap Analysis — Research Layer vs Full Portfolio Engine

Data version `dv_aa0f5ec7e4e8`; 2016-01-01 .. 2025-12-31; SH+SZ; initial 100万;
strategy Extreme Reversal (reversal_20 Top30, weekly; trading_days);
reference full run `p31_extreme_reversal_trading_days`; artifacts under
`/Users/zhiyutian/quantlab/artifacts/experiments/phase3_1/` (`gap_analysis.json`,
`gap_daily_nav.parquet`, `gap_research_weekly*.parquet`) and
`artifacts/backtests/p31_extreme_reversal_trading_days/`. Research stage:
**exploratory**. All numbers are real; not investment advice.

## 1. The gap to explain

Phase 3 had reported: research-layer `execution_aware` weekly Top30 cumulative
≈ −29.3%, while the full portfolio engine cumulative ≈ −87.14% (trading_days;
frozen Phase 2 valid_observations baseline −97.89%). This document reconciles
the two run by run.

**Conclusion up front:** there is no accounting or matching error. The gap is a
sum of measurable components that (a) do **not** cancel to zero individually
and (b) include a hidden coincidence: the research label both **over-charges
costs** (full round-trip fees on all 30 names every week ≈ 100% assumed
turnover; log change A0→A = −1.280) and **omits negative overnight/weekend
gaps** for the extreme-loser basket (open→close weekly label; log change
B0→C = −1.238). Those two large errors have opposite signs and nearly offset,
making −29.3% look close to the engine's −87.14% only by coincidence. The
remaining difference is engine mechanics, the legacy frozen-delisted policy
(which reduces effective exposure), limit blocks, lots/cash reserve, fees,
liquidity cap, delisting settlement/reinvestment and the open_full vs
prev_volume_cap monitoring difference. The log-contribution chain closes to
machine precision (residual −4.4e-16).

## 2. Reconciliation chain (trading_days)

Definitions:

- **A0**: research layer, ISO-week Top30, zero-cost `execution_aware` (enter
  next open, exit close t+5, missing = cash, equal 1/30).
- **A**: same with research proportional costs (commission 3 bps + slippage
  5 bps both sides + historical transfer + sell stamp, charged on every
  selected name every week).
- **B0 / B**: same zero-cost / proportional-cost research labels evaluated on
  the **engine's actual picks and signal dates** (including first week
  2016-01-04, denominator 30, missing = cash).
- **C**: paper portfolio on the exact engine weekly schedule (next open to next
  open), equal weight, total-return adjusted prices, no costs, no lots, no cash
  buffer, no limits; untradable/missing = cash/last close.
- **S2_settle**: engine with all frictions off (no costs, 1-share lots, no cash
  buffer, no limits, no liquidity cap, max_weight 1) and
  `delisted_policy=settle_last_close`.
- **S2_frozen** (attribution Step 2): same but `delisted_policy=frozen_last_close`
  (legacy mark-only policy: delisted holdings are never sold, stay at last close,
  continue to occupy weights and reduce effective exposure).
- **S3..S11**: cumulative engine toggle steps (Step 3 limits; 4 board lots +
  1% cash reserve + 10% weight cap; 5 commission 3 bps min 0; 6 min commission
  5元; 7 historical stamp duty; 8 historical transfer fee; 9 5 bps slippage;
  10 prior-day-volume 10% participation cap; 11 settle delisting at last close
  and recycle proceeds).
- **Production**: reference run `p31_extreme_reversal_trading_days`
  (open_full fills; settle delisting; all production costs/constraints).

| Step | Cum. return | Ann. | Sharpe | Max DD | Δ log vs previous | First divergence vs previous |
|---|---:|---:|---:|---:|---:|---|
| A0 zero-cost research label | +154.31% | +9.64% | 0.434 | −50.83% | — | — |
| B0 zero-cost, engine picks/dates | +137.40% | +8.90% | 0.414 | — | **−0.0688** | — (different schedule) |
| C paper portfolio, engine schedule | −31.18% | −3.80% | 0.042 | −72.17% | **−1.2382** | — (exit timing) |
| S2_settle frictionless + settle | −54.76% | −7.90% | −0.111 | −79.45% | **−0.4195** | 2016-01-05 (1.57e-5 daily diff; 1-share lot residual) |
| S2_frozen frictionless + frozen delist | +7.53% | +0.76% | 0.139 | — | **+0.8658** | 2017-07-10 (0.00097; first frozen delisted holding) |
| S3 + theoretical limits/suspension | −16.75% | −1.88% | 0.003 | — | **−0.2560** | 2016-05-23 (0.00061 limit block) |
| S4 + board lots, 1% cash reserve, weight cap | −17.82% | −2.01% | −0.006 | — | **−0.0128** | 2016-01-05 (0.00198 lot/cash) |
| S5 + commission 3 bps (no minimum) | −26.25% | −3.11% | −0.066 | — | **−0.1083** | 2016-01-05 (1.04e-5 cost) |
| S6 + minimum commission 5元 | −27.69% | −3.31% | −0.077 | — | **−0.0198** | 2016-01-11 (1.48e-5) |
| S7 + historical sell stamp duty | −40.66% | −5.27% | −0.188 | — | **−0.1977** | 2016-01-11 (0.00079) |
| S8 + historical transfer fee | −40.88% | −5.30% | −0.190 | — | **−0.0036** | 2016-01-07 (1.80e-6) |
| S9 + 5 bps adverse slippage | −47.61% | −6.48% | −0.259 | — | **−0.1209** | 2016-01-05 (1.73e-5) |
| S10 + 10% prior-day-volume cap | −46.76% | −6.33% | −0.249 | — | **+0.0161** | 2018-05-21 (0.00019 liquidity fill cap) |
| S11 + settle delisting/recycle | −86.54% | −18.77% | −0.604 | — | **−1.3748** | 2017-07-10 (0.00067 delisted settlement) |
| Production reference (open_full) | −87.14% | −19.16% | −0.623 | −90.41% | **−0.0457** | 2018-05-21 (0.00016) |

Reconciliation (exact log returns):

- A0 → production total log difference: **−2.984199**; sum of chain contributions:
  **−2.984199**; residual: **−4.44e-16**.
- A0 → A (research proportional-cost label): **−1.280155** (cost drag).
- A → production total log difference: **−1.704045**.
- Daily-return correlation between C and S2_settle is 0.984; between S2_settle
  and S2_frozen 0.854; between adjacent cost steps 0.997–0.9999.

Selected component magnitudes (cumulative deltas are order-dependent and do not
add up linearly; use log contributions for totals):

- 研究层比例成本标签（A vs A0）: −1.280 log (≈ −13%/yr proportional cost on 100%
  weekly turnover).
- 退出时点/周末隔夜缺口（B0 → C）: −1.238 log.
- 纯引擎机制（公司行为/分红现金 vs 复权/份额取整/订单顺序，C → S2_settle）:
  −0.420 log, with daily-return correlation 0.984.
- 退市策略效应: frozen vs settle appears in two interacting links:
  S2_settle → S2_frozen **+0.866** (frozen delisted positions reduce exposure and
  costs) and S10 → S11 **−1.375** (settling and recycling proceeds funds further
  extreme-losers trades). Net ≈ **−0.509** log; the magnitude is path/order
  dependent because it interacts with costs and selection.
- 涨跌停/停牌限制 (S2 → S3): −0.256 log — blocked sells (limit-down) extend
  losing positions.
- 交易费用（S4 → S9: commission + min commission + stamp + transfer + slippage）:
  −0.108 −0.020 −0.198 −0.004 −0.121 = **−0.450** log.
- 资金利用率（S3 → S4: board lots + 1% cash reserve + 10% weight cap）:
  −0.013 log at zero cost; under production costs, lots/min commission/cash drag
  are large in total (average 10.6% cash; cost/avg NAV 82.2%).
- 流动性上限 (S9 → S10): +0.016 log at 1M (prev-volume cap restricts some
  fills of illiquid extreme names); at larger capital this grows (see report §18).
- S11 (prev_volume_cap) → production (open_full): −0.046 log (the only residual
  after closing the chain; because S10/S11 used prev_volume_cap while the
  production reference uses open_full).

## 3. Selection, factor and timing reconciliation

- **Signal timing / no look-ahead:** factor values and selections are identical
  between the engine and research layer when evaluated on the same signal dates;
  factors use data ≤ t; entries at t+1 open; no last-day fill. Prefix/truncation
  tests pass (Phase 3 + Phase 3.1).
- **Factor values:** 15,300 common selected observations; max absolute factor
  difference **0.0**; mean 0.0.
- **Selection lists:** 510 common signal dates; exact Top30 set match on
  **506/510 (99.22%)**. The 4 mismatches are all the same cause: the research
  layer's `frozen` mask did not know the symbol's next-day delisting at signal
  time, while the engine correctly excludes names where the execution date is on
  or after the known `delist_date`. First mismatch: signal 2017-08-25; engine
  chooses 002783 and excludes 300372 (delist_date 2017-08-28 = next trading day).
  This is an engine conservatism/known-delist-date rule, not a factor difference.
- **First week/schedule:** A0 (ISO weekly first signal 2016-01-08) vs B0 (engine
  first signal 2015-12-31/execution 2016-01-04, including the January 2016
  crash) contributes −0.069 log.
- **Daily reconciliation:** C vs S2_settle max daily return difference 0.081,
  correlation 0.984; first divergence on 2016-01-05 at 1.6e-5 (1-share lot/cash
  residual). C vs S2_frozen correlation 0.854; S2_frozen vs production
  correlation 0.9996 (only liquidity model differs).
- **Period-level files:** `gap_daily_nav.parquet` (paper C, S2, final, EW,
  CSI500 daily NAV), `gap_research_weekly*.parquet` (A/A0 and B/B0 period NAVs).

## 4. Independent accounting / ledger verification

Full artifact `p31_extreme_reversal_trading_days` replayed independently from
trades + corporate actions + positions + daily (no engine imports):

| Check | Result |
|---|---|
| Cash ledger replay vs daily `cash` | **2430/2430 days** exact (max abs diff 0.0000 CNY) |
| Per-trade `cash_after` | **20,133/20,133** exact |
| Share ledger replay vs daily positions | **2430/2430 days** exact |
| NAV identity (`cash + receivable + position_value = nav`) | 0 mismatched days; max abs diff 0.0000 CNY |
| Dividends/bonus/transfer/delisting events | applied from `corporate_actions.parquet`; delisting 60 settlements (net cash 722,967 CNY) |
| Independent Phase 2 reference script on frozen baseline | **11/11 checks pass** (150 factor values, 25 future perturbations, 300 timing, 300 trade fees, 14,856 cash/share ledger events, 97 dividend/bonus, 145 delisting, 230 NAV marks, 80 benchmark, 450 suspension/rejection checks). Run: `uv run python scripts/verify_phase2_reference.py --run-id p31_rev20_frozen_valid_observations`. |

Run with `--run-id p31_rev20_frozen_valid_observations` after Phase 3.1; see
`docs/PHASE3_1_REVIEW.md` for its recorded result.

## 5. Eight gap hypotheses — evidence

Full quantitative detail is in `gap_analysis.json` (`hypotheses` and
`holdings_diagnostics`):

1. **Research marks untradable exits at price only?** Yes — research
   `execution_aware` marks an exit at the target/last close (does not search
   backward; Phase 3 fix). The engine actually holds unsellable positions: 1,212
   rejected sell orders (1,067 missing-bar, 130 limit-down, 15 delisted no bar);
   average 2.13 stale/delisted positions = 7.8% of position value per day.
2. **Research frees cash from unsellable positions?** Yes implicitly — its weekly
   equal-weight label treats missing/unexecutable weights as cash (0 return) and
   reallocates next week; in the engine untradable holdings remain invested:
   average 2.29 non-target holdings = 8.1% of position value, on 1,690 of 2,430
   days. This is part of the −1.24 log exit-timing/frozen effect.
3. **Double use of funds?** No — engine cash is non-negative after every trade,
   independent ledger matches 100%, NAV identity holds; research weights sum to
   1 per week (30×1/30) with no cross-period cash reuse.
4. **Cross-period continuation ignored?** Yes in the research label (independent
   weekly portfolios); engine carries unsellable holdings across periods
   (2.29 non-target holdings/day, 8.1% value share).
5. **Untradable stocks deleted?** Yes in the research label (missing = cash 0);
   engine keeps them until sellable (stale/delisted value share 7.8%). The
   resulting difference is captured by S2/S3 and the frozen-delisted links.
6. **Different denominator/weights/returns?** Yes, quantified: research 1/30
   weight, open→close 5-day label, full round-trip cost on every pick every week;
   engine target weight 0.033 (sum 0.99), board lots, min commission, 1% reserve,
   open→next open holding, cash dividends with pay-date handling, bonus shares,
   limit/liquidity blocks, delisting settlement. These account for the rest of
   the chain (costs −0.450 log, limits −0.256, lots/cash reserve −0.013 at zero
   cost but larger with min commission, delisting/recycle −0.509 net).
7. **Look-ahead?** No — factor/selection inputs use ≤ t data; exit marks do not
   look back; prefix truncation tests pass; factor values identical (max diff
   0.0); 99.22% selection match with the 4 mismatches explained by known
   next-day delist exclusion (engine is more conservative, not using future data).
8. **Real accounting or matching error?** No — cash/share ledgers, per-trade cash,
   NAV identity and Phase 2 independent reference all pass. The −29.3% vs
   −87.14% gap is model/friction/label error cancellation, not an engine bug.

## 6. What this means for interpretation

- Do **not** use research-layer `execution_aware` weekly labels (or their
  cumulative returns) as a tradable estimate for extreme-tail strategies: they
  omit the negative overnight/weekend gap and over-charge costs. Report both the
  zero-cost and cost labels and the engine result.
- Always distinguish: selection ranking evidence (research-layer curves, with
  convention caveats), and tradable outcome (full engine).
- The order/sequence of friction toggles matters (e.g. frozen vs settle delisting
  interacts with costs and selection); use log-return contributions for exact
  totals and keep the interaction warning.
- The research-vs-engine diagnostic ("paper portfolio on the exact engine
  schedule") is now standardized in `phase31.gap_analysis` and should be used in
  Phase 3.5 when adding new strategies.

## 7. Limitations

- `A`/`B` research labels use proportional costs without minimum commission,
  lots, cash sharing or multi-week holding; `C` is a zero-cost paper portfolio;
  the chain is conditional on the chosen ordering.
- The frozen-delisted policy is the legacy engine option; production uses
  `settle_last_close`. The large S2_settle→S2_frozen and S10→S11 links show the
  policy interaction rather than a pure "delisting loss" (delisting loss before
  settlement is already in NAV marks).
- The engine's theoretical limit model is an approximation; recorded limit-pool
  history is only recent; historical ST is Shenzhen-only; market impact is not
  modelled.
- 2016–2025 is exploratory (already viewed); this reconciliation is a correctness
  and interpretation diagnostic, not an out-of-sample test.
