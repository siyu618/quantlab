# Research 001 — Does the A-share low-amount strategy have independent Alpha?

**Research ID**: `study_001_low_amount` · version 1 · plan_hash `5993849ec9c5525c` · spec `configs/research/001_low_amount.yaml`
**Data version**: `dv_2718f96460ed` · **Data cutoff**: 2025-12-31 · **Stage**: **EXPLORATORY** (2016–2025 and 2019-07..2025-12 were both already viewed in Phases 2–3.5; no pristine holdout).
**Execution**: registered → standard Phase 4 DAG workflow (`data_audit → universe → factor_analysis → bias_audit → portfolio_construction → backtest → risk_analysis → attribution → robustness → statistical_validation → quality_gate → independent_review → report → memory`), 66 recorded attempts / 65 unique engine runs (22 core A–G × 2 periods + 2 truncation + 42 robustness including G seeds 1/2), 217–224s fresh run, peak RSS ~13.0–13.3 GB (single Apple Silicon Mac, 36GB; cached resume 60s).
**Artifacts**: `artifacts/research/phase4/study_001_low_amount/` (`backtest.json`, `factor_analysis.json`, `bias_audit.json`, `risk_analysis.json`, `attribution.json`, `robustness.json`, `statistical_validation.json`, `quality_gate.json`, `independent_review.json`, `report/report.html`, `report.md`, `report.json`, `runs/*.json`).

## 1. Question, hypotheses, null
- **Question**: Does the A-share low-amount (lowest `amount_mean_20` Top30 weekly) strategy's 2016–2025 cumulative **+318.73%** represent independent Alpha, or mainly small-cap/industry/liquidity/style exposure, regime concentration and cost/capacity fragility?
- **H1** independent predictive power after controlling total/float cap, industry, volatility, momentum, reversal.
- **H2** mainly small-cap exposure. **H3** liquidity risk premium. **H4** concentrated in few regimes. **H5** decays under realistic costs/constraints.
- **H0 Null**: after controlling size/industry/style, residual RankIC is zero and relative to matched random there is no incremental return.
- **Direction note**: the strategy is long low amount (ascending), so a negative RankIC for `amount_mean_20` is sign-favorable (low amount predicts higher forward returns). The factor registry metadata `higher_is_better=True` is generic; this study orients the factor ascending.
- **Pre-registered acceptance/rejection**: H1 only if residual IC keeps sign with |HAC t|≥2 AND E beats EW and matched random on common universe in BOTH full and aligned periods; formal Alpha requires quality gate pass + prospective validation (not expected for exploratory history). All results are exploratory regardless of profitability.

## 2. Data quality & universe
- Warehouse `dv_2718f96460ed`; `stock_bars` 12,037,296 rows / 5,842 symbols; weekly factor cache 511 signal dates × 5,565 SH/SZ symbols; aligned window 333 weekly signals (2019-07-05..2025-12-26), execution 2019-07-08..2025-12-31.
- Universe: SH+SZ reference (`stock_list` + `delistings`), `min_listing_days=250`, known ST excluded (legacy SZ only), suspended/zero-volume excluded, delisted settled at last close, research mode keeps ST-unknown. Average eligible names in aligned period reported in `universe.json`.
- **Look-ahead truncation test**: rerun A with `end_date=2024-12-31`; overlapping daily NAV 2016–2024 identical to full run (`max_abs_nav_diff=0.0`, passed).
- **Known gaps/limitations**: 2016–2025 history viewed; SH/BJ ST unknown; industry_csrc PIT snapshots exist from 2015-01-30 (49 quarterly snapshots; known coverage among eligible ~99%, unknown ~0.1%; category codes change PIT); float shares for 2016+ delisted SH/SZ are Tencent turnover-implied estimates (`rem_phase35_v1`, never official); historical limit prices, opening-auction volume, delisting announcement dates, calibrated impact unavailable; true prospective shadow count = 0.
- Phase 3.5 factor bias audit for `amount_mean_20`: not barred, WARNING (data snooping/corporate action notes; delisting PASS etc.).

## 3. Experiment design (A–L)
Frozen base config: 1,000,000 CNY, Top30 equal weight, weekly rebalance, max_weight 10%, cash_buffer 1%, commission 3bp min 5 CNY, historical stamp/transfer fee, 5bp slippage, board lots, T+1, theoretical limit model, research universe, delist settle last close; all variants share rules/costs except stated overrides. Neutralisation = per-date cross-sectional rank-OLS (then-known data only).
- **A** original low-amount (`amount_mean_20`, Top30 weekly).
- **B** total-cap neutralised (`log_market_cap`). **C** float-cap neutralised (`log_float_market_cap`). **D** industry neutralised (CSRC PIT dummies incl. unknown). **E** total-cap + industry neutralised. **F** volatility + momentum + reversal controls. **F2** all controls (cap+industry+vol+mom+rev).
- **A_common_universe** = raw amount masked to E coverage (identical sample; E cover matched all eligible names, so equals A in practice).
- **G** cap+industry matched random (nearest, max_distance 0.25, seed 0; seeds 1/2 robustness give identical picks/results due deterministic nearest matching); `random_top30` seed 0; `tradable_ew` (equal_weight_all @1M, lots/costs — study audit FAIL cash proxy 98% cash, disclosed reference, NOT a market benchmark).
- **H** quantile group returns (10 groups) & RankIC/ICIR/HAC for windows 5/10/20/60; **I** low-amount × small-cap double sort (theoretical 5×5/10×10 + engine 10×10 cell(1,1)); **J** liquidity constraints (min_avg_amount_20 5M/20M/50M; ADV20 participation caps 2%/5%/10%); **K** capital 10万/30万/100万/500万/1000万/5000万/1亿; **L** cost multiplier 0x/0.5x/1x/2x/3x. Plus TopN 30/50/100/200 and weekly/biweekly/monthly. Staged univariate sensitivity (not Cartesian); all cells retained.
- Benchmarks: theoretical EW (fractional shares, zero costs/lots; independent implementation cross-validated vs engine `benchmark_ew_nav`: full status PASS, cum diff 1.08%, mean abs daily diff 3.2e-6, corr 0.9999965; aligned PASS); CSI300/500/1000/2000 price indices (exclude dividends; first-trading-day open entry matching engine, includes first-day return); tradable EW audited FAIL as market benchmark (cash 97.9% due to 1M + 100-share lots); cash 0%.

## 4. Core results (both periods)

| Variant | Full 2016–2025 Cum | Ann | Vol | Sharpe | MDD | Excess ann vs EW | IR | Aligned 2019-07..2025-12 Cum | Ann | Sharpe | MDD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A low amount | **+318.73%** | 16.03% | 21.53% | 0.798 | −46.10% | +9.35% | 0.879 | **+235.03%** | 21.30% | 1.014 | −35.6% |
| B total-cap neutral | +93.41% | 7.10% | 18.2% | 0.467 | −35.6% | +0.70% | 0.061 | +103.30% | 12.0% | 0.731 | −23.3% |
| C float-cap neutral | +148.86% | 9.9% | 18.0% | 0.616 | −36.2% | +3.28% | 0.281 | +163.2% | 16.7% | 0.982 | −19.1% |
| D industry neutral | +201.4% | 12.1% | 24.0% | 0.598 | −45.1% | +6.53% | 0.610 | +131.1% | 14.3% | 0.677 | −45.0% |
| E cap+industry neutral | +99.36% | 7.4% | 19.0% | 0.472 | −36.2% | +0.11% | 0.108 | +97.60% | 11.5% | 0.676 | −25.6% |
| F vol+mom+rev control | −52.9% | −7.5% | 24.9% | −0.187 | −78.6% | −12.4% | −1.08 | −21.2% | −3.7% | −0.033 | −60.6% |
| F2 all controls | −16.6% | −1.9% | 21.8% | 0.023 | −48.8% | −7.3% | −0.747 | +14.4% | 2.2% | 0.207 | −37.6% |
| G cap+industry matched random | +37.65% | 3.4% | 27.1% | 0.259 | −57.0% | −0.66% | −0.066 | +137.65% | 15.2% | 0.650 | −40.8% |
| random Top30 (seed 0) | −68.16% | −11.2% | 23.1% | −0.396 | −80.8% | −16.9% | −2.33 | −1.2% | −0.2% | 0.107 | −53.4% |
| Theoretical EW benchmark | 56.93% | 4.78% | 24.64% | 0.314 | -48.35% | 0 | — | 127.96% | 14.08% | 0.683 | -32.3% |
| CSI500 price index | -1.97% | -0.21% | 22.51% | 0.104 | -43.13% | — | — | 48.46% | — | — | — |
| CSI300 price index | 24.27% | 2.28% | 18.99% | 0.214 | -45.60% | — | — | 19.46% | — | — | — |
| CSI1000 price index | -28.33% | -3.40% | 24.93% | -0.013 | -57.26% | — | — | 40.39% | — | — | — |

- A vs EW weekly active HAC: full +9.4%/yr, t=2.59 (p=0.0095); aligned +6.3%/yr, t=1.35 (p=0.176) — significance weakens in aligned period.
- Paired weekly differences vs A (HAC t): B −8.99%/yr t=−2.07 (p=0.038, BH q=0.049); C −6.82% t=−1.53; D −2.60% t=−0.90; E −8.66% t=−2.18 (p=0.029, q=0.044); F −21.15% t=−5.44; F2 −16.70% t=−3.98; G matched random −9.70% t=−2.63 (p=0.0086, q=0.017); random −26.18% t=−6.32. Aligned: E −9.46% t=−1.75 (p=0.080); G −4.74% t=−1.00 (p=0.318) — aligned difference not significant, but G does not replicate A's excess (G 137.65% vs A 235.03%).
- **RankIC (weekly, 5d execution-aware forward return, oriented as raw amount so negative = low-amount predicts higher return; 510 label-valid dates after excluding post-cutoff 2025-12-26)**: amount_mean_5 −0.0675 (HAC t −8.95), amount_mean_10 −0.0642 (t −8.56), amount_mean_20 −0.0588 (t −7.90, ICIR −0.405), amount_mean_60 −0.0476 (t −6.58). Horizon 5 only is cached in Phase 3.5 factor cache; h1/10/20 marked unavailable (not fabricated). Engine backtests still use 511 full-period weeks / 333 aligned weeks; label analyses exclude the last signal (explicit cutoff note).
- **Residual RankIC after neutralisation** (E cap+industry): −0.0498 full (ICIR −0.413, HAC t −8.67), aligned −0.0448 (t −5.94); B/C/D similarly strong negative; F vol+mom+rev −0.0310 (t −4.28), aligned −0.0293 (t −3.18); F2 −0.0168 (t −4.87) full / −0.0100 (t −2.44) aligned. Statistical rank predictive power survives controls, but long-only Top30 portfolio results show it does not translate into robust tradable independent Alpha: E changes exposure to large caps (median cap percentile 73.3% vs A 10.0%), F/F2 are negative, and E underperforms EW in the aligned period.
- **Quantile groups (10 groups, theoretical frictionless)**: full-group cumulative returns (low→high amount) 512.7%, 456.7%, 349.9%, 219.8%, 151.5%, 92.3%, 37.0%, 2.5%, −40.5%, −47.9%; monotonicity Spearman −0.208 (negative = low amount group higher); group1−group10 +0.474%/week, HAC t=3.64 (p=0.00027); aligned cumulative groups 348.5%, 373.4%, 309.8%, 235.0%, 190.7%, 163.9%, 100.1%, 59.7%, 13.5%, 0.6%, group1−10 t=2.44 (p=0.0148).
- **Double sort low-amount × small-cap**: theoretical 5×5 cell(0,0) cumulative 786.3% full / 484.2% aligned vs low-amount/high-cap cell(0,last) 39.8% / 18.1% — small-cap is a major driver; engine 10×10 cell(1,1) full +402.8% / aligned +328.5%.
- **Factor rank correlations**: amount_mean_20 vs log_market_cap +0.636, vs log_float_market_cap +0.627, vs volatility_20 +0.445, vs turnover_mean_20 +0.418; momentum_20 vs reversal_20 −1.0. High size correlation explains much of A's return.
- **Exposures (full)**: A low amount median percentile vs universe: cap 10.0% (p10 3%, p90 21.6%), float cap 13.3%, amount 0.4%, vol 19.7%, momentum 46.3%, reversal 53.7%. E cap+industry neutral: cap 73.3%, float cap 65.5%, amount 9.1%, vol 13.4%. Industry weights in `risk_analysis.json` / report §15 (PIT 2019+; earlier unknown).
- **Attribution (full, approximate weekly cross-sectional regression)**: summed contributions: amount +0.732, log_market_cap +0.874, log_float_market_cap −0.453, industry −0.104, volatility +0.087, momentum/reversal +0.029 each, specific −0.145 vs summed active +1.048 (arithmetic weekly sum; approximate, specific is not Alpha). Exact industry table in report/attribution.json.
- Delisting settlement P&L / dividends / costs per variant in `attribution.json`.

## 5. Robustness (staged univariate sweep, all cells retained)
- **Amount window** (Top30, full/aligned cum): 5d −42.1% / −31.5%; 10d +92.1% / +77.6%; 20d +318.7% / +235.0%; 60d +373.3% / +312.0%.
- **TopN**: 30 +318.7%/+235.0%, 50 +347.5%/+257.6%, 100 +275.1%/+207.4%, 200 +257.1%/+221.4%.
- **Rebalance**: weekly +318.7%/+235.0%, biweekly +334.6%/+281.0%, monthly +300.6%/+317.2% (higher aligned).
- **Liquidity constraints**: min_avg_amount_20 5M full +302.9%; 20M +125.0% full / +153.7% aligned; 50M −6.1% full (filter removes low-amount universe); ADV20 amount-cap participation 2%/5%/10% full +357.3%/+342.4%/+333.1%, aligned 5% +243.1% (open_full base +318.7%); calibrated impact unavailable.
- **Capital sweep** (full, standard costs): 10万 +232.7%, 30万 +289.7%, 100万 +318.7%, 500万 +320.7%, 1000万 +321.7%, 5000万 +322.0%, 1亿 +321.9% (aligned 1000万/1亿 +241.9%/+242.4%); costs rise to 42.1M CNY at 1亿. Open_full model + top30 100-share lots do not bind at 1亿; capacity is **model-conditional**, not real capacity (no calibrated impact/ADV binding without cap).
- **Cost multiplier**: 0x +456.6%, 0.5x +383.8%, 1x +318.7%, 2x +215.8%, 3x +135.9% (full); aligned 0x +294.5% (lots still constrained), 1x +235.0%, 2x +185.1%. Cost drag is material; zero-cost is not frictionless theoretical.
- Negative/failed cells retained: amount_mean_5 full/aligned, min_avg_amount 50M full.
- Rolling full-window 12m/36m (A full, fixed full-window metric): 12m median window return 15.20%, positive share 72.0%, worst window −37.56%, best +131.12%; 36m median 48.98%, positive share 89.4%, worst −16.92%, best +140.75%. Yearly returns: 2017 −19.4%, 2018 −13.8%, 2021 +55.5%, 2025 +64.9% (heatmap report §12).
- **Regime concentration**: returns positive in majority of rolling windows but highly dependent on small-cap/low-liquidity regime; see yearly table/report.

## 6. Answers to the research question
1. **Does low-amount have independent Alpha?** Statistical residual predictive power exists (negative RankIC is sign-favorable because the strategy is long low amount), but robust tradable long-only independent Alpha is not established. Raw low-amount RankIC t −7.90 full / −5.84 aligned; residual RankIC after cap+industry neutralisation remains significant (E t −8.66 full / −5.94 aligned); however: (a) A's +318.73% collapses to +93.4% (B total-cap neutral) / +99.4% (E cap+industry); (b) E's Top30 portfolio shifts to large caps and **underperforms theoretical EW in the aligned 2019-07..2025-12 period** (+97.6% vs +128.0%), and E active vs EW weekly HAC is insignificant (full t=0.25, aligned t=−0.81); (c) controlling volatility/momentum/reversal makes the portfolio negative (F −52.9% full / −21.2% aligned); (d) cap+industry matched random G does **not** replicate A's excess (G +37.7% full / +137.6% aligned vs A +318.7% / +235.0%; A−G paired full t −2.63 p=0.0086 q=0.017, aligned t −1.00 p=0.318), so the size/style decomposition explains the level of A's return but not all of its excess over matched controls; E underperforms EW/G aligned and E active vs EW is insignificant (full t=0.25, aligned t=−0.81). Statistical residual signal exists but does not survive as robust long-only tradable Alpha.
2. **Where did 318.73% come from?** Mainly small-cap/size/low-liquidity exposure (amount vs cap rank corr +0.636; cap exposure median percentile 10%; double sort small-cap + low-amount theoretical 786.3% (10×10 816.3%); cap neutralisation removes ~225pp of cumulative return), style/liquidity and viewed-history regime concentration; costs still allow positive net return 1x–3x, but liquidity filters (min amount 50M) and style controls flip it negative.
3. **Concentrated in few years?** Yearly/rolling see report §12/13; rolling 12m positive 73% but min window deeply negative; results sensitive to regime (small-cap crash years).
4. **Covers costs and capacity?** Costs: 1x +318.7%, 2x +215.8%, 3x +135.9%, 0x +456.6% (lots retained). Capacity: open_full model shows returns robust to 1亿 with only costs rising (model-conditional); under min_avg_amount 50M constraint return turns negative; calibrated impact/auction volume missing → capacity unresolved.
5. **Unresolved risks**: incomplete ST (SH/BJ), estimated float shares overlay, no calibrated impact/limit history, viewed history only, true prospective count 0; industry PIT snapshots exist from 2015 (~99% known coverage).
6. **Worth true forward observation?** Only as an exploratory shadow candidate with strict true-prospective protocol; not formal Alpha.

## 7. Quality gate & independent review
- Quality gate: overall **WARNING**, formal_alpha_allowed=false (formal Alpha requires overall PASS + prospective validation), exploratory_allowed=true; 10 PASS / 10 WARNING / 0 FAIL / 0 INCONCLUSIVE. Warnings: selection, data_snooping, overfitting, train_test_leakage, benchmark_validity (tradable EW audit FAIL disclosed), liquidity, capacity, missing_data, multiple_testing, holdout_used_check; pit_availability PASS (industry PIT from 2015 ~99% known coverage); data_version_consistency PASS (run/spec/store dv_2718f96460ed).
- Independent review (`independent_review.json` / report §22): **SUPPORTED** (independent context, reviewer `independent-review-subagent-001`), with P1/P2 findings fixed and artifacts regenerated: conclusion separated statistical residual predictive power from robust tradable long-only Alpha; rolling path/metric fixed; per-run data_version/input_hash recorded; formal_alpha_allowed=false semantics; benchmark audits (A PASS, tradable EW FAIL disclosed) in gate/report; label cutoff applied; industry PIT text corrected; all negative core+robustness cells listed.
- All 66 attempts recorded vs max_experiments budget 120; 10 negative/failed cells retained in report §21 (core F/F2/random/tradable_ew full/aligned + robustness amount_5 full/aligned + min_avg_amount_50M full). Per-run JSON carry data_version, input_hash, config_hash, override_hash.

## 8. Reproduce
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run quantlab research validate --config configs/research/001_low_amount.yaml --json
uv run quantlab research register --config configs/research/001_low_amount.yaml --json
uv run quantlab research run --study-id study_001_low_amount --json
uv run quantlab research status --id study_001_low_amount --json
uv run quantlab research reproduce --id study_001_low_amount --json
uv run quantlab research report --study-id study_001_low_amount --json
uv run quantlab memory search --query "低成交额 独立 Alpha" --json
```
