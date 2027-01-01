# Phase 8.4.2 Independent Acceptance B — Market-Model Residual Volatility Custom Factor (`mm_resid_vol`)

> **Post-review note (2027-01-02):** this report is preserved as produced during independent acceptance (commit `e508243`/`7954fea`). Explanatory corrections made after independent review round 1 are listed in `docs/PHASE8_4_2_CORRECTIONS.md`; platform defects found here were fixed on the branch (`e508243`, `5e78ce3`, and review-round-1 fixes). Acceptance artifacts were not regenerated.


**Status:** EXPLORATORY_COMPLETED · **Research ID:** `ql_accept_842_b` · **Factor:** `mm_resid_vol` · **Data version:** `dv_3d1780008440` · **Platform commit:** `e508243`

**Scope:** Independent quantitative research in a fresh Orca worker session/worktree; no platform source/Skills/tests modified; production data read-only (`<QUANTLAB_DATA_DIR>`); artifacts isolated under `/tmp/ql_accept_842_B`; no Git commit; no self-approval; all results EXPLORATORY (2016–2025 history previously viewed).

## 1. Answer in brief

- Both final approved versions (`1.0.2`, window=60; `1.1.2`, window=120) pass `factor test` (15 workspace tests each), full 19-check unified validation (0 FAIL; `1.0.2` 17 PASS/2 WARN incl. duplicate `volatility_60` non-blocking WARN, `1.1.2` 18 PASS/1 WARN `resource_limits`), and `factor reproduce` IDENTICAL for all four evaluation runs.
- Frozen hypothesis sign (higher market-model residual volatility → lower subsequent returns; `lower_is_better`) is supported at 5d and 20d horizons: 60d RankIC −0.0629 (HAC t −9.30) / −0.0973 (t −8.92); 120d RankIC −0.0545 (t −7.70) / −0.0874 (t −7.57). **Negative result retained:** at 1d/2d the IC/RankIC signs are positive (short-horizon reversal), so the relation is horizon-dependent.
- Long-only weekly Top30 low-residual-volatility backtests (cap,industry neutralized, A-share costs) beat theoretical EW and CSI500 in-sample: 60d cumulative 127.24% (Sharpe 0.509, maxDD −41.46%) and 120d 162.86% (Sharpe 0.566, maxDD −37.53%) vs EW 56.93% / CSI500 −1.97% / random_top_n −68.16%. Cost 2× still 67.83%/113.00%; monthly rebalance and top-n robustness retained.
- Important caveats: this is a **1-factor MARKET_MODEL residual volatility** proxy (not multifactor idiosyncratic volatility); 60d rank correlation with built-in `volatility_60` is **0.9571** (validation WARN, disclosed, non-blocking); attribution shows large `volatility_20` exposure contribution; quality gate **FAIL** (critical `survivorship`, noncritical `delisting`, inconclusive `reproducibility`; `exploratory_allowed=false`, `formal_alpha_allowed=false`). No formal alpha or OOS claim.

## 2. Frozen hypothesis, formula and handling

- **Question:** Over 2016-01-01..2025-12-31 A-shares, does market-model residual volatility (trailing 1-factor rolling OLS of stock daily_return on equal-weight market_return, windows 60 and 120 trading days) cross-sectionally predict forward returns, and does a low-residual-volatility long-only tilt earn positive alpha after costs and cap/industry controls? (EXPLORATORY; all history previously viewed; not OOS)
- **Hypothesis (frozen 2027-01-01T16:38:26+00:00):** Frozen before any factor execution: (1) higher market-model residual volatility RESIDVOL_i,t(W) = trailing std of OLS residuals from r_i,d = alpha_i + beta_i * r_m,d + eps_i,d over W in {60,120} paired trading days is associated with lower subsequent returns; expected 20-trading-day forward Rank IC is NEGATIVE (HAC t < 0) and factor direction is lower_is_better; (2) a weekly rebalanced Top30 low-residual-volatility long-only portfolio is expected to show modest or no alpha vs theoretical equal-weight and CSI500 benchmarks after A-share costs and cap/industry neutralization; falsified if realized 20d Rank IC is not negative or the long-only tilt fails to beat the theoretical equal-weight benchmark after costs. This is a 1-factor market-model residual volatility proxy, NOT full multifactor idiosyncratic volatility (no size/value factors).
- **Model:** `r_{i,d} = alpha_i + beta_i * r_{m,d} + eps_{i,d}` (intercept included), per stock i over trailing `W` trading-day window rows `t-W+1..t`.
- **Factor:** `RESIDVOL_{i,t}(W) = sqrt(SSE / (n - 2))`; n = number of pairwise-complete finite `(daily_return, market_return)` rows in the window; residual degrees of freedom n−2.
- **Windows / parameters:** `W ∈ {60, 120}`; `min_observations = ceil(0.8*W)` → 48 for 60d, 96 for 120d; `window` int ≥ 3 and ≤ lookback=120; `min_observations` int in [3, window].
- **Market benchmark definition:** platform PIT field `market_return` = equal-weight cross-sectional aggregate/mean of `daily_return` (deps `stock_bars`, `adj_factors`, `stock_dividends`), available close of day t; explicitly **not** an official index or Fama-French MKT.
- **Fields / units:** `daily_return` = total-return decimal fraction (adjusted for corporate actions + dividends, close t); `market_return` = fraction (close t); output = residual return std in fraction units.
- **PIT / missing / degenerate handling:** strictly trailing loop (value at t reads only rows ≤ t); no look-ahead; no clipping/winsorization. Any row where either field is NaN/±Inf is dropped pairwise for that stock-window; no imputation/forward-fill; NaN if n < min_observations or n < 3 or market variance `Sxx/n <= 1e-20` (constant/degenerate market return). Exact fit (e.g. constant stock return with varying market) returns 0.0. Rows t < W−1 in the slice return NaN. Never ±Inf.
- **Universe for portfolio backtests:** SH/SZ (no BJ), ST excluded in research mode (SZSE-only ST history; SH/BJ unknown kept in research mode), suspended/zero-volume excluded, min_listing_days=250, PIT eligibility; no cap/price filters.

## 3. Data version, coverage and factor distribution

- **Data version:** `dv_3d1780008440` (stock_bars 2015-01-05..2026-12-31; period evaluated 2016-01-01..2025-12-31; 2016-2025 EXPLORATORY).
- **60d (1.0.2) factor coverage:** finite coverage ratio 0.9889 over 9,107,799 eligible stock-days; valid factor stock-days 9,006,463; missing ratio 0.0111; mean valid names/date 3289.4; window dates 2430; dates with min names 2430. Factor stats: mean 0.02259, std 0.01036, p01 0.00722, p50 0.02070, p99 0.05495 (n=9,739,636).
- **120d (1.1.2) factor coverage:** finite coverage ratio 0.9807 over 9,107,799 eligible stock-days; valid factor stock-days 8,932,405; missing ratio 0.0193; mean valid names/date 3262.4; window dates 2430; dates with min names 2430. Factor stats: mean 0.02314, std 0.00907, p01 0.00834, p50 0.02180, p99 0.04984 (n=9,552,824).
- Full-grid validation output: 2708 days × 5565 symbols (warm-up 2014-11-14..2025-12-31); NaN ratio over full grid 0.3266 (60d) / 0.3474 (120d).

## 4. Versions, approvals, hashes and line counts

| Version | Window | min_obs | code_hash | metadata_hash | content_hash | approval |
|---|---|---|---|---|---|---|
| 1.0.2 | 60 | 48 | `5b8088df7543e43577be54f0dc5d08c030705390a8220f4400234dc44632fb60` | `7156aa56e3c96bba8ddc3566ca0c111d80223e8a4de1578f293fd847b215f305` | `acfd2a8d737edfde01ca50e646ef73965ec0bdd954812d6a28b00949bee69569` | apr_e3d061bd92323dec (coordinator-quantlab) |
| 1.1.2 | 120 | 96 | `3345c3d32c570fe0093d979b07df297a791476b1eed0a41f77c0c5140bf7ac80` | `0c88a1c283ee9c1994c2d84a8a0665c0c916eb9e72ca71cebc6a0303ea68a3e3` | `f330ea879284923a025a05336f371781e011feef4becf7c8c1e3d25f7db4b2a9` | apr_551e06c441896010 (coordinator-quantlab) |

- **Auxiliary hashes (all versions tests shared per revision):** final `tests/reference.py` `62133afc36964da902e94f3b57a78f336cd694fbd97820d97fddad4401eef345` (69 lines, unchanged since Phase 1); final `tests/test_factor.py` `7f4fec1fcc8db756cb52719ba7ec5b103cf38760b55fd6719ca2d89bfc76491d` (439 lines).
- **Code line counts:** `factors/mm_resid_vol/factor.py` 170 lines; `tests/reference.py` 69 lines; `tests/test_factor.py` 439 lines; total 678 lines.
- **Approval history (explicit coordinator review; no self-approval):** reviews `/tmp/ql_accept_842_B/coordinator_review_B.txt` and `coordinator_review_B_v3.txt`. Approvals: 1.0.0 `apr_a99cabcf568602ac`, 1.1.0 `apr_9ab25409ec95d1a6`, 1.0.1 `apr_43a2629f33a56929`, 1.1.1 `apr_a12fba2cc933039a`, 1.0.2 `apr_e3d061bd92323dec`, 1.1.2 `apr_551e06c441896010`. Scope `TRUSTED_SUBPROCESS_REVIEWED_CODE`; backend `trusted_subprocess`; isolation claim `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` (**NOT an OS sandbox**; filesystem/network not OS-enforced; data boundary API-level). Container backend live-probed UNAVAILABLE (Docker daemon/Podman VM unavailable).

### 4.1 Superseded version history (honest disclosure)

- **1.0.0** — IMMUTABLE; approved apr_a99cabcf568602ac; validation PASS 17 PASS/2 WARN; factor test FAIL 6/15 (not hidden/waived). code_hash `ef755858ea6b0e8d713f558cfe1a22ce2ad9a53d1aec972e1da36f770c37e6da`, metadata_hash `330b928225ccb2f4fe6afd06c1b60a24654c08ce6ce93551de13436d2f125574`, content_hash `01c2b9ad848afed28b32d66234d02aada7aa3e94e046b27f77cb1f64d233199b`, tests sha256 `a93bfb698a2cf2c1e6b8cac32d569527e2b8ccbb573d7552960e2c8e30b528c8`. Test evidence: exec_20270102015702_a807ecdb (FAILED, 6 failed/9 passed; 4 platform reference.py staging FileNotFoundError + 2/3 _synthetic_panel IndexError in approved test helper).
- **1.1.0** — IMMUTABLE; approved apr_9ab25409ec95d1a6; validation PASS 18 PASS/1 WARN; factor test not run after 1.0.0 test failure; superseded. code_hash `3c432df67719277e464b6240768e7377bd3e047798bb20b517e0a09871e2c54c`, metadata_hash `a8294879b62cf7d8b8d76c1c626172d959459e0721500b960dad91cce399e6d1`, content_hash `99035adc285ddb4354c5e564df8a7d84410de02044786c135a8f7baea1d115a3`, tests sha256 `a93bfb698a2cf2c1e6b8cac32d569527e2b8ccbb573d7552960e2c8e30b528c8`.
- **1.0.1** — IMMUTABLE; approved apr_43a2629f33a56929 but UNUSABLE for factor test; never executed. code_hash `97dc304eb1d270998cf9bb6c61e7849b89add5ca559430b8dcb506d732ffb886`, metadata_hash `1f1720c310b752b87f6a8ebc2a53d808518f8946ddf4c319a03df48bcbd05056`, content_hash `8befc3846b753e10dc19f4bfe15d883bd3d48497922cde21eca46d7317cc0eec`, tests sha256 `a313229e88c82bbf782ce25919497c94738a1d5948d7d46392fd4cf45201c0cc`. tests/test_factor.py still hard-coded factor_version "1.0.0" and default window=60/min_obs=48; fails on 1.0.1 snapshot (and 1.1.x); fixed in version-agnostic v3
- **1.1.1** — IMMUTABLE; approved apr_a12fba2cc933039a but UNUSABLE for factor test; never executed. code_hash `22752370578fab58eced0fc5babdaa0974ab99f3787de611205bf722bb580498`, metadata_hash `19c63e1fa347e738d30873007e6eafe33d1a4c2c92d07ac3c8570e99e92bae25`, content_hash `9bf08e39a8395a1687db97722652fa8ee741d8969d179a2ed8a20f29a72cff1e`, tests sha256 `a313229e88c82bbf782ce25919497c94738a1d5948d7d46392fd4cf45201c0cc`. same version-hardcoded tests; superseded by 1.1.2 before execution
- **1.0.0 factor test failure detail (not hidden/waived):** `exec_20270102015702_a807ecdb` FAILED 6 failed/9 passed. Causes: (a) platform staging defect — test work dir copied only `factor.py` + `test_factor.py`, so `_load_reference()` raised FileNotFoundError for `reference.py` (4 tests); (b) bug in approved `tests/test_factor.py` `_synthetic_panel`: unguarded fixed indices (`r[40,3]`, `r[17,1]`, `m[17,2]`, `m[25,0]`) raised IndexError for small synthetic panels (2 tests, plus 1 latent). Fixed in later test revisions; platform staging fixed in `e508243`.
- **1.0.1 / 1.1.1:** approved by coordinator but never executed; found to still hard-code `factor_version == "1.0.0"` and default `window=60/min_obs=48` assertions in the shared workspace test file; superseded unexecuted by version-agnostic tests in 1.0.2/1.1.2.

## 5. Independent reference, tests and validation (final versions)

- **Independent reference:** `tests/reference.py` implements explicit per-(day,symbol) loops and OLS normal equations with intercept; does not import `factor.py`. Validation `reference_comparison` PASS: 60d max_abs_diff 1.39e-17 (2728 compared); 120d max_abs_diff 1.39e-17 (2248 compared).
- **`factor test` 1.0.2 (60d):** PASS; `...............                                                          [100%]
15 passed in 0.40s`; test execution exec_20270102031715_b6364719 wall 1.1678s peak 106.52 MB; smoke compute exec_20270102031718_2fef0faf wall 0.5513s; static checks all PASS (metadata_contract, workspace_test_file, workspace_reference_file, python_syntax, static_safety_scan).
- **`factor validate` 1.0.2 (60d):** status **PASS**, summary {'FAIL': 0, 'PASS': 17, 'SKIP': 0, 'WARN': 2}, failed [], warnings ['duplicate_factor', 'resource_limits'], elapsed 68.472s.

| check_id | status | detail |
|---|---|---|
| metadata_contract | PASS | metadata contract valid |
| dependency_code_version | PASS | registered snapshot hash matches metadata hash and dependency version is recorded |
| input_fields | PASS | declared fields available: ['daily_return', 'market_return'] |
| output_schema | PASS | dense output shape (2708, 5565) aligned to slice (2708 days x 5565 symbols), dtype float64 |
| time_index | PASS | slice calendar 2014-11-14..2025-12-31 strictly increasing and unique; output aligned by (date,symbol) grid |
| nan_inf | PASS | no +/-Inf values; NaN ratio over full grid 0.3266 |
| coverage | PASS | finite coverage ratio 0.9889 over 9107799 eligible stock-days |
| constant_factor | PASS | factor varies (overall std=0.0100787, max cross-sectional std=0.0121786) |
| extreme_values | PASS | no extreme values above 1e12; distribution reported |
| repeat_determinism | PASS | repeat execution identical (n_compared=2728, max_abs_diff=0.0) |
| symbol_alignment | PASS | symbol-order invariant (permutation n=10; max_abs_diff=0.0) |
| missing_value_handling | PASS | execution handles NaN inputs without crashing/Inf (injected NaN into 3x5 cells; output NaN ratio 0.3180) |
| window_boundary | PASS | short-history slice (119 rows < lookback=120) handled without crash/Inf; finite values=74 (early rows may be NaN by design) |
| truncation_check | PASS | trailing-only invariance holds on 1493 rows <= 2020-12-28 (max_abs full-vs-trunc=0.0, full-vs-perturbed=0.0) |
| future_data_perturbation | PASS | perturbing rows after 2020-12-28 does not change prior values (max_abs_diff=0.0) |
| duplicate_factor | WARN | very high rank correlation (>=0.95) with built-in factor(s): [('volatility_60', 0.9571)]; policy=NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE |
| reference_comparison | PASS | independent reference matches on sample (400x10; max_abs_diff=1.3877787807814457e-17, n_compared=2728) |
| resource_limits | WARN | executions within requested limits; trusted subprocess enforces wall timeout/RLIMIT_CPU/RLIMIT_FSIZE/RSS-poll/concurrency; filesystem & network isolation NOT enforced (no OS sandbox) |
| static_safety_scan | PASS | advisory static scan: no suspicious patterns found (NOT a sandbox; not proof of safety) |

- **`factor test` 1.1.2 (120d):** PASS; `...............                                                          [100%]
15 passed in 0.59s`; test execution exec_20270102031535_b654440d wall 1.4229s peak 111.05 MB; smoke compute exec_20270102031538_4cb72d47 wall 0.5745s; static checks all PASS (metadata_contract, workspace_test_file, workspace_reference_file, python_syntax, static_safety_scan).
- **`factor validate` 1.1.2 (120d):** status **PASS**, summary {'FAIL': 0, 'PASS': 18, 'SKIP': 0, 'WARN': 1}, failed [], warnings ['resource_limits'], elapsed 81.478s.

| check_id | status | detail |
|---|---|---|
| metadata_contract | PASS | metadata contract valid |
| dependency_code_version | PASS | registered snapshot hash matches metadata hash and dependency version is recorded |
| input_fields | PASS | declared fields available: ['daily_return', 'market_return'] |
| output_schema | PASS | dense output shape (2708, 5565) aligned to slice (2708 days x 5565 symbols), dtype float64 |
| time_index | PASS | slice calendar 2014-11-14..2025-12-31 strictly increasing and unique; output aligned by (date,symbol) grid |
| nan_inf | PASS | no +/-Inf values; NaN ratio over full grid 0.3474 |
| coverage | PASS | finite coverage ratio 0.9807 over 9107799 eligible stock-days |
| constant_factor | PASS | factor varies (overall std=0.00883226, max cross-sectional std=0.0105339) |
| extreme_values | PASS | no extreme values above 1e12; distribution reported |
| repeat_determinism | PASS | repeat execution identical (n_compared=2248, max_abs_diff=0.0) |
| symbol_alignment | PASS | symbol-order invariant (permutation n=10; max_abs_diff=0.0) |
| missing_value_handling | PASS | execution handles NaN inputs without crashing/Inf (injected NaN into 3x5 cells; output NaN ratio 0.4380) |
| window_boundary | PASS | short-history slice (119 rows < lookback=120) handled without crash/Inf; finite values=0 (early rows may be NaN by design) |
| truncation_check | PASS | trailing-only invariance holds on 1493 rows <= 2020-12-28 (max_abs full-vs-trunc=0.0, full-vs-perturbed=0.0) |
| future_data_perturbation | PASS | perturbing rows after 2020-12-28 does not change prior values (max_abs_diff=0.0) |
| duplicate_factor | PASS | no duplicate built-in factor detected (checked 63 candidates; max /rank corr/=0.8906653183625078) |
| reference_comparison | PASS | independent reference matches on sample (400x10; max_abs_diff=1.3877787807814457e-17, n_compared=2248) |
| resource_limits | WARN | executions within requested limits; trusted subprocess enforces wall timeout/RLIMIT_CPU/RLIMIT_FSIZE/RSS-poll/concurrency; filesystem & network isolation NOT enforced (no OS sandbox) |
| static_safety_scan | PASS | advisory static scan: no suspicious patterns found (NOT a sandbox; not proof of safety) |

- **Duplicate disclosure:** 60d `duplicate_factor` WARN: rank correlation 0.9571 with built-in `volatility_60` (`policy=NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`; correlations: volatility_60 pearson 0.9688/rank 0.9571, high_low_range_20 0.768, amplitude_20 0.765, turnover_mean_60 0.763, downside_volatility_20 0.746, volatility_20 0.721, log_market_cap −0.616). 120d: no duplicate, max |rank corr| 0.8907 (`volatility_60`, pearson 0.8855).

## 6. Factor evaluation — 60d vs 120d (weekly, 2016–2025, EXPLORATORY)

### 6.1 Primary IC / Rank IC / HAC / ICIR

| Version | Horizon | mean IC | IC HAC t | IC IR | mean RankIC | RankIC HAC t | RankIC HAC p | ICIR weekly | RankIC positive rate | n dates | mean names |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 60d (1.0.2) | 5 | -0.02052 | -3.37 | -0.157 | -0.06292 | -9.30 | 0.00e+00 | -0.432 | 0.337 | 510 | 3701.5 |
| 60d (1.0.2) | 20 | -0.05305 | -5.50 | -0.409 | -0.09732 | -8.92 | 0.00e+00 | -0.666 | 0.241 | 507 | 3694.2 |
| 120d (1.1.2) | 5 | -0.01614 | -2.58 | -0.121 | -0.05448 | -7.70 | 1.31e-14 | -0.353 | 0.347 | 510 | 3671.4 |
| 120d (1.1.2) | 20 | -0.04660 | -4.65 | -0.351 | -0.08736 | -7.57 | 3.64e-14 | -0.570 | 0.266 | 507 | 3663.8 |

### 6.2 IC decay across horizons 1/2/5/10/20 (same weekly signal)

| Version | Horizon | mean IC | IC HAC t | mean RankIC | RankIC HAC t | RankIC ICIR | RankIC pos. rate |
|---|---|---|---|---|---|---|---|
| 60d (1.0.2) | 1 | 0.04074 | 6.20 | 0.01137 | 1.61 | 0.075 | 0.538 |
| 60d (1.0.2) | 2 | 0.02737 | 4.21 | -0.00916 | -1.33 | -0.061 | 0.483 |
| 60d (1.0.2) | 5 | -0.02052 | -3.37 | -0.06292 | -9.30 | -0.432 | 0.337 |
| 60d (1.0.2) | 10 | -0.03632 | -4.60 | -0.07971 | -9.05 | -0.556 | 0.285 |
| 60d (1.0.2) | 20 | -0.05305 | -5.50 | -0.09732 | -8.92 | -0.666 | 0.241 |
| 120d (1.1.2) | 1 | 0.03603 | 5.45 | 0.01132 | 1.52 | 0.071 | 0.524 |
| 120d (1.1.2) | 2 | 0.02719 | 4.24 | -0.00427 | -0.61 | -0.027 | 0.507 |
| 120d (1.1.2) | 5 | -0.01614 | -2.58 | -0.05448 | -7.70 | -0.353 | 0.347 |
| 120d (1.1.2) | 10 | -0.03004 | -3.66 | -0.06976 | -7.48 | -0.456 | 0.310 |
| 120d (1.1.2) | 20 | -0.04660 | -4.65 | -0.08736 | -7.57 | -0.570 | 0.266 |

HAC = Newey-West Bartlett, lag=max(4, ceil(horizon/spacing)); weekly spacing 5d. **Note:** h1/h2 IC signs are positive (short-horizon reversal), while h5/h10/h20 are strongly negative; RankIC h1 is +0.0114/+0.0113 (t 1.61/1.52, not significant).

### 6.3 Quantile groups, monotonicity, theoretical long-short (frictionless, no costs/lots)

Direction ascending: group 1 = lowest factor value (lowest residual volatility).

| Version / run | Horizon | Group annualized returns G1..G5 | Group Sharpe G1..G5 | G1−G5 mean weekly | G1−G5 HAC t | Monotonicity Spearman mean | pos. rate |
|---|---|---|---|---|---|---|---|
| 60d | 5 | 14.2%, 12.2%, 9.7%, 4.7%, -3.6% | 0.73, 0.61, 0.50, 0.31, 0.03 | 0.284% | 2.84 | -0.103 | 0.425 |
| 60d | 20 | 68.8%, 70.0%, 54.4%, 29.3%, -14.7% | 1.42, 1.35, 1.12, 0.75, 0.03 | 1.158% | 3.51 | -0.254 | 0.337 |
| 120d | 5 | 12.8%, 11.9%, 8.6%, 5.1%, -1.5% | 0.69, 0.61, 0.46, 0.32, 0.10 | 0.214% | 2.07 | -0.100 | 0.439 |
| 120d | 20 | 66.3%, 65.6%, 50.8%, 31.1%, -9.7% | 1.42, 1.31, 1.08, 0.77, 0.13 | 0.997% | 2.88 | -0.229 | 0.353 |

- **Theoretical long-short (not tradable, no costs):** G1−G5 mean weekly return 0.284%/1.158% (60d h5/h20; HAC t 2.84/3.51), 0.214%/0.997% (120d h5/h20; t 2.07/2.88). Group cumulative theoretical returns (h5) 60d G1 +267.6% vs G5 −30.2%; h20 60d G1 +16,353% vs G5 −78.7% (overlapping 20d forward returns; frictionless theoretical only — not a portfolio result).
- **Coverage/turnover:** 60d coverage 0.9889, mean names 3289.4, mean one-way turnover 21.55% per rebalance (511 rebalances); 120d coverage 0.9807, mean names 3262.4, turnover 11.97%.
- **Neutralization in factor run:** `factor run` has no `--neutralize` option; outputs report `neutralization=[]`. Neutralization variants were therefore applied only in portfolio backtests (`--neutralize cap,industry`), and signal-neutralized IC diagnostics are reported inside the backtest report (Section 7).

## 7. Portfolio backtests (weekly Top30 low residual vol, 2016–2025, EXPLORATORY)

Design: `direction=ascending` (lowest residual vol = Top30), `top_n=30`, `max_weight=0.10`, `rebalance=weekly`, `horizon=5`, `seed=0`, `benchmarks=theoretical_equal_weight,csi500,random_top_n`, `neutralize=cap,industry`, A-share costs defaults (commission 0.03%, min 5 CNY, stamp duty sell-side historical schedule, transfer fee, slippage 5 bps) with robustness `portfolio.top_n [20,50]`, `portfolio.rebalance [monthly]`, `costs.cost_multiplier [0.0, 2.0]`. 6 experiments per study (baseline + 5 variants), all ingested as immutable lab experiment records.

### 7.1 Baseline headline and benchmarks

| Item | Cumulative | Annualized | Vol | Sharpe | MaxDD | Costs (CNY) |
|---|---|---|---|---|---|---|
| 60d Top30 `ql_accept_842_b` baseline | 127.24% | 8.89% | 21.16% | 0.509 | -41.46% | 375,076.35 |
| 120d Top30 `ql_accept_842_b_bt120` baseline | 162.86% | 10.54% | 22.04% | 0.566 | -37.53% | 297,517.02 |
| Theoretical equal-weight (gross) | 56.93% | 4.78% | 24.64% | 0.314 | -48.35% | n/a (gross) |
| CSI500 index 000905 (price, ex-div) | -1.97% | -0.21% | 22.51% | 0.104 | -43.13% | n/a |
| random_top_n control (seed 0, costs) | -68.16% | -11.19% | 23.13% | -0.396 | -80.77% | 534,620.42 |

Full baseline metrics: 60d calmar 0.214, Sortino 0.678, avg positions 30.3, trades 13,295, annualized turnover 22.56x, avg cash 1.78%, final NAV 2,272,365.76; 120d calmar 0.281, Sortino 0.753, avg positions 30.2, trades 12,427, annualized turnover 14.93x, avg cash 1.71%, final NAV 2,628,558.48.

### 7.2 Robustness / cost / rebalance variants (all 6 experiments)

| Study | Experiment | Cumulative | Annualized | Sharpe | MaxDD | Costs CNY | Turnover | Trades | Excess ann vs EW | IR |
|---|---|---|---|---|---|---|---|---|---|---|
| 60d | baseline | 127.24% | 8.89% | 0.509 | -41.46% | 375,076 | 22.56 | 13295 | 2.17% | 0.229 |
| 60d | portfolio_top_n_20 | 139.98% | 9.50% | 0.532 | -37.82% | 393,036 | 23.53 | 9785 | 2.80% | 0.273 |
| 60d | portfolio_top_n_50 | 115.77% | 8.30% | 0.487 | -42.54% | 362,962 | 21.07 | 19282 | 1.59% | 0.179 |
| 60d | portfolio_rebalance_monthly | 122.98% | 8.67% | 0.506 | -43.66% | 208,409 | 12.89 | 4996 | 2.36% | 0.214 |
| 60d | costs_cost_multiplier_0_0 | 206.56% | 12.32% | 0.655 | -38.48% | 0 | 22.67 | 13850 | 5.29% | 0.560 |
| 60d | costs_cost_multiplier_2_0 | 67.83% | 5.52% | 0.361 | -44.45% | 641,695 | 22.48 | 12812 | -0.98% | -0.103 |
| 120d | baseline | 162.86% | 10.54% | 0.566 | -37.53% | 297,517 | 14.93 | 12427 | 3.88% | 0.399 |
| 120d | portfolio_top_n_20 | 143.20% | 9.65% | 0.526 | -39.65% | 282,010 | 15.58 | 9042 | 3.12% | 0.296 |
| 120d | portfolio_top_n_50 | 137.44% | 9.38% | 0.524 | -40.55% | 278,010 | 13.64 | 17168 | 2.73% | 0.308 |
| 120d | portfolio_rebalance_monthly | 161.64% | 10.49% | 0.571 | -40.54% | 172,736 | 9.04 | 4387 | 4.22% | 0.378 |
| 120d | costs_cost_multiplier_0_0 | 224.32% | 12.98% | 0.664 | -35.46% | 0 | 14.97 | 12856 | 6.07% | 0.626 |
| 120d | costs_cost_multiplier_2_0 | 113.00% | 8.16% | 0.467 | -39.56% | 534,237 | 14.91 | 12079 | 1.69% | 0.173 |

- **Cost sensitivity:** zero-cost cumulative 206.56% (60d) / 224.32% (120d); 2× cost cumulative 67.83% / 113.00%; baseline (1×) 127.24% / 162.86%. Costs erode substantial return; at 2× cost still above EW cumulative but excess is much smaller than zero-cost.
- **Baseline cost breakdown:** 60d total 375,076.35 CNY = commission 115,788.01 + stamp duty 114,950.55 + transfer fee 4,259.69 + slippage 140,078.10 (ratio 0.2913 of avg NAV, 0.00134 of traded notional); 120d total 297,517.02 CNY = commission 101,556.40 + stamp duty 86,947.43 + transfer fee 3,170.96 + slippage 105,842.23 (ratio 0.2023 of avg NAV, 0.00141 of traded notional). Policy: null not zero-filled; components from engine trades.
- **Top30 robustness:** 60d top_n=20 cumulative 139.98%/Sharpe 0.532, top_n=50 115.77%/Sharpe 0.487; 120d top_n=20 143.20%/0.526, top_n=50 137.44%/0.524. Monthly rebalance: 60d 122.98% (costs 208,409, turnover 12.89x), 120d 161.64% (costs 172,736, turnover 9.04x).

### 7.3 Backtest signal-neutralized diagnostics and attribution

- **60d signal neutralized (cap/industry):** RankIC h5 -0.05843 (HAC t -10.30, ICIR -0.475, positive rate 0.318, n=509); 10-group G1−G10 mean weekly 0.262% (t 2.78); G1/G10 annualized 15.6% / -1.2%; monotonicity Spearman -0.104. Attribution contribution sums: volatility_20 0.285, amount_mean_20 0.183, industry -0.133, log_market_cap -0.099, specific -0.078 (specific share of active sum -0.495; approximate, not a risk-model attribution).
- **120d signal neutralized (cap/industry):** RankIC h5 -0.05160 (HAC t -8.72, ICIR -0.398, positive rate 0.326, n=509); 10-group G1−G10 mean weekly 0.235% (t 2.41); G1/G10 annualized 15.6% / 0.2%; monotonicity Spearman -0.105. Attribution contribution sums: volatility_20 0.288, amount_mean_20 0.193, industry -0.051, log_market_cap -0.079, specific -0.142 (specific share of active sum -0.679; approximate, not a risk-model attribution).
- **Capacity (model-conditional, not real capacity):** 60d baseline avg daily traded notional 115,290.76 CNY, max daily 2,688,547.63, annualized one-way turnover ratio 217.6x; 120d avg daily 87,113.12, max daily 1,393,920.41, turnover ratio 143.9x. No calibrated impact/auction volume.

### 7.4 Yearly baseline returns

| Year | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| 60d | 27.72% | -10.36% | -29.37% | 25.18% | 16.68% | 15.19% | -4.59% | 15.16% | 18.46% | 28.33% |
| 120d | 24.65% | -10.35% | -16.22% | 33.35% | 7.95% | 22.55% | -5.47% | 22.08% | 7.90% | 27.81% |

### 7.5 Optional liquidity-neutralized variant

- **`ql_accept_842_b_liq` NOT RUN:** a dry-run with `--neutralize cap,industry,liquidity` was executed (plan_hash `e66665e552f553a0`, dry-run elapsed 1.409s, no side effects), then the coordinator instructed to skip the actual run to conserve time/avoid heavy-job contention. No metrics exist and none are fabricated. Liquidity/joint neutralization metrics therefore remain unavailable.

## 8. Reproduction

### 8.1 Factor-level reproduction (all 4 runs)

- **1.0.2 h5** `factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z`: **IDENTICAL** (values_max_abs_diff 0.0, metrics_max_abs_diff 0.0).
- **1.0.2 h20** `factor_mm_resid_vol_1.0.2_weekly_20270101T192033065541Z`: **IDENTICAL** (values_max_abs_diff 0.0, metrics_max_abs_diff 0.0).
- **1.1.2 h5** `factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z`: **IDENTICAL** (values_max_abs_diff 0.0, metrics_max_abs_diff 0.0).
- **1.1.2 h20** `factor_mm_resid_vol_1.1.2_weekly_20270101T194008415575Z`: **IDENTICAL** (values_max_abs_diff 0.0, metrics_max_abs_diff 0.0).
- **`factor inspect`:** both final versions lifecycle `RESEARCHED`, validation PASS, working files match latest (`1.1.2`), 2 runs each, reproduction record latest IDENTICAL.

### 8.2 Study-level cache verification (light, hash-only)

- **ql_accept_842_b (60d):** **IDENTICAL**; baseline_report_unchanged=True; nodes_cached=19, nodes_computed=0; elapsed 0.351s; external_factor_recomputation=False; reproduced_dir `/private/tmp/ql_accept_842_B/research/phase4_1/reproductions/ql_accept_842_b/cache`.
- **ql_accept_842_b_bt120 (120d):** **IDENTICAL**; baseline_report_unchanged=True; nodes_cached=19, nodes_computed=0; elapsed 0.326s; external_factor_recomputation=False; reproduced_dir `/private/tmp/ql_accept_842_B/research/phase4_1/reproductions/ql_accept_842_b_bt120/cache`.

### 8.3 Study-level FULL reproduction

- **`ql_accept_842_b` (60d):** overall **NUMERICALLY_EQUIVALENT** (`identical=False`, `numeric_diffs=[]`, `diffs=[]`, `additive_fields=[]`); `external_factor_reproduction.classification=IDENTICAL`, `recomputation_performed=True`, method="approved factor code recomputed through the controlled execution backend; recomputed frozen values compared to recorded artifact; portfolio engine re-executed on frozen (IDENTICAL) or numerically equivalent recomputed values". Factor feature: version 1.0.2, run factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z, `values_max_abs_diff=0.0`, `values_n_mismatch=0`, `metrics_max_abs_diff=0.0`, recomputed values sha256 `bc5e193fd71e6dc6fa84ccf2992ed4f0a24cd590cf1d765384d9b053ac473b37` is **identical** to the recorded values sha256 (the earlier report assembly typo said "matches recorded values sha256 False"; `identical=False` refers to the overall study classification `NUMERICALLY_EQUIVALENT`, not the factor-values sha; the recomputed `.meta.json` sha differs because recomputation adds `recomputed_at`/`reproduced_from_run` fields — corrected per `docs/PHASE8_4_2_CORRECTIONS.md`). Factor recompute execution `exec_20270102045137_f74a2969`: backend trusted_subprocess, approval apr_e3d061bd92323dec, status SUCCEEDED, wall 11.0275s, cpu 10.7483s, peak 881.62 MB, isolation `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX`. Engine rerun: nodes_computed 32, elapsed 58.444s, peak memory 13453.75 MB, run_status COMPLETED, reproduced_dir `/private/tmp/ql_accept_842_B/research/phase4_1/reproductions/ql_accept_842_b/full/research/phase4_1/ql_accept_842_b`.
- **Wall-clock note:** the full reproduce process took ~1,942s (~32 min) wall from start file to result under heavy host load from concurrent acceptance workers (load average ~10–14), exceeding the coordinator 8-min threshold; internal recorded timings are much smaller (factor recompute 11.0s, engine rerun 58.4s), exit 0, no memory error (peak ~13.5 GB). Basis report bytes were confirmed unchanged (`baseline_report_unchanged` in cache verification; full reproduction writes isolated dir).
- **`ql_accept_842_b_bt120` (120d) FULL reproduction: NOT RUN** — coordinator instructed to skip after 60d full to conserve time; its `cache_verification` is IDENTICAL and all four factor-level `factor reproduce` are IDENTICAL. No result fabricated.

## 9. Experiment archive

- **Factor evaluation experiments (4):** `factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z` (v1.0.2 h5, run `factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z`); `factor_mm_resid_vol_1.0.2_weekly_20270101T192033065541Z` (v1.0.2 h20, run `factor_mm_resid_vol_1.0.2_weekly_20270101T192033065541Z`); `factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z` (v1.1.2 h5, run `factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z`); `factor_mm_resid_vol_1.1.2_weekly_20270101T194008415575Z` (v1.1.2 h20, run `factor_mm_resid_vol_1.1.2_weekly_20270101T194008415575Z`)
- **Backtest ql_accept_842_b (6 experiments):** `exp_d8036b508c66` baseline (ok); `exp_39a984ed63ba` portfolio_top_n_20 (ok); `exp_892c2d0f3b02` portfolio_top_n_50 (ok); `exp_89cb7304231a` portfolio_rebalance_monthly (ok); `exp_9d4de663553e` costs_cost_multiplier_0_0 (ok); `exp_285137280aad` costs_cost_multiplier_2_0 (ok)
- **Backtest ql_accept_842_b_bt120 (6 experiments):** `exp_7af1139d1083` baseline (ok); `exp_7331a9182d88` portfolio_top_n_20 (ok); `exp_64e870503cf6` portfolio_top_n_50 (ok); `exp_ccf9ae8c11af` portfolio_rebalance_monthly (ok); `exp_cf31fa2ba943` costs_cost_multiplier_0_0 (ok); `exp_098b9b89f969` costs_cost_multiplier_2_0 (ok)
- **Immutable experiment records / archive:** `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b/experiments.json`, `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b_bt120/experiments.json`; machine-readable lists in phase2 evidence (`experiment_list_*.json`). Factor run values metadata carries `labels_included: false`, code/metadata/content hashes, data_version, values_sha256; backtest reports embed `external_factor_provenance` (approval id, approved=true, duplicate evidence, lineage).

## 10. Quality gate, disclosures, limitations and negative results

- **Quality gate (both studies): FAIL** — `overall_status=FAIL`, `formal_alpha_allowed=false`, `exploratory_allowed=false`; critical failures `["survivorship"]`; noncritical failures `["delisting"]`; inconclusive `["reproducibility"]`; warnings: selection, data_snooping, overfitting, train_test_leakage, pit_availability, liquidity, capacity, missing_data, holdout_used_check, tradability. Check counts: 8 PASS, 10 WARNING, 2 FAIL, 1 INCONCLUSIVE (21 checks).
- **Survivorship/delisting detail:** delisted bar rows in window 392,094; delisted symbols missing float shares in overlay list etc.; delisting data-quality alignment within 30d fraction 0.6443 (settlement policy PASS; settlement configurable settle_last_close/haircut/zero_write_off). These are known warehouse gaps (P0 per Phase 3.3/3.5 context); results must not be treated as formal alpha or true capacity.
- **Duplicate exposure / style caveat:** factor is designed as 1-factor market-model residual volatility; it is highly correlated with low total volatility (`volatility_60` rank corr 0.9571 at 60d; `volatility_20` exposure contribution ~0.285–0.288 in attribution) and has negative specific, industry and size exposure contributions. Long-only high returns partly reflect low-volatility/other style exposures; they are not evidence of independent residual-volatility alpha.
- **Negative/null results retained:** (1) horizon 1–2d IC signs positive contrary to simple long-horizon negative relation; (2) 60d validation duplicate WARN (non-blocking); (3) 1.0.0 factor test failure 6/15 (platform + test helper; old versions immutable); (4) 1.0.1/1.1.1 unusable hard-coded tests never executed; (5) validation warnings; (6) cost 2× materially reduces returns; (7) no liquidity-neutralized and no bt120 full reproduction run (explicitly not fabricated); (8) quality gate FAIL.
- **Data limitations:** SZSE-only legacy ST history (SH/BJ unknown kept in research mode, strict excludes); missing bars = unknown/non-tradable (no forward-fill); historical limit prices, opening-auction volume, delisting announcement dates, calibrated market impact unavailable; free-float shares for 2016+ delisted SH/SZ are Tencent turnover-implied estimates (never official); PIT CSRC industry snapshots start 2015-01-30; CSI500/other indices are price indices excluding dividends; capacity/liquidity numbers are model-conditional stress diagnostics, not real capacity; 2016–2025 history viewed in earlier phases → EXPLORATORY, no OOS/holdout; true prospective shadow count = 0; no broker/live orders.

## 11. Exact commands (representative; full command log in JSON)

**phase1_setup**
```bash
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B research workspace create --research-id ql_accept_842_b --question "..." --hypothesis "..." --research-stage EXPLORATORY --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor init --research-id ql_accept_842_b --factor-id mm_resid_vol --definition-type python --name "Market-model residual volatility (1-factor OLS)" --description "..." --formula "..." --required-fields daily_return,market_return --lookback 120 --parameters '{"window": 60, "min_observations": 48}' --direction lower_is_better --source-type AGENT_GENERATED --source-reference "independent acceptance B / Claude Code" --version 1.0.0 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --json  # 1.0.0
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.0 --json  # after bump to window=120
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --json  # 1.0.1
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --json  # 1.1.1
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --json  # 1.0.2 (final v3 tests)
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor register --research-id ql_accept_842_b --factor-id mm_resid_vol --json  # 1.1.2 (final v3 tests)
# Coordinator approvals (external reviewer, not self-approved):
quantlab research execution approve --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --approver coordinator-quantlab --review-hash 45f4c707... / f8887562... --json  # apr_e3d061bd92323dec
quantlab research execution approve --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --approver coordinator-quantlab --review-hash 45f4c707... / f8887562... --json  # apr_551e06c441896010
```

**test_validate_runs_final**
```bash
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor restore --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --json   # and --version 1.0.2 as needed; working files match version under test
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor test --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor test --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor validate --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor validate --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor run --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --warmup-days 400 --output /tmp/ql_accept_842_B/phase2/e508243/run_v102_h5_output.json --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor run --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --warmup-days 400 --output /tmp/ql_accept_842_B/phase2/e508243/run_v102_h20_output.json --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor run --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --warmup-days 400 --output /tmp/ql_accept_842_B/phase2/e508243/run_v112_h5_output.json --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor run --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons 1,2,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --warmup-days 400 --output /tmp/ql_accept_842_B/phase2/e508243/run_v112_h20_output.json --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor reproduce --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --run-id factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor reproduce --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --run-id factor_mm_resid_vol_1.0.2_weekly_20270101T192033065541Z --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor reproduce --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --run-id factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor reproduce --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --run-id factor_mm_resid_vol_1.1.2_weekly_20270101T194008415575Z --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor inspect --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.0.2 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B factor inspect --research-id ql_accept_842_b --factor-id mm_resid_vol --version 1.1.2 --json
```

**backtests**
```bash
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest run --custom-factor --factor-research-id ql_accept_842_b --factor-id mm_resid_vol --factor-version 1.0.2 --factor-run-id factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z --research-id ql_accept_842_b --name "mm_resid_vol_1.0.2_weekly_top30" --question "..." --hypothesis "..." --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --dry-run --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest run --custom-factor --factor-research-id ql_accept_842_b --factor-id mm_resid_vol --factor-version 1.0.2 --factor-run-id factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z --research-id ql_accept_842_b --name "mm_resid_vol_1.0.2_weekly_top30" --question "..." --hypothesis "..." --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest run --custom-factor --factor-research-id ql_accept_842_b --factor-id mm_resid_vol --factor-version 1.1.2 --factor-run-id factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z --research-id ql_accept_842_b_bt120 --name "mm_resid_vol_1.1.2_weekly_top30" --question "..." --hypothesis "..." --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --dry-run --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest run --custom-factor --factor-research-id ql_accept_842_b --factor-id mm_resid_vol --factor-version 1.1.2 --factor-run-id factor_mm_resid_vol_1.1.2_weekly_20270101T193911822482Z --research-id ql_accept_842_b_bt120 --name "mm_resid_vol_1.1.2_weekly_top30" --question "..." --hypothesis "..." --start 2016-01-01 --end 2025-12-31 --horizon 5 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --seed 0 --attribution --json
# Liquidity-neutralized variant ql_accept_842_b_liq: dry-run only (plan_hash e66665e552f553a0); actual run NOT executed per coordinator instruction to skip to conserve time.
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest results --id ql_accept_842_b --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab backtest results --id ql_accept_842_b_bt120 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab report inspect --id ql_accept_842_b --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab report inspect --id ql_accept_842_b_bt120 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab experiment list --research-id ql_accept_842_b --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B lab experiment list --research-id ql_accept_842_b_bt120 --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B research reproduce --id ql_accept_842_b --mode cache_verification --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B research reproduce --id ql_accept_842_b_bt120 --mode cache_verification --json
uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_B research reproduce --id ql_accept_842_b --mode full --json
# research reproduce --id ql_accept_842_b_bt120 --mode full : NOT RUN (skipped per coordinator to conserve time).
```

## 12. Run metrics

- **Agent/runtime/model:** Claude Code agent in an Orca dispatched worker session (no subagents/helper workers started); configured model=configured model=deepseek-reasoner, effort=medium; worktree `<acceptance-worktree>/phase8-4-2-accept-b-residvol` (Phase 1 base `7954fea`; final platform fix commit `e508243`).
- **Elapsed:** Phase 1 to `approval_request_B.json` 2145s; Phase 2 total from start file 12669s; total since Phase 1 start 16529s (includes coordinator review waits and host contention). Backtest wall: 60d 70s (engine 54.2s), 120d 986s (engine 56.7s) under load; full 60d reproduce wall 1,942s (~32min; internal 58.4s, factor recompute 11.0s).
- **Approved-code execution records:** 51 records; sum wall 360.2s; sum CPU 313.0s; max peak memory 1164.9 MB (factor profile); 1 FAILED record (`factor_test` 1.0.0, disclosed). Backtest engine peak memory 13,676.72 MB (60d, 6 experiments) and 9,950.88 MB (120d); full 60d reproduce engine peak 13,453.75 MB.
- **Disk:** artifacts root 1,974.32 MB total; factor workspace `ql_accept_842_b` 1,580.91 MB; phase4_1 backtests/reproductions 388.57 MB; frozen values parquet 77.09 MB (60d h5) and 75.47 MB (120d h5).
- **Code lines:** factor.py 170; reference.py 69; test_factor.py 439.
- **Source reads:** no files under `src/quantlab` read; skills (`quantlab`, `custom-factor-development` + refs/example, `factor-validation` + checks, `research-execution` + approval/limits) and selected docs (`CUSTOM_FACTOR_SDK`, `FORMULA_TRANSLATION`, `PHASE5_REVIEW`, `PHASE8_4_2_RESULTS`, `RESEARCH_SPEC_V2`, extension audit/AGENT_TOOL_CATALOG grep context) + CLI help/JSON inspection.
- **Human/coordinator interventions:** two explicit review notes (`coordinator_review_B.txt`, `coordinator_review_B_v3.txt`) and six approval records (listed §4); directives: pause before code execution until approval, do not edit approved files, stop on platform reference staging defect and resume after fix commit `e508243`, make tests version-agnostic (v3), separate study ids, serialized heavy backtests, skip liquidity variant and skip bt120 full. No self-approval; no edits to approved files after approval; no platform edits; no commits; no production artifact writes.
- **Failures / fixes:** see §4.1 and §10; all recorded honestly with execution ids.

## 13. Artifact paths

- artifacts_root_total: 1,974.32 MB
- research_ql_accept_842_b_workspace_all_versions_and_runs: 1,580.91 MB
- research_ql_accept_842_b_bt120_study_config: 0.13 MB
- phase4_1_backtest_artifacts_and_reproductions: 388.57 MB
- values_parquet_60d_run_h5: 77.09 MB
- values_parquet_120d_run_h5: 75.47 MB

**Key evidence files:**
- workspace: `/tmp/ql_accept_842_B/research/ql_accept_842_b`
- phase2_evidence_dir: `/tmp/ql_accept_842_B/phase2/e508243`
- backtests_evidence_dir: `/tmp/ql_accept_842_B/phase2/e508243/backtests`
- steps1_3_summary: `/tmp/ql_accept_842_B/phase2/e508243/steps1_3_summary.json`
- results_bt60: `/tmp/ql_accept_842_B/phase2/e508243/backtests/results_bt60.json`
- results_bt120: `/tmp/ql_accept_842_B/phase2/e508243/backtests/results_bt120.json`
- report_inspect_bt60: `/tmp/ql_accept_842_B/phase2/e508243/backtests/report_inspect_ql_accept_842_b.json`
- report_inspect_bt120: `/tmp/ql_accept_842_B/phase2/e508243/backtests/report_inspect_ql_accept_842_b_bt120.json`
- experiment_list_bt60: `/tmp/ql_accept_842_B/phase2/e508243/backtests/experiment_list_ql_accept_842_b.json`
- experiment_list_bt120: `/tmp/ql_accept_842_B/phase2/e508243/backtests/experiment_list_ql_accept_842_b_bt120.json`
- bt60_report_md: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b/report/report.md`
- bt60_report_json: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b/report/report.json`
- bt60_report_html: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b/report/report.html`
- bt120_report_md: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b_bt120/report/report.md`
- bt120_report_json: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b_bt120/report/report.json`
- bt120_report_html: `/tmp/ql_accept_842_B/research/phase4_1/ql_accept_842_b_bt120/report/report.html`
- reproduce_full_bt60: `/tmp/ql_accept_842_B/phase2/e508243/backtests/reproduce_full_ql_accept_842_b.json`
- reproduce_cache_bt60: `/tmp/ql_accept_842_B/phase2/e508243/backtests/reproduce_cache_ql_accept_842_b.json`
- reproduce_cache_bt120: `/tmp/ql_accept_842_B/phase2/e508243/backtests/reproduce_cache_ql_accept_842_b_bt120.json`

**Final report files:** `/tmp/ql_accept_842_B/final/acceptance_B_residvol.md`, `/tmp/ql_accept_842_B/final/acceptance_B_residvol.json`, and copies at `docs/research/phase8_4_2/acceptance_B_residvol.md/.json` (untracked; no commit).

