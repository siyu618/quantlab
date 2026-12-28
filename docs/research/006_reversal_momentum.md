# Research 006 — Short Reversal + Long Momentum Combo

- **Research ID**: `research_006_reversal_momentum` (Research Spec V2, generic engine; no dedicated Python module)
- **Spec**: `configs/research/v2/006_reversal_momentum.yaml`
- **Stage**: EXPLORATORY (2016–2025 and 2019-07..2025-12 history already viewed; not true OOS)
- **Data version**: `dv_2718f96460ed` · **Spec hash**: `f35f38c9d0cb5162` · **Plan hash**: `3ff79a38f7dced18`
- **Run**: status `COMPLETED`, elapsed 216.603s, peak RSS 9963.28 MB, 18 experiments; cache reuse nodes_cached=170, nodes_computed=61
- **Report**: `artifacts/research/phase4_1/research_006_reversal_momentum/report/report.html`

## Question / hypothesis (pre-registered in spec before run)
- Question: Does combining short-term reversal (5/20d) with long-term momentum (120/250d / 12-1) improve on prior extreme short reversal single factors, across rank/equal-weight and style-neutral combination rules?
- H1: H1: short reversal (5d) alone is weak/unstable after costs; H2: momentum 12-1 / 120d / 250d has positive residual predictability; H3: cross-sectional rank or z-score combination improves risk-adjusted return over single reversal.
- Null: Neither single reversal/momentum factors nor their combinations deliver robust excess returns after costs/style controls beyond the extreme-reversal baseline.
- Economic rationale: Horizon mismatch: short-horizon reversal and long-horizon momentum can diversify; rank-based combinations may balance signals better than equal-weight z-scores.

## Pre-registered acceptance / rejection criteria and observed evaluation

Overall metric acceptance status: **NOT_MET**

| Criterion | op | threshold | observed | passed |
|---|---|---:|---:|---|
| analytics.rev_5.ic.rank_ic.hac_t (full) | >= | 2.0 | 7.2926 | True |
| analytics.comb_rank_style_neutral.ic.rank_ic.hac_t (full) | >= | 2.0 | 6.1541 | True |
| analytics.mom_12_1.ic.rank_ic.hac_t (aligned) | >= | 2.0 | -1.3794 | False |
| (textual) Secondary: compare single vs rank/equal/style-neutral combinations on cumulative return, MDD, turnover and quantiles | — | — | — | recorded |

Rejection criteria evaluation: analytics.comb_rank_style_neutral.ic.rank_ic.hac_t < 2.0 -> triggered=False

## Experiments (all variants retained, including failures)

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -99.22% | -39.56% | -2.276 | -99.22% | 0.211 | 243848 | 81.56 | 15849 |
| baseline | aligned | -96.74% | -42.16% | -2.310 | -96.74% | 0.226 | 212362 | 81.95 | 14617 |
| rev_20 | full | -87.14% | -19.16% | -0.623 | -90.41% | 0.279 | 406961 | 59.38 | 20133 |
| rev_20 | aligned | -82.32% | -24.20% | -0.902 | -86.23% | 0.267 | 219246 | 58.57 | 13247 |
| mom_120 | full | -94.65% | -26.19% | -1.189 | -94.85% | 0.233 | 94476 | 22.75 | 7684 |
| mom_120 | aligned | -87.47% | -28.26% | -1.017 | -90.33% | 0.286 | 110332 | 23.64 | 6622 |
| mom_250 | full | -84.00% | -17.31% | -0.658 | -88.09% | 0.244 | 127956 | 20.57 | 8114 |
| mom_250 | aligned | -56.75% | -12.54% | -0.310 | -79.80% | 0.293 | 132358 | 19.10 | 6295 |
| mom_12_1 | full | -52.24% | -7.38% | -0.138 | -72.55% | 0.277 | 184535 | 21.91 | 9786 |
| mom_12_1 | aligned | -8.26% | -1.37% | 0.105 | -63.52% | 0.302 | 163779 | 20.52 | 6962 |
| comb_rank | full | -49.00% | -6.74% | -0.083 | -74.53% | 0.299 | 716635 | 81.57 | 26601 |
| comb_rank | aligned | -17.81% | -3.09% | 0.057 | -64.41% | 0.313 | 642754 | 85.91 | 17807 |
| comb_equal | full | -34.29% | -4.26% | -0.003 | -69.00% | 0.291 | 325547 | 35.86 | 14058 |
| comb_equal | aligned | -10.84% | -1.82% | 0.089 | -57.36% | 0.299 | 233868 | 34.56 | 9144 |
| comb_rank_style_neutral | full | -41.70% | -5.44% | -0.077 | -70.34% | 0.265 | 709625 | 81.96 | 26560 |
| comb_rank_style_neutral | aligned | -10.90% | -1.83% | 0.062 | -53.82% | 0.263 | 599504 | 86.18 | 17829 |
| comb_equal_style_neutral | full | -42.13% | -5.51% | -0.078 | -71.88% | 0.267 | 421181 | 52.85 | 19429 |
| comb_equal_style_neutral | aligned | +4.93% | +0.77% | 0.165 | -55.58% | 0.272 | 416260 | 55.70 | 13386 |

## Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4)

| Feature | Period | Mean RankIC | ICIR | HAC t | HAC p | Positive rate | Dates |
|---|---|---:|---:|---:|---:|---:|---:|
| comb_equal | aligned | 0.0272 | 0.199 | 4.09 | 0.0000 | 0.554 | 332 |
| comb_equal | full | 0.0350 | 0.265 | 6.42 | 0.0000 | 0.604 | 508 |
| comb_equal_style_neutral | aligned | 0.0307 | 0.285 | 5.60 | 0.0000 | 0.593 | 332 |
| comb_equal_style_neutral | full | 0.0355 | 0.337 | 7.84 | 0.0000 | 0.628 | 508 |
| comb_rank | aligned | 0.0173 | 0.123 | 2.28 | 0.0224 | 0.548 | 332 |
| comb_rank | full | 0.0248 | 0.181 | 4.28 | 0.0000 | 0.589 | 508 |
| comb_rank_style_neutral | aligned | 0.0236 | 0.215 | 3.83 | 0.0001 | 0.590 | 332 |
| comb_rank_style_neutral | full | 0.0286 | 0.267 | 6.15 | 0.0000 | 0.622 | 508 |
| mom_120 | aligned | -0.0399 | -0.252 | -4.26 | 0.0000 | 0.404 | 332 |
| mom_120 | full | -0.0365 | -0.235 | -4.88 | 0.0000 | 0.398 | 510 |
| mom_12_1 | aligned | -0.0115 | -0.081 | -1.38 | 0.1678 | 0.458 | 332 |
| mom_12_1 | full | -0.0059 | -0.041 | -0.88 | 0.3763 | 0.478 | 508 |
| mom_250 | aligned | -0.0305 | -0.211 | -3.47 | 0.0005 | 0.419 | 332 |
| mom_250 | full | -0.0264 | -0.179 | -3.70 | 0.0002 | 0.427 | 508 |
| rev_20 | aligned | 0.0442 | 0.303 | 5.97 | 0.0000 | 0.611 | 332 |
| rev_20 | full | 0.0516 | 0.350 | 7.78 | 0.0000 | 0.618 | 510 |
| rev_5 | aligned | 0.0362 | 0.258 | 5.04 | 0.0000 | 0.599 | 332 |
| rev_5 | full | 0.0411 | 0.296 | 7.29 | 0.0000 | 0.627 | 510 |

## Primary feature quantile analysis (theoretical frictionless equal-weight groups; ascending feature group 1 = lowest)

- **aligned** (`rev_5`, n_dates=10): group cumulative returns = [-0.5094, 1.068, 1.7337, 1.9059, 1.9071, 2.3631, 2.4432, 2.4007, 2.3513, 1.4327]; monotonicity Spearman mean = 0.075; group1-minus-last HAC t = -4.01
- **full** (`rev_5`, n_dates=10): group cumulative returns = [-0.87, 0.3068, 1.1738, 1.4867, 1.8131, 2.2586, 2.5143, 2.6648, 2.3003, 1.2635]; monotonicity Spearman mean = 0.115; group1-minus-last HAC t = -5.77

## Benchmarks & matched random controls (Phase 4.1 matched-random distinction)

| Control | Seed | Period | Cumulative | Sharpe | Match rate | Effective independent draws | Mean Jaccard vs deterministic nearest |
|---|---|---|---:|---:|---:|---:|---:|
| deterministic_nearest_match | None | aligned | -71.85% | -0.600 | 0.987 | 0 | 1.000 |
| deterministic_nearest_match | None | full | -93.49% | -0.930 | 0.987 | 0 | 1.000 |
| randomized_matched_sampling | 0 | aligned | -42.49% | -0.212 | 0.988 | 9707 | 0.052 |
| randomized_matched_sampling | 0 | full | -82.44% | -0.595 | 0.987 | 14841 | 0.061 |
| randomized_matched_sampling | 1 | aligned | -61.39% | -0.461 | 0.988 | 9709 | 0.051 |
| randomized_matched_sampling | 1 | full | -88.80% | -0.809 | 0.987 | 14847 | 0.059 |

Matched random modes are distinct: `deterministic_nearest_match` is deterministic (seed recorded only); `randomized_matched_sampling` draws from the eligible matched pool (same seed reproducible, different seed valid variation). Match error / candidate counts / effective independent draws are recorded in the diagnostics artifact.

## Quality gate & acceptance
- Quality gate: **WARNING**, failed=[], warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'benchmark_validity', 'capacity', 'missing_data']; formal_alpha_allowed=False, exploratory_allowed=True
- Metric acceptance status: **NOT_MET**
- All experiments/attempts retained; no post-hoc deletion of losing cells; no parameter tuning on viewed history.

## Independent review
Pending / see `quantlab research review --id research_006_reversal_momentum --json`; not fabricated. This document reports observed artifacts only.

## Known limitations
- 2016–2025 and 2019-07..2025-12 already viewed in earlier phases → EXPLORATORY only; no pristine holdout / true prospective record (=0).
- ST history legacy SZSE only (SH/BJ unknown kept in research mode); industry PIT CSRC snapshots early coverage limited; float shares for delisted SH/SZ are estimated overlay (never official).
- Historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; capacity diagnostics are model-conditional.
- Quantile/IC use execution-aware weekly forward returns (evaluation only); labels never enter features/signals.

## Reproduce
```bash
uv run quantlab research validate --config configs/research/v2/006_reversal_momentum.yaml --json
uv run quantlab research compile --config configs/research/v2/006_reversal_momentum.yaml --json
uv run quantlab research run --study-id research_006_reversal_momentum --json
uv run quantlab research reproduce --id research_006_reversal_momentum --mode cache_verification --json
uv run quantlab research reproduce --id research_006_reversal_momentum --mode full --json
```
