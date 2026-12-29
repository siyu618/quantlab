# Phase 6 Study A — Reversal Effective Region & Tail Decomposition

- **Research id**: `phase6_a_reversal_tail` · **Config**: `configs/research/phase6/A_reversal_tail.yaml` · **Hypothesis**: `phase6_h_a_reversal_tail`
- **Stage**: EXPLORATORY (2016–2025 view history; not pristine OOS; true prospective separate)
- **Data version**: `dv_c2545e79e4dc` · **Plan hash**: `03115f912a462b2b` · **Spec hash**: `eac5c3e11a5bb140`
- **Configs executed**: 24 · **Elapsed**: 278.6 s · **Status**: COMPLETED

## Question / Hypothesis / Null

**Question**: Why is 20d reversal Rank IC often significant while Top30 extreme-loser portfolios lose severely; does reversal gain come mainly from avoiding winners rather than buying extreme losers?

**H1**: H1: extreme-loser Top30 suffers tail/distress damage; H2: middle reversal bands outperform extreme Top30 and the excess is not explained by cap/industry/liquidity neutralization; H3: excluding top-decile winners changes reversal performance more than buying extreme losers.

**H0**: H0: excluding extreme losers / excluding winners does not change risk-adjusted performance; reversal alpha is uniform across rank bands.

**Economic rationale**: Extreme decile losers are dominated by distress, suspension, limit-down and delisting risk (lottery/distress tail); rank IC is driven by broad middle cross-section, not investable extreme losers.

## Pre-registration & quality gate

- Hypothesis registered immutable before run; pre-critic verdict PASS (round-1 built-in critic; independent context flag false; independent review in `docs/PHASE6_REVIEW.md`).
- Acceptance status: **REJECTED**; post-critic: **FAIL**; negative controls pass/unavailable/fail: {'n_fail': 0, 'n_pass': 8, 'n_unavailable': 1}.
- QG overall: **WARNING**; critical_failures=[]; noncritical_failures=['delisting']; inconclusive=['reproducibility']; warnings=['selection', 'data_snooping', 'overfitting', 'train_test_leakage', 'pit_availability', 'liquidity', 'capacity', 'missing_data', 'holdout_used_check', 'tradability']; formal_alpha_allowed=False; exploratory_allowed=True.
- Alpha Library record: `alpha_phase6_a_reversal_tail`.

## Results (real artifacts; full tables in `artifacts/research/phase6/studies_summary.json`)

| Experiment | Period | Cumulative | Sharpe | MaxDD | Costs | Turnover | Trades | Fill | Rejected | Delist P&L |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | -87.14% | -0.623 | -90.41% | 406960.7 | 59.38 | 20133 | 0.914 | 1888 | -92714.9 |
| baseline | aligned | -82.32% | -0.902 | -86.23% | 219245.5 | 58.57 | 13247 | 0.942 | 820 | -96437.8 |
| band_top1 | full | -86.70% | -0.634 | -90.21% | 391073.0 | 60.08 | 20259 | 0.916 | 1866 | -87973.9 |
| band_top1 | aligned | -77.23% | -0.782 | -83.20% | 242786.6 | 58.44 | 15989 | 0.946 | 908 | -119247.7 |
| band_1_5 | full | -27.16% | -0.026 | -63.04% | 826247.6 | 58.13 | 87044 | 0.977 | 2005 | -15909.9 |
| band_1_5 | aligned | 9.78% | 0.177 | -45.28% | 611325.2 | 56.04 | 66307 | 0.991 | 632 | -22238.9 |
| band_5_10 | full | -62.74% | -0.429 | -68.80% | 833339.2 | 58.71 | 106473 | 0.977 | 2459 | -2315.2 |
| band_5_10 | aligned | -7.82% | 0.028 | -44.76% | 761992.4 | 60.95 | 91835 | 0.993 | 672 | -4954.0 |
| band_10_20 | full | -74.55% | -0.948 | -74.55% | 842250.7 | 40.73 | 130737 | 0.977 | 3098 | -755.6 |
| band_10_20 | aligned | -34.28% | -0.426 | -44.07% | 856577.9 | 42.97 | 131398 | 0.995 | 721 | -1923.7 |
| band_20_40 | full | -69.01% | -1.303 | -69.01% | 771183.7 | 21.37 | 132970 | 0.971 | 4010 | -276.8 |
| band_20_40 | aligned | -45.62% | -1.166 | -45.65% | 763852.8 | 22.39 | 133307 | 0.994 | 759 | -396.5 |
| band_40_60 | full | -70.60% | -1.471 | -70.60% | 755743.8 | 21.47 | 130676 | 0.974 | 3464 | 0.0 |
| band_40_60 | aligned | -47.52% | -1.267 | -47.56% | 819710.4 | 23.75 | 143116 | 0.995 | 682 | 0.0 |
| exclude_winners_top30 | full | -87.14% | -0.623 | -90.41% | 406960.7 | 59.38 | 20133 | 0.914 | 1888 | -92714.9 |
| exclude_winners_top30 | aligned | -82.32% | -0.902 | -86.23% | 219245.5 | 58.57 | 13247 | 0.942 | 820 | -96437.8 |
| cap_neutral_top30 | full | -56.25% | -0.179 | -77.78% | 527495.5 | 66.62 | 22535 | 0.960 | 942 | -40819.8 |
| cap_neutral_top30 | aligned | -31.72% | -0.098 | -65.72% | 387807.0 | 69.46 | 15153 | 0.988 | 177 | -56026.3 |
| industry_neutral_top30 | full | -82.36% | -0.539 | -86.46% | 410785.2 | 63.19 | 21348 | 0.946 | 1214 | -25075.8 |
| industry_neutral_top30 | aligned | -67.77% | -0.566 | -78.67% | 297335.8 | 64.50 | 14370 | 0.972 | 418 | -53280.3 |
| liquidity_neutral_top30 | full | -58.68% | -0.168 | -78.63% | 435184.0 | 62.16 | 21452 | 0.954 | 1036 | -17358.3 |
| liquidity_neutral_top30 | aligned | -29.88% | -0.057 | -65.77% | 341673.9 | 66.95 | 14727 | 0.991 | 130 | -23673.7 |
| cap_industry_liquidity_neutral_top30 | full | -73.85% | -0.372 | -85.07% | 418340.4 | 63.46 | 21717 | 0.963 | 838 | -9045.2 |
| cap_industry_liquidity_neutral_top30 | aligned | -36.43% | -0.125 | -71.79% | 375403.2 | 67.60 | 14971 | 0.988 | 189 | -21490.4 |

### Weekly Rank IC / HAC t

| Feature | mean RankIC | HAC t | ICIR |
|---|---:|---:|---:|
| band_10_20 | 0.0013 | 0.47 | 0.021 |
| band_1_5 | -0.0025 | -0.54 | -0.023 |
| band_20_40 | 0.0005 | 0.20 | 0.008 |
| band_40_60 | 0.0088 | 3.43 | 0.153 |
| band_5_10 | 0.0065 | 1.70 | 0.078 |
| band_top1 | -0.0505 | -4.21 | -0.265 |
| rev20 | 0.0516 | 7.78 | 0.350 |
| rev20_cap | 0.0509 | 8.44 | 0.385 |
| rev20_cap_ind_liq | 0.0459 | 8.39 | 0.393 |
| rev20_ex_winners | 0.0286 | 4.37 | 0.200 |
| rev20_ind | 0.0512 | 8.33 | 0.379 |
| rev20_liq | 0.0477 | 7.47 | 0.335 |

## Post-hoc diagnostics (generic diagnostics from lineage artifacts; extreme removal is EX-POST only)

| Experiment | Daily skew | Delist rate selected | Limit-down rej rate | Suspended rej rate | Worst stock P&L | Top5 loss conc | Top-year share | Top10 stock share | Cum ex-best10d (ex-post) | MDD recovery days | Overnight share |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | -0.369 | 0.068 | 0.069 | 0.598 | -40853.6 | 0.040 | 0.512 | 0.073 | -93.02% | None | 0.537 |
| band_top1 | -0.308 | 0.068 | 0.077 | 0.563 | -35213.0 | 0.046 | 0.537 | 0.087 | -92.69% | None | 0.543 |
| band_1_5 | -0.821 | 0.054 | 0.134 | 0.706 | -14893.4 | 0.023 | 0.514 | 0.037 | -53.32% | None | 0.385 |
| band_5_10 | -1.149 | 0.060 | 0.110 | 0.793 | -4677.7 | 0.014 | 0.566 | 0.042 | -73.98% | None | 0.374 |
| band_10_20 | -1.666 | 0.073 | 0.096 | 0.878 | -4125.5 | 0.013 | 0.583 | 0.056 | -81.14% | None | 0.390 |
| band_20_40 | -2.167 | 0.088 | 0.077 | 0.903 | -1598.8 | 0.009 | 0.604 | 0.077 | -74.76% | None | 0.391 |
| band_40_60 | -2.255 | 0.090 | 0.053 | 0.919 | -1872.9 | 0.011 | 0.600 | 0.081 | -75.82% | None | 0.417 |
| exclude_winners_top30 | -0.369 | 0.068 | 0.069 | 0.598 | -40853.6 | 0.040 | 0.512 | 0.073 | -93.02% | None | 0.537 |
| cap_neutral_top30 | -0.605 | 0.060 | 0.074 | 0.637 | -22609.5 | 0.027 | 0.532 | 0.049 | -73.83% | None | 0.480 |
| industry_neutral_top30 | -0.593 | 0.069 | 0.079 | 0.607 | -31359.8 | 0.040 | 0.470 | 0.054 | -89.25% | None | 0.533 |
| liquidity_neutral_top30 | -0.551 | 0.060 | 0.069 | 0.606 | -24512.0 | 0.030 | 0.494 | 0.053 | -76.97% | None | 0.490 |
| cap_industry_liquidity_neutral_top30 | -0.534 | 0.063 | 0.082 | 0.669 | -26935.4 | 0.030 | 0.522 | 0.048 | -84.33% | None | 0.522 |

## Pre-registration sign/path caveat

The registered v1 acceptance criterion for `analytics.rev20.ic.rank_ic.hac_t` was written as `<= -2.0` while the economic narrative H1 says reversal tail failure; observed rev20 RankIC is **+0.0516 (HAC t +7.78)** (losers on average outperform, consistent with short reversal), so the pre-registered metric criterion is NOT_MET/REJECTED because of the sign convention error. We did not alter the registered hypothesis after seeing results; secondary interpretation: extreme Top30 still loses -87.14% despite positive broad RankIC, middle band 1-5% loses -27.16% full / +9.78% aligned, all bands generally underperform EW. `band_1_5` Sharpe criterion >0 full failed (-0.026; aligned +0.177).

## Interpretation boundary

- All numbers are historical exploratory simulations on viewed data with next-open execution, board lots, T+1, costs, delisting settlement and model-conditional capacity; they are not true forward evidence or investment advice.
- Statistical significance is judged with Newey-West HAC and BH-FDR/multiple-testing; ex-post extreme-day/stock removal is not tradable.
- See `artifacts/research/phase6/studies/` diagnostics JSON and `artifacts/research/phase4_1/<id>/report/report.json` for full evidence; reproduce with `uv run quantlab research reproduce --id <id> --mode full --json`.
