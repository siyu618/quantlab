# Phase 8.4.2 Independent Acceptance C — Downside / Ordinary / Upside Beta Custom Factors

> **Post-review note (2027-01-02):** this report is preserved as produced during independent acceptance (commit `e508243`/`7954fea`). Explanatory corrections made after independent review round 1 are listed in `docs/PHASE8_4_2_CORRECTIONS.md`; platform defects found here were fixed on the branch (`e508243`, `5e78ce3`, and review-round-1 fixes). Acceptance artifacts were not regenerated.


- **Generated (UTC):** 2027-01-01T21:26:57Z
- **Research ID:** `ql_accept_842_c` (EXPLORATORY)
- **Factor IDs / versions:** `beta_downside`, `beta_ordinary`, `beta_upside` v1.0.0 (AGENT_GENERATED Python SDK custom factors)
- **Backtest study IDs:** `ql_accept_842_c_bt_downside` (primary), `ql_accept_842_c_bt_ordinary`, `ql_accept_842_c_bt_upside`
- **Worktree commit:** `e508243443004f8ce4f2bae09202089caf5faaae` (worktree `phase8-4-2-accept-c-beta2`; no platform or approved edits; no commit)
- **Data version:** `dv_3d1780008440` (warehouse read-only); period **2016-01-01..2025-12-31**
- **Model / effort:** sonnet / high (fresh worker C2, Claude Code, Orca)
- **Artifacts root:** `/tmp/ql_accept_842_C2` (isolated; production `data/` and `artifacts/` untouched)

## 1. Verdict (honest, negative result retained)

**Frozen hypothesis: NOT SUPPORTED.** The pre-registered expectation was that higher trailing 120-day downside beta predicts lower subsequent returns, so a low-downside-beta Top30 weekly portfolio should outperform theoretical equal-weight and CSI500 after costs. Observed results:

- **Factor level (raw, weekly 2016-2025):** 5-day mean Rank IC is slightly negative but statistically insignificant for all three variants — downside **-0.00430** (HAC t **-0.54**, p 0.588), ordinary **-0.01271** (t -1.30, p 0.194), upside **-0.01053** (t -1.46, p 0.146). At 20d decay: -0.00697 / -0.01666 / -0.01347 (|t| <= 1.08).
- **Theoretical frictionless quantiles (ascending, group 1 = lowest beta):** low-beta G1 **underperforms** high-beta G5; G1-G5 mean weekly return **-0.188%** (HAC t -1.729) downside, **-0.137%** (t -1.009) ordinary, **-0.051%** (t -0.498) upside; monotonicity Spearman slightly positive (+0.088 / +0.056 / +0.016).
- **Executable long-only low-beta Top30 (weekly, cap+industry neutralized, default costs, 1M CNY):** cumulative **-72.90%** (downside), **-60.07%** (ordinary), **-43.85%** (upside) vs theoretical EW **+56.93%**, CSI500 **-1.97%**, random_top_n control **-68.16%**.
- **Neutralized signal 5-day Rank IC in backtest:** downside -0.01044 (HAC t -1.857), ordinary -0.01689 (t -2.270), upside -0.01098 (t -2.019) — weak negative rank ordering after controls that does not produce positive low-beta long-only performance.
- **Quality gate: FAIL** on all three studies (critical `survivorship`; noncritical `delisting`; 10 warnings; `reproducibility` recorded INCONCLUSIVE before full study reproduction; subsequent primary full study reproduction NUMERICALLY_EQUIVALENT with external factor recomputation IDENTICAL). **EXPLORATORY**, no formal alpha, no prospective validation.
- Direction was frozen before execution and **not flipped post hoc**; all negative variants and failed hypothesis conclusions are retained.

## 2. Frozen design (before any execution)

**Question:** Do trailing downside, ordinary and upside beta (daily stock return regressed on an equal-weight market return proxy over 120 trading days) cross-sectionally predict subsequent A-share returns and portfolio performance over 2016-2025, and how does downside beta differ from ordinary and upside beta?

**Hypothesis:** Falsifiable primary hypothesis (frozen before any factor execution): over 2016-01-01..2025-12-31, stocks with higher trailing 120-day downside beta (OLS slope of daily_return on platform PIT market_return using only days with market_return < 0, >=60 valid pairs, >=20 negative-market days) have lower subsequent 5-day returns, i.e. 5-day cross-sectional Spearman Rank IC of beta_downside is negative and the low-downside-beta (ascending) Top30 weekly portfolio outperforms the theoretical equal-weight benchmark after costs; secondary: downside beta is not identical to ordinary beta and is expected to have a more negative/stronger Rank IC than ordinary or upside beta (all three: higher beta predicts lower returns).

**Frozen parameters:** window = 120 trading days; `min_valid_days` = 60 valid (stock return, market return) pairs; `min_down_days` = 20 strictly negative market-return days; `min_up_days` = 20 strictly positive market-return days; downside uses `m < 0`, upside uses `m > 0`, `m == 0` excluded from both subset modes but counts as a valid pair for ordinary; OLS slope = `sum((m-mean_m)*(r-mean_r)) / sum((m-mean_m)^2)`; NaN if thresholds unmet or subset market-return variance <= 1e-30; pairwise-complete missing handling within the trailing window; never forward-filled; trailing-only (value at t uses rows <= t only); `direction = lower_is_better`; all three factors `v1.0.0` share one parameterized implementation with `mode=downside|ordinary|upside`.

**Market proxy definition:** platform PIT field `market_return` = adjusted equal-weight aggregate / cross-sectional mean of `daily_return` over the available stock panel, available at close of day t; it is a **local equal-weight proxy, explicitly NOT an official value-weighted index** (`docs/FORMULA_TRANSLATION.md`, `docs/FACTOR_EXPRESSION.md`). Per calendar date the factor and independent reference compute the arithmetic mean of finite `market_return` entries across symbols. Beta values are therefore relative to this equal-weight proxy, not CSI500/CSI300.

**PIT universe / execution / costs (backtest):** markets SH,SZ; `exclude_st=true` with `st_mode=research` (SH/BJ ST unknown kept and flagged; ST legacy SZSE only); `exclude_suspended=true`; `exclude_zero_volume=true`; `min_listing_days=250`; no price/cap/amount filters; boards all; signal at close t, **next-open** execution (`lag_days=1`), board lots + T+1, long-only, no leverage, cash >= 0, delisted settlement at last close (haircut 0 default); commission 0.0003 (min 5 CNY), historical sell stamp duty, transfer fee, 5 bps adverse slippage; portfolio top_n=30 ascending (lowest beta), equal weight, max_weight=0.10, cash_buffer=0.01, initial capital 1,000,000 CNY, weekly rebalance; neutralization rank-OLS on `log_market_cap` (cap) + PIT CSRC level-1 industry; benchmarks `theoretical_equal_weight`, `csi500`, `random_top_n`; seed 0; attribution enabled.

## 3. Data coverage and integrity

- **data_version:** `dv_3d1780008440`; datasets include stock_bars 11.13M rows 2015-01-05..2026-12-31, adj_factors, stock_dividends, share_capital, float_shares_daily, industry_csrc, trading_status_history, index_bars, index_constituents (catalog read-only).
- **Factor computation panel (validation):** slice calendar 2014-11-14..2025-12-31 = **2708 days x 5565 symbols**; in-window eligible stock-days **9,107,799**; finite coverage ratio **0.9916**; full-grid NaN ratio **0.3237–0.3241**; factor valid values ~**9,810,069** (downside) / **9,810,244** (ordinary, upside).
- **Backtest panel:** 2725 days (warmup start 2014-11-27 + 2430 window days 2016-01-04..2025-12-31), 5565 symbols, warmup_days 400; PIT universe mean **3748.07** names/day (min 2302, max 4963); exclusion reasons: eligible 9,107,799 stock-days; listing-age excluded 651,092; not-listed/delisted/no-valid-bar 4,246,152; ST excluded 168,976; suspended/zero-volume 23; total stock-days 13,522,950.
- **Known data gaps disclosed:** ST SH/BJ unknown; historical limit prices/opening-auction volume/delisting announcement dates/calibrated impact unavailable; PIT CSRC industry before 2019 limited; 253 delisted 2016+ SH/SZ symbols have zero float coverage (estimated Tencent overlay not used in these factors; survivorship/delisting gate FAIL applies); CSI index benchmarks are price indices excluding dividends.

## 4. Factors, hashes, approvals, independent reference and tests

| Factor | code_hash | metadata_hash | content_hash | approval_id | PASS | WARN | FAIL |
|---|---|---|---|---|---|---|---|
| `beta_downside` | 3c78829b88ba552f… | 2293bfe2bce4b68c… | d6f5e21cc4465f0f… | apr_c8979a49f4f94c0b | 18 | 1 | 0 |
| `beta_ordinary` | cd9e0dea9e6a5f67… | 89a52b461546a6b1… | 6623eb13d6c8a196… | apr_fc03232352731de4 | 18 | 1 | 0 |
| `beta_upside` | 13cd711b918da133… | 89feeff2650c523a… | 98974e71be646d4e… | apr_5ddaf5596aca1c8d | 18 | 1 | 0 |

Full hashes: `beta_downside` code `3c78829b88ba552fd2d438e9a02984131bd24709f5ef3e2c2cc052757bbc10d0`, metadata `2293bfe2bce4b68ca967713441cd37775c487428cc5b6164215108f63d0ff1b2`, content `d6f5e21cc4465f0fb07390ebefa55f338dcdeba36cca956ed126c2e451732b25`; `beta_ordinary` code `cd9e0dea9e6a5f67a9ba0ede063c6d6d5d7016be73f39f6c0998fe2ec322107c`, metadata `89a52b461546a6b1e0f7bd652a9347b34bbcc258456f40a2ef7468fac454fea8`, content `6623eb13d6c8a1966ba4582deea196452b94b24b0a35ea38a7c54a734be79aa5`; `beta_upside` code `13cd711b918da133f17e5103398ee7ccc29056ee9cca19e83d628528fcec2239`, metadata `89feeff2650c523a8526ab689ea5710858a17556693a80df82b20c959a427d2b`, content `98974e71be646d4eb057b34f3f54640dfa1dfa4e64e6f0fdc11870927a914827`.

Auxiliary hashes (workspace and version snapshots identical): `tests/reference.py` `e3cfda59027d597b986240482fad44940c52fb088e62dc6c21499ea244b7bdf1`; `tests/test_factor.py` `23bc1db16408d5a04c6fc43381250f3e6a4f4b265f052e6baf8347b8c651a82a`. Coordinator review: `/tmp/ql_accept_842_C2/coordinator_review_C.txt`, approver `coordinator-quantlab`, review_hash `6c624525f3c15f4b3c63b62943deafdb9bf610414108240fc7af25e35f1c4614`, isolation claim `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` (trusted local subprocess, NOT OS sandbox).

**Source line counts:** `factor.py` 175 (downside) / 174 (ordinary) / 174 (upside); `tests/reference.py` 123; `tests/test_factor.py` 419; total authored Python **1065 lines** (plus CLI-generated unchanged `metadata.yaml` 34/32/34 lines). Working files match registered snapshots.

**Independent reference (`tests/reference.py`, does not import `factor.py`):** explicit Python loops per date/symbol/window + textbook OLS slope; factor vs reference on validation sample (400x10, n=2248): max_abs_diff `6.66e-16` (downside), `6.66e-16` (ordinary), `8.88e-16` (upside) at atol 1e-8 / rtol 1e-6 — PASS.

**Workspace tests (`tests/test_factor.py`):** 11 pytest tests passed for each factor (hand-checkable synthetic samples: m<0/m>0 partition with m==0 exclusion, insufficient down/up days, degenerate market variance and constant-stock-return non-degeneracy, missing stock/market values, short history, per-date market aggregation across symbols, trailing/truncation/future-perturbation invariance, default 120-day window, parameter validation). Static checks 5/5 PASS (metadata, test file, reference file, syntax, advisory safety scan); smoke compute n_finite=2154, n_nan=1846, n_inf=0.

**Unified validation 2016-2025 (19 Python checks):** each factor **PASS** = 18 PASS / 0 FAIL / 1 WARN. WARN is `resource_limits` (filesystem/network isolation not enforced on trusted subprocess; advisory static scan is not a sandbox). Key checks: output shape (2708, 5565) float64; no Inf; coverage 0.9916; constant_factor PASS; repeat_determinism max_abs_diff 0.0; symbol_alignment max_abs_diff 0.0; missing_value_handling PASS (injected NaN 3x5); window_boundary PASS (119 rows < lookback=120 => finite 0); truncation_check PASS (1493 rows <= 2020-12-28, full-vs-trunc max_abs_diff 0.0, full-vs-perturbed 0.0); future_data_perturbation PASS (max_abs_diff 0.0); duplicate_factor PASS nonblocking policy (max |rank corr| vs 63 built-ins: downside 0.7167, ordinary 0.8655, upside 0.6174; no exact/near duplicate).

## 5. Factor evaluation — raw factor, weekly 2016-2025

Command per factor: `R factor run --research-id ql_accept_842_c --factor-id <fid> --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --json`. All three runs completed with 0 errors; lifecycle advanced `DRAFT -> VALIDATING -> VALIDATED -> RESEARCHED` (RESEARCHED = exploratory evaluation, not alpha).

### `beta_downside` — run `factor_beta_downside_1.0.0_weekly_20270101T193659327910Z` (experiment `factor_beta_downside_1.0.0_weekly_20270101T193659327910Z`)

| Horizon (d) | n dates | Mean RankIC | HAC t | HAC p | Rank ICIR(weekly) | Positive rate | Mean IC | IC HAC t | IC IR |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 511 | 0.00892 | 1.011 | 0.3121 | 0.0500 | 0.5519 | 0.01251 | 1.729 | 0.0840 |
| 2 | 511 | 0.01674 | 2.201 | 0.0277 | 0.0960 | 0.5695 | 0.02311 | 3.684 | 0.1606 |
| 5 | 510 | -0.00430 | -0.542 | 0.5881 | -0.0245 | 0.5078 | 0.00992 | 1.517 | 0.0701 |
| 10 | 509 | -0.00576 | -0.537 | 0.5913 | -0.0324 | 0.4715 | 0.00868 | 0.999 | 0.0602 |
| 20 | 507 | -0.00697 | -0.523 | 0.6012 | -0.0393 | 0.4872 | 0.00699 | 0.653 | 0.0491 |

**Theoretical frictionless quantiles (ascending; G1 = lowest beta; weekly rebalanced; execution-aware next-open 5d forward returns; NO costs/lots — theoretical long-short, NOT executable):**

| Group (ascending beta) | Mean weekly | Annualized | Cumulative (theoretical) | Sharpe | MaxDD |
|---|---|---|---|---|---|
| G1 | 0.077%/wk | 2.03% | 21.83% | 0.202 | -30.33% |
| G2 | 0.176%/wk | 6.83% | 91.08% | 0.408 | -32.66% |
| G3 | 0.210%/wk | 8.11% | 114.85% | 0.440 | -39.36% |
| G4 | 0.247%/wk | 9.50% | 143.62% | 0.472 | -40.27% |
| G5 | 0.266%/wk | 9.38% | 140.84% | 0.445 | -41.02% |

- Monotonicity Spearman mean **0.0878** (positive rate 0.5471); note: Theoretical frictionless equal-weight group portfolios rebalanced weekly using execution-aware next-open 5d forward returns; no costs/lots.
- **Theoretical long-short G1-G5 (low minus high)**: mean weekly **-0.188%**, HAC t **-1.729** (p 0.0839), n=510, naive annualized mean×52 **-9.79%**. Theoretical frictionless spread, not executable; no costs, no lots.
- Turnover (top30, ascending): mean one-way per rebalance **17.55%** (median 13.33%, n rebalances 511).
- Coverage: finite ratio **0.9916**, missing ratio 0.0084, mean valid names/date 3298.3, dates_with_min_names 2430/2430; factor stats: n 9810069, mean 1.0012, std 0.5199, p01 -0.3377, p50 1.0061, p99 2.3889.
- Factor-level reproduce: **IDENTICAL** (verification `factor_recomputation`, recomputation performed True, values max_abs_diff **0.0**, mismatches 0/9810069, metric diffs 0.0, elapsed 47.16s).

### `beta_ordinary` — run `factor_beta_ordinary_1.0.0_weekly_20270101T193902482095Z` (experiment `factor_beta_ordinary_1.0.0_weekly_20270101T193902482095Z`)

| Horizon (d) | n dates | Mean RankIC | HAC t | HAC p | Rank ICIR(weekly) | Positive rate | Mean IC | IC HAC t | IC IR |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 511 | 0.01957 | 1.802 | 0.0716 | 0.0870 | 0.5401 | 0.02483 | 2.696 | 0.1301 |
| 2 | 511 | 0.01961 | 2.066 | 0.0388 | 0.0900 | 0.5499 | 0.03046 | 3.765 | 0.1683 |
| 5 | 510 | -0.01271 | -1.299 | 0.1939 | -0.0582 | 0.4765 | 0.00724 | 0.886 | 0.0410 |
| 10 | 509 | -0.01508 | -1.144 | 0.2528 | -0.0696 | 0.4538 | 0.00548 | 0.504 | 0.0309 |
| 20 | 507 | -0.01666 | -1.008 | 0.3134 | -0.0762 | 0.4596 | 0.00289 | 0.214 | 0.0162 |

**Theoretical frictionless quantiles (ascending; G1 = lowest beta; weekly rebalanced; execution-aware next-open 5d forward returns; NO costs/lots — theoretical long-short, NOT executable):**

| Group (ascending beta) | Mean weekly | Annualized | Cumulative (theoretical) | Sharpe | MaxDD |
|---|---|---|---|---|---|
| G1 | 0.098%/wk | 3.51% | 40.22% | 0.282 | -30.14% |
| G2 | 0.179%/wk | 6.97% | 93.59% | 0.414 | -34.66% |
| G3 | 0.217%/wk | 8.45% | 121.52% | 0.450 | -39.83% |
| G4 | 0.247%/wk | 9.33% | 139.78% | 0.462 | -39.67% |
| G5 | 0.235%/wk | 7.05% | 95.10% | 0.374 | -44.41% |

- Monotonicity Spearman mean **0.0565** (positive rate 0.5314); note: Theoretical frictionless equal-weight group portfolios rebalanced weekly using execution-aware next-open 5d forward returns; no costs/lots.
- **Theoretical long-short G1-G5 (low minus high)**: mean weekly **-0.137%**, HAC t **-1.009** (p 0.3131), n=510, naive annualized mean×52 **-7.13%**. Theoretical frictionless spread, not executable; no costs, no lots.
- Turnover (top30, ascending): mean one-way per rebalance **12.78%** (median 10.00%, n rebalances 511).
- Coverage: finite ratio **0.9916**, missing ratio 0.0084, mean valid names/date 3298.4, dates_with_min_names 2430/2430; factor stats: n 9810244, mean 1.0007, std 0.3687, p01 0.1121, p50 0.9995, p99 1.9077.
- Factor-level reproduce: **IDENTICAL** (verification `factor_recomputation`, recomputation performed True, values max_abs_diff **0.0**, mismatches 0/9810244, metric diffs 0.0, elapsed 67.38s).

### `beta_upside` — run `factor_beta_upside_1.0.0_weekly_20270101T193951988549Z` (experiment `factor_beta_upside_1.0.0_weekly_20270101T193951988549Z`)

| Horizon (d) | n dates | Mean RankIC | HAC t | HAC p | Rank ICIR(weekly) | Positive rate | Mean IC | IC HAC t | IC IR |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 511 | 0.01469 | 1.813 | 0.0698 | 0.0867 | 0.5303 | 0.01776 | 2.585 | 0.1232 |
| 2 | 511 | 0.01120 | 1.630 | 0.1032 | 0.0680 | 0.5284 | 0.01717 | 2.894 | 0.1246 |
| 5 | 510 | -0.01053 | -1.456 | 0.1455 | -0.0639 | 0.4667 | 0.00210 | 0.346 | 0.0156 |
| 10 | 509 | -0.01243 | -1.270 | 0.2041 | -0.0769 | 0.4538 | 0.00016 | 0.019 | 0.0012 |
| 20 | 507 | -0.01347 | -1.082 | 0.2790 | -0.0814 | 0.4556 | -0.00159 | -0.154 | -0.0116 |

**Theoretical frictionless quantiles (ascending; G1 = lowest beta; weekly rebalanced; execution-aware next-open 5d forward returns; NO costs/lots — theoretical long-short, NOT executable):**

| Group (ascending beta) | Mean weekly | Annualized | Cumulative (theoretical) | Sharpe | MaxDD |
|---|---|---|---|---|---|
| G1 | 0.123%/wk | 4.40% | 52.59% | 0.314 | -32.10% |
| G2 | 0.205%/wk | 8.32% | 119.06% | 0.465 | -35.69% |
| G3 | 0.231%/wk | 9.34% | 140.15% | 0.487 | -36.25% |
| G4 | 0.242%/wk | 9.36% | 140.55% | 0.470 | -36.67% |
| G5 | 0.174%/wk | 4.49% | 53.86% | 0.298 | -47.01% |

- Monotonicity Spearman mean **0.0157** (positive rate 0.4863); note: Theoretical frictionless equal-weight group portfolios rebalanced weekly using execution-aware next-open 5d forward returns; no costs/lots.
- **Theoretical long-short G1-G5 (low minus high)**: mean weekly **-0.051%**, HAC t **-0.498** (p 0.6185), n=510, naive annualized mean×52 **-2.66%**. Theoretical frictionless spread, not executable; no costs, no lots.
- Turnover (top30, ascending): mean one-way per rebalance **20.61%** (median 20.00%, n rebalances 511).
- Coverage: finite ratio **0.9916**, missing ratio 0.0084, mean valid names/date 3298.4, dates_with_min_names 2430/2430; factor stats: n 9810244, mean 1.0004, std 0.5575, p01 -0.2994, p50 0.9659, p99 2.5749.
- Factor-level reproduce: **IDENTICAL** (verification `factor_recomputation`, recomputation performed True, values max_abs_diff **0.0**, mismatches 0/9810244, metric diffs 0.0, elapsed 40.75s).

## 6. Cross-factor comparison (downside vs ordinary vs upside)

Independent script `/tmp/ql_accept_842_C2/phase2/analysis_cross_factor.py` reads only frozen values parquet (no platform source import, no factor re-execution). Sample: 486 dates (every 5th trading date), mean 4034.8 common symbols/date; full-panel pairwise Pearson over all common finite stock-days (~9,810,069).

| Pair | CS Rank corr mean | CS Rank corr median | CS Pearson mean | Full-panel Pearson | Mean |diff| | Frac first > second |
|---|---|---|---|---|---|---|
| beta_downside vs beta_ordinary | 0.7435 | 0.7478 | 0.7485 | 0.7160 | 0.2377 | 0.5280 |
| beta_downside vs beta_upside | 0.3378 | 0.3362 | 0.3111 | 0.2846 | 0.4449 | 0.5261 |
| beta_ordinary vs beta_upside | 0.6392 | 0.6379 | 0.6410 | 0.6314 | 0.2999 | 0.5087 |

- Downside vs ordinary: mean cross-sectional rank correlation **0.743** (range by year 0.653–0.873), full-panel Pearson 0.716; mean |difference| 0.238; downside std 0.520 vs ordinary 0.369; means ~1.001 each. Not identical (no exact duplicates).
- Downside vs upside: mean rank corr **0.338** (full-panel Pearson 0.285, yearly 0.187–0.582); mean |difference| 0.445; downside vs upside means 1.0012 vs 1.0004, std 0.520 vs 0.557.
- Ordinary vs upside: mean rank corr **0.639** (full-panel Pearson 0.631; yearly 0.473–0.826); mean |difference| 0.300.
- All three variants have mean beta ~1.0, reflecting the equal-weight market proxy; downside/upside partition creates more extreme and distinct estimates than ordinary beta.

## 7. Executable portfolio backtests (lab backtest run --custom-factor)

All three studies ran dry-run then full on e508243, strictly sequentially. Each expands 6 unique experiments: `baseline`, `portfolio_top_n_20`, `portfolio_top_n_50`, `portfolio_rebalance_monthly`, `costs_cost_multiplier_0_0`, `costs_cost_multiplier_2_0`. No `--variations` transformations override was used (known no-op defect in e508243 (fixed generically on platform commit `5e78ce3`; point-in-time note)). Common config: 2016-01-01..2025-12-31, horizon 5, direction ascending (lowest beta), top_n 30, weekly rebalance, max_weight 0.10, cash_buffer 0.01, initial capital 1,000,000 CNY, neutralization cap+industry (PIT rank-OLS on log_market_cap + PIT CSRC industry), benchmarks theoretical_equal_weight + csi500 + random_top_n, seed 0, attribution enabled, default costs.

| Study (factor) | Baseline cumulative | Annualized | Volatility | Sharpe | MaxDD | Total costs CNY | Turnover annualized | Peak RSS MB | CLI wall |
|---|---|---|---|---|---|---|---|---|---|
| `ql_accept_842_c_bt_downside` (beta_downside) | -72.90% | -12.66% | 23.61% | -0.454 | -84.51% | 149,593 | — | 8900.38 | 972s |
| `ql_accept_842_c_bt_ordinary` (beta_ordinary) | -60.07% | -9.08% | 19.57% | -0.388 | -78.62% | 148,747 | — | 11604.12 | 51s |
| `ql_accept_842_c_bt_upside` (beta_upside) | -43.85% | -5.81% | 22.02% | -0.161 | -73.04% | 175,426 | — | 10993.11 | 978s |

**Benchmarks (observed, same for all three studies):** theoretical equal-weight gross price index cumulative **+56.93%** (annualized 4.78%, vol 24.64%, Sharpe 0.314, maxDD -48.35%); CSI500 price index (`000905`, `index_bars`) cumulative **-1.97%** (annualized -0.21%, vol 22.51%, Sharpe 0.104, maxDD -43.13%); `random_top_n` control (seed 0; executable random Top30 with costs) cumulative **-68.16%** (annualized -11.19%, vol 23.13%, Sharpe -0.396, maxDD -80.77%, total costs 534,620 CNY — high turnover 914.7x annualized; not a gross benchmark). Benchmark cross-validation `theoretical_ew_cross_validation:full` PASS (engine 55.85% vs independent 56.93%, diff 1.08pp, max abs daily return diff 9.2e-4, daily corr 0.999997).

**Excess vs EW (annualized, executable baseline and robustness variants):**

`ql_accept_842_c_bt_downside`:

| Experiment | Excess ann vs EW | Tracking error | IR | Hit rate |
|---|---|---|---|---|
| baseline | -19.33% | 12.19% | -1.587 | 0.448 |
| portfolio_top_n_20 | -19.00% | 14.02% | -1.355 | 0.444 |
| portfolio_top_n_50 | -15.90% | 10.59% | -1.500 | 0.447 |
| portfolio_rebalance_monthly | -10.72% | 12.53% | -0.855 | 0.464 |
| costs_cost_multiplier_0_0 | -15.88% | 12.23% | -1.299 | 0.459 |
| costs_cost_multiplier_2_0 | -23.43% | 12.27% | -1.909 | 0.436 |

`ql_accept_842_c_bt_ordinary`:

| Experiment | Excess ann vs EW | Tracking error | IR | Hit rate |
|---|---|---|---|---|
| baseline | -16.20% | 14.50% | -1.117 | 0.464 |
| portfolio_top_n_20 | -16.20% | 16.61% | -0.975 | 0.470 |
| portfolio_top_n_50 | -15.90% | 12.96% | -1.226 | 0.452 |
| portfolio_rebalance_monthly | -8.69% | 14.82% | -0.587 | 0.471 |
| costs_cost_multiplier_0_0 | -13.48% | 14.48% | -0.931 | 0.469 |
| costs_cost_multiplier_2_0 | -19.00% | 14.58% | -1.304 | 0.456 |

`ql_accept_842_c_bt_upside`:

| Experiment | Excess ann vs EW | Tracking error | IR | Hit rate |
|---|---|---|---|---|
| baseline | -12.15% | 13.30% | -0.914 | 0.469 |
| portfolio_top_n_20 | -9.26% | 14.87% | -0.623 | 0.465 |
| portfolio_top_n_50 | -14.32% | 11.86% | -1.207 | 0.455 |
| portfolio_rebalance_monthly | -8.94% | 13.86% | -0.645 | 0.459 |
| costs_cost_multiplier_0_0 | -8.51% | 13.25% | -0.642 | 0.470 |
| costs_cost_multiplier_2_0 | -15.22% | 13.33% | -1.142 | 0.458 |

**Robustness / cost sensitivity / rebalance sensitivity tables (from report.json; all experiments completed status ok):**

`ql_accept_842_c_bt_downside` (`beta_downside`):

| Experiment | Period | Status | Cumulative | Annualized | Sharpe | MaxDD | Vol | Costs | Turnover | Avg cash | Trades |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | full | ok | -72.90% | -12.66% | -0.454 | -84.51% | 23.61% | 149,593 | 18.86 | 0.046 | 10819 |
| portfolio_top_n_20 | full | ok | -73.03% | -12.71% | -0.413 | -85.33% | 25.18% | 144,286 | 19.47 | 0.034 | 8036 |
| portfolio_top_n_50 | full | ok | -61.12% | -9.33% | -0.327 | -79.65% | 22.30% | 172,774 | 17.50 | 0.071 | 15642 |
| portfolio_rebalance_monthly | full | ok | -40.80% | -5.29% | -0.110 | -73.65% | 23.73% | 91,923 | 10.19 | 0.041 | 4339 |
| costs_cost_multiplier_0_0 | full | ok | -62.43% | -9.65% | -0.304 | -80.09% | 23.91% | 0 | 19.00 | 0.039 | 11183 |
| costs_cost_multiplier_2_0 | full | ok | -81.48% | -16.05% | -0.644 | -88.56% | 23.00% | 271,833 | 18.55 | 0.065 | 10277 |

`ql_accept_842_c_bt_ordinary` (`beta_ordinary`):

| Experiment | Period | Status | Cumulative | Annualized | Sharpe | MaxDD | Vol | Costs | Turnover | Avg cash | Trades |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | full | ok | -60.07% | -9.08% | -0.388 | -78.62% | 19.57% | 148,747 | 15.47 | 0.038 | 10945 |
| portfolio_top_n_20 | full | ok | -60.77% | -9.25% | -0.372 | -78.54% | 20.43% | 141,993 | 16.31 | 0.030 | 8098 |
| portfolio_top_n_50 | full | ok | -58.06% | -8.62% | -0.394 | -78.66% | 18.48% | 155,685 | 14.29 | 0.064 | 15096 |
| portfolio_rebalance_monthly | full | ok | -20.91% | -2.40% | -0.030 | -67.68% | 19.20% | 87,715 | 8.41 | 0.038 | 4023 |
| costs_cost_multiplier_0_0 | full | ok | -48.19% | -6.59% | -0.248 | -74.28% | 19.65% | 0 | 15.59 | 0.034 | 11220 |
| costs_cost_multiplier_2_0 | full | ok | -69.48% | -11.58% | -0.533 | -82.42% | 19.49% | 276,809 | 15.38 | 0.044 | 10655 |

`ql_accept_842_c_bt_upside` (`beta_upside`):

| Experiment | Period | Status | Cumulative | Annualized | Sharpe | MaxDD | Vol | Costs | Turnover | Avg cash | Trades |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | full | ok | -43.85% | -5.81% | -0.161 | -73.04% | 22.02% | 175,426 | 20.07 | 0.062 | 11656 |
| portfolio_top_n_20 | full | ok | -27.49% | -3.28% | -0.028 | -65.92% | 23.07% | 176,621 | 20.79 | 0.041 | 8653 |
| portfolio_top_n_50 | full | ok | -52.98% | -7.53% | -0.278 | -77.45% | 20.50% | 188,535 | 19.07 | 0.099 | 16370 |
| portfolio_rebalance_monthly | full | ok | -25.93% | -3.06% | -0.039 | -69.32% | 21.31% | 99,096 | 10.15 | 0.054 | 4360 |
| costs_cost_multiplier_0_0 | full | ok | -20.54% | -2.36% | 0.005 | -65.04% | 22.21% | 0 | 20.28 | 0.053 | 12069 |
| costs_cost_multiplier_2_0 | full | ok | -58.07% | -8.62% | -0.303 | -78.41% | 21.83% | 320,132 | 19.92 | 0.070 | 11262 |

**Neutralized signal analytics inside the backtest (signal_neutralized = cap+industry residual, weekly):**

| Factor | RankIC | HAC t | HAC p | ICIR weekly | Positive | n dates | Monotonicity | G1-G10 theoretical (10 groups) |
|---|---|---|---|---|---|---|---|---|
| beta_downside | -0.01044 | -1.857 | 0.0633 | -0.0849 | 0.4715 | 509 | 0.0379 | -0.079%/wk (t -0.96) |
| beta_ordinary | -0.01689 | -2.270 | 0.0232 | -0.1005 | 0.4558 | 509 | 0.0240 | -0.075%/wk (t -0.67) |
| beta_upside | -0.01098 | -2.019 | 0.0435 | -0.0880 | 0.4460 | 509 | 0.0042 | -0.034%/wk (t -0.43) |

Attribution (ridge-stabilised rank exposure regression on signal_neutralized; approximate, specific residual is unexplained not alpha):

| Factor | log_market_cap | industry | volatility_20 | amount_mean_20 | specific | Mean weekly active | n dates |
|---|---|---|---|---|---|---|---|
| beta_downside | 0.4814 | -0.1919 | -0.1297 | 0.1325 | -0.7262 | -0.00085 | 510 |
| beta_ordinary | 0.4327 | -0.0642 | -0.0195 | 0.1285 | -0.9129 | -0.00085 | 510 |
| beta_upside | 0.2597 | 0.0322 | -0.1235 | -0.1549 | -0.3163 | -0.00059 | 510 |

**Quality gate (all three studies identical status):** **FAIL** — critical failure `survivorship` (253/253 delisted 2016+ SH/SZ symbols have zero float coverage in the warehouse; Tencent turnover-implied float overlay is estimated, never official); noncritical failure `delisting`; INCONCLUSIVE `reproducibility` as recorded in the report artifact (cache verification IDENTICAL; primary full study reproduction subsequently NUMERICALLY_EQUIVALENT / external factor recomputation IDENTICAL; recorded gate artifact not rewritten); 10 WARNING checks (`selection`, `data_snooping`, `overfitting`, `train_test_leakage`, `pit_availability`, `liquidity`, `capacity`, `missing_data`, `holdout_used_check`, `tradability`); PASS checks 8 (`look_ahead`, `label_leakage`, `benchmark_validity`, `transaction_cost`, `corporate_actions`, `multiple_testing`, `target_vs_actual_portfolio`, `data_version_consistency`); 21 checks total; `formal_alpha_allowed=false`, `exploratory_allowed=false`. Truncation/anti-lookahead test PASS (cutoff 2020-12-29, frozen factor validation evidence hash-verified). Acceptance criteria: TEXTUAL_ONLY (0 metric passed/failed, 1 textual recorded).

**Yearly returns of baseline executable strategy (for transparency; negative years retained):**

| Factor | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| beta_downside | 14.4% | -34.7% | -46.9% | 24.4% | -15.3% | 8.4% | -24.7% | -3.3% | -18.7% | 1.0% |
| beta_ordinary | 15.3% | -32.7% | -35.5% | 21.7% | -3.4% | 19.0% | -25.7% | -12.3% | -22.2% | 12.5% |
| beta_upside | 11.4% | -28.1% | -49.2% | 17.0% | 1.6% | 26.3% | -27.1% | 11.0% | -10.7% | 27.5% |

## 8. Experiment archive (all attempts retained)

`lab experiment list --json` shows 21 records under research IDs starting `ql_accept_842_c`: **18 backtest experiment records** (3 studies x 6 experiments, all SUCCEEDED) + **3 factor evaluation records** (all SUCCEEDED). No experiment failed or was discarded; negative results are retained. Full artifact: `/tmp/ql_accept_842_C2/phase2/backtest/experiment_list_all.json` (302 KB).

| Experiment ID | Research ID | Factor | Status | Cumulative / mean RankIC | Sharpe / HAC t |
|---|---|---|---|---|---|
| ql_accept_842_c_bt_upside__costs_cost_multiplier_2_0 | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -58.07% | -0.303 |
| ql_accept_842_c_bt_upside__costs_cost_multiplier_0_0 | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -20.54% | 0.005 |
| ql_accept_842_c_bt_upside__portfolio_top_n_50 | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -52.98% | -0.278 |
| ql_accept_842_c_bt_upside__portfolio_top_n_20 | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -27.49% | -0.028 |
| ql_accept_842_c_bt_upside__portfolio_rebalance_monthly | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -25.93% | -0.039 |
| ql_accept_842_c_bt_upside__baseline | ql_accept_842_c_bt_upside | beta_upside | SUCCEEDED | -43.85% | -0.161 |
| ql_accept_842_c_bt_ordinary__costs_cost_multiplier_2_0 | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -69.48% | -0.533 |
| ql_accept_842_c_bt_ordinary__portfolio_top_n_50 | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -58.06% | -0.394 |
| ql_accept_842_c_bt_ordinary__portfolio_top_n_20 | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -60.77% | -0.372 |
| ql_accept_842_c_bt_ordinary__portfolio_rebalance_monthly | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -20.91% | -0.030 |
| ql_accept_842_c_bt_ordinary__costs_cost_multiplier_0_0 | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -48.19% | -0.248 |
| ql_accept_842_c_bt_ordinary__baseline | ql_accept_842_c_bt_ordinary | beta_ordinary | SUCCEEDED | -60.07% | -0.388 |
| ql_accept_842_c_bt_downside__portfolio_top_n_50 | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -61.12% | -0.327 |
| ql_accept_842_c_bt_downside__portfolio_top_n_20 | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -73.03% | -0.413 |
| ql_accept_842_c_bt_downside__portfolio_rebalance_monthly | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -40.80% | -0.110 |
| ql_accept_842_c_bt_downside__costs_cost_multiplier_2_0 | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -81.48% | -0.644 |
| ql_accept_842_c_bt_downside__costs_cost_multiplier_0_0 | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -62.43% | -0.304 |
| ql_accept_842_c_bt_downside__baseline | ql_accept_842_c_bt_downside | beta_downside | SUCCEEDED | -72.90% | -0.454 |
| factor_beta_upside_1.0.0_weekly_20270101T193951988549Z | ql_accept_842_c | beta_upside | SUCCEEDED | — | -1.456 |
| factor_beta_ordinary_1.0.0_weekly_20270101T193902482095Z | ql_accept_842_c | beta_ordinary | SUCCEEDED | — | -1.299 |
| factor_beta_downside_1.0.0_weekly_20270101T193659327910Z | ql_accept_842_c | beta_downside | SUCCEEDED | — | -0.542 |

## 9. Reproduction evidence

**Factor-level recomputation (`factor reproduce`):** all three **IDENTICAL** — verification `factor_recomputation`, recomputation performed true, values exact match max_abs_diff **0.0** (0 mismatches over 9,810,069 / 9,810,244 / 9,810,244 values), metric diffs 0.0, data_version recorded = reproduced = `dv_3d1780008440`. Execution wall 21.5s / 31.2s / 20.1s, peak RSS 941 / 953 / 937 MB.

**Study-level cache verification (`research reproduce --id <study> --mode cache_verification`):** all three **IDENTICAL** — `baseline_report_unchanged=true`, `nodes_cached=19`, `nodes_computed=0`, `diffs=[]`, `numeric_diffs=[]`, elapsed 0.41s / 0.52s / 0.35s; frozen values/lineage hash- and data_version-verified without re-executing factor code.

**Study-level FULL reproduction (`research reproduce --id ql_accept_842_c_bt_downside --mode full`):** classification **NUMERICALLY_EQUIVALENT** (mode `full_uncached_recompute`, identical=false, `diffs=[]`, `numeric_diffs=[]`); elapsed_seconds **57.144** (engine internal), peak_memory_mb **13123.45**, nodes_cached n/a (not reported) / nodes_computed **32**; CLI wall full_repro exit=0 elapsed=879s finished_utc=2027-01-01T21:26:19Z; `external_factor_reproduction` classification **IDENTICAL**, recomputation_performed=True, feature `beta_downside` values max_abs_diff **0.0** / mismatches 0, metrics_max_abs_diff 0.0, factor execution wall 13.7712s / peak 923.19 MB / cpu 13.5861s, execution_id exec_20270102051146_1e48ff45; data_version dv_3d1780008440 = dv_3d1780008440; reproduced_dir `/private/tmp/ql_accept_842_C2/research/phase4_1/reproductions/ql_accept_842_c_bt_downside/full/research/phase4_1/ql_accept_842_c_bt_downside`. Baseline report was not overwritten.

**Not run (disclosed):** optional liquidity-neutralized variant `ql_accept_842_c_bt_downside_liq` NOT RUN per coordinator instruction; factor-level `factor neutralize --factor` / `factor correlate --factors` unsupported for custom factors (`E_UNSUPPORTED_CAPABILITY`, custom factors not in built-in FactorRegistry); transformations override (`raw_unneutralized`) not used due to known no-op defect in e508243 (fixed generically on platform commit `5e78ce3`; point-in-time note).

## 10. Exact reproduction commands

```bash
R() { uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_C2 "$@"; }
R factor test --research-id ql_accept_842_c --factor-id beta_downside --version 1.0.0 --json
R factor test --research-id ql_accept_842_c --factor-id beta_ordinary --version 1.0.0 --json
R factor test --research-id ql_accept_842_c --factor-id beta_upside --version 1.0.0 --json
R factor validate --research-id ql_accept_842_c --factor-id beta_downside --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --json
R factor validate --research-id ql_accept_842_c --factor-id beta_ordinary --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --json
R factor validate --research-id ql_accept_842_c --factor-id beta_upside --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --json
R factor run --research-id ql_accept_842_c --factor-id beta_downside --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --json
R factor run --research-id ql_accept_842_c --factor-id beta_ordinary --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --json
R factor run --research-id ql_accept_842_c --factor-id beta_upside --version 1.0.0 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --json
R factor reproduce --research-id ql_accept_842_c --factor-id beta_downside --version 1.0.0 --run-id factor_beta_downside_1.0.0_weekly_20270101T193659327910Z --json
R factor reproduce --research-id ql_accept_842_c --factor-id beta_ordinary --version 1.0.0 --run-id factor_beta_ordinary_1.0.0_weekly_20270101T193902482095Z --json
R factor reproduce --research-id ql_accept_842_c --factor-id beta_upside --version 1.0.0 --run-id factor_beta_upside_1.0.0_weekly_20270101T193951988549Z --json
R research reproduce --id ql_accept_842_c_bt_downside --mode cache_verification --json
R research reproduce --id ql_accept_842_c_bt_ordinary --mode cache_verification --json
R research reproduce --id ql_accept_842_c_bt_upside --mode cache_verification --json
# full reproduction (primary; run only in an approved serialized slot):
R research reproduce --id ql_accept_842_c_bt_downside --mode full --json
```

Backtest commands (per study; dry-run is the same with `--dry-run` appended and no side effects):

```bash
R lab backtest run --custom-factor --factor-research-id ql_accept_842_c --factor-id beta_downside --factor-version 1.0.0 --factor-run-id factor_beta_downside_1.0.0_weekly_20270101T193659327910Z --research-id ql_accept_842_c_bt_downside --name ql_accept_842_c_bt_downside_top30 --question <frozen question> --hypothesis <frozen hypothesis> --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --json
R lab backtest run --custom-factor --factor-research-id ql_accept_842_c --factor-id beta_ordinary --factor-version 1.0.0 --factor-run-id factor_beta_ordinary_1.0.0_weekly_20270101T193902482095Z --research-id ql_accept_842_c_bt_ordinary --name ql_accept_842_c_bt_ordinary_top30 --question <frozen question> --hypothesis <frozen hypothesis> --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --json
R lab backtest run --custom-factor --factor-research-id ql_accept_842_c --factor-id beta_upside --factor-version 1.0.0 --factor-run-id factor_beta_upside_1.0.0_weekly_20270101T193951988549Z --research-id ql_accept_842_c_bt_upside --name ql_accept_842_c_bt_upside_top30 --question <frozen question> --hypothesis <frozen hypothesis> --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --json
```

## 11. Run metrics, governance and failures

- **Model / effort:** sonnet / high; worker C2 (fresh session, Orca task `task_bdfa7ffe77c5`).
- **Phase 1 elapsed:** started 2027-01-01T18:51:12Z, workspace created 19:08:36Z, approval request written 19:12:39Z → 1287 s from session start (243 s from workspace creation).
- **Phase 2 started:** 2027-01-01T19:15:25Z; report built 2027-01-01T21:26:57Z; phase-2 elapsed at build 7892 s.
- **Factor tests:** ~10-11 s CLI each (tests execution wall 0.69/0.82/1.01 s; smoke 0.37/0.52/0.62 s; peak ~82-90 MB).
- **Factor validations:** 74 s (downside), 89 s (ordinary), 99 s (upside); each runs multiple full-panel executions under 4-CPU/8GB profile.
- **Factor runs:** CLI ~45-50 s each when host quiet (execution wall 20.6/31.2/20.1 s; cpu 19.2/25.6/18.7 s; peak 1017/953/937 MB; values parquet 54/74/61 MB).
- **Factor reproduce:** 53 s / 82 s / 78 s CLI (execution wall 21.5/31.2/20.1 s; peak ~937-953 MB); values exact 0.0.
- **Backtests (6 experiments each):** downside wall 972 s (peak RSS 8,900 MB; engine internal elapsed 43.1 s; started 20:18:04Z finished 20:34:12Z), ordinary wall 51 s (peak 11,604 MB; internal 47.8 s), upside wall 978 s (peak 10,993 MB; internal 49.0 s). The long walls coincided with another worker's concurrent ~7.5 GB job and host swap at ~14/15 GB (swapins/outs high); no OOM. Engine timings e.g. downside: panel_load 8.1 s, analytics 18.8 s, benchmarks 14.5 s, validation 1.1 s; 24 nodes cached / 12 computed; plan hashes d9e43a736bf93734 / 1e77a76604b0b17e / 19e3b42598523d89.
- **Cache verification:** 1-2 s each; nodes cached 19, computed 0.
- **Full study reproduction (primary ql_accept_842_c_bt_downside only):** CLI wall 879 s under host contention (engine internal elapsed_seconds 57.144 s; external factor recomputation execution wall 13.77 s, cpu 13.59 s, peak 923 MB; study peak_memory_mb 13,123.45 MB; nodes_computed 32); classification NUMERICALLY_EQUIVALENT, external_factor_reproduction IDENTICAL (values exact 0.0 diff).
- **Disk:** artifacts dir `/tmp/ql_accept_842_C2` ≈ 1.7 GB after three backtests and reproductions (values parquet 189 MB, execution work dirs ~1 GB, reports/plans ~0.5 GB); disk free > 400 GB; backtest reports ~7.9 MB HTML/1.4 MB JSON/0.5 MB MD each; 3 studies + reproductions fit comfortably.
- **Platform source reads:** none under `src/quantlab` (docs, skills, CLI help/JSON, artifacts only). No platform/approved edits, no git commit, no network, production data read-only.
- **Temp scripts:** `/tmp/ql_accept_842_C2/phase2/analysis_cross_factor.py`, `/tmp/ql_accept_842_C2/final/build_acceptance_c.py`, inline python3 heredocs for JSON parsing/hashes/evidence copying.
- **Failures / deviations:** (1) wrong-id backtest `ql_accept_842_c_down` started from the first coordinator message was killed after the corrected `ql_accept_842_c_bt_*` ids arrived and moved to `/tmp/ql_accept_842_C2/phase2/backtest/discarded_study_ql_accept_842_c_down` (partial scaffold only, no experiments). **Post-review disclosure:** the killed attempt also left a stale `RUNNING` row for `ql_accept_842_c_down` (version 1, no `runs` row) in `research/phase4_1/engine.sqlite` and an empty directory `research/phase4_1/ql_accept_842_c_down`, and no FAILED lab experiment record; it produced no result and is excluded from all counts; `research status --id ql_accept_842_c_down` would report `RUNNING` (see `docs/PHASE8_4_2_CORRECTIONS.md`); (2) `factor neutralize --factor beta_downside` and `factor correlate --factors ...` return `E_UNSUPPORTED_CAPABILITY` (custom factors not in built-in FactorRegistry); (3) liquidity variant skipped per coordinator; (4) ordinary/upside full study reproduction not run per coordinator; (5) primary full study reproduction completed NUMERICALLY_EQUIVALENT (external factor recomputation IDENTICAL) in 879 s CLI wall / 57.1 s internal under contention; (6) host contention caused long walls on downside/upside backtests (972/978 s) and primary full reproduction (879 s) while engine compute itself was 43-57 s; peak RSS up to 13.1 GB, no OOM.

## 12. Final honest conclusion

On 2016-2025 A-share data (`dv_3d1780008440`), trailing 120-day downside, ordinary and upside beta computed against the platform equal-weight `market_return` proxy do **not** support the frozen low-beta hypothesis. Raw 5-day Rank IC is slightly negative but insignificant; theoretical frictionless quantiles and monotonicity lean toward higher beta earning higher returns; executable low-beta Top30 portfolios after A-share costs lose heavily versus theoretical EW (+56.93%) and CSI500 (-1.97%), with downside (-72.90%) below the high-turnover random_top_n control (-68.16%) and ordinary (-60.07%)/upside (-43.85%) above it. Downside beta is distinct from ordinary beta (mean cross-sectional rank corr 0.743) and far less correlated with upside beta (0.338). All results are **EXPLORATORY** historical simulations with a **FAIL** quality gate (critical survivorship, noncritical delisting), disclosed data limitations, and no prospective validation; the negative result and all variants are retained without post-hoc direction changes.

