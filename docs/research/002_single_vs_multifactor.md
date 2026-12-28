# Research 002 — Why might simple single factor beat ML multi-factor?

**Research ID**: `study_002_single_vs_multifactor` · version 1 · plan_hash `70dcb72b42b9f2e0` · spec `configs/research/002_single_vs_multifactor.yaml`
**Data version**: `dv_2718f96460ed` · **Aligned test window**: signals 2019-07-05..2025-12-26 (333 weeks), execution 2019-07-08..2025-12-31 · **Stage**: **EXPLORATORY** (window already viewed in Phase 3.5; no pristine holdout).
**Execution**: registered → standard Phase 4 DAG workflow; 27 recorded attempts / 27 engine runs (10 engine models × after-cost + gross 0x + 2 truncation tests + 4 seed robustness runs + 1 bias reference), 107.5–108s fresh run, peak RSS ~14.9 GB (cached resume 24–29s). Artifacts: `artifacts/research/phase4/study_002_single_vs_multifactor/` (report/report.html, report.md, report.json, backtest.json, factor_analysis.json, risk_analysis.json, attribution.json, robustness.json, statistical_validation.json, quality_gate.json, independent_review.json, runs/).

## 1. Question & design (strict alignment)
Question: under **strictly identical** period, capital (1,000,000 CNY), universe, trading rules (next-open, board lots, T+1, costs, limits/suspension, delist settlement), weekly rebalance dates (first signal 2019-07-05, first execution 2019-07-08), and benchmark definitions, does a simple single factor beat multi-factor/ML? All 12 models:

1. `csi500_price_index` — official CSI500 **price index** (excludes dividends).
2. `theoretical_EW` — independent fractional-share gross EW total return (cross-validated vs engine benchmark; PASS).
3. `tradable_EW` — engine equal_weight_all @1M, lots/costs (cash 98.1% — cash-constrained, audited; not market EW).
4. `random_top30` — random seed 0 (+ seeds 1–3 robustness).
5. `style_matched_random` — matched_random nearest on market_cap, industry, amount_mean_20, volatility_20; target amount; max_distance 0.25; seed 0 (+ seed 1).
6. `low_amount` — lowest `amount_mean_20` Top30 weekly.
7. `min_total_cap` — smallest total market cap Top30 (includes delisted names).
8. `min_float_cap_remediated` — smallest float cap Top30 using estimated `rem_phase35_v1` overlay for 253 delisted SH/SZ.
9. `factor_equal_weight_C1` — cached Phase 3.5 walk-forward test scores (rolling 3y train/6m valid/6m test, purge + 5d embargo).
10. `icir_weight_C5` — cached walk-forward historical-ICIR-weight scores.
11. `ridge_D2` — cached walk-forward Ridge multi-factor model (5d excess-return label, style/cap/liquidity/market-state features).
12. `lightgbm_D5` — cached walk-forward LightGBM (same features/label).

Every engine model run both **after-cost (1x)** and **tradable gross (cost_multiplier=0)**; theoretical frictionless top30 (fractional, execution-aware next-open 5d forward return) is computed separately for decomposition. No cross-period comparison (e.g., 10y single factor vs 6.5y ML) is used.

## 2. Results — aligned 2019-07..2025-12

| Rank | Model | Cum | Ann | Vol | Sharpe | Max DD | Excess ann vs EW | IR vs EW | Turnover/yr | Costs (CNY) | Avg cash | Avg positions |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | **low_amount** | **+235.03%** | 21.34% | 21.33% | 1.031 | −35.62% | +5.68% | 0.515 | 19.1 | 260,144 | 1.65% | 30.3 |
| 2 | style_matched_random | +156.32% | 16.25% | 24.84% | 0.750 | −38.30% | +2.33% | 0.231 | 60.6 | 666,847 | 1.77% | 29.4 |
| 3 | theoretical_EW | +127.96% | 14.09% | 23.25% | 0.706 | −32.30% | 0 | — | — | — | — | — |
| 4 | min_float_cap_remediated | +67.66% | 8.62% | 27.82% | 0.451 | −48.27% | −3.75% | −0.258 | 12.0 | 120,182 | 2.69% | 30.5 |
| 5 | csi500_price_index (price index) | +48.46% | 6.52%* | 22.51% | 0.404* | −41.81% | — | — | — | — | — | — |
| 6 | icir_weight_C5 | +30.49% | 4.35% | 25.66% | 0.307 | −46.32% | −8.43% | −0.607 | 74.2 | 558,447 | 3.90% | 30.0 |
| 7 | ridge_D2 | +20.32% | 3.00% | 27.84% | 0.254 | −56.86% | −9.25% | −0.626 | 62.0 | 402,113 | 5.42% | 29.6 |
| 8 | lightgbm_D5 | +5.03% | 0.79% | 27.72% | 0.184 | −61.77% | −11.20% | −0.711 | 62.8 | 386,061 | 10.14% | 28.5 |
| 9 | random_top30 | −1.21% | −0.19% | 22.99% | 0.128 | −53.36% | −13.37% | −1.776 | 100.2 | 670,426 | 4.21% | 29.8 |
| 10 | tradable_EW | −0.76% | −0.12% | 0.51% | −0.200 | −1.90% | −16.41% | −0.717 | 0.2 | 27,597 | 98.11% | 90.8 |
| 11 | factor_equal_weight_C1 | −15.71% | −2.70% | 26.36% | 0.042 | −63.34% | −15.20% | −1.027 | 70.5 | 422,501 | 4.70% | 30.0 |
| 12 | min_total_cap | −31.71% | −5.92% | 26.58% | −0.078 | −68.32% | −18.38% | −1.117 | 11.9 | 83,933 | 2.27% | 30.5 |

*CSI500 price index annualized/Sharpe shown with price-only returns (excludes dividends); not directly comparable to total-return portfolios without disclosure. All annualized returns now use trading-day 252/N convention in `series_metrics` (consistent with engine metrics). Note `style_matched_random` seed 1 reproduced seed 0 exactly (deterministic nearest matching; seed not affecting picks here).
- **Weak factor / weak IC? NO**: C1/C5 RankIC (0.0640/0.0645; HAC t ~8.4/9.2) and Ridge (0.0503) are not weaker than low_amount (0.0577, t ~5.9); LightGBM (0.0496) similar. min_total_cap/min_float_cap have weaker IC (0.0307/0.0256) and 4 drift years. ML underperformance is not explained by weak rank IC.
- **Paired weekly HAC vs low_amount (BH-FDR across family)**: tradable_EW −22.1% t −2.34 p 0.019 q 0.043; random −19.4% t −3.55 p 0.0004 q 0.0035; style-matched random −4.0% t −1.02 p 0.309 q 0.309 (not significant); min_total_cap −22.6% t −3.17 p 0.0015 q 0.0068; min_float_cap −9.6% t −1.75 p 0.081 q 0.091; C1 −20.4% t −2.75 p 0.0059 q 0.0178; C5 −14.1% t −2.16 p 0.0308 q 0.0555; Ridge −13.9% t −1.75 p 0.080 q 0.091; LightGBM −17.0% t −1.94 p 0.052 q 0.078. **Only C1 among ML models survives BH q<0.05.** low_amount vs engine gross EW weekly active: +6.33%/yr t=1.35 p=0.176 (not significant).
- **IC yearly (aligned)**: C1 0.046 (2019) → 0.082 (2025), always positive; C5 0.052→0.079; Ridge 0.031→0.067; low_amount 0.020→0.067; LightGBM −0.0185 in 2021 (2 direction-drift years, sign consistency 0.714); min_total_cap/min_float_cap sign consistency 0.429 with 4 drift years.
- **Factor/signal correlations**: C1–C5 0.968; min_float_cap–min_total_cap 0.932; C1–Ridge 0.711; C5–Ridge 0.694; low_amount–min_total_cap 0.668; low_amount–min_float_cap 0.659; Ridge–LightGBM 0.565. Mean absolute pairwise signal rank correlation 0.438 — combining factors adds little independent information while raising turnover.
- **Selection churn / overfitting**: 13 walk-forward windows → 13/13 ordered-tuple distinct sets but 12/13 sorted sets, consecutive Jaccard mean 0.634; core factors persistent (recent_missing_ratio & volume_ratio_20 13/13, upside_volatility_20 12/13, amount_volatility_20 10/13); window test RankIC mean 0.064 (C1/C5), 0.050 (Ridge/LGBM), std 0.021–0.039, positive window share 85–100%; C1 and C3 score arrays identical. Churn alone does not explain ML underperformance.
- **Predictive power in untradable names**: caveat — execution-aware fwd is NaN when entry/exit untradable, so eligible-vs-all-finite IC is computable only on finite-return names; gap ≈ 0 for C1/C5/Ridge/LGBM (0.0), low_amount −0.0002, min_float_cap +0.0081. This does not establish untradable leakage; it is not a supported cause. Coverage finite/eligible mean 4,248 names (low_amount 4,221); label analysis uses 332 cutoff-valid weeks (2025-12-26 excluded; engine trades 333 weeks through 2025-12-31).
- **Style exposure**: low_amount sits in extreme low cap (median percentile 6.1%) and low amount (0.4%), vol 19.3%; C1/C5/Ridge/LGBM are near mid cap (48.2%/52.7%/28.7%/37.4%) and mid amount (43.5%/41.2%/31.1%/47.2%), vol 43.5%/33.7%/64.1%/63.1% — different style/vol exposures and turnover.
- **Subperiod stability**: first half 2019-07..2022-09: low_amount +48.3%, style-matched random +36.2%, C1 −32.5%, C5 −16.9%, Ridge −31.5%, LightGBM −37.7%, min_total_cap −33.6%, tradable_EW −0.4%; second half 2022-10..2025-12: low_amount +134.4%, style-matched random +97.8%, C1 +30.8%, C5 +64.7%, Ridge +82.0%, LightGBM +76.9%, min_float_cap +70.5%. ML models deeply negative in first half; low_amount positive both halves (also style-matched random).
- **Random seeds**: random_top30 seed 0 −1.2%, seed 1 +1.1%, seed 2 +68.9%, seed 3 +22.4% (high dispersion; single seed is noisy).

## 3. Decomposition: predictive ability → ranking → target portfolio → theoretical → tradable gross → after-cost

Theoretical frictionless cache-fwd-h5 universe EW cumulative **+147.89%** (ann 15.28%) over 332 cutoff-valid label weeks (engine backtests use 333 weeks through 2025-12-31); this is a different convention from the independent weekly open-to-open theoretical_EW benchmark (+127.96%). Theoretical top30 cumulative uses each model's top30 signals and execution-aware weekly 5d forward returns (no costs/lots); tradable gross = engine with `cost_multiplier=0` (lots/limits/cash/T+1; no fees/slippage); after-cost = standard 1x.

| Model | RankIC | Theoretical top30 cum (332 label weeks) | Tradable gross (0x) cum | After-cost (1x) cum | Ranking vs cache-EW gap | Theoretical→tradable gap* | Cost loss (gross−net) | Total loss (theo−net) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| low_amount | 0.0577 | +252.14% | +294.55% | +235.03% | +104.25% | −42.41%* | +59.52% | +17.12% |
| min_float_cap_remediated | 0.0256 | +300.75% | +87.19% | +67.66% | +152.86% | +213.56% | +19.54% | +233.10% |
| min_total_cap | 0.0307 | +126.15% | −21.91% | −31.71% | −21.74% | +148.06% | +9.80% | +157.86% |
| C1 factor equal weight | 0.0640 | +203.19% | +50.28% | −15.71% | +55.30% | +152.91% | +65.99% | +218.90% |
| C5 ICIR weight | 0.0645 | +211.59% | +126.68% | +30.49% | +63.70% | +84.91% | +96.18% | +181.09% |
| Ridge D2 | 0.0503 | +202.28% | +98.21% | +20.32% | +54.39% | +104.07% | +77.89% | +181.96% |
| LightGBM D5 | 0.0496 | +125.22% | +70.99% | +5.03% | −22.67% | +54.23% | +65.96% | +120.19% |

*cache-fwd-h5 universe EW = +147.89% (332 cutoff-valid label weeks, next-open entry to close t+5) vs independent theoretical_EW benchmark = +127.96% (weekly open-to-open fractional EW). The two conventions are labelled separately. Theoretical→tradable gap mixes holding-window/rebalance-timing/accounting convention differences (e.g., close t+5 vs engine open→next-rebalance-open; independent review recomputed low_amount open→next-signal-open 293.05% vs engine gross 294.55%, close to engine) with lots/limits/cash/suspension frictions; it is NOT a pure execution-constraint loss.


### Why simple single factor beat ML / multi-factor here (evidence-supported vs unsupported)

**Evidence-supported causes**: theoretical→tradable gap (confounded by holding-window convention + lots/limits/cash); higher ML turnover/cost drag (small share of net gap vs ML); objective mismatch; factor correlation & selected-factor instability; direction drift & subperiod instability; style exposure differences.
**Not supported / weak causes**: weak ML rank IC (ML IC comparable/higher); untradable-stock predictive-power leakage (IC gap ~0; finite-return names only); universe coverage differences (~same); cost as main driver vs ML.
1. **Theoretical→tradable gap (evidence-supported but confounded)**: ML scores have good rank IC but cache-fwd-h5 top30 vs engine 0x-gross gaps are C1 +153pp, Ridge +104pp, C5 +85pp, LightGBM +54pp, min_float +214pp, vs low_amount −42pp. The gap includes holding-window/accounting convention differences (cache fwd close t+5 vs engine next-rebalance open) plus lots/limits/cash/suspension; it is not a pure execution-cost estimate. Rank IC over the whole cross-section does not identify Top30 tail behaviour.
2. **Higher ML turnover/cost drag, but not the main driver vs ML**: C1 70.5×/yr (cost loss 66.0pp, costs 422.5k CNY), C5 74.2× (96.2pp, 558.4k), Ridge 62.0× (77.9pp, 402.1k), LightGBM 62.8× (66.0pp, 386.1k), vs low_amount 19.1× (59.5pp, 260.1k). Cost difference explains only ~3–18% of low_amount's net advantage vs ML (most gross advantage already exists at 0x cost); against style-matched random, low_amount gross 294.6% is lower than style-matched gross 312.7%, so cost is key for that control.
3. **Objective mismatch (evidence-supported)**: Ridge/LightGBM are trained on 5d excess-return MSE, while the portfolio objective is Top30 equal-weight after costs. Their rank IC (0.050–0.065) is similar/higher than low_amount (0.058), yet Top30 theoretical returns are lower (C1 +203%, C5 +212%, Ridge +202%, LGBM +125% vs low_amount +252%) — ranking quality does not translate to tail/top30 portfolio return.
4. **Correlated factors / selected-factor instability (weak-factor dilution is NOT supported by IC here)**: signal correlations C1–C5 0.968, Ridge–C1 0.711, C5–Ridge 0.694; mean |corr| 0.438; 13/13 ordered-tuple distinct sets but sorted 12/13, consecutive Jaccard 0.634, core factors persistent. min_total_cap/min_float_cap have weaker IC (0.031/0.026), 4 drift years, and large theoretical→tradable gaps.
5. **Direction drift / instability (evidence-supported)**: LightGBM yearly RankIC flips negative in 2021 (2-year drift; sign consistency 0.714); min_total_cap/min_float_cap positive in only 3/7 years (sign consistency 0.429). First-half 2019–2022 ML models lost 17–38% while low_amount gained +48%.
6. **Style exposure change (evidence-supported)**: low_amount is deep small-cap/low-amount (cap pct 6.1%, amount pct 0.4%, vol 19.3%); ML/multi-factor scores sit mid-cap/mid-amount with much higher volatility exposure (vol pct 33.7–64.1%). Their excess return vs EW is negative (C1 −15.20%, C5 −8.43%, Ridge −9.25%, LGBM −11.20%/yr).
7. **Not supported causes**: weak factor dilution (ML IC 0.049–0.064 vs low_amount 0.057, comparable/higher); untradable-stock predictive power (eligible-vs-all-finite IC gap 0.0 for C1/C5/Ridge/LGBM; low_amount −0.0002); universe coverage differences (aligned finite eligible names 4,248 vs low_amount 4,221). min_float_cap has +0.0081 IC gap (part of its IC in filtered names).
8. **Benchmark conventions**: CSI500 price index +48.46% (first-open entry incl. first-day return) excludes dividends; theoretical EW total return +127.96%; tradable EW at 1M with lots is 98.1% cash and −0.76% (study audit FAIL — cash-constrained reference, NOT a market benchmark; disclosed in report §7 and gate evidence). Comparing single-factor 10y +318.7% against ML 6.5y is invalid; this study aligns everything to 2019-07..2025-12.

## 4. Quality gate & status
- Quality gate **WARNING**, formal_alpha_allowed=false (formal Alpha requires overall PASS + prospective), exploratory_allowed=true; 11 PASS / 9 WARNING (selection, data_snooping, overfitting, benchmark_validity (tradable EW audit FAIL disclosed), liquidity, capacity, missing_data, multiple_testing, holdout_used_check); all 10 engine model series + tradable EW audited; look-ahead truncation tests PASS for low_amount and C5 (diff 0.0).
- All 27 attempts recorded vs budget 40; negative models retained (C1, min_total_cap, random_top30, tradable_EW); data_version/input_hash recorded per run; cutoff-valid label analyses exclude post-cutoff 2025-12-26 signal.
- Independent review (`independent_review.json` / report §22): **INCONCLUSIVE** (independent context, reviewer `independent-review-subagent-002`); P1/P2 findings fixed and artifacts regenerated: conclusion revised to distinguish descriptive result from causal/statistical claim, BH-FDR added (only C1 survives q<0.05), style-matched random insignificance prominent, theoretical→tradable gap relabelled/qualified, two EW conventions labelled, cutoff-valid labels, all attempts/truncation tests recorded.
- Answers: descriptive result is that low_amount (+235.03%) beat ML models on cumulative return in this aligned, viewed window; however this is not a universal or statistically robust "simple factor beats ML" finding: style-matched random (+156.32%) is statistically indistinguishable (p=0.309), min_total_cap (−31.71%) loses to all ML, only C1 survives BH-FDR q<0.05 among ML comparisons, and cost difference explains only ~3–18% of low_amount's net advantage vs ML. Evidence-supported differences: objective mismatch, signal correlation, direction drift/subperiod instability, style exposure differences, and theoretical→tradable gap (confounded by holding-window convention + frictions). Not supported: weak ML IC, untradable-stock leakage, coverage differences, cost as main driver vs ML. All exploratory; true prospective records still 0.

## 5. Reproduce
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab research validate --config configs/research/002_single_vs_multifactor.yaml --json
uv run quantlab research register --config configs/research/002_single_vs_multifactor.yaml --json
uv run quantlab research run --study-id study_002_single_vs_multifactor --json
uv run quantlab research status --id study_002_single_vs_multifactor --json
uv run quantlab research reproduce --id study_002_single_vs_multifactor --json
uv run quantlab research report --study-id study_002_single_vs_multifactor --json
```
