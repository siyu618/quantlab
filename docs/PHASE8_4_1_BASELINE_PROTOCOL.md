# Phase 8.4.1 — Baseline Research Protocol (FROZEN BEFORE EXECUTION)

Frozen at: 2027-01-01 (CST), before any baseline result was produced.
Platform base commit: `376949b` (Phase 8.3.2).
Data warehouse: read-only `data/` at `dv_3d1780008440` (stock_bars 2015-01-05..2026-12-31,
5,842 symbols; see `data status`/`data coverage`).
Artifacts: isolated worktree `artifacts/` (never production DBs).

## Research question

Does the A-share low-volatility anomaly exist in 2016-2025, and does it survive
transaction costs, size and liquidity exposure, and PIT industry controls?

## Hypotheses

* H1: Trailing 20/60/120-trading-day return volatility is negatively related to
  subsequent 5-trading-day returns (low volatility earns higher risk-adjusted
  returns).
* H2: The relation is not fully explained by PIT size (log float market cap),
  PIT CSRC industry, or liquidity (log 20-day average amount).
* H3: A weekly Top30 lowest-volatility equal-weight portfolio, next-open
  execution, survives realistic A-share costs and liquidity/limit rules, and
  differs from matched-random and high-volatility controls.
* H4: Results are stable across windows (20/60/120d), regimes, costs and
  portfolio construction variants.
* H0: No cross-sectional relation and no net excess return after costs.

All 2016-2025 results are EXPLORATORY historical time-sample results (the
period has been viewed in earlier phases); they are not an independent final
test and must not be tuned on 2026 forward data.

## Frozen study design

| Item | Frozen specification |
|---|---|
| Evaluation period | 2016-01-01 .. 2025-12-31 (daily signal dates); warmup from 2015 warehouse data |
| Universe | SH/SZ A-shares; exclude ST (`st_mode=research`: unknown ST kept and labelled), exclude suspended / zero-volume, listing age >= 250 trading days; delisted names settled at last close with 0 haircut and labelled |
| Factors | `vol_20`, `vol_60`, `vol_120` = rolling sample std (ddof=1) of daily total-return close-to-close return over 20/60/120 valid observations |
| Return methodology | Raw bars for execution/valuation; total-return adjusted closes for signal returns; dividends credited as cash on ex-date (no double counting) |
| Neutralization | Raw; size (`log_market_cap`, PIT float shares overlay, estimates labelled); PIT industry (CSRC quarterly snapshots from 2015-01-30); liquidity (`log_amount_20`); full (size + industry + liquidity). If PIT exposures are missing for a date, that date is excluded and reported, never backfilled with current classifications |
| Factor metrics | Coverage / missing ratio; 5-day forward return Rank IC and Pearson IC, ICIR, HAC Newey-West t; IC decay (1/2/5/10/20/40/60d); 5-quantile returns & monotonicity; turnover; theoretical long-short; factor correlation among vol_20/60/120 and controls |
| Strategy | Weekly rebalance, Top30 lowest factor value, equal weight, max_weight 10%, cash buffer 1%, 1,000,000 CNY, next-trading-day open fills, 100-share lots, T+1, long-only, no leverage |
| Costs | Commission 0.03% per side (min 5 CNY), historical sell stamp duty and transfer fee, adverse slippage 5 bps per side; cost sensitivity 0x / 1x / 2x if supported |
| Benchmarks/controls | CSI500 (000905), theoretical all-market equal-weight gross (local proxy, missing bars excluded/counted), random Top30 (fixed seed), size-matched random, liquidity-matched random, high-volatility Top30 |
| Backtest metrics | Annualized return, volatility, Sharpe, Sortino, max drawdown, Calmar, excess vs CSI500/EW, IR, monthly/yearly returns, turnover, cost contribution, capacity/liquidity stressed where data allows |
| Robustness | Windows 20/60/120; rebalance weekly vs monthly; TopN 20/30/50; market regimes; cost multipliers; walk-forward splits with purge/embargo if supported |
| Significance limits | Multiple-testing (BH-FDR) and DSR where supported; all tested variants/attempts and failures recorded; no cherry-picking of the best variant |
| No-lookahead check | Truncation test (past signals/trades unchanged under future truncation); PIT data version/hash recorded |

## Planned evidence to capture

1. Exact commands, data version, run IDs, hashes, elapsed time, artifact paths.
2. Real observed metrics (including null/negative results) and recorded gaps.
3. Capability friction log classified A-G:
   A Agent reasoning/execution, B Skill missing, C Tool missing, D Tool design,
   E Platform missing, F Data source missing, G Security isolation.
4. Manual interventions, source reads, temp scripts, discovery difficulty,
   output parse difficulty, missing recovery advice, context cost, look-ahead
   and reproducibility risks.

## Pre-registered decision rules

* H1 supported if raw 5d Rank IC < 0 with |HAC t| >= 2 and quantile monotonicity
  is consistent in at least 2 of 3 windows.
* H2 supported if residual (full-control) Rank IC remains < 0 with |HAC t| >= 2.
* H3 supported only if net annualized excess vs CSI500 and vs matched-random /
  high-vol controls is positive with acceptable drawdown and turnover, and cost
  sensitivity is reported honestly; a null/negative result is a valid outcome.
* H4 judged descriptively across variants/periods; no post-hoc parameter tuning.
