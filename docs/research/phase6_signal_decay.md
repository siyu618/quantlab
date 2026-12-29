# Phase 6 Study E — Turnover & Signal Decay

- **Research ids**: `phase6_e_decay_h{1,2,5,10,20,40,60}` and `phase6_e_turnover` · **Hypothesis**: `phase6_h_e_signal_decay`
- **Stage**: EXPLORATORY (2016–2025 viewed history; not pristine OOS)
- **Data version**: `dv_c2545e79e4dc` · **Configs executed**: 7 horizons × 2 periods (14) + turnover 7×2 (14) = 28 configs
- **QG (all configs)**: WARNING; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; formal_alpha_allowed=false; exploratory_allowed=true

## Design

Factors: low amount `rolling_mean(amount,20)` ascending, reversal `negate(pct_change(close,20))` descending, MAX `rolling_max(daily_return,21)` ascending (low-MAX), low volatility `rolling_std(daily_return,20)` ascending, IVOL proxy `rolling_residual_std(daily_return, market_return, window=21)` ascending, Amihud `rolling_mean(divide(abs(daily_return), amount), 20)` ascending. Forward label horizon varied by separate Spec V2 files (data.label_horizon = 1/2/5/10/20/40/60); portfolio baseline low-amount top30 weekly, full + aligned periods; turnover study varies biweekly/monthly/buffer exit rank 60/min hold 10d/max turnover 50%/reversal monthly.

## Rank IC decay by horizon (full 2016–2025; mean RankIC (HAC t); weekly sampling)

| Horizon | low_amt | rev20 | max21 | vol20 | ivol21 | amihud20 |
|---:|---:|---:|---:|---:|---:|---:|
| 1d | 0.0068 (0.98) | -0.0064 (-0.97) | 0.0105 (1.62) | 0.0141 (1.66) | 0.0064 (1.03) | 0.0007 (0.09) |
| 2d | -0.0166 (-2.42) | 0.0263 (4.18) | -0.0141 (-2.39) | -0.0064 (-0.80) | -0.0213 (-3.49) | 0.0154 (2.21) |
| 5d | -0.0588 (-7.90) | 0.0516 (7.78) | -0.0630 (-10.66) | -0.0595 (-7.60) | -0.0737 (-12.19) | 0.0355 (4.82) |
| 10d | -0.0757 (-7.71) | 0.0592 (7.23) | -0.0751 (-9.71) | -0.0724 (-7.11) | -0.0898 (-11.56) | 0.0475 (4.84) |
| 20d | -0.0961 (-7.60) | 0.0656 (6.75) | -0.0863 (-8.75) | -0.0847 (-6.65) | -0.1035 (-10.47) | 0.0651 (5.10) |
| 40d | -0.1182 (-8.15) | 0.0588 (5.82) | -0.0989 (-9.56) | -0.1059 (-8.13) | -0.1212 (-11.93) | 0.0812 (5.39) |
| 60d | -0.1306 (-8.90) | 0.0522 (5.45) | -0.1068 (-11.18) | -0.1168 (-9.61) | -0.1311 (-13.85) | 0.0901 (5.74) |

Observed: predictive IC magnitudes are near zero at 1-day horizon for several factors and **increase** with horizon (e.g., low-amount |HAC t| 0.98 at 1d → 7.90 at 5d → 8.90 at 60d; IVOL 1.03 → -12.19 → -13.85; reversal peaks around 5–10d t≈7.8 then declines to 5.45 at 60d). This rejects the strong pre-registered 'monotone decay from 1 to 60 days' expectation; instead there is a short-horizon microstructure/label noise zone (1–2d) followed by persistence for risk/liquidity factors, while reversal is more horizon-peaked. All 7 decay configs have pre-registered acceptance status **REJECTED** because the signed HAC-t criterion was written with the wrong sign for ascending factors (low_amt/ivol21/vol20/max21 are negative-signed); this is a pre-registration sign error, not a data result. Secondary magnitude reading is reported with that caveat; decay-curve acceptance should use abs(HAC t) or sign-aware direction in future pre-registrations.

## Pre-registration sign convention caveat

All 7 horizon configs pre-registered `analytics.low_amt.ic.rank_ic.hac_t >= 2.0` (and aligned rejection `< 2.0`) for ascending low-amount, but the observed sign is negative (-7.90 t at 5d), so all 7 decay acceptance statuses are **REJECTED** due to the sign conflict (the magnitudes are large and significant at 2-60d). The turnover config pre-registered `experiments.monthly.metrics.sharpe >= 0` and passed (ACCEPTED). Registered criteria were not edited after observing results.

## Turnover / rebalancing rules (full period; net of costs)

| Experiment | Cumulative | Sharpe | MaxDD | Turnover (ann.) | Costs CNY | Rejected orders |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 318.73% | 0.798 | -46.10% | 20.35 | 451562 | 1016 |
| biweekly | 318.73% | 0.798 | -46.10% | 20.35 | 451562 | 1016 |
| monthly | 300.58% | 0.758 | -48.39% | 11.98 | 205150 | 194 |
| buffer_exit_60 | 321.94% | 0.798 | -45.19% | 14.46 | 345797 | 1219 |
| min_hold_10d | 270.10% | 0.731 | -48.37% | 18.46 | 365301 | 2059 |
| max_turnover_50pct | 321.91% | 0.802 | -46.03% | 20.34 | 454203 | 1016 |
| reversal_monthly | -70.29% | -0.302 | -83.41% | 20.69 | 126957 | 320 |

- **Monthly** cuts annual turnover from 20.35 to 11.98 and costs from 451,562 to 205,150 CNY while retaining +300.6% cumulative / Sharpe 0.758 (aligned Sharpe 1.14) — pre-registered primary criterion `experiments.monthly.metrics.sharpe >= 0` passed; **E_turnover acceptance = ACCEPTED**. Buffer exit rank 60 reduces turnover to 14.46 with similar return/Sharpe (+321.9%, 0.798) and lower MDD (-45.2%). Min-hold-10d and 2x cost variants reduce returns as expected. Biweekly override produced identical results to weekly in the engine (reported as capability/override limitation; not counted as a successful variant). Reversal monthly remains negative (-70.3%).

## Diagnostics / artifacts

- Reports: `artifacts/research/phase4_1/phase6_e_decay_h*/report/report.json`, `.../phase6_e_turnover/report/report.json`; diagnostics `artifacts/research/phase6/studies/phase6_e_turnover_diagnostics.json`.
- Signal autocorrelation / half-life: computed analysis is approximated by horizon IC curves; explicit signal autocorrelation and half-life are not separately emitted by the current generic executor (capability gap recorded; no fabricated half-life).
- All results exploratory viewed history; costs/capacity model-conditional.
