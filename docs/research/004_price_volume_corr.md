# Research 004 — Price-Volume Correlation (5/10/20/60d)

- **Research ID**: `research_004_price_volume_corr` (Research Spec V2, generic engine; no dedicated Python module)
- **Spec**: `configs/research/v2/004_price_volume_corr.yaml`
- **Stage**: EXPLORATORY (2016–2025 and 2019-07..2025-12 history already viewed; not true OOS)
- **Data version**: `dv_2718f96460ed` · **Spec hash**: `d7404e25306e8008` · **Plan hash**: `187ce6f8fb653d73`
- **Run**: status `COMPLETED`, elapsed 175.124s, peak RSS 10162.92 MB, 18 experiments; cache reuse nodes_cached=54, nodes_computed=40
- **Report**: `artifacts/research/phase4_1/research_004_price_volume_corr/report/report.html`

## Question / hypothesis (pre-registered in spec before run)
- Question: Is the trailing return-volume correlation predictive cross-sectionally across 5/10/20/60-day windows, different universes and cost assumptions, and what do quantile returns show?
- H1: H1: high return-volume correlation predicts higher subsequent returns (positive Rank IC); H2: signal is robust across windows and universe/cost variants; H3: quantile spread is monotone.
- Null: Return-volume correlation has no cross-sectional predictive power after costs (Rank IC = 0).
- Economic rationale: Price-volume confirmation reflects informed trading / attention and may predict continuation; relationship may vary with liquidity and universe.

## Pre-registered acceptance / rejection criteria and observed evaluation

Overall metric acceptance status: **REJECTED**

| Criterion | op | threshold | observed | passed |
|---|---|---:|---:|---|
| analytics.corr_20.ic.rank_ic.hac_t (full) | >= | 2.0 | -9.4192 | False |
| analytics.corr_20.ic.rank_ic.hac_t (aligned) | >= | 2.0 | -6.6603 | False |
| (textual) Secondary: window/universe/cost variants and quantile group returns | — | — | — | recorded |

Rejection criteria evaluation: analytics.corr_20.ic.rank_ic.hac_t < 2.0 -> triggered=True

## Experiments (all variants retained, including failures)

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -95.81% | -28.03% | -1.698 | -95.87% | 0.184 | 250432 | 64.75 | 18876 |
| baseline | aligned | -75.38% | -20.08% | -0.935 | -79.51% | 0.215 | 375249 | 75.92 | 15640 |
| corr_5 | full | -71.07% | -12.07% | -0.463 | -81.77% | 0.223 | 492434 | 91.98 | 28850 |
| corr_5 | aligned | -8.17% | -1.35% | 0.049 | -51.97% | 0.220 | 562540 | 98.63 | 19358 |
| corr_10 | full | -61.96% | -9.54% | -0.346 | -78.45% | 0.219 | 461160 | 82.81 | 26235 |
| corr_10 | aligned | -1.56% | -0.25% | 0.095 | -46.74% | 0.213 | 553120 | 88.21 | 17743 |
| corr_60 | full | -0.60% | -0.06% | 0.111 | -51.68% | 0.226 | 373029 | 39.42 | 15782 |
| corr_60 | aligned | +70.78% | +8.93% | 0.501 | -39.15% | 0.219 | 406108 | 41.62 | 11263 |
| corr_20_liquid20m | full | -95.42% | -27.37% | -1.617 | -95.47% | 0.187 | 252886 | 64.48 | 19083 |
| corr_20_liquid20m | aligned | -73.35% | -19.06% | -0.861 | -79.51% | 0.218 | 398775 | 75.37 | 15609 |
| corr_20_SH | full | -85.93% | -18.40% | -1.009 | -87.27% | 0.184 | 306543 | 60.77 | 19838 |
| corr_20_SH | aligned | -33.67% | -6.35% | -0.229 | -64.78% | 0.200 | 468833 | 70.47 | 15039 |
| corr_20_SZ | full | -95.67% | -27.78% | -1.579 | -95.72% | 0.194 | 254443 | 60.57 | 18651 |
| corr_20_SZ | aligned | -80.46% | -22.97% | -1.050 | -83.89% | 0.224 | 346502 | 72.23 | 15264 |
| corr_20_cost0 | full | -88.32% | -19.96% | -0.996 | -90.21% | 0.203 | 0 | 67.14 | 21744 |
| corr_20_cost0 | aligned | -48.76% | -10.14% | -0.360 | -69.37% | 0.226 | 0 | 77.49 | 16102 |
| corr_20_cost2 | full | -98.52% | -35.42% | -2.542 | -98.54% | 0.166 | 389036 | 63.96 | 14983 |
| corr_20_cost2 | aligned | -87.83% | -28.59% | -1.557 | -87.83% | 0.203 | 615942 | 74.44 | 14907 |

## Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4)

| Feature | Period | Mean RankIC | ICIR | HAC t | HAC p | Positive rate | Dates |
|---|---|---:|---:|---:|---:|---:|---:|
| corr_10 | aligned | -0.0226 | -0.274 | -5.53 | 0.0000 | 0.386 | 332 |
| corr_10 | full | -0.0237 | -0.282 | -7.11 | 0.0000 | 0.378 | 510 |
| corr_20 | aligned | -0.0253 | -0.322 | -6.66 | 0.0000 | 0.364 | 332 |
| corr_20 | full | -0.0307 | -0.383 | -9.42 | 0.0000 | 0.341 | 510 |
| corr_5 | aligned | -0.0195 | -0.265 | -5.06 | 0.0000 | 0.389 | 332 |
| corr_5 | full | -0.0209 | -0.275 | -6.59 | 0.0000 | 0.376 | 510 |
| corr_60 | aligned | -0.0315 | -0.363 | -6.76 | 0.0000 | 0.361 | 332 |
| corr_60 | full | -0.0323 | -0.383 | -8.16 | 0.0000 | 0.357 | 510 |

## Primary feature quantile analysis (theoretical frictionless equal-weight groups; ascending feature group 1 = lowest)

- **aligned** (`corr_20`, n_dates=10): group cumulative returns = [1.7899, 1.8558, 1.8131, 1.8314, 1.7245, 1.6274, 1.5854, 1.0919, 1.0261, 0.8042]; monotonicity Spearman mean = -0.049; group1-minus-last HAC t = 1.84
- **full** (`corr_20`, n_dates=10): group cumulative returns = [1.811, 1.8647, 1.7735, 1.5075, 1.4458, 1.1363, 1.056, 0.4133, 0.2962, 0.0409]; monotonicity Spearman mean = -0.102; group1-minus-last HAC t = 3.49

## Benchmarks & matched random controls (Phase 4.1 matched-random distinction)

| Control | Seed | Period | Cumulative | Sharpe | Match rate | Effective independent draws | Mean Jaccard vs deterministic nearest |
|---|---|---|---:|---:|---:|---:|---:|
| deterministic_nearest_match | None | aligned | +18.13% | 0.232 | 0.996 | 0 | 1.000 |
| deterministic_nearest_match | None | full | -52.53% | -0.244 | 0.993 | 0 | 1.000 |
| randomized_matched_sampling | 0 | aligned | -8.57% | 0.048 | 0.996 | 9870 | 0.040 |
| randomized_matched_sampling | 0 | full | -60.96% | -0.316 | 0.994 | 15052 | 0.051 |
| randomized_matched_sampling | 1 | aligned | +6.78% | 0.159 | 0.996 | 9869 | 0.040 |
| randomized_matched_sampling | 1 | full | -52.75% | -0.229 | 0.994 | 15049 | 0.051 |

Matched random modes are distinct: `deterministic_nearest_match` is deterministic (seed recorded only); `randomized_matched_sampling` draws from the eligible matched pool (same seed reproducible, different seed valid variation). Match error / candidate counts / effective independent draws are recorded in the diagnostics artifact.

## Quality gate & acceptance
- Quality gate: **WARNING**, failed=[], warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'benchmark_validity', 'capacity', 'missing_data']; formal_alpha_allowed=False, exploratory_allowed=True
- Metric acceptance status: **REJECTED**
- All experiments/attempts retained; no post-hoc deletion of losing cells; no parameter tuning on viewed history.

## Independent review
Pending / see `quantlab research review --id research_004_price_volume_corr --json`; not fabricated. This document reports observed artifacts only.

## Known limitations
- 2016–2025 and 2019-07..2025-12 already viewed in earlier phases → EXPLORATORY only; no pristine holdout / true prospective record (=0).
- ST history legacy SZSE only (SH/BJ unknown kept in research mode); industry PIT CSRC snapshots early coverage limited; float shares for delisted SH/SZ are estimated overlay (never official).
- Historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; capacity diagnostics are model-conditional.
- Quantile/IC use execution-aware weekly forward returns (evaluation only); labels never enter features/signals.

## Reproduce
```bash
uv run quantlab research validate --config configs/research/v2/004_price_volume_corr.yaml --json
uv run quantlab research compile --config configs/research/v2/004_price_volume_corr.yaml --json
uv run quantlab research run --study-id research_004_price_volume_corr --json
uv run quantlab research reproduce --id research_004_price_volume_corr --mode cache_verification --json
uv run quantlab research reproduce --id research_004_price_volume_corr --mode full --json
```
