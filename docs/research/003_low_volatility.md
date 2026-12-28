# Research 003 — Low Volatility (20/60/120d; neutralisation)

- **Research ID**: `research_003_low_volatility` (Research Spec V2, generic engine; no dedicated Python module)
- **Spec**: `configs/research/v2/003_low_volatility.yaml`
- **Stage**: EXPLORATORY (2016–2025 and 2019-07..2025-12 history already viewed; not true OOS)
- **Data version**: `dv_2718f96460ed` · **Spec hash**: `47caa3ab694999a0` · **Plan hash**: `f085b995b11dfcfa`
- **Run**: status `COMPLETED`, elapsed 224.037s, peak RSS 9876.41 MB, 24 experiments; cache reuse nodes_cached=154, nodes_computed=70
- **Report**: `artifacts/research/phase4_1/research_003_low_volatility/report/report.html`

## Question / hypothesis (pre-registered in spec before run)
- Question: Do low-volatility stocks earn independent excess returns after size and industry controls, and is any residual low-volatility Alpha robust across 20/60/120d windows, costs and controls?
- H1: H1: trailing volatility is negatively related to subsequent returns (low-volatility anomaly); H2: any relation survives market-cap and PIT industry neutralisation (independent component); H3: effect differs across 20/60/120d windows.
- Null: Low-volatility portfolio earns no significant residual return after size/industry controls; residual Rank IC is zero.
- Economic rationale: Leverage constraints and lottery preference can make low-volatility stocks earn higher risk-adjusted returns; part of the effect may proxy for size/industry.

## Pre-registered acceptance / rejection criteria and observed evaluation

Overall metric acceptance status: **ACCEPTED**

| Criterion | op | threshold | observed | passed |
|---|---|---:|---:|---|
| analytics.vol_20_cap_industry.ic.rank_ic.hac_t (full) | <= | -2.0 | -9.5557 | True |
| analytics.vol_20_cap_industry.ic.rank_ic.hac_t (aligned) | <= | -2.0 | -7.3143 | True |
| (textual) Secondary: compare 60/120d and raw/cap/industry/cap+industry variants; quantile monotonicity; see report | — | — | — | recorded |

Rejection criteria evaluation: analytics.vol_20_cap_industry.ic.rank_ic.hac_t > -2.0 -> triggered=False

## Experiments (all variants retained, including failures)

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -35.89% | -4.51% | -0.307 | -53.41% | 0.125 | 297758 | 35.55 | 14135 |
| baseline | aligned | +6.80% | +1.06% | 0.147 | -20.72% | 0.123 | 280391 | 38.11 | 10293 |
| vol_20_cap_neutral | full | -18.24% | -2.07% | -0.030 | -57.71% | 0.176 | 394427 | 43.82 | 16147 |
| vol_20_cap_neutral | aligned | +21.59% | +3.17% | 0.270 | -30.68% | 0.169 | 322043 | 42.83 | 10895 |
| vol_20_industry_neutral | full | -40.51% | -5.24% | -0.267 | -60.74% | 0.156 | 316530 | 40.07 | 15394 |
| vol_20_industry_neutral | aligned | +12.93% | +1.96% | 0.203 | -29.97% | 0.154 | 328869 | 43.04 | 11234 |
| vol_20_cap_industry | full | -37.24% | -4.72% | -0.181 | -63.01% | 0.178 | 349222 | 42.35 | 15949 |
| vol_20_cap_industry | aligned | +8.46% | +1.31% | 0.162 | -39.87% | 0.174 | 323285 | 42.25 | 10998 |
| vol_60 | full | +34.20% | +3.10% | 0.307 | -33.08% | 0.125 | 205812 | 15.15 | 10397 |
| vol_60 | aligned | +47.94% | +6.46% | 0.567 | -15.86% | 0.124 | 148360 | 15.65 | 7316 |
| vol_60_cap_neutral | full | +58.83% | +4.92% | 0.359 | -39.34% | 0.178 | 287922 | 20.89 | 12060 |
| vol_60_cap_neutral | aligned | +62.16% | +8.04% | 0.538 | -28.21% | 0.171 | 189763 | 20.87 | 8060 |
| vol_60_industry_neutral | full | +31.49% | +2.88% | 0.261 | -42.23% | 0.154 | 247431 | 19.09 | 11599 |
| vol_60_industry_neutral | aligned | +75.73% | +9.43% | 0.660 | -22.58% | 0.155 | 216559 | 19.95 | 8507 |
| vol_60_cap_industry | full | +47.31% | +4.10% | 0.316 | -45.55% | 0.177 | 266851 | 20.46 | 12029 |
| vol_60_cap_industry | aligned | +85.10% | +10.35% | 0.658 | -24.19% | 0.172 | 216459 | 20.73 | 8515 |
| vol_120 | full | +50.40% | +4.32% | 0.405 | -24.05% | 0.123 | 142847 | 8.43 | 9591 |
| vol_120 | aligned | +46.41% | +6.29% | 0.562 | -13.30% | 0.122 | 96247 | 8.79 | 6595 |
| vol_120_cap_neutral | full | +86.30% | +6.66% | 0.444 | -41.23% | 0.184 | 224319 | 14.14 | 11075 |
| vol_120_cap_neutral | aligned | +86.21% | +10.45% | 0.653 | -31.12% | 0.176 | 156829 | 14.75 | 7570 |
| vol_120_industry_neutral | full | +33.02% | +3.00% | 0.266 | -36.44% | 0.159 | 176866 | 12.12 | 10300 |
| vol_120_industry_neutral | aligned | +57.22% | +7.50% | 0.530 | -23.74% | 0.161 | 133598 | 12.06 | 7421 |
| vol_120_cap_industry | full | +73.55% | +5.88% | 0.402 | -40.74% | 0.185 | 217185 | 13.44 | 11204 |
| vol_120_cap_industry | aligned | +75.84% | +9.44% | 0.592 | -31.74% | 0.180 | 150453 | 13.59 | 7680 |

## Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4)

| Feature | Period | Mean RankIC | ICIR | HAC t | HAC p | Positive rate | Dates |
|---|---|---:|---:|---:|---:|---:|---:|
| vol_120 | aligned | -0.0463 | -0.227 | -3.90 | 0.0001 | 0.440 | 332 |
| vol_120 | full | -0.0475 | -0.232 | -5.22 | 0.0000 | 0.418 | 510 |
| vol_120_cap_industry | aligned | -0.0461 | -0.281 | -4.85 | 0.0000 | 0.410 | 332 |
| vol_120_cap_industry | full | -0.0485 | -0.299 | -6.71 | 0.0000 | 0.386 | 510 |
| vol_120_cap_neutral | aligned | -0.0491 | -0.254 | -4.29 | 0.0000 | 0.434 | 332 |
| vol_120_cap_neutral | full | -0.0513 | -0.272 | -6.01 | 0.0000 | 0.402 | 510 |
| vol_120_industry_neutral | aligned | -0.0441 | -0.252 | -4.42 | 0.0000 | 0.422 | 332 |
| vol_120_industry_neutral | full | -0.0452 | -0.255 | -5.86 | 0.0000 | 0.408 | 510 |
| vol_20 | aligned | -0.0613 | -0.350 | -5.89 | 0.0000 | 0.389 | 332 |
| vol_20 | full | -0.0595 | -0.342 | -7.60 | 0.0000 | 0.371 | 510 |
| vol_20_cap_industry | aligned | -0.0591 | -0.427 | -7.31 | 0.0000 | 0.358 | 332 |
| vol_20_cap_industry | full | -0.0594 | -0.428 | -9.56 | 0.0000 | 0.333 | 510 |
| vol_20_cap_neutral | aligned | -0.0628 | -0.384 | -6.44 | 0.0000 | 0.377 | 332 |
| vol_20_cap_neutral | full | -0.0628 | -0.391 | -8.59 | 0.0000 | 0.351 | 510 |
| vol_20_industry_neutral | aligned | -0.0586 | -0.391 | -6.69 | 0.0000 | 0.358 | 332 |
| vol_20_industry_neutral | full | -0.0568 | -0.376 | -8.46 | 0.0000 | 0.347 | 510 |
| vol_60 | aligned | -0.0540 | -0.277 | -4.73 | 0.0000 | 0.404 | 332 |
| vol_60 | full | -0.0538 | -0.276 | -6.21 | 0.0000 | 0.382 | 510 |
| vol_60_cap_industry | aligned | -0.0527 | -0.340 | -5.84 | 0.0000 | 0.383 | 332 |
| vol_60_cap_industry | full | -0.0542 | -0.348 | -7.83 | 0.0000 | 0.355 | 510 |
| vol_60_cap_neutral | aligned | -0.0563 | -0.308 | -5.19 | 0.0000 | 0.383 | 332 |
| vol_60_cap_neutral | full | -0.0575 | -0.319 | -7.05 | 0.0000 | 0.365 | 510 |
| vol_60_industry_neutral | aligned | -0.0512 | -0.307 | -5.33 | 0.0000 | 0.395 | 332 |
| vol_60_industry_neutral | full | -0.0512 | -0.302 | -6.91 | 0.0000 | 0.373 | 510 |

## Primary feature quantile analysis (theoretical frictionless equal-weight groups; ascending feature group 1 = lowest)

- **aligned** (`vol_20`, n_dates=10): group cumulative returns = [1.1459, 1.8112, 2.4362, 2.4177, 2.0955, 1.9864, 1.7327, 1.414, 1.0073, -0.0928]; monotonicity Spearman mean = 0.004; group1-minus-last HAC t = 1.00
- **full** (`vol_20`, n_dates=10): group cumulative returns = [0.9821, 1.5759, 2.3023, 2.1062, 1.9659, 1.8086, 1.5075, 0.816, 0.267, -0.6185]; monotonicity Spearman mean = -0.035; group1-minus-last HAC t = 1.82

## Benchmarks & matched random controls (Phase 4.1 matched-random distinction)

| Control | Seed | Period | Cumulative | Sharpe | Match rate | Effective independent draws | Mean Jaccard vs deterministic nearest |
|---|---|---|---:|---:|---:|---:|---:|
| deterministic_nearest_match | None | aligned | +55.44% | 0.520 | 0.983 | 0 | 1.000 |
| deterministic_nearest_match | None | full | +8.90% | 0.139 | 0.980 | 0 | 1.000 |
| randomized_matched_sampling | 0 | aligned | +6.48% | 0.144 | 0.984 | 9615 | 0.153 |
| randomized_matched_sampling | 0 | full | -37.66% | -0.172 | 0.981 | 14610 | 0.148 |
| randomized_matched_sampling | 1 | aligned | +25.56% | 0.301 | 0.983 | 9605 | 0.154 |
| randomized_matched_sampling | 1 | full | -26.63% | -0.079 | 0.981 | 14602 | 0.151 |

Matched random modes are distinct: `deterministic_nearest_match` is deterministic (seed recorded only); `randomized_matched_sampling` draws from the eligible matched pool (same seed reproducible, different seed valid variation). Match error / candidate counts / effective independent draws are recorded in the diagnostics artifact.

## Quality gate & acceptance
- Quality gate: **WARNING**, failed=[], warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'benchmark_validity', 'capacity', 'missing_data']; formal_alpha_allowed=False, exploratory_allowed=True
- Metric acceptance status: **ACCEPTED**
- All experiments/attempts retained; no post-hoc deletion of losing cells; no parameter tuning on viewed history.

## Independent review
Pending / see `quantlab research review --id research_003_low_volatility --json`; not fabricated. This document reports observed artifacts only.

## Known limitations
- 2016–2025 and 2019-07..2025-12 already viewed in earlier phases → EXPLORATORY only; no pristine holdout / true prospective record (=0).
- ST history legacy SZSE only (SH/BJ unknown kept in research mode); industry PIT CSRC snapshots early coverage limited; float shares for delisted SH/SZ are estimated overlay (never official).
- Historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; capacity diagnostics are model-conditional.
- Quantile/IC use execution-aware weekly forward returns (evaluation only); labels never enter features/signals.

## Reproduce
```bash
uv run quantlab research validate --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research compile --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research run --study-id research_003_low_volatility --json
uv run quantlab research reproduce --id research_003_low_volatility --mode cache_verification --json
uv run quantlab research reproduce --id research_003_low_volatility --mode full --json
```
