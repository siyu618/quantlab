# Phase 6 Study C — Low Volatility vs Idiosyncratic Volatility Proxy

- **Research id**: `phase6_c_volatility` · **Config**: `configs/research/phase6/C_volatility.yaml` · **Hypothesis**: `phase6_h_c_volatility`
- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)
- **Data version**: `dv_c2545e79e4dc` · **Plan hash**: `b2d763bc3e7b3055` · **Spec hash**: `679351155400a334`
- **Configs executed**: 22 · **Elapsed**: 196.8 s · **Status**: COMPLETED

## Question / Hypothesis / Null

**Question**: Total volatility and idiosyncratic volatility proxy monthly long-short return correlation is ~0.93; do they still have independent incremental value?

**H1**: H1: raw total vol and IVOL proxy both negatively predict returns; H2: mutual residualization/MAX neutralization leaves at most one independent component; H3: FF3-proxy difference (equal-weight market model IVOL vs total vol) is driven by common exposure rather than independent risk.

**H0**: H0: total vol and IVOL proxy are redundant; after controlling for each other and MAX/size/industry, incremental RankIC HAC t < 2.

**Economic rationale**: Ang et al. IVOL anomaly vs classic low-volatility anomaly: high IVOL may proxy for lottery/MAX or small-cap exposure; FF3 proxy unavailable locally (single-factor equal-weight market model), so correlation may partly reflect common proxy construction.

## Pre-registration & quality gate

- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).
- Acceptance status: **REJECTED**; post-critic: **FAIL**; negative controls pass/unavailable/fail: {'n_fail': 0, 'n_pass': 9, 'n_unavailable': 1}.
- QG overall: **WARNING**; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'liquidity', 'capacity', 'missing_data', 'holdout_used_check', 'tradability']; formal_alpha_allowed=False; exploratory_allowed=True.
- Alpha Library record: `alpha_phase6_c_volatility`.

## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)

| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -35.89% | -0.307 | -53.41% | 297757.5 | 35.55 | 14135 | 0.945 | 821 | -20261.8 |
| baseline | aligned | 6.80% | 0.147 | -20.72% | 280390.9 | 38.11 | 10293 | 0.996 | 43 | -33751.2 |
| ivol21 | full | 2.90% | 0.112 | -46.85% | 498862.5 | 50.41 | 18163 | 0.973 | 504 | -5375.3 |
| ivol21 | aligned | 40.95% | 0.390 | -31.09% | 419091.3 | 51.87 | 12396 | 0.994 | 70 | -7363.9 |
| vol_given_ivol | full | -69.98% | -0.580 | -81.12% | 459993.3 | 84.09 | 27197 | 0.974 | 726 | 344.6 |
| vol_given_ivol | aligned | -1.86% | 0.080 | -47.06% | 624086.7 | 95.24 | 18829 | 0.993 | 136 | -408.7 |
| ivol_given_vol | full | 226.13% | 0.542 | -50.10% | 1198709.0 | 64.98 | 22294 | 0.979 | 476 | 0.0 |
| ivol_given_vol | aligned | 172.93% | 0.658 | -50.09% | 783205.9 | 66.21 | 14833 | 0.994 | 88 | 0.0 |
| vol_max_neutral | full | -50.92% | -0.309 | -70.33% | 448245.8 | 74.43 | 24280 | 0.975 | 621 | 0.0 |
| vol_max_neutral | aligned | 21.52% | 0.262 | -34.95% | 605789.6 | 82.15 | 16911 | 0.994 | 96 | 0.0 |
| ivol_max_neutral | full | 92.02% | 0.387 | -46.34% | 825409.5 | 63.80 | 21865 | 0.970 | 671 | 0.0 |
| ivol_max_neutral | aligned | 154.29% | 0.689 | -43.21% | 797762.4 | 66.15 | 15005 | 0.994 | 85 | 0.0 |
| vol_cap_ind | full | -37.24% | -0.181 | -63.01% | 349221.6 | 42.35 | 15949 | 0.952 | 808 | -6449.3 |
| vol_cap_ind | aligned | 8.46% | 0.162 | -39.87% | 323285.0 | 42.25 | 10998 | 0.990 | 107 | -11009.8 |
| ivol_cap_ind | full | 14.52% | 0.174 | -48.25% | 458427.3 | 44.93 | 17136 | 0.961 | 701 | -9770.0 |
| ivol_cap_ind | aligned | 52.44% | 0.429 | -34.47% | 367299.9 | 44.67 | 11458 | 0.996 | 48 | -12984.1 |
| ivol_cap_ind_max | full | 85.83% | 0.376 | -48.58% | 752301.7 | 63.76 | 21812 | 0.977 | 521 | 0.0 |
| ivol_cap_ind_max | aligned | 155.10% | 0.708 | -39.28% | 731387.2 | 65.91 | 14869 | 0.994 | 88 | 0.0 |
| low_both | full | -30.60% | -0.219 | -49.13% | 326055.0 | 37.46 | 14652 | 0.948 | 801 | -18911.3 |
| low_both | aligned | 10.54% | 0.189 | -17.46% | 299171.4 | 39.82 | 10589 | 0.996 | 41 | -30034.4 |
| low_both_cap_ind | full | -13.05% | 0.018 | -54.23% | 382641.2 | 41.33 | 15904 | 0.964 | 591 | -7830.0 |
| low_both_cap_ind | aligned | 31.58% | 0.334 | -33.67% | 327170.2 | 40.55 | 10791 | 0.994 | 70 | -11886.2 |

### Weekly Rank IC / HAC t

| Feature | mean RankIC | HAC t | ICIR |
|---|---:|---:|---:|
| ivol21 | -0.0737 | -12.19 | -0.574 |
| ivol_cap_ind | -0.0682 | -13.28 | -0.621 |
| ivol_cap_ind_max | -0.0351 | -10.72 | -0.500 |
| ivol_given_vol | -0.0343 | -6.00 | -0.291 |
| ivol_max_neutral | -0.0406 | -10.49 | -0.495 |
| low_both | 0.0670 | 9.52 | 0.435 |
| low_both_cap_ind | 0.0648 | 11.29 | 0.513 |
| vol20 | -0.0595 | -7.60 | -0.342 |
| vol_cap_ind | -0.0594 | -9.56 | -0.428 |
| vol_given_ivol | 0.0023 | 0.31 | 0.014 |
| vol_max_neutral | -0.0197 | -3.02 | -0.137 |

## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)

| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | -0.914 | 0.065 | 0.040 | 0.537 | -21285.4 | 0.063 | 0.553 | 0.074 | -52.23% | None | 0.528 |
| ivol21 | -1.128 | 0.036 | 0.048 | 0.548 | -16989.2 | 0.035 | 0.554 | 0.048 | -33.24% | 567 | 0.388 |
| vol_given_ivol | -1.329 | 0.054 | 0.074 | 0.726 | -16332.4 | 0.027 | 0.494 | 0.042 | -77.73% | None | 0.510 |
| ivol_given_vol | -0.690 | 0.046 | 0.086 | 0.603 | -46944.9 | 0.029 | 0.269 | 0.055 | 58.70% | 299 | 0.112 |
| vol_max_neutral | -1.188 | 0.050 | 0.056 | 0.651 | -14698.8 | 0.023 | 0.486 | 0.045 | -65.82% | None | 0.493 |
| ivol_max_neutral | -0.793 | 0.041 | 0.036 | 0.560 | -18287.2 | 0.019 | 0.316 | 0.044 | 6.08% | 629 | 0.243 |
| vol_cap_ind | -1.277 | 0.053 | 0.043 | 0.590 | -19363.1 | 0.039 | 0.532 | 0.076 | -56.48% | None | 0.470 |
| ivol_cap_ind | -1.079 | 0.044 | 0.033 | 0.546 | -20249.7 | 0.038 | 0.451 | 0.068 | -28.99% | 512 | 0.372 |
| ivol_cap_ind_max | -0.767 | 0.042 | 0.044 | 0.547 | -21439.2 | 0.020 | 0.332 | 0.046 | 6.59% | 1042 | 0.272 |
| low_both | -1.142 | 0.050 | 0.037 | 0.517 | -21093.7 | 0.061 | 0.576 | 0.083 | -48.21% | None | 0.518 |
| low_both_cap_ind | -1.274 | 0.048 | 0.049 | 0.565 | -23200.0 | 0.041 | 0.512 | 0.064 | -41.26% | None | 0.441 |

## Pre-registration sign/path caveat

The registered v1 acceptance criterion `analytics.ivol_given_vol.ic.rank_ic.hac_t >= 2.0` has the wrong sign for an ascending vol-type factor: observed IVOL residual RankIC is **-0.0343 (HAC t -6.00)**, i.e. high residual IVOL predicts lower forward returns; criterion is NOT_MET/REJECTED due to sign convention error. Total vol residualized on IVOL has IC +0.0023 (t 0.31). Do not retroactively flip registered criteria; secondary interpretation is disclosed.

## Interpretation boundary

- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.
- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.
- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.
