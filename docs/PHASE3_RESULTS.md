# Phase 3 Results — Real-Data Experiments & Verification

**Data version:** `dv_aa0f5ec7e4e8` (AKShare 1.20.94; 12,037,296 stock daily bars,
5,842 bar symbols, 5,925 reference symbols incl. delistings, 2015-01-05..2026-12-23).
**Warehouse:** `/Users/zhiyutian/quantlab/data` (read-only).
**Artifacts:** `/Users/zhiyutian/quantlab/artifacts`.
**Research disclaimer:** all results are historical research observations, not
investment advice. 2016–2025 (including 2023–2025) was already viewed in Phase
2; all Phase 3 experiments are labelled `exploratory` and no parameters were
tuned to improve returns. No number below is synthetic.

## 1. Engineering features delivered

- **Factor framework**: `FactorDefinition` / `FactorRegistry` (metadata,
  formula, hypothesis, inputs, parameters, lookback, min_observations,
  direction, version, implementation_hash, YAML load/export, aliases,
  disable/enable, parameter overrides) + 39 built-in factors across 6
  categories, backward compatible with the 8 Phase 2 factors.
- **Window definitions**: `valid_observations` and `trading_days` with
  `min_observations`, `max_calendar_span` (research auto cap
  `ceil(1.6*w)+20` days), `max_staleness`, `missing_policy` drop|carry and
  per-row diagnostics (`window_mode`, `window_start_date`, `window_span_days`,
  `stale_flag`).
- **FactorPreprocessor**: per-date winsorise (MAD/std/quantile), standardise
  (zscore/robust_zscore/rank/percentile_rank), missing drop/keep/median/
  industry_median, validity/coverage/constant/infinite checks, optional
  historical-exposure neutralisation (unavailable in this warehouse).
- **FactorStore**: Parquet + SQLite, raw/preprocessed layers, cache key includes
  factor id, implementation hash, parameters, window config, data version,
  preprocessing hash, universe hash, dependencies and date range; covering-range
  reuse, invalidation, status.
- **Forward returns**: 5 conventions × 3 samples
  (complete_case/delisting_adjusted/execution_aware), horizons 1–60,
  missing-reason codes and per-horizon/year missing analysis.
- **Analytics**: IC/RankIC with HAC Newey-West, non-overlap t, block bootstrap,
  rolling/cumulative/monthly/yearly; quantile 5/10/20/50/custom with
  non-overlapping NAV; extreme absolute/percentile cumulative & exclusive bands,
  Top-N curve, value bins, rank×year heatmap, nonlinearity/tail-failure;
  decay/autocorrelation/half-life; turnover & cost for daily/weekly/monthly/
  every_n; stability by time/board/exchange/age/price/amount/volatility/regime
  (market cap/industry unavailable); correlation/Pearson/Spearman/long-short/
  rolling/clusters/orthogonalisation/incremental; BH-FDR; purge/embargo splits;
  DSR; stepwise attribution helper.
- **Research experiment engine**: resumable (per-factor checkpoints),
  background runs, failure retention, hypothesis/config/metadata/hashes,
  top-level & per-factor Parquet frames, data_quality, summary.md, `report.html`
  (24 items) and interactive static `factor_library_overview.html`, manager
  list/show/compare/replay/search (replay and reports byte-identical).
- **CLI & Python API**: `quantlab factor ...` and `quantlab research ...` with
  `--json`; `scripts/example_factor_api.py`.
- **Skills**: `quant-research` (unified entry), `quant-diagnostics`, updated
  `quant-factor`, `quant-review`, `quant-report`.

## 2. Factor library (39 factors)

Full table with formulas, hypotheses, missing-value rules and limitations:
`docs/FACTOR_LIBRARY.md`. Categories: momentum & reversal (10), volatility (8),
volume (3), liquidity (5), price-volume relationship (6), technical (7).
All 39 pass independent formula tests and prefix-invariance (no look-ahead) in
both window modes.

## 3. Per-factor evaluation results (Experiment 6 — batch, 39 factors)

Run: `configs/research/factor_library.yaml` → research id
`res_factor_library_2016_2025` (SH+SZ 2016-01-01..2025-12-31, valid_observations
with research default calendar-span cap, horizon 5, complete_case
close_to_close, min_obs 20, top_n 30, weekly turnover, quick batch flags).

<!-- EXP6_TABLE -->

## 4. `reversal_20` extreme loss analysis (Experiment 1/2/4/7)

Details, tables and commands: `docs/REVERSAL_20_RESEARCH.md`. Summary:

- Overall IC is genuinely positive: daily IC +0.0324, Rank IC +0.0562
  (2016–2025; NW t = 10.76 lag 4; non-overlap t = 8.64); Phase 2 weekly sample
  IC +0.0301463585 / RankIC +0.0534283739 reproduced to 10 decimals.
  Spearman group monotonicity is only 0.370 (10 groups) / 0.300 (5 groups):
  non-monotone, with a broad improvement from Q1 to the middle and flattening
  at Q10.
- The relation is **inverted-U with extreme-tail failure**: Top 1–10 5-day mean
  −1.86%, Top 1–30 −0.77%, Rank 11–30 −0.24%, while broad ranks 101–300 /
  301–500 earn +0.31% / +0.30% and the top decile (daily complete-case) +0.19%
  (non-overlap annualised +4.07%, Sharpe 0.28, max DD −55.0%).
- Tail composition (post-hoc attribution only): baseline daily Top 1–10 vs
  Rest >1000 — future delisted 1.29% vs 0.0005%, future suspended at target
  2.95% vs 0.26%, missing bar in prior 20 days 33.1% vs 1.21%, ST true 13.93%
  vs 1.57%, ST unknown 38.49% vs 44.53%, median price 9.55 vs 11.67, vol20
  4.34% vs 2.68%, executable 99.05% vs 99.94%. SH+SZ weekly Top30 vs ranks
  >500 — ST true 10.35% vs 1.58%, ST unknown 38.8% vs 43.2%, future delisted
  0.53% vs 0.0006%, median price 23.55 vs 19.83, mean amount20 2.78e8 vs 1.96e8,
  mean vol20 3.03% vs 2.59%.
- Engine baseline is unchanged and reproduced exactly: cumulative −97.89%,
  annualised −32.99%, Sharpe −1.512, max DD −98.00%, final NAV 21,064.82;
  cost-0 reference −92.63% / −23.69% ann. Costs CNY 241,616.80 = 81.9% of avg
  NAV (commission 87,880, stamp 74,865, slippage 75,872, transfer 2,999);
  delisting realized P&L −CNY 238,212 (145 settlements); average 23.7/30
  positions and 27.9% cash weight due to lots/cash buffer/partial fills;
  rejections: missing_bar 1,069, insufficient_cash 726, limit_down 104,
  limit_up 19, delisted_no_bar 32, suspended 1.
- Window definition and suspension-related names matter: `trading_days`
  Top30 research portfolio −29.3% vs valid_observations −86.5%; engine
  backtest −87.14% vs −97.89% cumulative. `recent_gap20_filter` gives −38.1%
  vs base −97.1% in the research-level comparison; `long_suspension_resume_filter`
  −77.0%.
- Signal-to-execution overnight gap for frozen Top30 selections averaged
  −0.430% (open t+1 / close t − 1; 40.9% positive), so entering at next open
  avoids a negative overnight move relative to signal close (the
  next_open_to_close label also holds one fewer overnight interval).
- Risk filters (one variable at a time, PIT only): engine strict ST exclusion
  −78.71% vs reference −99.49%; min price ≥5 −78.61%; amount ≥100M −88.94%;
  research-level (SH+SZ weekly Top30, execution-aware 5d, final run)
  data-quality filter −38.8% / recent-gap −38.4%; price ≥5 −48.3%;
  amount ≥100M **+40.5%**, amount ≥50M +14.6%; high-vol filter −94.1%;
  long-suspension-resume filter −77.0%; known-ST exclude −88.5%; listing ≥250
  −96.5%. Listing-age filters alone do not help. Some research-level filters
  (amount, gap) turn the return positive in this equal-weight forward-return
  label, but the frozen engine vs strict filter remains negative; no tuning
  was done and these are exploratory. In SH+SZ weekly Top30 the extreme tail
  underperforms the broad top decile by ~0.19%/week (execution-aware:
  Top30 −0.555% vs top decile +0.19% mean forward; broad top-decile portfolio
  cumulative +7.4%).

## 5. IC positive vs extreme-portfolio loss — explanation

The positive IC is a broad cross-sectional statistic over all valid stocks:
group 1 (lowest reversal) earns −0.42%/5d, groups 3–9 earn +0.21%~+0.30%, and
group 10 +0.19%. The linear IC mostly measures the separation of the broad
bottom from the middle; the extreme right tail (top few ranks) flattens and
turns negative. Top30 holds only that tail. The loss is amplified by (a)
distressed/suspended-resume/cheap/high-volatility composition, (b) negative
next-open gap and execution constraints, (c) ~59% one-way weekly turnover and
cost drag (weekly cost estimate ~6.4%/yr proportional; engine 53× annual
turnover, 81.9% avg-NAV costs with minimum commission), (d) lot/cash
constraints reducing positions to ~24 and holding ~28% cash, (e) delisting
settlement losses. This is tail failure + frictions, not an accounting error.

## 6. Group returns (Experiment 2 & 4)

- Quantile groups (baseline daily, 10 groups, 5-day forward mean):
  Q1 −0.419%, Q2 +0.051%, Q3 +0.211%, Q4 +0.267%, Q5 +0.293%, Q6 +0.299%,
  Q7 +0.285%, Q8 +0.282%, Q9 +0.259%, Q10 +0.193%; 5-group: −0.184%, +0.239%,
  +0.296%, +0.283%, +0.226%. Spearman monotonicity 0.370 (10 groups) / 0.300
  (5 groups) — non-monotone: broad improvement from Q1 to the middle then
  flattening at Q10 (Pearson over group means was 0.614; rank correlation is
  the documented measure). Per-group non-overlapping rebalance turnover:
  Q1 44.2%, Q2 71.5%, Q3 78.2%, Q4 80.6%, Q5 81.7%, Q6 81.8%, Q7 81.1%,
  Q8 79.0%, Q9 73.7%, Q10 50.8% (middle quantiles churn far more than the
  extreme top/bottom deciles).
- Tail buckets SH+SZ weekly (execution-aware 5-day, table in
  `REVERSAL_20_RESEARCH.md` §3, post-review run): Top30 −0.555%/week
  (2019 −0.712%), Rank 31–100 +0.234% (2019 +0.467%), Rank 101–300 +0.117%
  (2019 +0.520%), Rank 301–500 +0.065%, Top 5% +0.084%, Top 10% +0.100%,
  Top 20% +0.076%, Rank 501+ −0.022%.

## 7. Holding-period / rebalance-frequency comparison (Experiment 3)

Engine backtests on the frozen strategy (SH+SZ, 2016–2025, same costs):

| Rebalance | Cumulative | Annualised | Sharpe | Max DD | Annualised turnover |
|---|---:|---:|---:|---:|---:|
| Daily | −99.67% | −44.79% | −2.618 | −99.67% | 120.4× |
| Weekly (frozen) | −97.89% | −32.99% | −1.512 | −98.00% | 53.3× |
| Biweekly (every 10 trading days) | −95.70% | −27.83% | −1.194 | −96.11% | 33.5× |
| Monthly | −82.84% | −16.71% | −0.550 | −88.91% | 19.8× |

Research-level turnover/cost vs holding period (baseline `factor_decay.parquet`):
one-way top-decile turnover 22.9% (1d) → 50.8% (5d) → 68.7% (10d) → 89.6%
(20d) → 89.0% (60d); estimated annualised cost drag 14.5% (1d) → 6.4% (5d) →
2.8% (20d) → 0.9% (60d). Slower rebalancing reduces losses/turnover but remains
negative; no holding period makes the extreme Top30 profitable.

## 8. Window definition (Experiment 5)

`res_reversal_20_trading_days` vs `res_reversal_20_baseline` and engine:

| Metric | valid_observations | trading_days |
|---|---:|---:|
| Common factor obs / Pearson / Spearman | 9,808,097 | 0.9970 / 0.9991 |
| extra observations | 67,639 | 105 |
| Daily IC / RankIC (complete, h=5) | 0.03287 / 0.05639 | 0.03707 / 0.05752 |
| NW t (RankIC) | 10.66 | 10.79 |
| Execution-aware IC / RankIC | 0.02668 / 0.04653 | 0.02949 / 0.04746 |
| Top decile mean 5d | +0.211% | +0.257% |
| Bottom decile mean 5d | −0.432% | −0.428% |
| Research Top30 (complete) cumulative | −91.39% | −31.85% |
| Research Top30 (execution-aware) cumulative | −86.53% | −29.30% |
| Engine backtest cumulative / ann / Sharpe | −97.89% / −32.99% / −1.512 | −87.14% / −19.16% / −0.623 |
| Engine max DD / turnover | −98.00% / 53.3× | −90.41% / 59.4× |

(Research Top30 numbers in this table use frozen PIT filters; see `exp5_window_definition.json`.)
The full `trading_days` research run (`res_reversal_20_trading_days`, SH+SZ+BJ,
daily, uncapped) gives daily IC 0.03650 / RankIC 0.05734 (NW t 10.89), top
decile non-overlap annualised +6.77%, Spearman 10-group monotonicity 0.455
(non-monotone), one-way turnover 63.9% and estimated annualised cost drag
8.49%; future-sample comparison (complete / delisting-adjusted /
execution-aware) RankIC 0.05734 / 0.05733 / 0.04709.

## 9. Factor correlation & redundancy (Experiment 6 correlation)

<!-- EXP6_CORR -->

## 10. Tests, review & verification

- `uv run ruff check .` — All checks passed.
- `uv run pytest -o addopts="" -q` — **223 passed, 1 skipped** (live AKShare test
  not run by default; 135 original Phase 1/1.5/2 tests all still pass).
- Phase 2 independent reference check (`scripts/verify_phase2_reference.py`,
  run `p3_rev20_baseline`): all 11 checks pass (150 factor values, 25
  future-perturbation checks, 300 timing, 300 trade fee, 14,856 cash ledger,
  14,856 share ledger, 97 dividend/bonus, 145 delisting settlements, 230
  NAV/mark checks, 80 benchmark checks, 450 suspension/rejection checks).
- Research replay: `res_reversal_20_baseline` core artifacts byte-identical.
- HTML report regeneration byte-identical; browser check (headless Chrome)
  confirms charts render, Chinese text displays, layout/tables fit.
- Independent adversarial review (fresh agent context): 1 P0 (lower_is_better
  orientation in quantile/decay) and 7 P1 findings fixed with regression tests;
  selected P2 fixes; all real-data experiments/reports in this document were
  rerun after the fixes. Full findings/dispositions: `docs/PHASE3_REVIEW.md` §3.

## 11. Performance & resource consumption

See `docs/PERFORMANCE.md` (Phase 3 section): panel load ~4.6 s; single-factor
full research ~108–123 s / ~5.3–6.7 GB peak; batch per factor ~20–21 s
(cache-hit) — 39-factor batch within the 20-minute reference target (exact
timings in `res_factor_library_2016_2025/metadata.json`); no unbounded
concurrency; single shared panel per run; factor matrices loaded pairwise for
correlation to bound memory.

## 12. HTML research report paths

- `artifacts/research/res_reversal_20_baseline/report.html` (single-factor,
  24 items) and `factor_library_overview.html`
- `artifacts/research/res_reversal_20_trading_days/report.html`
- `artifacts/research/res_factor_library_2016_2025/factor_library_overview.html`
  (interactive overview of all 39 factors: search/filter/sort/detail)
- Regenerate: `uv run quantlab research report --id <id>` / `--overview`.

## 13. Data quality & research limitations

- No historical free-float market cap or industry classification → size/
  industry neutralisation unavailable; not backfilled.
- Historical ST only Shenzhen; SH/BJ unknown; strict mode excludes unknown.
- Historical limit-pool data only recent; execution-aware uses theoretical
  limit approximations (no min commission/lots — engine covers those).
- 2016–2025 viewed in Phase 2 → not pristine OOS for new hypotheses; all Phase
  3 runs exploratory; no tuning on OOS.
- Future delisting/ST ratios are post-hoc attribution only.
- Forward-return labels are evaluation outcomes; `execution_aware` is a return
  label with proportional costs, not a portfolio backtest; tradable claims use
  the Phase 2 engine.
- Research panels default to SH+SZ; baseline factor evaluation includes BJ to
  match Phase 2 diagnostics; differences disclosed.

## 14. Git commits

Phase 3 branch `siyu618/phase3-factor-research`: see `git log --oneline main..HEAD`
(feature commits for factor platform/library/analytics, research engine/CLI/
reports, tests & fixes, experiments/docs; each logical unit committed separately
and pushed to origin).

## 15. Phase 4 suggestions

1. Acquire historical SH/BJ ST status, full suspension history, historical
   limit-pool data and historical free-float market cap / industry
   classification; re-run neutralisation and strict ST experiments.
2. Model delisting risk ex-ante using only PIT data (e.g. ST / audit / price /
   liquidity histories), with a pre-registered holdout; never use future
   delisting.
3. Expand factor library with fundamentals and analyst data when available;
   evaluate combinations/orthogonalised alpha with incremental IC and portfolio
   construction; keep multiple-testing correction.
4. Add capacity/liquidity-aware portfolio construction (participation limits,
   turnover penalties, lot-aware optimization) and compare against the frozen
   baseline without tuning on OOS.
5. Strengthen execution modelling: historical limit-up/down and suspension
   data, dividend tax by holding period, auction/VWAP fills.
6. Extend ForwardReturnCalculator with an explicit post-horizon exit for
   blocked target days and report both mark-to-market and delayed-exit variants
   as sensitivity (documented, not hidden).
7. Add streaming/lazy factor computation for larger universes and a reserved
   holdout manager with access logging.
