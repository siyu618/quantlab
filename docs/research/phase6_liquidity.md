# Phase 6 Study D — Low-Amount Independence & Prior +318.73% Verification

- **Research id**: `phase6_d_liquidity` · **Config**: `configs/research/phase6/D_liquidity.yaml` · **Hypothesis**: `phase6_h_d_low_amount`
- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)
- **Data version**: `dv_c2545e79e4dc` · **Plan hash**: `f6d791aba827a3c7` · **Spec hash**: `f8709ee5fbb387b4`
- **Configs executed**: 22 · **Elapsed**: 227.9 s · **Status**: COMPLETED

## Question / Hypothesis / Null

**Question**: Is the low-amount factor independent of total/float cap, Amihud, turnover, MAX, volatility, price and delisting risk, and what explains the prior +318.73% historical result?

**H1**: H1: low-amount top30 beats benchmarks before controls; H2: after total/float cap, Amihud, turnover, MAX, vol, price, industry and nonlinear cap controls, residual low-amount RankIC/return weakens substantially; H3: capacity/fill/impact stress reduces net performance.

**H0**: H0: low-amount retains significant incremental RankIC and net return after size/liquidity/style controls and realistic fill/impact/cost stress.

**Economic rationale**: Low-amount is a size/liquidity cluster proxy (Phase 5 factor-return correlation 0.67-0.94 with small cap/Amihud); prior +318.73% may reflect small-cap/liquidity exposure, delisting/remediation effects and optimistic fill assumptions.

## Pre-registration & quality gate

- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).
- Acceptance status: **REJECTED**; post-critic: **WARN**; negative controls pass/unavailable/fail: {'n_fail': 0, 'n_pass': 9, 'n_unavailable': 1}.
- QG overall: **WARNING**; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'liquidity', 'capacity', 'missing_data', 'holdout_used_check', 'tradability']; formal_alpha_allowed=False; exploratory_allowed=True.
- Alpha Library record: `alpha_phase6_d_liquidity`.

## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)

| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | 318.73% | 0.798 | -46.10% | 451561.6 | 20.35 | 13357 | 0.929 | 1016 | -150320.7 |
| baseline | aligned | 235.03% | 1.014 | -35.62% | 260143.6 | 19.11 | 8431 | 0.971 | 254 | -127894.6 |
| low_amt_cap_neutral | full | 130.81% | 0.576 | -35.07% | 299138.7 | 17.66 | 12528 | 0.982 | 236 | 0.0 |
| low_amt_cap_neutral | aligned | 135.30% | 0.887 | -20.65% | 212616.2 | 17.45 | 8481 | 0.995 | 39 | 0.0 |
| low_amt_multivar | full | -70.39% | -0.661 | -76.30% | 237429.7 | 38.70 | 14611 | 0.960 | 614 | 0.0 |
| low_amt_multivar | aligned | -25.30% | -0.187 | -44.48% | 267503.9 | 41.89 | 10882 | 0.994 | 63 | 0.0 |
| low_amt_nonlinear_cap | full | 93.43% | 0.467 | -35.63% | 269636.1 | 17.28 | 11961 | 0.970 | 376 | 0.0 |
| low_amt_nonlinear_cap | aligned | 103.32% | 0.731 | -23.35% | 191867.6 | 17.05 | 8105 | 0.999 | 9 | 0.0 |
| low_amt_industry | full | 201.36% | 0.598 | -45.12% | 358722.6 | 18.18 | 13197 | 0.924 | 1090 | -86324.1 |
| low_amt_industry | aligned | 131.11% | 0.677 | -44.99% | 193128.8 | 17.03 | 8234 | 0.957 | 366 | -69130.1 |
| low_amt_full_controls | full | -63.43% | -0.488 | -71.43% | 240260.5 | 38.10 | 14623 | 0.952 | 736 | 0.0 |
| low_amt_full_controls | aligned | -10.63% | -0.012 | -36.36% | 288330.2 | 41.05 | 10996 | 0.994 | 68 | 0.0 |
| low_amt_double_sort | full | -1.70% | -0.098 | -5.86% | 112879.3 | 0.79 | 21091 | 0.834 | 4183 | -4410.7 |
| low_amt_double_sort | aligned | -0.44% | -0.053 | -3.00% | 69022.7 | 0.61 | 13074 | 0.903 | 1407 | -4867.6 |
| low_amt_adv20_fill | full | 333.11% | 0.814 | -46.04% | 462145.9 | 20.33 | 13429 | 0.931 | 999 | -126972.8 |
| low_amt_adv20_fill | aligned | 241.38% | 1.028 | -35.62% | 263991.6 | 19.11 | 8458 | 0.973 | 239 | -110197.9 |
| low_amt_prev_volume_fill | full | 330.80% | 0.812 | -46.10% | 456416.0 | 20.32 | 13356 | 0.929 | 1015 | -101237.5 |
| low_amt_prev_volume_fill | aligned | 242.34% | 1.030 | -35.60% | 263455.0 | 19.11 | 8429 | 0.973 | 238 | -100782.2 |
| low_amt_impact_sqrt | full | 228.80% | 0.683 | -47.67% | 767000.6 | 20.49 | 13117 | 0.930 | 989 | -124321.2 |
| low_amt_impact_sqrt | aligned | 187.97% | 0.901 | -35.77% | 476518.0 | 19.13 | 8307 | 0.970 | 258 | -115934.2 |
| low_amt_cost_2x | full | 215.85% | 0.663 | -48.76% | 771567.5 | 20.50 | 12962 | 0.931 | 968 | -115014.3 |
| low_amt_cost_2x | aligned | 185.14% | 0.893 | -35.80% | 475004.4 | 19.12 | 8259 | 0.971 | 251 | -111365.8 |

### Weekly Rank IC / HAC t

| Feature | mean RankIC | HAC t | ICIR |
|---|---:|---:|---:|
| amt_cap_double_sort | -0.0591 | -6.52 | -0.335 |
| low_amt | -0.0588 | -7.90 | -0.405 |
| low_amt_cap_neutral | -0.0546 | -8.05 | -0.383 |
| low_amt_full_controls | -0.0025 | -1.17 | -0.062 |
| low_amt_industry | -0.0570 | -8.15 | -0.422 |
| low_amt_multivar | -0.0016 | -0.74 | -0.038 |
| low_amt_nonlinear_cap | -0.0529 | -8.01 | -0.382 |

## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)

| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | -0.857 | 0.091 | 0.009 | 0.472 | -77238.3 | 0.142 | 0.315 | 0.144 | 160.03% | 657 | 0.177 |
| low_amt_cap_neutral | -0.909 | 0.048 | 0.017 | 0.436 | -26917.0 | 0.110 | 0.374 | 0.195 | 52.58% | 1148 | 0.241 |
| low_amt_multivar | -0.560 | 0.000 | 0.036 | 0.614 | -17109.7 | 0.037 | 0.564 | 0.087 | -79.55% | None | 0.617 |
| low_amt_nonlinear_cap | -0.728 | 0.054 | 0.016 | 0.519 | -36428.2 | 0.106 | 0.425 | 0.166 | 24.24% | 1323 | 0.246 |
| low_amt_industry | -0.627 | 0.106 | 0.023 | 0.511 | -80997.4 | 0.144 | 0.281 | 0.132 | 69.66% | 274 | 0.283 |
| low_amt_full_controls | -0.504 | 0.000 | 0.034 | 0.605 | -15279.2 | 0.040 | 0.567 | 0.087 | -75.53% | None | 0.577 |
| low_amt_double_sort | -1.081 | 0.157 | 0.055 | 0.935 | -878.8 | 0.047 | 0.924 | 0.080 | -5.99% | None | 0.362 |
| low_amt_adv20_fill | -0.860 | 0.091 | 0.009 | 0.481 | -79658.0 | 0.144 | 0.316 | 0.144 | 169.00% | 657 | 0.167 |
| low_amt_prev_volume_fill | -0.851 | 0.091 | 0.009 | 0.473 | -78353.5 | 0.143 | 0.319 | 0.144 | 167.19% | 657 | 0.168 |
| low_amt_impact_sqrt | -0.886 | 0.091 | 0.009 | 0.485 | -68227.9 | 0.130 | 0.291 | 0.141 | 105.55% | 938 | 0.177 |
| low_amt_cost_2x | -0.873 | 0.091 | 0.009 | 0.496 | -64722.7 | 0.126 | 0.298 | 0.142 | 97.27% | 959 | 0.177 |

## Pre-registration sign/path caveat

The registered v1 acceptance criterion `analytics.low_amt_full_controls.ic.rank_ic.hac_t >= 2.0` has the wrong sign for ascending low-amount (observed **-0.0025, HAC t -1.17**, magnitude < 2 anyway). The cap-neutral Sharpe criterion passed (+0.576). Acceptance is REJECTED: full-control residual is insignificant in magnitude as well as sign; do not modify registered hypothesis post hoc.

## Interpretation boundary

- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.
- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.
- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.
