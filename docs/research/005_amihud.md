# Research 005 — Amihud Illiquidity (20/60/120d; neutralisation) vs low-amount

- **Research ID**: `research_005_amihud` (Research Spec V2, generic engine; no dedicated Python module)
- **Spec**: `configs/research/v2/005_amihud.yaml`
- **Stage**: EXPLORATORY (2016–2025 and 2019-07..2025-12 history already viewed; not true OOS)
- **Data version**: `dv_2718f96460ed` · **Spec hash**: `f1e7c942871b6896` · **Plan hash**: `32ba11f63aefa5db`
- **Run**: status `COMPLETED`, elapsed 258.001s, peak RSS 10709.23 MB, 32 experiments; cache reuse nodes_cached=204, nodes_computed=88
- **Report**: `artifacts/research/phase4_1/research_005_amihud/report/report.html`

## Question / hypothesis (pre-registered in spec before run)
- Question: Does Amihud illiquidity (20/60/120d) carry independent return predictability after amount, market-cap and industry controls, and how does it compare with the simple low-amount strategy?
- H1: H1: high Amihud illiquidity predicts higher subsequent returns (illiquidity premium); H2: residual relation after amount/cap/industry controls is near zero or weak; H3: simple low-amount differs from Amihud residual because both proxy size/liquidity.
- Null: Amihud illiquidity has no independent predictive power after controlling for amount, market cap and industry; simple low-amount captures the same illiquidity/size exposure.
- Economic rationale: Illiquid assets may require a liquidity premium, but Amihud may largely proxy for size and turnover; neutralising exposes whether residual predictability exists.

## Pre-registered acceptance / rejection criteria and observed evaluation

Overall metric acceptance status: **ACCEPTED**

| Criterion | op | threshold | observed | passed |
|---|---|---:|---:|---|
| analytics.amihud_20.ic.rank_ic.hac_t (full) | >= | 2.0 | 4.8154 | True |
| analytics.amihud_20_joint.ic.rank_ic.hac_t (full) | <= | -2.0 | -8.6452 | True |
| (textual) Secondary: compare 60/120d and neutralisations with low_amount baseline; quantiles | — | — | — | recorded |

Rejection criteria evaluation: analytics.amihud_20_joint.ic.rank_ic.hac_t > -2.0 -> triggered=False

## Experiments (all variants retained, including failures)

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -29.63% | -3.58% | -0.036 | -67.63% | 0.235 | 240107 | 22.19 | 12783 |
| baseline | aligned | -19.70% | -3.45% | -0.037 | -63.03% | 0.230 | 148026 | 20.05 | 8354 |
| amihud_20_amount_neutral | full | -39.62% | -5.10% | -0.278 | -56.91% | 0.148 | 275903 | 35.45 | 14048 |
| amihud_20_amount_neutral | aligned | +6.78% | +1.05% | 0.145 | -23.62% | 0.145 | 267609 | 36.46 | 10186 |
| amihud_20_cap_neutral | full | -93.70% | -24.93% | -0.909 | -95.52% | 0.274 | 129678 | 30.96 | 11872 |
| amihud_20_cap_neutral | aligned | -68.27% | -16.77% | -0.457 | -82.41% | 0.302 | 159139 | 35.07 | 10032 |
| amihud_20_industry_neutral | full | -32.89% | -4.05% | -0.109 | -54.67% | 0.198 | 115501 | 12.66 | 7400 |
| amihud_20_industry_neutral | aligned | +30.25% | +4.32% | 0.315 | -40.00% | 0.194 | 117434 | 12.53 | 5623 |
| amihud_20_joint | full | -54.30% | -7.80% | -0.368 | -69.03% | 0.178 | 270924 | 42.27 | 15553 |
| amihud_20_joint | aligned | +14.40% | +2.17% | 0.211 | -29.37% | 0.178 | 350437 | 45.00 | 11707 |
| amihud_60 | full | +16.46% | +1.59% | 0.186 | -57.47% | 0.236 | 159655 | 10.99 | 10349 |
| amihud_60 | aligned | +12.88% | +1.96% | 0.200 | -57.53% | 0.227 | 92342 | 9.84 | 6862 |
| amihud_60_amount_neutral | full | -21.92% | -2.53% | -0.086 | -50.95% | 0.156 | 243233 | 27.49 | 12472 |
| amihud_60_amount_neutral | aligned | +28.39% | +4.08% | 0.340 | -22.51% | 0.151 | 225373 | 27.62 | 9171 |
| amihud_60_cap_neutral | full | -64.62% | -10.22% | -0.218 | -83.13% | 0.294 | 126019 | 19.43 | 10308 |
| amihud_60_cap_neutral | aligned | -16.14% | -2.78% | 0.050 | -62.31% | 0.291 | 136355 | 20.58 | 8482 |
| amihud_60_industry_neutral | full | +5.58% | +0.56% | 0.130 | -41.50% | 0.204 | 95032 | 6.94 | 6735 |
| amihud_60_industry_neutral | aligned | +36.52% | +5.10% | 0.355 | -41.66% | 0.192 | 70550 | 6.39 | 4604 |
| amihud_60_joint | full | -28.70% | -3.45% | -0.041 | -68.27% | 0.226 | 225540 | 30.84 | 13320 |
| amihud_60_joint | aligned | +61.30% | +7.94% | 0.448 | -37.33% | 0.230 | 276751 | 32.05 | 10301 |
| amihud_120 | full | +49.02% | +4.22% | 0.292 | -54.42% | 0.249 | 129488 | 7.95 | 9586 |
| amihud_120 | aligned | +41.70% | +5.73% | 0.356 | -54.46% | 0.234 | 80236 | 7.40 | 6466 |
| amihud_120_amount_neutral | full | -16.23% | -1.82% | -0.027 | -46.97% | 0.166 | 256712 | 26.93 | 12768 |
| amihud_120_amount_neutral | aligned | +20.78% | +3.07% | 0.271 | -29.31% | 0.158 | 218086 | 27.27 | 9075 |
| amihud_120_cap_neutral | full | -46.27% | -6.24% | -0.069 | -75.90% | 0.295 | 123906 | 15.64 | 10007 |
| amihud_120_cap_neutral | aligned | +9.62% | +1.48% | 0.197 | -52.62% | 0.291 | 126694 | 16.40 | 8100 |
| amihud_120_industry_neutral | full | +37.48% | +3.36% | 0.263 | -38.38% | 0.207 | 91602 | 5.24 | 6812 |
| amihud_120_industry_neutral | aligned | +43.80% | +5.98% | 0.398 | -35.65% | 0.192 | 58716 | 4.73 | 4404 |
| amihud_120_joint | full | +17.67% | +1.70% | 0.194 | -56.86% | 0.249 | 237713 | 25.11 | 12885 |
| amihud_120_joint | aligned | +106.07% | +12.26% | 0.590 | -37.16% | 0.249 | 252672 | 25.28 | 9605 |
| low_amount_baseline | full | +318.73% | +16.01% | 0.798 | -46.10% | 0.215 | 451562 | 20.35 | 13357 |
| low_amount_baseline | aligned | +235.03% | +21.33% | 1.014 | -35.62% | 0.213 | 260144 | 19.11 | 8431 |

## Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4)

| Feature | Period | Mean RankIC | ICIR | HAC t | HAC p | Positive rate | Dates |
|---|---|---:|---:|---:|---:|---:|---:|
| amihud_120 | aligned | 0.0220 | 0.141 | 2.36 | 0.0182 | 0.590 | 332 |
| amihud_120 | full | 0.0206 | 0.136 | 2.77 | 0.0056 | 0.586 | 510 |
| amihud_120_amount_neutral | aligned | -0.0327 | -0.223 | -3.82 | 0.0001 | 0.437 | 332 |
| amihud_120_amount_neutral | full | -0.0335 | -0.224 | -5.03 | 0.0000 | 0.427 | 510 |
| amihud_120_cap_neutral | aligned | -0.0038 | -0.044 | -0.76 | 0.4476 | 0.485 | 332 |
| amihud_120_cap_neutral | full | 0.0020 | 0.024 | 0.50 | 0.6153 | 0.525 | 510 |
| amihud_120_industry_neutral | aligned | 0.0228 | 0.156 | 2.59 | 0.0097 | 0.602 | 332 |
| amihud_120_industry_neutral | full | 0.0210 | 0.149 | 3.00 | 0.0027 | 0.600 | 510 |
| amihud_120_joint | aligned | -0.0339 | -0.471 | -8.28 | 0.0000 | 0.319 | 332 |
| amihud_120_joint | full | -0.0320 | -0.437 | -9.40 | 0.0000 | 0.335 | 510 |
| amihud_20 | aligned | 0.0347 | 0.218 | 3.66 | 0.0003 | 0.630 | 332 |
| amihud_20 | full | 0.0355 | 0.240 | 4.82 | 0.0000 | 0.629 | 510 |
| amihud_20_amount_neutral | aligned | -0.0317 | -0.199 | -3.51 | 0.0004 | 0.425 | 332 |
| amihud_20_amount_neutral | full | -0.0299 | -0.187 | -4.24 | 0.0000 | 0.429 | 510 |
| amihud_20_cap_neutral | aligned | 0.0173 | 0.172 | 2.82 | 0.0049 | 0.581 | 332 |
| amihud_20_cap_neutral | full | 0.0230 | 0.244 | 5.02 | 0.0000 | 0.629 | 510 |
| amihud_20_industry_neutral | aligned | 0.0348 | 0.234 | 3.88 | 0.0001 | 0.636 | 332 |
| amihud_20_industry_neutral | full | 0.0351 | 0.254 | 5.04 | 0.0000 | 0.643 | 510 |
| amihud_20_joint | aligned | -0.0322 | -0.441 | -7.87 | 0.0000 | 0.325 | 332 |
| amihud_20_joint | full | -0.0288 | -0.393 | -8.65 | 0.0000 | 0.333 | 510 |
| amihud_60 | aligned | 0.0280 | 0.177 | 2.99 | 0.0028 | 0.614 | 332 |
| amihud_60 | full | 0.0273 | 0.182 | 3.70 | 0.0002 | 0.610 | 510 |
| amihud_60_amount_neutral | aligned | -0.0312 | -0.210 | -3.69 | 0.0002 | 0.434 | 332 |
| amihud_60_amount_neutral | full | -0.0315 | -0.210 | -4.80 | 0.0000 | 0.429 | 510 |
| amihud_60_cap_neutral | aligned | 0.0061 | 0.065 | 1.12 | 0.2627 | 0.527 | 332 |
| amihud_60_cap_neutral | full | 0.0111 | 0.126 | 2.64 | 0.0084 | 0.569 | 510 |
| amihud_60_industry_neutral | aligned | 0.0285 | 0.192 | 3.21 | 0.0013 | 0.605 | 332 |
| amihud_60_industry_neutral | full | 0.0273 | 0.195 | 3.91 | 0.0001 | 0.608 | 510 |
| amihud_60_joint | aligned | -0.0319 | -0.448 | -8.09 | 0.0000 | 0.325 | 332 |
| amihud_60_joint | full | -0.0303 | -0.423 | -9.34 | 0.0000 | 0.341 | 510 |
| low_amount | aligned | -0.0577 | -0.365 | -5.90 | 0.0000 | 0.346 | 332 |
| low_amount | full | -0.0588 | -0.405 | -7.90 | 0.0000 | 0.316 | 510 |

## Primary feature quantile analysis (theoretical frictionless equal-weight groups; ascending feature group 1 = lowest)

- **aligned** (`amihud_20`, n_dates=10): group cumulative returns = [0.2174, 0.4338, 0.5165, 0.9489, 1.1784, 1.7881, 2.2579, 3.1191, 3.5316, 3.273]; monotonicity Spearman mean = 0.185; group1-minus-last HAC t = -2.29
- **full** (`amihud_20`, n_dates=10): group cumulative returns = [-0.1997, -0.1695, -0.0757, 0.387, 0.5545, 1.2801, 1.8548, 3.0493, 4.1778, 4.6576]; monotonicity Spearman mean = 0.206; group1-minus-last HAC t = -3.14

## Benchmarks & matched random controls (Phase 4.1 matched-random distinction)

| Control | Seed | Period | Cumulative | Sharpe | Match rate | Effective independent draws | Mean Jaccard vs deterministic nearest |
|---|---|---|---:|---:|---:|---:|---:|
| deterministic_nearest_match | None | aligned | +215.32% | 0.838 | 0.972 | 0 | 1.000 |
| deterministic_nearest_match | None | full | +230.22% | 0.605 | 0.977 | 0 | 1.000 |
| randomized_matched_sampling | 0 | aligned | +81.35% | 0.493 | 0.973 | 9418 | 0.070 |
| randomized_matched_sampling | 0 | full | +19.86% | 0.204 | 0.977 | 14536 | 0.074 |
| randomized_matched_sampling | 1 | aligned | +154.33% | 0.707 | 0.973 | 9419 | 0.069 |
| randomized_matched_sampling | 1 | full | +81.37% | 0.368 | 0.977 | 14538 | 0.073 |

Matched random modes are distinct: `deterministic_nearest_match` is deterministic (seed recorded only); `randomized_matched_sampling` draws from the eligible matched pool (same seed reproducible, different seed valid variation). Match error / candidate counts / effective independent draws are recorded in the diagnostics artifact.

## Quality gate & acceptance
- Quality gate: **WARNING**, failed=[], warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'benchmark_validity', 'capacity', 'missing_data']; formal_alpha_allowed=False, exploratory_allowed=True
- Metric acceptance status: **ACCEPTED**
- All experiments/attempts retained; no post-hoc deletion of losing cells; no parameter tuning on viewed history.

## Independent review
Pending / see `quantlab research review --id research_005_amihud --json`; not fabricated. This document reports observed artifacts only.

## Known limitations
- 2016–2025 and 2019-07..2025-12 already viewed in earlier phases → EXPLORATORY only; no pristine holdout / true prospective record (=0).
- ST history legacy SZSE only (SH/BJ unknown kept in research mode); industry PIT CSRC snapshots early coverage limited; float shares for delisted SH/SZ are estimated overlay (never official).
- Historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; capacity diagnostics are model-conditional.
- Quantile/IC use execution-aware weekly forward returns (evaluation only); labels never enter features/signals.

## Reproduce
```bash
uv run quantlab research validate --config configs/research/v2/005_amihud.yaml --json
uv run quantlab research compile --config configs/research/v2/005_amihud.yaml --json
uv run quantlab research run --study-id research_005_amihud --json
uv run quantlab research reproduce --id research_005_amihud --mode cache_verification --json
uv run quantlab research reproduce --id research_005_amihud --mode full --json
```
