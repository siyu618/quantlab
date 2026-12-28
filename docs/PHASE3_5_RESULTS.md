# Phase 3.5 Results — Multi-Factor Alpha, Risk Model & Portfolio Optimization

**Data version**: `dv_2718f96460ed` + research overlay `rem_phase35_v1` (warehouse never modified in place)
**Branch**: `siyu618/phase3-5-multifactor` — https://github.com/siyu618/quantlab/tree/siyu618/phase3-5-multifactor
**Research stage**: **EXPLORATORY** — 2016–2025 has been viewed in Phases 2/3/3.1/3.2/3.3 and 2026 bars are loaded; no interval is a pristine holdout. Nothing here is investment advice.
**Authoritative config**: `configs/experiments/phase3_5.yaml`.

**Tests**: 355 collected (326 baseline incl. 1 skipped + 29 new Phase 3.5 tests); full suite passes: 354 passed, 1 skipped; `ruff check .` clean.
**Experiment count / runtime**: 31 matrix run artifacts + 18 revalidation runs + 38 unique robustness variants (39 files incl. baseline) + 8 shadow predictions + 64 factor screening evaluations ≈ 160 deterministic run artifacts; runtime C/D 294s, Group E 44s, screening 837s, robustness ~52s, attribution ~35s, shadow ~60s.
**HTML report path**: `artifacts/experiments/phase3_5/report.html` (8.4 MB, 30 sections + model table + 20-Q appendix; byte-identical regeneration verified; headless Chrome inspected).

## 0. Commands & reproducibility

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run python scripts/phase35_fetch_tencent.py --group delisted --workers 8
uv run python scripts/phase35_fetch_tencent.py --group validation --workers 8
uv run python scripts/phase35_fetch_tail_validation.py
uv run python scripts/phase35_build_remediation.py
uv run python scripts/phase35_revalidate.py
uv run python scripts/phase35_run_screening.py
uv run python scripts/phase35_run_matrix_ab.py
uv run python scripts/phase35_run_matrix_cd.py --groups C,D
uv run python scripts/phase35_run_matrix_e.py
uv run python scripts/phase35_run_robustness.py
uv run python scripts/phase35_run_attribution.py
uv run python scripts/phase35_shadow_cli.py generate
uv run python scripts/phase35_seed_registry.py
uv run quantlab phase35 report
uv run quantlab audit all --json
uv run ruff check .
uv run pytest -q
```

All Phase 3.5 artifacts are resumable/checkpointed; report regeneration from artifacts is deterministic/byte-identical.

## 1. P0 survivorship-bias remediation & revalidation

| Strategy | Cum pre | Cum post | Ann pre | Ann post | Sharpe pre | Sharpe post | MDD pre | MDD post | Delisted sel rows pre/post | Settle P&L post (CNY) | Holdings Jaccard |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| min_float_cap | 756.57% | 115.93% | 24.95% | 8.31% | 0.8983590134 | 0.4229589609 | -48.34% | -48.40% | 0/1342 | -1,854,397 | 0.8522736294293092 |
| min_total_cap | -27.30% | -27.30% | -3.25% | -3.25% | 0.0212481393 | 0.0212481393 | -75.03% | -75.03% | 4608/4608 | -1,524,221 | 1.0 |
| low_amount | 318.73% | 318.73% | 16.01% | 16.01% | 0.798434717 | 0.798434717 | -46.10% | -46.10% | 1932/1932 | -150,321 | 1.0 |
| low_turnover | 132.31% | 132.31% | 9.13% | 9.13% | 0.694058022 | 0.694058022 | -21.20% | -21.20% | 0/0 | 0 | 1.0 |
| low_volatility | -35.89% | -35.89% | -4.51% | -4.51% | -0.3067299785 | -0.3067299785 | -53.41% | -53.41% | 552/552 | -20,262 | 1.0 |
| reversal_20 | -87.14% | -87.14% | -19.16% | -19.16% | -0.6231619098 | -0.6231619098 | -90.41% | -90.41% | 2066/2066 | -92,715 | 1.0 |
| momentum_20 | -98.65% | -98.65% | -36.02% | -36.02% | -2.2060727181 | -2.2060727181 | -98.67% | -98.67% | 789/789 | 35 | 1.0 |
| random_selection | -68.16% | -68.16% | -11.19% | -11.19% | -0.3963103053 | -0.3963103053 | -80.77% | -80.77% | 705/705 | -189 | 1.0 |
| equal_weight_universe | -0.75% | -0.75% | -0.08% | -0.08% | -0.1354776995 | -0.1354776995 | -2.21% | -2.21% | 72326/72326 | -23,931 | 1.0 |

Masking validation (normal stocks, n=471293, symbols=272): median MAPE 0.17%, P90 1.70%, P95 2.94%, P99 12.06%, rank corr median 0.9995165218009563, Top30 overlap 0.9868670234664473, tail20% P95 2.59%, P99 22.09%. Details in `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`.

## 2. Factor screening & bias audit

- Registered factors: 64 (computed 64; one `free_float_market_cap` is unavailable). Valid screening status: 58.
- Bias Audit levels: {"FAIL": 4, "WARNING": 60}; barred from formal candidate Alpha: 4 (free_float_market_cap, turnover_mean_20, turnover_mean_60, zero_volume_ratio_20).
- High-correlation pairs (|corr|≥0.90): 0; opposite-equivalent (≤−0.90): 0; same-formula multi-window groups: 10.

Top 20 factors by |5d RankIC HAC t| (descriptive/exploratory):

| Factor | Family | RankIC(5d) | ICIR | HAC t | FDR q | Coverage | Yearly consistency | Audit | Eligible formal |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| amount_volatility_20 | Liquidity | -0.04281428101187778 | -0.5982781497878793 | -12.936742420845402 | 1.7590863261205216e-36 | 0.9855010738882061 | 0.9090909090909091 | WARNING | True |
| volume_volatility_20 | Volume | -0.03883703419861323 | -0.5435013035584914 | -11.892860236446715 | 4.060817142316729e-31 | 0.9855010738882061 | 0.9090909090909091 | WARNING | True |
| price_volume_corr_20 | Price-Volume | -0.04524518547166828 | -0.5119188064576287 | -11.539567242346227 | 1.750212672035678e-29 | 0.9855010738882061 | 0.9090909090909091 | WARNING | True |
| price_amount_corr_20 | Price-Volume | -0.046223333796434896 | -0.5049086889054358 | -11.446499351566745 | 3.856141982655618e-29 | 0.9855010738882061 | 0.9090909090909091 | WARNING | True |
| upside_volatility_20 | Volatility | -0.06887793105701408 | -0.4675211642148402 | -10.576161452203202 | 4.843250560415856e-25 | 0.9846790209479966 | 1.0 | WARNING | True |
| recent_missing_ratio | Risk Filter | -0.013437284327901144 | -0.4640530344642482 | -10.044067786505174 | 1.0244407739875334e-22 | 0.9999958244930021 | 0.9090909090909091 | WARNING | True |
| amount_mean_5 | Liquidity | -0.06718425386950659 | -0.45883850792402997 | -9.754614184559156 | 1.5864267376863148e-21 | 0.9970014640371412 | 1.0 | WARNING | True |
| amount_mean_10 | Liquidity | -0.06389119599041206 | -0.43644675133325816 | -9.297208327035841 | 1.1354295615190757e-19 | 0.9931239838512267 | 1.0 | WARNING | True |
| return_volume_corr_20 | Price-Volume | -0.030560016377336977 | -0.38086906166197976 | -8.762746283328868 | 1.3338514620503335e-17 | 0.9846831964549946 | 0.9090909090909091 | WARNING | True |
| amount_mean_20 | Liquidity | -0.05850728067468413 | -0.4027377609078651 | -8.557984656112628 | 7.236031711839285e-17 | 0.9855010738882061 | 1.0 | WARNING | True |
| volatility_5 | Volatility | -0.05488756222411816 | -0.38224851358554385 | -8.438034579515746 | 1.8482949376642458e-16 | 0.9960901596348519 | 1.0 | WARNING | True |
| momentum_20 | Momentum | -0.051612005804810214 | -0.34971746994929587 | -7.908444563917536 | 1.2630271687439588e-14 | 0.9931349445570962 | 1.0 | WARNING | True |
| reversal_20 | Reversal | 0.05161200580481021 | 0.3497174699492958 | 7.908444563917536 | 1.2630271687439588e-14 | 0.9931349445570962 | 1.0 | WARNING | True |
| ma_bias_20 | Technical | -0.05101168192268516 | -0.34291156787457505 | -7.777993741131016 | 3.315767142435904e-14 | 0.9855010738882061 | 1.0 | WARNING | True |
| volume_ratio_20 | Volume | -0.029727165048547274 | -0.3364624087513499 | -7.664077211661757 | 7.565103665363251e-14 | 0.9846831964549946 | 0.9090909090909091 | WARNING | True |
| ma_bias_60 | Technical | -0.05823914873313504 | -0.3502954118934609 | -7.619066792480472 | 9.75775556486866e-14 | 0.9563894390989256 | 1.0 | WARNING | True |
| amount_median_20 | Liquidity | -0.052232325071689234 | -0.35855040443761804 | -7.615189677364213 | 9.75775556486866e-14 | 0.9855010738882061 | 1.0 | WARNING | True |
| volatility_20 | Volatility | -0.059452332221773166 | -0.3421748703439079 | -7.606924127574382 | 9.824359307737657e-14 | 0.9846831964549946 | 1.0 | WARNING | True |
| amplitude_20 | Volatility | -0.06162207879443283 | -0.33694443891273457 | -7.445875424145925 | 3.1932262969829813e-13 | 0.9846831964549946 | 1.0 | WARNING | True |
| high_low_range_20 | Technical | -0.06048737521887965 | -0.3283239594204482 | -7.247288616732096 | 1.3393714827973532e-12 | 0.9855010738882061 | 1.0 | WARNING | True |

## 3. Formal experiment matrix (A–E)

| Model | Cum | Ann | Vol | Sharpe | Sortino | Calmar | MDD | IR vs EW | TE vs EW | Turnover | Cost (CNY) | Positive years | #Factors | Trust tier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| A3_EW_universe_gross | 4.00% | 0.41% | 0.63% | 0.6515197383 | 0.951476221 | 0.3010930629 | -1.35% | -0.34120581759027796 | 24.00% | 0.2282222077 | 0 | 7 | - | gross_model_no_costs |
| A4_EW_tradable | -0.75% | -0.08% | 0.57% | -0.1354776995 | -0.1862435055 | -0.0353361444 | -2.21% | -0.3605190449896862 | 24.06% | 0.2069042546 | 40,201 | 4 | - | tradable_model_documented_gaps |
| A5_random_selection | -68.16% | -11.19% | 23.13% | -0.3963103053 | -0.510056864 | -0.1385568149 | -80.77% | -2.3265402905024697 | 7.24% | 94.8534243568 | 534,620 | 4 | - | deterministic_random_seed0 |
| A6_style_matched_random | 109.27% | 7.96% | 24.83% | 0.4339889431 | 0.5696877751 | 0.152937122 | -52.04% | 0.3242248275795858 | 9.34% | 60.6033311538 | 802,132 | 7 | - | style_matched_random_nearest |
| B1_min_float_cap_remediated | 115.93% | 8.31% | 28.86% | 0.4229589609 | 0.5572352712 | 0.1716990539 | -48.40% | 0.32518679738960493 | 13.74% | 11.7888138586 | 211,467 | 6 | - | estimated_float_remediated_primary |
| B1_min_float_cap_pre_remediation | 756.57% | 24.95% | - | 0.8983590134 | None | None | -48.34% | None | - | 11.0045610723 | 363,487 | None | - | pre_remediation_biased_reference |
| B2_min_total_cap | -27.30% | -3.25% | 27.75% | 0.0212481393 | 0.0276393971 | -0.0433426271 | -75.03% | -0.4887329106949103 | 14.60% | 12.7248699968 | 160,322 | 4 | - | market_data_total_shares_incl_estimated |
| B3_low_amount | 318.73% | 16.01% | 21.53% | 0.798434717 | 1.0704017996 | 0.347308339 | -46.10% | 0.8791537882879068 | 10.64% | 20.3463595396 | 451,562 | 7 | - | market_data |
| B4_low_volatility | -35.89% | -4.51% | 12.48% | -0.3067299785 | -0.4031347136 | -0.084365567 | -53.41% | -0.6567177438217523 | 17.95% | 35.546275907 | 297,758 | 5 | - | market_data_adj_close |
| B5_moderate_reversal | -47.15% | -6.40% | 28.67% | -0.0858638348 | -0.1148077314 | -0.0859290107 | -74.47% | -0.780100179373994 | 12.98% | 85.8370008836 | 640,544 | 4 | - | market_data_rank_band_11_110 |
| C1_equal_weight | -15.71% | -2.70% | 26.37% | 0.02890805 | 0.0396795154 | -0.0425669253 | -63.34% | -1.0269306988286957 | 14.80% | 70.5371036163 | 422,501 | 3 | 8.9 | exploratory_walkforward_historical_simulation |
| C2_equal_rank | -42.17% | -8.39% | 24.52% | -0.2333619561 | -0.307480226 | -0.1131343185 | -74.12% | -1.5508752656005662 | 13.90% | 75.639699754 | 385,045 | 2 | 8.9 | exploratory_walkforward_historical_simulation |
| C3_family_equal_weight | -15.71% | -2.70% | 26.37% | 0.02890805 | 0.0396795154 | -0.0425669253 | -63.34% | -1.0269306988286957 | 14.80% | 70.5371036163 | 422,501 | 3 | 8.9 | exploratory_walkforward_historical_simulation |
| C4_historical_ic_weight | -30.39% | -5.63% | 25.86% | -0.0940243836 | -0.1290123293 | -0.0815437911 | -69.01% | -1.2342850271797434 | 14.93% | 67.9949400496 | 381,662 | 1 | 8.9 | exploratory_walkforward_historical_simulation |
| C5_historical_icir_weight | 30.49% | 4.35% | 25.67% | 0.2947198526 | 0.4092007853 | 0.093865869 | -46.32% | -0.6073140306547381 | 13.89% | 74.2377530453 | 558,447 | 4 | 8.9 | exploratory_walkforward_historical_simulation |
| C6_covariance_adjusted | 19.53% | 2.89% | 22.54% | 0.2396462029 | 0.3324476167 | 0.0713721214 | -40.55% | -0.8259916895081426 | 12.73% | 72.003833631 | 519,289 | 4 | 8.9 | exploratory_walkforward_historical_simulation |
| C7_orthogonalized | 1.35% | 0.21% | 25.84% | 0.137998525 | 0.191879754 | 0.0036991827 | -58.04% | -0.8985114228220014 | 13.79% | 68.3209147405 | 440,459 | 4 | 8.9 | exploratory_walkforward_historical_simulation |
| D1_linear | 19.73% | 2.92% | 27.91% | 0.2436375497 | 0.3325387766 | 0.0513058612 | -56.95% | -0.6264649288293934 | 14.85% | 62.0154354232 | 401,609 | 4 | 10 | exploratory_walkforward_historical_simulation |
| D2_ridge | 20.32% | 3.00% | 27.84% | 0.246331215 | 0.3363795235 | 0.0528042744 | -56.86% | -0.6258998387060377 | 14.78% | 61.9734739493 | 402,113 | 4 | 10 | exploratory_walkforward_historical_simulation |
| D3_lasso | -23.96% | -4.28% | 27.19% | -0.0240848965 | -0.0324766069 | -0.0666368116 | -64.30% | -1.1241458844570895 | 14.69% | 60.9426068399 | 351,367 | 4 | 10 | exploratory_walkforward_historical_simulation |
| D4_elastic_net | -22.16% | -3.93% | 27.23% | -0.0099204427 | -0.0133450736 | -0.0604170689 | -65.00% | -1.0959865294041322 | 14.73% | 59.9755983673 | 354,151 | 4 | 10 | exploratory_walkforward_historical_simulation |
| D5_lightgbm | 5.03% | 0.79% | 27.74% | 0.1676045591 | 0.2294904025 | 0.0127597252 | -61.77% | -0.7114530767139713 | 15.75% | 62.8078003145 | 386,061 | 4 | 10 | exploratory_walkforward_historical_simulation |
| E1_equal_weight | -17.01% | -2.94% | 26.03% | 0.0162857415 | 0.0223170194 | -0.0465117077 | -63.15% | -1.0673925623076421 | 14.56% | 69.9300776132 | 416,424 | 2 | - | exploratory_walkforward_historical_simulation |
| E2_alpha_rank_weight | -28.08% | -5.13% | 26.75% | -0.0625685271 | -0.0857911089 | -0.0768130945 | -66.85% | -1.1052749792877068 | 16.02% | 72.1831797998 | 417,664 | 3 | - | exploratory_walkforward_historical_simulation |
| E3_inverse_volatility | 5.77% | 0.90% | 25.85% | 0.164693654 | 0.2270168773 | 0.016482696 | -54.68% | -0.8256738984490684 | 14.17% | 71.8329544924 | 475,508 | 3 | - | exploratory_walkforward_historical_simulation |
| E4_minimum_variance | -8.90% | -1.48% | 22.97% | 0.0507695647 | 0.0683196056 | -0.0288535111 | -51.27% | -1.2909859011415676 | 11.39% | 80.2205502934 | 545,750 | 2 | - | exploratory_walkforward_historical_simulation |
| E5_mean_variance | -47.27% | -9.73% | 29.46% | -0.1992812114 | -0.2725517235 | -0.1340941442 | -72.54% | -1.0948242289761358 | 20.05% | 78.412729296 | 407,549 | 2 | - | exploratory_walkforward_historical_simulation |
| E6_risk_parity | 2.96% | 0.47% | 24.33% | 0.1415362349 | 0.194154679 | 0.0086363781 | -54.21% | -1.0123783405052726 | 12.32% | 66.7969561413 | 443,768 | 3 | - | exploratory_walkforward_historical_simulation |
| E7_risk_constrained_alpha | -44.69% | -9.03% | 28.83% | -0.183762452 | -0.2541562904 | -0.1291715024 | -69.94% | -1.1166708262221994 | 19.14% | 78.622241288 | 410,046 | 2 | - | exploratory_walkforward_historical_simulation |
| E8_transaction_cost_aware | -44.41% | -8.96% | 29.45% | -0.1708842629 | -0.2341018537 | -0.1258685818 | -71.20% | -1.0526935631689875 | 20.05% | 78.2088421257 | 415,251 | 2 | - | exploratory_walkforward_historical_simulation |

Index benchmarks (price index, excludes dividends): A1_CSI500 cum 6.90%, ann 0.67%; A2_CSI1000 cum -21.66%, ann -2.41%.

Walk-forward models (Group C/D) use rolling 3y/6m/6m (purge + 5d embargo) on weekly signal dates; test period 2019-07..2025-12 stitched into one continuous engine backtest per model. Group E uses fixed C3 alpha; targets are continuous weights while engine fills differ (lots/limits/suspension/costs). See `matrix/group_*.json`, `matrix/walkforward/`.

## 4. Attribution

| Model | Net total | EW benchmark | Net alpha | Est gross alpha | Costs (CNY) | Cost drag ann | Cash drag opp | Unfilled count | Unfilled opp proxy | Delist P&L | Factor sum | Specific residual |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| B1_min_float_cap_remediated | 115.93% | 71.27% | 44.66% | 60.52% | 211,467 | 1.59% | -0.72% | 1469 | 104,642 | -1,854,397 | 1.3225554941465025 | 0.03962849506881555 |
| C1_equal_weight | -15.71% | 133.72% | -149.43% | -94.04% | 422,501 | 8.54% | -1.46% | 447 | -36,211 | -171,305 | 1.1574109631282667 | -1.047029668729809 |
| C3_family_equal_weight | -15.71% | 133.72% | -149.43% | -94.04% | 422,501 | 8.54% | -1.46% | 447 | -36,211 | -171,305 | 1.1574109631282667 | -1.047029668729809 |
| C4_historical_ic_weight | -30.39% | 133.72% | -164.11% | -110.01% | 381,662 | 8.34% | -1.49% | 543 | -31,549 | -201,084 | 1.0739352587487259 | -1.1459593686865512 |
| D2_ridge | 20.32% | 133.72% | -113.40% | -64.94% | 402,113 | 7.47% | 6.21% | 441 | 6,040 | -59,233 | 1.397810072038356 | -0.8810079048528429 |
| E1_equal_weight | -17.01% | 133.72% | -150.73% | -95.72% | 416,424 | 8.48% | 0.88% | 369 | -45,807 | -163,649 | 1.150098807791199 | -1.0608733749261654 |
| E4_minimum_variance | -8.90% | 133.72% | -142.62% | -77.75% | 545,750 | 10.01% | 1.87% | 372 | -20,203 | -2,877 | 1.4294585376604896 | -1.3225446659870157 |
| E7_risk_constrained_alpha | -44.69% | 133.72% | -178.41% | -116.63% | 410,046 | 9.53% | 3.20% | 263 | -47,842 | -106,348 | 0.9493329202408325 | -1.226022748780917 |
| E8_transaction_cost_aware | -44.41% | 133.72% | -178.13% | -116.76% | 415,251 | 9.47% | 3.35% | 189 | -53,047 | -151,863 | 1.0022109065224978 | -1.258977661113244 |

Specific residual is NOT Alpha; reconciliation and factor/style/industry split in `attribution/*.json`.

## 5. Robustness & stress

- Robustness unique runs: 38 (artifact files incl. baseline: 39); design: stratified: full matrix baseline -> representative C3 robustness -> cost/liquidity/risk stress; no test-set cherry-picking.
- RB_positions_: RB_positions_20 cum -28.93% Sharpe -0.0608655512; RB_positions_30 cum -15.71% Sharpe 0.02890805; RB_positions_50 cum 0.88% Sharpe 0.130616318; RB_positions_100 cum 11.04% Sharpe 0.1889775534; RB_positions_200 cum 24.52% Sharpe 0.2730192199; RB_positions_300 cum 15.93% Sharpe 0.2204745402
- RB_rebalance_: RB_rebalance_weekly cum -15.71% Sharpe 0.02890805; RB_rebalance_biweekly cum 25.15% Sharpe 0.2682073546; RB_rebalance_monthly cum 37.53% Sharpe 0.3281040808; RB_rebalance_quarterly cum 65.16% Sharpe 0.4477956301
- RB_capital_: RB_capital_100000 cum -69.33% Sharpe -1.0290112696; RB_capital_300000 cum -30.14% Sharpe -0.1243723856; RB_capital_500000 cum -22.26% Sharpe -0.033223848; RB_capital_1000000 cum -16.16% Sharpe 0.0254695516; RB_capital_5000000 cum -16.51% Sharpe 0.0314775122; RB_capital_10000000 cum -15.12% Sharpe 0.0419050487
- RB_slippage_: RB_slippage_5bps cum -15.71% Sharpe 0.02890805; RB_slippage_10bps cum -31.63% Sharpe -0.0999102962; RB_slippage_20bps cum -55.88% Sharpe -0.3730130393; RB_slippage_30bps cum -72.63% Sharpe -0.6730508793; RB_slippage_50bps cum -88.94% Sharpe -1.2848905354; RB_slippage_100bps cum -98.19% Sharpe -2.9052785401
- RB_doubled_costs: RB_doubled_costs cum -51.02% Sharpe -0.307287119
- RB_B1_float_delay_: RB_B1_float_delay_1d cum 122.82% Sharpe 0.4337884793; RB_B1_float_delay_5d cum 91.79% Sharpe 0.3801046815; RB_B1_float_delay_20d cum 48.51% Sharpe 0.2884350255
- RB_rank_perturbation_: RB_rank_perturbation_0 cum -15.13% Sharpe 0.0335096138; RB_rank_perturbation_1 cum -3.62% Sharpe 0.1096994478; RB_rank_perturbation_2 cum -23.56% Sharpe -0.0357646792
- RB_factor_random_failure: RB_factor_random_failure_10pct cum -25.89% Sharpe -0.0540587487
- RB_universe_missing: RB_universe_missing_10pct cum -4.12% Sharpe 0.1066587418

Extreme windows: 2016-01_selloff strategy - vs EW -; 2018-10_selloff strategy - vs EW -; 2020-02_03_covid strategy 7.32% vs EW 6.18%; 2024-01_02_microcap_crash strategy -17.19% vs EW -13.20%; 2024-09_rally strategy 45.08% vs EW 34.09%; 2025-04_tariff strategy -0.08% vs EW -3.39%
Sell-delay price-impact diagnostic (trade-level, not NAV overlay): delay=3d weighted_impact=0.0020095278426203534 sum_pnl=336689.3711899907; delay=5d weighted_impact=0.0021359283886630237 sum_pnl=357867.3411899905; delay=10d weighted_impact=0.003112635350308527 sum_pnl=521511.1811899908
B1 full-period extreme windows: 2016-01_selloff -21.55% vs EW -22.91%; 2018-10_selloff 12.90% vs EW -6.01%; 2020-02_03_covid 10.39% vs EW 6.18%; 2024-01_02_microcap_crash -26.33% vs EW -13.20%; 2024-09_rally 25.75% vs EW 34.09%; 2025-04_tariff 0.21% vs EW -3.39%
Consecutive limit-down scenario (model): {"description": "Model scenario: equity market falls -10% on 3 consecutive days; no forced liquidation modelled; beta-scaled first-order shock.", "estimated_nav_shock": -0.2548594560308668, "market_shock_3d": -0.2709999999999999, "note": "This is a first-order beta scenario, NOT an engine backtest; forced-no-sell overlay is the trade-replay stress.", "strategy_beta_to_ew": 0.9404407971618703}

## 6. Shadow forward validation

- Latest warehouse bar `2026-12-23`; signal `2026-12-23` -> target `2026-12-24`; generated_at `2026-12-28T02:27:26+00:00`; provenance class **backfilled_post_target**; true prospective count **0**.
- Candidates: {"cost_optimized_multi_factor_30": "written", "family_equal_multi_factor_30": "written", "float_cap_30": "written", "float_cap_50": "written", "low_amount_30": "written", "random_benchmark_30": "written", "ridge_multi_factor_30": "written", "risk_constrained_multi_factor_30": "written"}
- No true prospective prediction exists yet; historical replay/backfilled records are NOT independent forward evidence. See `artifacts/research/phase3_5/shadow/report.md` and `docs/FORWARD_VALIDATION.md`.

## 7. Model registry

- Registered records: 40 (statuses: {"experimental": 31, "rejected": 1, "shadow": 8}). No auto-promotion; B1 pre-remediation rejected; shadow candidates explicit.

## 8. Runtime & experiment count

- Matrix run artifacts: 31; revalidation runs: 18; robustness run files (incl. baseline): 39; robustness unique variants: 38; shadow prediction files: 8; factor screening factor evaluations: 64; **total deterministic run artifacts ≈ 160**.
- Runtime artifacts: {"cd_runtime.json": {"elapsed_seconds": 294.48, "groups": ["C", "D"]}, "e_runtime.json": {"elapsed_seconds": 44.19}}; robustness elapsed: 0.08s; screening elapsed: 836.75s (recorded before audit; audit additional).

## 9. Independent review conclusion

- Reviewer: fresh-context read-only subagent (general-purpose, separate context, no file writes); post-fix verification by implementer
- Conclusion: No unresolved P0/P1 issues after fixes. Independent review found one substantive P0 (risk-model market/reference parameterization) and four P1 issues (Ledoit-Wolf rho_hat bug, industry-data documentation error, attribution reconciliation opacity, flawed stress overlay); all were fixed and affected risk cache, Group E, attribution, shadow, robustness stress, registry, report and docs regenerated. Historical results remain exploratory and not investment advice.
- P0 issues: [{"evidence": "intercept + omitted reference industry dummy gave market mean +0.045/week, max +0.459 on 2016-07-15; B1 attribution market +22.69 vs industry -22.00.", "files": ["src/quantlab/risk/factor_risk.py", "src/quantlab/risk/exposures.py"], "fix_applied": "Market factor = cross-sectional EW mean weekly return; styles + relative industry returns (reference sector 0, explicit unknown dummy) from excess returns without intercept; all CSRC sectors deterministic; risk cache/factor history recomputed; Group E/attribution/shadow rerun; post-fix market mean 0.00166/week std 0.0331; B1 attribution market 0.978 style 0.631 industry -0.286.", "id": "P0-1", "title": "Factor-return regression parameterization made 'market' factor the omitted small reference sector group, not the market"}]
- P1 issues: [{"files": ["src/quantlab/risk/covariance.py"], "fix_applied": "Full (k,k) rho_hat formula; direct nested-loop reference test; risk cache/E/attribution rerun.", "id": "P1-1", "title": "Ledoit-Wolf constant-correlation rho_hat broadcasting bug weakened shrinkage"}, {"files": ["src/quantlab/risk/exposures.py", "docs/RISK_MODEL.md", "docs/RETURN_ATTRIBUTION.md", "docs/PHASE3_5_RESULTS.md", "report"], "fix_applied": "Updated to 49 quarterly snapshots from 2015-01-30; 23.7% of all panel symbol-days unknown (mostly pre-listing/unmatched; ~99% listed coverage) with explicit unknown dummy.", "id": "P1-2", "title": "Docs/meta wrongly said industry CSRC snapshots begin 2019"}, {"files": ["scripts/phase35_run_attribution.py", "src/quantlab/report/phase35_html.py", "docs/RETURN_ATTRIBUTION.md"], "fix_applied": "Explicit additive vs compounded reconciliation fields; B1 unattributed_first_week_and_tail_gap -23.0%, initial_day_gap -19.6%, total_reconciliation_gap -42.6%, additivity_error ~2e-15; report note/docs updated.", "id": "P1-3", "title": "Attribution reconciliation opaque (additive sums vs compounded/net; first week excluded not named)"}, {"files": ["scripts/phase35_run_robustness.py", "src/quantlab/report/phase35_html.py", "docs/PHASE3_5_RESULTS.md"], "fix_applied": "Removed flawed NAV overlay; replaced with per-sell delayed-exit price-impact diagnostic (delay 3/5/10d, weighted impact 0.20%/0.21%/0.31%, caveat not NAV/backtest); report/doc updated.", "id": "P1-4", "title": "Legacy forced-no-sell NAV overlay double-counted reinvested proceeds and mislabeled delay horizon"}]
- Fixes applied: null

## 10. 20 core questions

1. **253 只退市股补了多少？** 253/253 全部补到 Tencent 换手率反推的估算日度流通股本（estimated，非官方；437,723 行，质量标签全为 estimated：high 251、medium 1、low 1）。
2. **估算误差多大？** 正常股票掩码测试（n=471293）：中位绝对相对误差 0.174%、P90 1.70%、P95 2.94%、P99 12.06%；截面秩相关中位 0.9995、Top30 重叠 0.9869；尾部20% P95 2.59%；误差 P99 主因是股本变更日。
3. **756.57% 修复后还剩多少？** 最小流通市值策略修复前 756.57% → 修复后 115.93%（年化 24.95% → 8.31%，Sharpe 0.898 → 0.423，MDD -48.34% → -48.40%）；修复后仍持有退市股，结算亏损 -1,854,397 元。剩余收益不等于 Alpha。
4. **318.73% 受影响了吗？** 低成交额策略修复前后均为 318.73% / 318.73%（持仓 Jaccard=1.000），覆盖层未改变其选股；该策略本就可持有退市股（退市结算亏损 -150,321 元），因此不存在同一流通股本缺失偏差，但仍有退市/成本/流动性风险。
5. **61 个因子有多少通过数据审计？** 注册表实际 64 个因子（其中 1 个 data_availability=unavailable 的 free_float_market_cap 无法计算）；筛选状态 valid 58；Bias Audit 级别计数 {"FAIL": 4, "WARNING": 60}；被禁止进入正式候选Alpha 4 个（free_float_market_cap, turnover_mean_20, turnover_mean_60, zero_volume_ratio_20）。
6. **多少因子有独立预测力？** 筛选 valid 且 |5d RankIC|>0.005 的因子 58 个；但约 10 组同公式多窗口（momentum/reversal/volatility/amount_mean/ma_bias/volume_ratio/amihud/max_drawdown/suspension_days/turnover_mean）与 11 个家族高度重复；基于相关矩阵的近似增量 IC 中 |incremental|>0.005 仅 30/64（且为全样本近似，非因果）。13 个 Walk-Forward 训练窗口各选 7–11 个（合计仅 25 个不同因子，最高频 recent_missing_ratio / volume_ratio_20 13/13），方向上以反转/低流动性/低上行波动/缺失风险为主，但测试期未产生稳健独立 Alpha。
7. **多因子比单因子好吗？** 测试期（2019-07..2025-12）C3家族等权累计 -15.71% / Sharpe 0.029；单因子低成交额全期(2016-2025) 318.73% / Sharpe 0.798；不可直接同时期比较；同测试期A/B基准与多因子对照见总表。多因子未显示出稳定、稳健超过单因子的证据。
8. **IC 加权比等权好吗？** C4历史IC权重 -30.39% / Sharpe -0.094，C5历史ICIR 30.49% / 0.295，对比 C1等权 -15.71% / 0.029、C2等秩 -42.17% / -0.233；未观察到 IC 加权稳定优于简单等权。
9. **Ridge 比简单组合好吗？** D2 Ridge 20.32% / Sharpe 0.246，Linear 19.73% / 0.244；对比 C3 -15.71% / 0.029。若未稳健改进则按预先规则记录，不强制保留为正式Alpha。
10. **LightGBM 有增量吗？** D5 LightGBM 5.03% / Sharpe 0.168，对比 D2 Ridge 20.32% / 0.246；LightGBM 是否可用与特征重要性见第 8、模型对比表。结论以净值与风险调整后是否稳健改善为准，当前未见稳定显著增量。
11. **风险模型能解释风险吗？** 风险模型为轻量级周频风格因子模型 Sigma=XFX^T+D（非商业Barra）；market 为截面等权市场收益，风格+行业(含 unknown 哑变量，参考行业省略)相对收益回归识别；归因因子贡献占比与特定风险占比见第 18、19 节及 attribution.json；特定残差是未解释收益，不是 Alpha；行业为 2015-01 起季度 PIT 快照，缺失用 unknown 披露（全样本 symbol-day 缺分类约 23.7%，含上市前行）。
12. **优化能降低回撤吗？** 固定Alpha C3 下：E1等权 MDD -63.15%；E4最小方差 MDD -51.27%；E5均值方差 -72.54%；E6风险平价 -54.21%；E7风险约束 -69.94%；E8成本感知 -71.20%。是否降低取决于方法与约束；见第 21 节。
13. **成本约束改善净收益了吗？** E8成本感知累计 -44.41% / Sharpe -0.171 vs E1等权 -17.01% / 0.016；成本归因显示佣金/印花税/滑点与换手拖累显著，见第 20 节。
14. **哪个模型跨年最稳定？** 按分年度收益/年度RankIC一致性见第 4、12 节；C3 窗口内 RankIC 与正收益年数见总表；无任何模型在所有年份稳定为正，2016-2025为探索性。
15. **有明显过拟合吗？** 存在显著探索性风险：2016-2025 已被反复查看、因子库/窗口/模型参数经过多轮研究；Walk-Forward 训练窗口内做因子选择/方向/缩放，但测试期与历史研究重叠；未看到可被证明的稳健样本外超额。
16. **10万/30万/100万资金结果？** 资金压力（ADV 10%参与率上限模型）：10万累计 -69.33% / Sharpe -1.029；30万 -30.14% / -0.124；100万 -16.16% / 0.025；小资金受最低佣金影响、大资金受流动性参与约束影响，详见第 23 节。
17. **真实前瞻生成了吗？** 真实前瞻 = 0。This generation ran at real wall-clock generated_at; because the latest legal bar is 2026-12-23 and target 2026-12-24 open already passed before generation, the record is classified backfilled_post_target and does NOT count as true prospective evidence.
18. **最大研究限制？** 2016-2025 已反复查看且无纯净保留集；253只退市股流通股本为 Tencent 估算（estimate≠official）；Sina 股本生效日早于公告日带来PIT风险；SH/BJ ST、历史涨跌停、自由流通股本、公告日等数据缺口；结果仅为探索性历史模拟。
19. **哪些模型值得观察？** 低成交额多因子/家族等权组合（C3）与成本感知优化（E8）可在下一阶段真实前瞻中观察；最小流通市值（修复后）作为数据诊断基准；任何模型需通过 Bias Audit、预注册前瞻与成本/流动性复核后才能提升状态。
20. **Phase 4 AI 研究智能体需要什么能力？** 自动运行数据审计/Bias Audit 并硬性拒绝带偏误因子；严格 PIT/预注册 walk-forward 与 holdout 管理；模型注册表版本冻结与不可自动晋级；自动记录所有失败/探索实验；数据缺口登记与只读数据边界；多智能体分工（数据修复/研究/风控/组合/审阅）与可复现实验编排。

## 11. Known limitations / unfinished

- 2016–2025 exploratory only; no pristine holdout; true prospective = 0.
- 253 delisted float shares are Tencent-estimated (not official); Sina effective-date PIT risk; SH/BJ historical ST unavailable; industry CSRC quarterly snapshots start 2015-01-30 with ~23.7% symbol-days unknown (explicit unknown dummy); free float/limit prices/opening auction volume/impact calibration unavailable.
- Optimization target-vs-fill deviation and non-convex position count heuristic documented; report is historical research only, not investment advice.
