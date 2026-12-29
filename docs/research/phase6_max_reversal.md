# Phase 6 Study B — MAX vs Reversal Interaction

- **Research id**: `phase6_b_max_reversal` · **Config**: `configs/research/phase6/B_max_reversal.yaml` · **Hypothesis**: `phase6_h_b_max_reversal`
- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)
- **Data version**: `dv_c2545e79e4dc` · **Plan hash**: `09be47707919b402` · **Spec hash**: `c370c55d8818a37a`
- **Configs executed**: 20 · **Elapsed**: 146.3 s · **Status**: COMPLETED

## Question / Hypothesis / Null

**Question**: Can the MAX lottery-demand factor explain part of the extreme reversal strategy failure and does it add independent incremental information?

**H1**: H1: low-MAX stocks outperform high-MAX stocks; H2: reversal residualized on MAX retains incremental IC; H3: excluding high-MAX names and combining reversal with low MAX improves risk-adjusted return beyond raw reversal.

**H0**: H0: MAX and reversal are redundant; controlling for MAX does not change reversal IC/performance and the combined signal adds no incremental IC.

**Economic rationale**: Bali-Cakici-Whitelaw lottery-demand: investors overpay for lottery-like high-MAX stocks; extreme past losers may overlap with high-MAX lottery/distress names; residual reversal may be more stable once MAX is controlled.

## Pre-registration & quality gate

- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).
- Acceptance status: **INCONCLUSIVE**; post-critic: **FAIL**; negative controls pass/unavailable/fail: {'n_fail': 0, 'n_pass': 8, 'n_unavailable': 1}.
- QG overall: **WARNING**; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'liquidity', 'capacity', 'missing_data', 'holdout_used_check', 'tradability']; formal_alpha_allowed=False; exploratory_allowed=True.
- Alpha Library record: `alpha_phase6_b_max_reversal`.

## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)

| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| raw_low_max | full | -48.81% | -0.383 | -65.62% | 379136.9 | 50.73 | 17978 | 0.961 | 720 | -15804.7 |
| raw_low_max | aligned | -6.73% | -0.002 | -41.46% | 371547.1 | 53.76 | 12676 | 0.995 | 58 | -28797.3 |
| rev_control_max | full | -68.59% | -0.241 | -80.33% | 483867.4 | 69.89 | 23418 | 0.961 | 962 | -17547.2 |
| rev_control_max | aligned | -47.81% | -0.188 | -68.39% | 376298.8 | 74.16 | 15911 | 0.985 | 241 | -49078.3 |
| max_control_rev | full | 94.84% | 0.487 | -37.87% | 782677.4 | 64.96 | 21623 | 0.968 | 724 | 0.0 |
| max_control_rev | aligned | 171.75% | 1.026 | -18.47% | 785858.3 | 68.08 | 14941 | 0.993 | 98 | 0.0 |
| bivariate_lowmax_highrev | full | -20.23% | -0.971 | -21.20% | 304692.5 | 2.51 | 56746 | 0.931 | 4218 | -2347.0 |
| bivariate_lowmax_highrev | aligned | -12.66% | -1.176 | -13.82% | 209870.9 | 2.17 | 39614 | 0.972 | 1140 | -2481.2 |
| reversal_exclude_high_max | full | -57.48% | -0.164 | -78.14% | 515843.8 | 63.82 | 21710 | 0.933 | 1560 | -99510.5 |
| reversal_exclude_high_max | aligned | -54.57% | -0.319 | -74.68% | 265500.0 | 63.55 | 13982 | 0.954 | 675 | -104864.3 |
| reversal_plus_low_max | full | -60.98% | -0.254 | -77.99% | 553308.7 | 68.44 | 22892 | 0.941 | 1430 | -136493.9 |
| reversal_plus_low_max | aligned | -53.44% | -0.363 | -70.46% | 319625.5 | 70.70 | 15150 | 0.971 | 446 | -133428.7 |
| rev_cap_ind | full | -71.08% | -0.358 | -83.78% | 489879.7 | 65.08 | 22031 | 0.956 | 1016 | -23678.7 |
| rev_cap_ind | aligned | -51.54% | -0.322 | -76.47% | 370458.6 | 67.63 | 14867 | 0.987 | 197 | -44035.4 |
| max_cap_ind | full | -2.85% | 0.085 | -62.18% | 496639.6 | 52.66 | 18906 | 0.952 | 951 | -18523.3 |
| max_cap_ind | aligned | 48.41% | 0.419 | -43.22% | 438647.1 | 53.97 | 12877 | 0.994 | 80 | -28210.0 |
| rev_control_all | full | -70.80% | -0.374 | -80.79% | 539888.6 | 91.63 | 28599 | 0.972 | 815 | -4593.5 |
| rev_control_all | aligned | -38.34% | -0.166 | -62.11% | 509651.1 | 95.78 | 19039 | 0.988 | 229 | -7086.3 |

### Weekly Rank IC / HAC t

| Feature | mean RankIC | HAC t | ICIR |
|---|---:|---:|---:|
| biv_lowmax_highrev | 0.0774 | 11.45 | 0.503 |
| max21 | -0.0630 | -10.66 | -0.473 |
| max_cap_ind | -0.0611 | -13.01 | -0.563 |
| max_resid_rev | -0.0507 | -8.26 | -0.393 |
| rev20 | 0.0516 | 7.78 | 0.350 |
| rev20_cap_ind | 0.0508 | 9.13 | 0.426 |
| rev20_ctrl_all | 0.0048 | 0.86 | 0.036 |
| rev20_resid_max | 0.0305 | 4.46 | 0.207 |
| rev_ex_high_max | 0.0267 | 3.63 | 0.169 |
| rev_plus_low_max | 0.0668 | 12.45 | 0.528 |

## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)

| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| raw_low_max | -1.170 | 0.059 | 0.031 | 0.569 | -18747.8 | 0.044 | 0.578 | 0.059 | -62.41% | None | 0.484 |
| rev_control_max | -0.375 | 0.059 | 0.105 | 0.610 | -22040.8 | 0.028 | 0.524 | 0.048 | -84.35% | None | 0.496 |
| max_control_rev | -0.490 | 0.046 | 0.041 | 0.598 | -53380.0 | 0.035 | 0.352 | 0.073 | 21.10% | 1183 | 0.369 |
| bivariate_lowmax_highrev | -1.374 | 0.121 | 0.050 | 0.930 | -1315.9 | 0.024 | 0.833 | 0.087 | -25.78% | None | 0.367 |
| reversal_exclude_high_max | -0.456 | 0.063 | 0.078 | 0.587 | -36526.9 | 0.035 | 0.492 | 0.058 | -77.60% | None | 0.477 |
| reversal_plus_low_max | -0.664 | 0.059 | 0.069 | 0.613 | -24697.4 | 0.030 | 0.519 | 0.047 | -76.73% | None | 0.481 |
| rev_cap_ind | -0.564 | 0.064 | 0.072 | 0.609 | -31418.6 | 0.033 | 0.503 | 0.047 | -82.05% | None | 0.509 |
| max_cap_ind | -1.098 | 0.054 | 0.025 | 0.545 | -20523.0 | 0.034 | 0.487 | 0.052 | -37.21% | None | 0.400 |
| rev_control_all | -0.484 | 0.055 | 0.086 | 0.627 | -14822.6 | 0.022 | 0.533 | 0.054 | -83.78% | None | 0.508 |

## Pre-registration sign/path caveat

The registered v1 acceptance criterion `experiments.rev_plus_low_max.metrics.sharpe` referenced the feature name `rev_plus_low_max`, while the experiment variation is named `reversal_plus_low_max`; the engine recorded observed=None (criterion cannot resolve), so acceptance is INCONCLUSIVE despite `rev20_resid_max` HAC t +4.46 passing. This is a pre-registration path typo, not changed after seeing results.

## Interpretation boundary

- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.
- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.
- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.
