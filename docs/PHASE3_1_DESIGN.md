# Phase 3.1 Design — Selection Strategy Benchmark & Negative Alpha Research

Status: implemented on branch `siyu618/phase3-1-selection-benchmark` (base `main` @
`ca76749`). Phase 1/1.5/2/3 APIs and the 224 baseline tests remain backward
compatible (new Phase 3.1 tests added).

Companions:
- `docs/PHASE3_1_PROGRESS.md` — milestone log / resume state
- `docs/PHASE3_1_RESULTS.md` — real-data results (all numbers, commands, hashes)
- `docs/PHASE3_1_REVIEW.md` — independent review findings & fixes
- `docs/RANDOM_SELECTION_RESEARCH.md` — random selection / Monte Carlo study
- `docs/NEGATIVE_ALPHA_RESEARCH.md` — extreme rank, moderate reversal, filters, negative alpha
- `docs/EXECUTION_GAP_ANALYSIS.md` — research layer vs portfolio engine reconciliation

## 1. Scope & non-goals

Phase 3.1 is a real-data research phase on the existing warehouse
(`dv_aa0f5ec7e4e8`), existing factor library, existing Phase 2 portfolio engine,
experiment manager and report stack. It adds only what the experiments need:

- Phase 3.1 selection modes and point-in-time risk filters in the engine;
- a shared-data batch runner with checkpoint/resume, progress/ETA and compact
  NAV storage;
- an experiment orchestrator (`quantlab experiment ...`), analysis scripts and
  a Chinese interactive HTML report.

Non-goals: architecture rewrite, live trading, broker connectivity, new data
sources, market-cap/industry backfilling, tuning parameters on 2016–2025, or
buying/shortability beyond the documented long-only A-share rules.

## 2. Unified experiment conditions

Fixed for all primary comparisons (unless a group explicitly varies one axis):

| Item | Value |
|---|---|
| Window | 2016-01-01 .. 2025-12-31 (252-day annualisation) |
| Universe | SH + SZ A-shares, listed ≥ 250 trading days, ST known excluded (research mode; unknown kept & caveated), missing/zero-volume bars non-tradable |
| Positions | 30 equal-weight, `max_weight=0.10`, `cash_buffer=0.01` |
| Rebalance | weekly: last trading day of ISO week close signal → next trading day open execution |
| Capital | CNY 1,000,000 |
| Commission | 0.03% per side, minimum CNY 5 |
| Slippage | 5 bps adverse per side |
| Stamp duty | historical statutory sell-side schedule (0.10% until 2023-08-27, 0.05% from 2023-08-28) |
| Transfer fee | historical statutory schedule (both sides) |
| Board lots | main/ChiNext 100; STAR 200+1; BSE 100+1 |
| T+1 / long-only / no leverage | yes / yes / yes, cash ≥ 0 |
| Limit model | theoretical price-limit approximation (recorded pools only cover recent dates) |
| Delisting | settle at last valid close on/after delist_date, 0% haircut default (50%/100% sensitivity documented) |
| Benchmarks | CSI500 price index 000905 (excludes dividends, gross) + gross equal-weight universe (fractional shares, zero costs, same schedule/actions) |
| Window modes | primary `trading_days`; sensitivity `valid_observations` with the research default calendar-span cap `ceil(1.6*20)+20 = 52` days (prevents silent reuse of pre-suspension prices; `research_layer.load_layer` and all Phase 3.1 `valid_observations` tasks pass `factor_max_calendar_span=52`). Frozen Phase 2 replication keeps the legacy uncapped `valid_observations` semantics via the original YAML (`p31_rev20_frozen_valid_observations`, exact match). |

All strategies share the same data version, calendar, universe rules, capital
and cost model. No parameter is tuned after observing results. All results are
**exploratory** because 2016–2025 (including 2023–2025) was already viewed in
Phase 2; no 2023–2025 holdout claim is made.

## 3. Selection modes & risk filters

Implemented in `strategies/registry.py`, `portfolio/config.py`,
`portfolio/selection.py` and `portfolio/engine.py`. Selection rules are
deterministic functions of signal-date data only.

- `random_selection`: a seeded permutation of the base-eligible universe
  (seed derived from `(random_seed, signal_date)` via `SeedSequence([seed,
  date_ordinal])` / PCG64) selects the first `top_n` names. Uniform without
  replacement. Permutation is invariant to future bars.
- `random_buy_and_hold`: same selection on the first rebalance only; subsequent
  plans are held (`hold_only`), no scheduled trading; delisted holdings still
  settle under the configurable policy.
- `factor_rank_band` (`rank_band_reversal`): ranks eligible names by the factor
  in direction order (for `reversal_20` descending: rank 1 = largest 20-day
  decline); restricts to ranks `[rank_start, rank_end]`; either takes a seeded
  uniform sample of `top_n` (`rank_sample=random`) or holds the whole band
  (`rank_sample=all`).
- `factor_quantile_group` (`rank_quantile_reversal`): equal-count groups
  `floor((g-1)*n/G)..floor(g*n/G)-1` of the factor-direction ranking; group 1 =
  largest losers, group G = largest gainers.
- Existing `factor_top_k` / `equal_weight` / `custom_weights` are unchanged.

Point-in-time risk filters (applied to the base-eligible universe at signal
time, then strategy selection; benchmark optionally filtered with
`apply_risk_filters_to_benchmark`):

| Field | Rule |
|---|---|
| `filter_exclude_reversal_top_n` | exclude the N names with highest `reversal_20` (largest 20-day declines) among eligible |
| `filter_exclude_reversal_top_pct` | exclude `floor(n * pct/100)` largest 20-day declines |
| `filter_exclude_decline_pct` | exclude names with 20-day decline > pct% (`reversal_20 > pct/100`) |
| `filter_exclude_low_liquidity_pct` | exclude `floor(n*pct/100)` lowest 20-day average amount |
| `filter_exclude_high_volatility_pct` | exclude `floor(n*pct/100)` highest `volatility_20` |
| `filter_exclude_recent_gap_days` | exclude names with any missing bar in the last N trading days |
| `filter_exclude_recent_resume_gap/lookback` | exclude names with ≥G consecutive missing bars within the last L trading days that have a bar on the signal date |
| `filter_exclude_price_below` | exclude names with signal-day close < X (risk-filter layer; added after independent review so paired seeds/rank boundaries/benchmark parity are preserved) |
| `min_price`, `min_avg_amount_20` | existing PIT universe filters (price < X, amount < X; kept for Phase 2 backward compatibility) |

All factor inputs for filters (`reversal_20`, `volatility_20`) are computed
with the same window mode as the experiment. Unknown/missing values are never
excluded (unknown ≠ bad). Future delisting/ST is never used. Percentile / top-N
tie-breaking is deterministic by dense column id.

Random ordering pairing: the filtered random sample is the restriction of the
same seeded permutation to non-excluded names, so paired seed differences are
not resampling noise. Cross-sectional rank-group boundaries are computed on the
base universe before risk exclusions (so "rank 31–100" keeps its meaning).

## 4. BatchExperimentRunner

`src/quantlab/experiments/batch.py`.

- `BatchContext` loads the warehouse once through the shared read-only
  `DataPortal` (bars, reference, adjustments, dividends, ST, limit status,
  index bars) and caches prepared bars, factor panels, signal-date snapshots,
  dense price matrices and bar-presence matrices. Each engine invocation still
  constructs independent account/cash/holding/corporate-action state; semantics
  are identical to a single run (tested).
- `BatchJobRunner` runs a list of `BatchTask` (config + window mode + seed),
  appends one JSON line per run to `results.jsonl` (compact metrics + replayable
  config), saves a compact NAV `.npy` (float64) and optionally benchmark NAVs;
  `status.json` exposes progress/ETA; resume skips completed tasks with the same
  `config_hash`; failures are retained and retried; completed tasks can be
  reused; `spec_hash` and `data_version` guard resume.
- Full orders/positions/trades artifacts are saved only for selected
  representative/extreme runs via the normal `run_portfolio_from_store`.
- Controlled concurrency: Monte Carlo seeds can be split into independent
  resumable shard jobs (`--shards N --shard i`), each a separate detached
  process with its own account state and independent checkpoint dir; summaries
  merge shards deterministically. Sensitivity grid modes can be run in parallel
  the same way.

## 5. Experiment groups

The pre-registered plan is `configs/experiments/phase3_1.yaml` (hypotheses,
primary/secondary metrics, all group parameters, config hash).

1. **Strategy comparison (A–M)**: Extreme Reversal, Extreme Momentum, Moderate
   Reversal 1/2/3 (rank bands 31–100 / 101–300 / 301–500, random 30 × 10 seeds +
   whole-band equal weight), Low/High Volatility, Low/High Liquidity, Random
   Selection, Equal-Weight Universe (gross benchmark), CSI500, Random Buy & Hold
   (20 seeds). Both window modes. Full artifacts for key runs; frozen Phase 2
   replication via the original YAML verified item-by-item.
2. **Monte Carlo**: seeds 0..999, checkpoints 10/100/1000, summary stats &
   quantiles, empirical distributions, NAV confidence bands, active-strategy
   percentiles and finite-sample-corrected empirical p-values
   `(extreme_count+1)/(N+1)`; representative/extreme runs saved with full
   artifacts. Explicit disclosure that all runs share one market path.
3. **Rank–return relationship**: full 20-day-return cross-sectional ranking
   (1 = largest decline) with 10/20/50/100 equal groups and Top-N loser/gainer
   bands 10/30/50/100/200/300/500; horizons 1/5/10/20; research layer
   (complete_case, execution_aware finite / missing-as-cash; non-overlapping
   NAV, Sharpe, MDD, vol, turnover, estimated cost drag, post-hoc delisting,
   future no-bar ratio) and full engine portfolios (engine run for all groups
   and bands, both window modes). Nonlinearity/shape classification.
4. **Negative-alpha risk filters**: 13 single-variable filters (F1–F6, R1–R7) ×
   6 strategies (random, low vol, momentum, moderate reversal, EW universe,
   supplemental extreme reversal); paired seeds; sensitivity subset in both
   window modes; 2 exploratory multi-filter combos labelled separately.
5. **Sensitivity grid**: positions × frequencies × 4 strategies, full grid
   (no best-only cherry-picking), stability summary.
6. **Capital scale**: 10万…1亿 × 4 strategies with prior-day-volume 10%
   participation cap; average positions, cash utilisation, min-commission
   impact, lot-rounding gap, rejections, liquidity constraints; explicit
   warning that market impact/capacity are not modelled.
7. **Cost attribution**: 10-step cumulative engine toggle sequence from
   frictionless next-open to production; theoretical research reference; log
   return contributions (additive) + cumulative deltas; interaction/order
   dependence warning.
8. **Yearly & regimes**: yearly/monthly return matrices; PIT and ex-post
   market-state definitions (bull/bear/sideways via CSI500 trailing 60d or
   next-month return; high/low volatility and market amount vs expanding or
   full-sample median); filter cross-year stability; random style exposure via
   amount/price/volatility percentiles.

## 6. Execution-gap reconciliation

`run_gap_analysis` (Phase 3.1) reconciles the research-layer trading_days Top30
label vs the full engine:

- A0/A: research layer ISO-week Top30, zero-cost / proportional-cost
  execution-aware label.
- B0/B: same research labels on the engine's actual signal dates & picks
  (denominator 30, missing as cash).
- C: paper portfolio on the exact engine weekly schedule (next-open to
  next-open), equal weight, total-return adjusted prices, no costs/lots/cash
  buffer.
- S2…S11: engine friction toggle chain (frictionless → limits → lots/cash
  reserve → commission → min commission → stamp → transfer → slippage →
  liquidity cap → delisting settlement).
- Log-return contributions along A0→B0→C→S2→…→S11 are exactly additive (residual
  reported); first-divergence dates, daily return correlations, selection
  reconciliation (names, factor values, signal dates), independent cash/share
  ledger replay and NAV identity checks are recorded.
- Eight specific hypotheses (research marks vs engine holds, cash release,
  double use of funds, cross-period holdings, deleting untradable names,
  denominators/weights/returns, look-ahead, accounting/matching errors) are
  answered quantitatively.

## 7. Reproducibility & tests

- Config hash in `configs/experiments/phase3_1.yaml`; every batch record stores
  config dict + `config_hash` + `data_version`; job `meta.json` + `spec_hash`
  guard resume. Fixed seeds; deterministic RNG keyed by seed & signal date.
- Report built only from saved artifacts with deterministic Plotly div ids;
  regeneration byte-identical (tested).
- New tests: seed determinism/uniformity, random no-look-ahead, rank-band and
  quantile boundaries, risk filter hand cases, filter timing, paired random
  ordering, no future delisting filter, batch == single-run & account isolation,
  checkpoint/resume/failure retention, cost/lot counters, report generation &
  CLI status/compare/report.
- Commands:
  ```bash
  uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups strategies
  uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups attribution,gap_analysis
  uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups rank_research,rank_engine
  uv run quantlab experiment monte-carlo --runs 1000 [--shards 4 --shard i] [--background]
  uv run quantlab experiment sensitivity
  uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups filters,capital,regimes
  uv run quantlab experiment status --json
  uv run quantlab experiment compare A F
  uv run quantlab experiment report
  ```
