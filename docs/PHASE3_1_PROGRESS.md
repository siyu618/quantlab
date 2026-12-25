# Phase 3.1 Progress — Selection Strategy Benchmark & Negative Alpha Research

Branch: `siyu618/phase3-1-selection-benchmark` (base `main` @ `ca76749`).
Real warehouse: `/Users/zhiyutian/quantlab/data` (`dv_aa0f5ec7e4e8`).
Artifacts: `/Users/zhiyutian/quantlab/artifacts`.
Research stage: **exploratory** (2016–2025 including 2023–2025 already viewed in Phase 2).

## Final status — COMPLETE

- [x] M0 orientation & baseline (224 passed, 1 skipped; engine benchmarked).
- [x] M1 selection/filters/engine extensions + tests (random_selection,
      random_buy_and_hold, rank_band_reversal, rank_quantile_reversal,
      extreme_momentum, high/low volatility, low/high liquidity, quarterly
      rebalance, 13 PIT risk filters incl. `filter_exclude_price_below`,
      execution-capacity counters, shared caches).
- [x] M2 BatchExperimentRunner (shared DataPortal/caches, checkpoint/resume/ETA,
      contiguous shards, per-task window+span skip key, compact NAV/JSONL) + tests.
- [x] M3 Group 1 strategies A–M both modes; frozen Phase 2 replication exact
      (`p31_rev20_frozen_valid_observations`, cum −97.8935%, NAV 21,064.8195,
      costs 241,616.8017, all_match=true). valid_observations sensitivity uses
      research span cap 52 days; frozen keeps uncapped legacy semantics.
- [x] M4 Group 2 Monte Carlo 10/100/1000 completed (`mc_summary_*`,
      `mc_results.parquet`, `mc_nav_quantiles.parquet`,
      `mc_active_percentiles*.json`, 5 representative full artifacts).
- [x] M5 Group 3 rank research (group-boundary bug fixed; 10/20/50/100 groups +
      Top-N bands 1/5/10/20d; nonlinearity) + rank engine 388 runs both modes
      (`rank_engine.parquet`, per-mode files, `rank_engine_shape.json`).
- [x] M6 Group 4 filters: 13 single-variable filters × 6 strategies paired
      (5 seeds random/moderate) + 2 exploratory combos; valid subset; final
      `filters_runs.parquet`, `filters_summary.parquet`, `filter_yearly.parquet`.
      R5/R6 price risk-filter fix, degenerate moderate-band cash cases flagged.
- [x] M7 Group 5 sensitivity 280 cells both modes (full grid; stability summary);
      Group 6 capital 35 runs (5 strategies incl. low liquidity) +
      `low_liquidity_supplemental.json` stress tests.
- [x] M8 attribution 10-step waterfall + theoretical selection-loss conventions;
      gap chain A0→B0→C→S2_settle→S2_frozen→S3…S11→production closes to 4e-16;
      ledger replay 2430/2430; selection 506/510 (engine excludes next-day
      delisting 300372); verify_phase2_reference 11/11 pass.
- [x] M8b regimes: PIT lagged previous-month-end buckets & ex-post same-month
      realised (hindsight) definitions; yearly/monthly matrices; random style
      exposure percentiles ≈0.49–0.51.
- [x] M10 Chinese 25-section interactive report + auto 15 answers + summary.md;
      regenerated twice byte-identical; inspected in headless Chrome (MC, rank,
      waterfall, filters heatmaps, gap, 15 answers; Chinese fonts/layout fine).
- [x] M11 independent fresh-context adversarial review: no P0; 4 P1 + 9 P2 fixed
      with tests; 3 additional artifact-QA issues fixed; affected groups rerun
      (see `docs/PHASE3_1_REVIEW.md`).
- [x] M12 final docs (`PHASE3_1_DESIGN/RESULTS/REVIEW`, `RANDOM_SELECTION_RESEARCH`,
      `NEGATIVE_ALPHA_RESEARCH`, `EXECUTION_GAP_ANALYSIS`), README/AGENTS/CLAUDE/
      PERFORMANCE updates, skills (new `quant-experiment`; updated
      research/backtest/diagnostics/review/report), `scripts/summarize_phase31.py`.
      `uv run ruff check .` clean; `uv run pytest -o addopts="" -q` →
      **244 passed, 1 skipped**.

## Headline real-data observations (exploratory; full detail in docs)

- Monte Carlo 1000 weekly random 30: mean final NAV 423,051 (median 408,453);
  mean cumulative −57.69% (median −59.15%, 5–95% −72.7%..−37.3%); profit 0/1000;
  loss>50% 77.7%; random buy&hold +3.35% mean — weekly turnover/cost dominates.
- trading_days: A −87.14%, B −98.65%, C −21.19% (Sh .051), D −28.67%,
  E −31.14%, F −35.89% (Sh −.307, 5/10 positive yrs, MDD −53.41%),
  G −97.17%, H +318.73% (Sh .798; low-liquidity/microcap/ST caveats; stress
  tests & 100M+1% cap +90.3% ann 6.9%), I −79.13%, J(seed0) −68.16%,
  M +3.35%, K EW gross +55.85%, L CSI500 price −1.97%.
- Rank: broad reversal monotonic down with gainer-tail crash (Spearman −0.77,
  G=10); extreme Top10 losers continue falling (5d −0.37%, 20d −0.86%); Top10
  gainers 1d +0.99% then 5d −1.28% / 20d −3.42%; moderate bands Top100–500
  +0.11–0.17%/5d but engine all negative at 1M due lots/min commission/cash drag.
- Filters: no filter helps all strategies; R4 (exclude top5% vol) +2.6pp random,
  +1.8pp EW; R1/R2 +0.5–1.0pp random; F5/F6 degrade random; extreme reversal
  improvements (+6.6 to +19pp) reflect avoiding the extreme tail/moderate tilt;
  moderate F3/F5/F6/C1/C2 become cash (degenerate, not alpha); combos exploratory.
- Gap: research -29.3% is error cancellation: full weekly roundtrip cost
  overcharge −1.280 log vs weekend-gap omission −1.238 log; engine chain sums
  exactly −2.9842 log (residual 4e-16); no accounting bug.
- Regimes: PIT (lagged previous-month state) F +0.79%/mo bull vs −0.06% bear;
  ex-post bear F −3.70% vs A −8.41%; H +7/10 positive years; A only 2019 positive.
