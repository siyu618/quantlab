---
name: quant-experiment
description: Use when running or interpreting Phase 3.1 selection-strategy benchmarks — multi-strategy comparisons (extreme/moderate reversal, momentum, volatility, liquidity, random, buy-and-hold, benchmarks), Monte Carlo random-selection distributions and percentiles, rank–return curves, negative-alpha risk filters, position/frequency/capital sensitivity grids, stepwise cost attribution, market-regime/yearly analysis, and the research-vs-engine execution-gap reconciliation in quantlab.
---

> **Phase 3.2:** low-liquidity & micro-cap falsification experiments (exp0–exp11),
> PIT reference data, execution models, capacity, matched-random and shadow
> portfolio live in the `quant-low-liquidity` skill and `quantlab phase32 ...`
> (`configs/experiments/phase3_2.yaml`, `docs/PHASE3_2_RESULTS.md`,
> `docs/PHASE3_2_REVIEW.md`). Phase 3.1 and Phase 3.2 artifacts are distinct
> (`artifacts/experiments/phase3_1/` vs `phase3_2/`); do not mix them.


# quant-experiment — Phase 3.1 selection benchmark & negative alpha research

Deterministic Python/CLI computes every number; the agent plans, runs resumable
jobs, interprets results honestly and never invents or "estimates" statistics.
All 2016–2025 results are **exploratory** (the period, incl. 2023–2025, was
already viewed in Phase 2). Read `AGENTS.md`, `docs/RESEARCH_DISCIPLINE.md`,
`docs/PHASE3_1_DESIGN.md`, `docs/TRADING_RULES.md` first.

## Key files

- Config / pre-registered plan: `configs/experiments/phase3_1.yaml` (hypotheses,
  primary/secondary metrics, groups, config hash).
- Engine additions: `portfolio/selection.py` (seeded permutation, PIT risk
  filters), `strategies/registry.py` (random_selection, random_buy_and_hold,
  rank_band_reversal, rank_quantile_reversal, extreme_momentum, high/low
  volatility, low/high liquidity), `portfolio/config.py` (random/rank/filter
  fields), `portfolio/engine.py` (selection modes, risk filters, shared caches,
  execution-capacity counters).
- Batch: `experiments/batch.py` (`BatchContext`, `BatchJobRunner`, checkpoints,
  NAV storage, status/ETA, shards).
- Orchestrator/analysis: `experiments/phase31.py`, `experiments/research_layer.py`.
- Report: `report/phase31_html.py` → `artifacts/experiments/phase3_1/report.html`
  + `summary.md`.
- Artifacts: `artifacts/experiments/phase3_1/` (`strategies_*`, `mc_*`,
  `rank_*`, `filters_*`, `sensitivity*`, `capital*`, `attribution.json`,
  `gap_analysis.json`, `regimes.json`, `report.html`, `summary.md`);
  full artifacts for key/extreme runs under `artifacts/backtests/p31_*`.

## Commands

```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts

# status / resume (all long jobs are checkpointed; use --background for detached)
uv run quantlab experiment status --json
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups strategies [--background]
uv run quantlab experiment resume --config configs/experiments/phase3_1.yaml
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups attribution,gap_analysis [--background]
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups rank_research,rank_engine [--background]
uv run quantlab experiment run --config configs/experiments/phase3_1.yaml --groups filters,capital,regimes [--background]
uv run quantlab experiment monte-carlo --runs 1000 --shards 4 --shard 0 --background   # launch shards 0..3
uv run quantlab experiment monte-carlo --runs 1000 --summary-only --save-representatives
uv run quantlab experiment sensitivity [--window-mode trading_days|valid_observations] [--background]
uv run quantlab experiment attribution [--background]
uv run quantlab experiment compare A F [--window-mode trading_days] [--json]
uv run quantlab experiment report [--output PATH] [--json]
```

Multi-shard Monte Carlo: contiguous seed ranges (`0..249`, `250..499`, …);
each shard is an independent detached resumable process with its own job dir
and account state; summaries merge completed seeds 0..N-1 and produce 10/100/1000
checkpoints.

## Research interpretation rules (binding)

1. **Random distribution is not multiple market histories.** 1000 Monte Carlo
   runs share the same 2016–2025 path, universe and costs. Use percentiles and
   empirically corrected p-values `(extreme_count+1)/(N+1)` to describe random
   sampling variation, never as independent-sample significance.
2. **Empirical percentiles** (higher = better): cumulative, Sharpe, max drawdown
   (closer to zero better). Report both one-sided p-values
   (`p(主动≤随机)` small = worse than random; `p(主动≥随机)` small = better).
3. **Research labels ≠ tradable backtests.** Rank-return curves / execution_aware
   returns ignore board lots, min commission, cash sharing across weeks; tradable
   claims use full engine metrics (costs, lots, limits, cash buffer, delisting
   settlement).
4. **No look-ahead / no future filters.** All risk filters use signal-date data
   only (trailing bars, close, amount, vol, reversal_20). Never use future
   delist/ST status to filter. Market-cap/industry neutralisation unavailable.
5. **Report losses and failures.** Keep all strategies and filter/combination
   attempts; label multi-filter combos exploratory; do not cherry-pick best grid
   cells or re-label 2016–2025 as out-of-sample.
6. **Capacity caveat.** Large-capital / liquidity results use prior-day-volume
   participation caps only; market impact and crowding are not modelled — never
   present them as real capacity. Low-liquidity strategies under `open_full`
   fills must be checked with the liquidity cap before interpretation.
7. **Cost attribution is order-dependent.** Use log-return contributions for
   additive totals and state interaction warnings; never sum cumulative deltas
   as if independent.
8. **Gap reconciliation.** Explain research-vs-engine gaps with the measured chain
   (schedule/start alignment, exit timing/weekend exposure, engine mechanics,
   lots/cash reserve, costs, liquidity, delisting), plus independent ledger and
   selection checks. Do not hand-wave "models differ".

## Answering user questions

- "Compare extreme reversal, extreme momentum, random selection and low
  volatility over the past ten years" → read `strategies_summary.json` (or
  `experiment compare A F`), report cumulative/annualized/Sharpe/DD/turnover/
  costs/random percentile; note exploratory & window mode.
- "What is the probability a strategy beats random selection?" → use
  `mc_active_percentiles.json` percentile and
  `p_value_active_ge_random_cumulative` (finite-sample corrected).
- "Does excluding the largest 5% 20-day losers improve a portfolio?" → use
  `filters_summary.parquet` (`F5` rows; paired seeds; base vs filtered) and
  `filter_yearly.parquet`; report all strategies (some improve, some do not) and
  label combos exploratory.
- "Explain why this strategy loses money, with evidence" → use
  `attribution.json` / `gap_analysis.json` / `strategies_results.parquet`:
  selection loss vs EW (rank curves), costs/cash drag/lots/min commission,
  delisting, turnover; cite window mode and data version.

Always cite data version, window, window mode, config hash, costs and the
"exploratory / not investment advice" framing.

## Phase 8.4.1 agent-native quick path (also available)

For a fresh agent or a new factor/strategy question, start at `skills/quantlab/SKILL.md`
(router) and its `references/`. Reuse these generic commands before writing specs/scripts:
`quantlab doctor --json`; `quantlab data catalog|describe|quality --json`;
`quantlab factor evaluate|neutralize|correlate --json` (arbitrary safe expressions);
`quantlab lab backtest run|status|results|compare --json`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study --json`;
`quantlab lab report generate|inspect|export --json`;
`quantlab lab quality validate|audit|bias-check --json`;
`quantlab lab workspace init|show --json`. See `docs/AGENT_RESEARCH_GUIDE.md` and
`docs/AGENT_TOOL_CATALOG.md`. Existing Phase 3–8 commands/artifacts remain unchanged.
