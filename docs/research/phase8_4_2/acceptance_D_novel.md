# Phase 8.4.2 Independent Acceptance D — Novel Agent-Generated Custom Factor

> **Post-review note (2027-01-02):** this report is preserved as produced during independent acceptance (commit `e508243`/`7954fea`). Explanatory corrections made after independent review round 1 are listed in `docs/PHASE8_4_2_CORRECTIONS.md`; platform defects found here were fixed on the branch (`e508243`, `5e78ce3`, and review-round-1 fixes). Acceptance artifacts were not regenerated.


**Research ID:** `ql_accept_842_d`  
**Factor:** `signed_amount_imbalance_20` v1.0.1 (approved); superseded immutable v1.0.0 retained  
**Date (UTC):** 2027-01-01 / 2027-01-02 (host local UTC+8)  
**Worktree:** `<acceptance-worktree>/phase8-4-2-accept-d-novel` @ `e508243443004f8ce4f2bae09202089caf5faaae` (clean, no commits)  
**Artifacts:** `/tmp/ql_accept_842_D` (isolated; 1.7 GB, 648 files)  
**Data (read-only):** `<QUANTLAB_DATA_DIR>`, `data_version = dv_3d1780008440`  
**Research stage:** **EXPLORATORY** (2016–2025 history viewed in earlier phases; not OOS / not prospective)  
**Author:** independent acceptance D / Claude Code (session `orca_session_id:a710dcec-6576-4ab2-a32d-1c5f60eb0d6c`); model `deepseek-reasoner`, effort medium.

---

## 1. Executive summary (observed results, no tuning after seeing them)

| Item | Result |
|---|---|
| Factor idea | **Signed Amount Imbalance (SAI)**: turnover-amount-weighted average sign of daily returns over trailing 20 days, range [-1, 1] |
| Frozen direction / hypothesis H1 | `lower_is_better`: higher SAI (recent turnover concentrated on up days) predicts **lower** 20d forward returns |
| Validation v1.0.1 | **PASS** — 19 Python checks: 18 PASS, 0 FAIL, 1 WARN (`resource_limits`: trusted subprocess not an OS sandbox) |
| Primary factor eval (weekly, horizon 20, 2016–2025) | Mean Rank IC **-0.03734** (HAC t **-5.66**, p 1.49e-8, ICIR -0.3596, n=507); h=5 -0.02806 (t -6.61), h=10 -0.03107 (t -5.78), h=1 +0.00648 (t +1.32, insignificant) |
| H1 (pre-registered sign) | **SUPPORTED** (negative Rank IC, HAC t ≤ -2) |
| H2 (theoretical quantiles) | **Partially supported**: Q1 minus Q5 mean weekly +0.5747% (HAC t 2.87, p 0.0041); Q1 cum 42.80× vs Q5 1.70×; strict monotonicity imperfect (Q2 highest; Spearman mean -0.096, positive rate 42.6%) |
| H3 (after cap+industry neutralisation) | **SUPPORTED** in backtest analytics: neutralised Rank IC **-0.03478** (HAC t -6.63, ICIR -0.431, n=506); liquidity variant -0.03072 (t -6.09) |
| H4 (tradable Top30 long-only vs EW/CSI500 after costs) | **NOT SUPPORTED** — baseline cumulative **-27.65%** (ann -3.30%, Sharpe -0.0296, MDD -66.68%) vs theoretical EW **+56.93%**, CSI500 **-1.97%**, random_top_n **-68.16%**; total costs **687,112 CNY** (87.1% of avg NAV) |
| Cost sensitivity | Costs are decisive: 0× costs **+79.67%** (Sharpe 0.378); 1× **-27.65%** (Sharpe -0.030); 2× **-74.69%** (Sharpe -0.522) |
| Raw unneutralised study | **-61.49%** (Sharpe -0.301, MDD -78.67%, costs 497,827); neutralisation improved the loss but did not create net alpha |
| Liquidity-neutralised variant | -26.18% (Sharpe -0.0057, MDD -63.65%, costs 651,806) |
| Quality gate / bias audit | **FAIL** — critical `survivorship`; noncritical `delisting`; reproducibility `INCONCLUSIVE` at audit time (full reproduction evidence recorded afterwards); 10 warnings |
| Reproduction | `factor reproduce` **IDENTICAL**; `research reproduce --mode cache_verification` **IDENTICAL** for all three studies; `--mode full` **NUMERICALLY_EQUIVALENT** for primary and liquidity studies, with external-factor recomputation **IDENTICAL** (values sha256 unchanged, diff 0.0) |
| Platform defects found | (1) `factor test` staging omitted approved `tests/reference.py` (pre-fix, fixed in `e508243`); (2) variation `transformations: []` override is a **no-op** (same config_hash/metrics as baseline); (3) rejected same-research-id run `E_SPEC_IMMUTABLE` still **overwrote workspace `configs/spec_v2.yaml`** before failing; (4) legacy `factor neutralize/correlate/evaluate` do not accept custom research factors (`E_UNSUPPORTED_CAPABILITY`) |

**One-sentence conclusion:** SAI has a robust, pre-registered negative cross-sectional relation to 20-day forward returns that survives cap+industry and liquidity neutralisation, but high weekly turnover (~70× annualised) makes the long-only Top30 portfolio deeply loss-making after realistic A-share costs; the pre-registered tradability hypothesis H4 is rejected on 2016–2025 exploratory data.

---

## 2. Frozen hypothesis, economic rationale, formula and parameters

Frozen **before any real-data factor computation** in `/tmp/ql_accept_842_D/hypothesis.md` (sha256 `b72143b65b425fa97bed3b9a2ac2c145e3e5a86c64fa4a8b3da1c49db8386567`, written 2027-01-01T16:38Z; amended only to add the current-row validity rule before any computation).

- **Economic rationale:** A-share market is retail/attention-driven. A high share of recent turnover executed on up days proxies crowded speculative buying/sentiment-driven overreaction, associated with subsequent multi-week underperformance (volume/turnover anomaly); the informed-accumulation alternative would predict continuation and is falsified if H1 holds.
- **Formula (exact):** for stock `s` on trading day `t`, window `w=20`, `m=15`:
  `SAI(t,s) = Σ_{k∈V(t)} sign(daily_return[k,s]) · amount[k,s] / Σ_{k∈V(t)} amount[k,s]`, where `V(t)` = rows in `[t-w+1, t]` with finite `daily_return` and finite `amount > 0`; `sign(r) = +1 / 0 / -1` for `r > 0 / = 0 / < 0`. Row `t` itself must be valid; `|V(t)| < m` or denominator `<= 0` or invalid current row → `NaN`. Zero-return day contributes 0 to numerator but its amount is in the denominator. Output bounded in [-1,1] by construction (no clipping).
- **Inputs:** `daily_return` (adjusted return, close of day t), `amount` (raw CNY turnover, close of day t). Only declared PIT fields accessed.
- **Frozen parameters:** `window=20`, `min_observations=15`, `lookback=20`, `frequency=daily`, `direction=lower_is_better`, `source_type=AGENT_GENERATED`, `source_reference="independent acceptance D / Claude Code"`.
- **Parameter validation:** unknown keys rejected; `window` integer in [5,250], `min_observations` integer in [2, window]; booleans/non-integral values rejected (`ValueError`).
- **Missing/extreme/suspension/zero-volume policy:** missing/suspended bars are NaN inputs and excluded from both numerator and denominator (no forward-fill); zero/negative amount excluded; invalid current row → NaN (no stale carry); extreme values impossible beyond [-1,1]; factor distribution p01 -0.501, p50 0.0568, p99 0.573, mean 0.0512, std 0.2340 (n=9,810,917).
- **Frozen evaluation plan:** 2016-01-01..2025-12-31 only (2026 untouched); weekly factor evaluation, primary horizon 20d, decay horizons 1/5/10/20, 5 quantiles, top_n 30, min_names 30, warmup 400; portfolio primary Top30 lowest SAI, weekly, max_weight 0.10, cap+industry neutralisation, benchmarks EW/CSI500/random_top_n, costs/lots/T+1 defaults; robustness grid top_n {20,50}, rebalance {weekly,monthly}, cost_multiplier {0,2}; sub-period disclosure; no 2026 tuning.
- **Frozen falsifiable hypotheses:** H1 negative Rank IC with HAC t ≤ -2; H2 monotonic quantiles Q1>Q5; H3 residual negative IC after cap+industry; H4 weekly Top30 lowest-SAI beats gross EW and CSI500 after costs.

- **Novelty vs 64 built-in factors:** none aggregates the sign of daily returns weighted by turnover amount over a trailing window. Closest built-ins: unsigned amount/volume statistics, unsigned correlations, single-day `close_location_value`, price momentum/reversal. Verified by `factor list --json` and duplicate check (max |rank corr| 0.7537 with `momentum_20`; `-0.7537` with `reversal_20`; `ma_bias_20` 0.667; `rsi_14` 0.613; `return_volume_corr_20` 0.390).

---

## 3. Data, coverage, PIT and data gaps

- **Data version:** `dv_3d1780008440`; read-only warehouse; `stock_bars` 2015-01-05..2026-12-31, 12,070,747 rows, 5,842 symbols, completeness 97.6945%; 284,327 missing days (284,238 unclassified — historical suspension completeness unavailable), 89 recorded suspension days; `trade_calendar`, `stock_list`, `delistings`, index bars present; 217 recorded data gaps (+ 298 info issues).
- **Evaluation slice (factor validate):** 2,708 days × 5,565 symbols, 2014-11-14..2025-12-31 (400 warm-up); in-window eligible stock-days 9,107,799; finite factor coverage **0.9921**; valid factor stock-days 9,035,574; mean valid names/date 3,300.06; n_window_dates 2,430; missing ratio 0.00793.
- **Backtest universe policy (platform spec):** markets SH/SZ; exclude ST (`st_mode=research` keeps unknown SH/BJ ST, labelled), exclude suspended, exclude zero volume, min_listing_days 250; next-open execution, board lots (100 main/ChiNext, 200+1 STAR), T+1, long-only, no leverage, cash buffer 1%, max weight 10%, commission 0.03% min 5 CNY, historical stamp duty/transfer fee, 5 bps slippage, delisted settle at last close (haircut 0).
- **Known data gaps disclosed:** ST history legacy SZSE-only (SH/BJ unknown); historical limit prices and opening-auction volume unavailable; historical suspension completeness missing; PIT float shares for delisted 2016+ SH/SZ are Tencent turnover-implied estimates (overlay, never official); 253 delisted names lack PIT float shares → float-cap strategies cannot hold them; PIT CSRC industry starts 2015-01-30; CSI indices are price indices (no dividends); theoretical EW +56.93% vs tradable EW differ; all 2016–2025 results **EXPLORATORY**; no true prospective records (count 0); no broker/live orders.

---

## 4. Factor identity, hashes, versions, approval, tests

### 4.1 Current approved version 1.0.1 (immutable snapshot `versions/1.0.1/`)

| Field | Value |
|---|---|
| research_id / factor_id | `ql_accept_842_d` / `signed_amount_imbalance_20` |
| factor_version | `1.0.1` (registered 2027-01-01T19:16:58Z) |
| code_hash | `eb91679eedc85b0caa49675ea1962825f73e40b9f40f18b7e0b8310f06765106` |
| metadata_hash | `4b2caa9508f0361f3f104724c1d907aac9c642cd362482eadc2a39a3a3033629` |
| content_hash | `1198b41a4509ad9df68413c0e85fcf1f4c1ca50c5c5854aea036dab9237cd03e` |
| tests/test_factor.py sha256 | `b8661fe351b7409ca365e8472f036e1fcaff8623ad59e437df9ae71e7eb90189` (288 lines) |
| tests/reference.py sha256 | `a067f21497186b0a7a3ea4290bffb7ac6b30b4788a340ce750a885b35a498623` (61 lines, unchanged from v1.0.0) |
| factor.py sha256 | `eb91679eedc85b0caa49675ea1962825f73e40b9f40f18b7e0b8310f06765106` (107 lines) |
| metadata.yaml sha256 | `4c3b8fb607bc22b4441e848ce929111121907ade711844d63e74c8c3a215abdf` |
| snapshot metadata.json sha256 | `ca65d1a76fd2aa68330aa8d14acdd869580052365ce040b71f792a2580f2990f` |
| approval | `apr_5d86d7379d95742f`, approver `coordinator-quantlab`, 2027-01-01T19:17:27Z, review_hash `a63980a33ad7baeeb9d3ea100c16f633bbb3b045033daa967e00dee274059579`, review file `/tmp/ql_accept_842_D/coordinator_review_D_v2.txt` |
| lifecycle | DRAFT → VALIDATING → VALIDATED (19:18:34Z) → RESEARCHED (19:19:15Z) |
| generated code line count | factor.py 107 + reference.py 61 + test_factor.py 288 = **456** lines |

**Approved v1.0.1 change scope (from v1.0.0):** only (a) test-assertion fixes in `tests/test_factor.py` (window boundary row 19→row 14 under `min_observations=15`; S1 hand-check value -50/250→+50/250; version expectation 1.0.0→1.0.1) and (b) `factor_version` label updates in `factor.py` docstring/class attribute and `metadata.yaml`. `compute()`, `validate_parameters()`, all other class metadata and `tests/reference.py` are unchanged. Full diff: `/tmp/ql_accept_842_D/diff_v100_to_v101.txt` (sha256 `70f98c36d25fe0009ce57acb8489ad088f5ee63b131033838ad290677660ea22`).

### 4.2 Superseded immutable v1.0.0 (honest disclosure; kept unmodified)

- code_hash `0e2edd9879c7e886a9a184b78717b8cdb48bc28a551eac61d6f1455d3f7fa0fd`, metadata_hash `1107af1d9c0fc3a8fa7cdbda52ecfaccef3b8d0c061708675080b883a4c492e2`, content_hash `534839429d581e47f9a46fb92e3aa5e186013618c78e9d8ec04f998877b4084f`; approval `apr_d1b5a66151da2d06` (16:56:13Z).
- **Validation on pre-fix commit `7954fea`:** PASS 18 PASS / 1 WARN (executions `exec_20270102012819_92a01362`..`exec_20270102012845_0a7a2348`).
- **factor test pre-fix (`7954fea`):** FAILED `E_FACTOR_TEST_FAILED`, `exec_20270102011221_cb9717d9` exit 2 — **platform defect**: test-mode staging copied only `factor.py` and `test_factor.py`, not approved `tests/reference.py`, so `from reference import compute_reference` raised `ModuleNotFoundError`; smoke compute `exec_20270102011225_04486edc` SUCCEEDED. Fixed on platform commit `e508243`.
- **factor test post-fix (`e508243`, before v1.0.1):** `exec_20270102031531_5cdf8d04` exit 1 — reference.py staged correctly, but 3 failures / 7 passes from **incorrect assertions in my approved v1.0.0 tests** (window boundary row 19 vs row 14 for `min_observations=15`; S1 day4 arithmetic sign). Factor computation was correct (reference comparison and recompute diff 0.0). This required authorized immutable v1.0.1 (test + version label only) and new approval.
- v1.0.0 validation on `e508243`: PASS 18/1 WARN (`factor_validate_postfix.json`); v1.0.0 run/reproduce on `7954fea`: `factor_signed_amount_imbalance_20_1.0.0_weekly_20270101T175650052409Z`, reproduce IDENTICAL (values/metrics diff 0.0). v1.0.0 run/reproduce on `e508243` were paused as superseded.

### 4.3 Factor test and validation v1.0.1 (on `e508243`)

- **factor test:** **PASS**; `factor_test` `exec_20270102031743_4a6571e4` SUCCEEDED (wall 0.687 s, peak 77.88 MB); smoke compute `exec_20270102031745_9bce05a0` SUCCEEDED (wall 0.325 s, peak 78.28 MB); static checks passed. (10 s CLI wall.)
- **factor validate** 2016-01-01..2025-12-31 (warmup 400): **PASS** 18 PASS / 0 FAIL / 1 WARN (`resource_limits`), validated_at 2027-01-01T19:18:34Z, 9 executions `exec_20270102031802_3f375f82`..`exec_20270102031833_cc9a22ee`, elapsed 44.857 s, sum execution wall 12.467 s, max execution peak 942.42 MB. Checks:
  metadata_contract PASS; dependency_code_version PASS; input_fields PASS; output_schema PASS (2708×5565 float64); time_index PASS; nan_inf PASS (no ±Inf, NaN ratio 0.3162 full grid); coverage PASS (0.9921 over 9,107,799 eligible stock-days); constant_factor PASS (std 0.233613); extreme_values PASS (none >1e12); repeat_determinism PASS (680 compared, max_abs_diff 0.0); symbol_alignment PASS (permutation n=10, max_abs_diff 0.0); missing_value_handling PASS (NaN injected 3×5 cells, no crash/Inf); window_boundary PASS (19-row short slice, 0 finite); **truncation_check PASS** (1493 rows ≤ 2020-12-28; full-vs-trunc 0.0, full-vs-perturbed 0.0); **future_data_perturbation PASS** (max_abs_diff 0.0); duplicate_factor PASS (57 candidates, max |rank corr| 0.753656, policy NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE); **reference_comparison PASS** (100×10 sample, 680 compared, max_abs_diff 0.0); resource_limits **WARN** (trusted subprocess not OS sandbox; filesystem/network not enforced); static_safety_scan PASS (advisory only).
- **Independent reference** (`tests/reference.py`): explicit nested-loop implementation of the frozen formula; does NOT import factor.py; matches implementation at max_abs_diff 0.0.
- **Workspace tests** (`tests/test_factor.py`): 10 tests covering metadata contract, parameter validation, template contract, hand-checkable values, min-observation boundary, default-window boundary, bounds/no-Inf, trailing-only future perturbation, symbol permutation invariance, reference agreement. Executed via approved backend: all pass.

---

## 5. Factor evaluation metrics (v1.0.1, exploratory, weekly, 2016-01-01..2025-12-31)

Run `factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z` (experiment record same id; execution `exec_20270102031852_2d1f53e9` wall 5.22 s, cpu 4.27 s, peak 986.23 MB; compute elapsed 20.286 s; `--horizon 20 --decay-horizons 1,5,10,20 --quantiles 5 --top-n 30 --direction ascending --min-names 30 --warmup-days 400`). Metrics identical to v1.0.0 run (same frozen computation).

### 5.1 IC / Rank IC decay

| Horizon | n_dates | Mean Rank IC | HAC t | HAC p | ICIR (weekly) | Positive rate | Mean IC | IC HAC t |
|---|---|---|---|---|---|---|---|---|
| 1 | 511 | +0.006484 | +1.3201 | 0.1868 | +0.0596 | 0.530 | +0.023276 | +4.9994 |
| 5 | 510 | **-0.028060** | **-6.6125** | 3.78e-11 | -0.2752 | 0.375 | -0.013382 | -3.3701 |
| 10 | 509 | **-0.031072** | **-5.7780** | 7.56e-09 | -0.3047 | 0.377 | -0.015683 | -3.1608 |
| **20 (primary)** | **507** | **-0.037337** | **-5.6627** | 1.49e-08 | **-0.3596** | 0.361 | -0.019688 | -3.2718 |

HAC policy: Newey-West Bartlett, lag = max(4, ceil(horizon / signal_spacing 5)) = 4 per horizon; mean names 3,706. Yearly Rank IC at h=20 is negative in **every** year: 2016 -0.0172, 2017 -0.0330, 2018 -0.0425, 2019 -0.0505, 2020 -0.0175, 2021 -0.0307, 2022 -0.0723, 2023 -0.0213, 2024 -0.0326, 2025 -0.0556 (plus 2015-12-31 single date -0.1218). Mean IC is positive in 2020 (+0.0109) while Rank IC stays negative (-0.0175).

### 5.2 Theoretical quantile portfolios (frictionless; **not executable**)

5 groups, ascending factor (group 1 = lowest SAI = most down-day turnover; group 5 = highest SAI). Platform note (pre-fix): "theoretical frictionless equal-weight group portfolios rebalanced weekly using execution-aware next-open 5d forward returns; no costs/lots." **Post-review quantile caveat (see `docs/PHASE8_4_2_CORRECTIONS.md`):** this run uses **horizon 20** at weekly signal dates; the pre-fix platform hard-coded the "5d" note and compounded **overlapping 20-day forward returns** at weekly signal dates. The cumulative 42.80× etc., annualized 47.35%, Sharpe 1.007 and "mean weekly +0.5747%" are therefore overlapping 20-day forward-return statistics, **NOT weekly portfolio returns** (the executable primary study is −27.65%); the Q1−Q5 spread direction and overlap-aware HAC t (2.87) are unaffected. The corrected platform labels the actual horizon, uses non-overlapping horizon-aligned period metrics and nulls `group_mean_weekly_return` when horizon != spacing.

| Group (1=lowest SAI … 5=highest) | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Annualised return | 0.4735 | 0.4956 | 0.4522 | 0.4037 | 0.1072 |
| Cumulative theoretical return (×) | 42.80 | 49.65 | 37.00 | 26.28 | 1.70 |
| Mean weekly return | 0.009968 | 0.010262 | 0.009639 | 0.008959 | 0.004222 |
| Sharpe | 1.007 | 1.037 | 0.986 | 0.922 | 0.451 |
| Max drawdown | -0.867 | -0.864 | -0.870 | -0.874 | -0.904 |

- **Theoretical long-short (not executable):** group 1 − group 5 mean weekly **+0.5747%** (n=507, HAC t **2.8715**, p 0.00409) — i.e., long lowest-SAI / short highest-SAI, frictionless, no borrow/lot/cost constraints.
- Monotonicity: Spearman(group index, group mean forward return) mean **-0.0959**, positive rate 0.426 (negative in 57.4% of dates); groups 1→5 mostly decline but group 2 exceeds group 1 — strict monotonicity not clean.
- Top-30 weekly one-way turnover (factor diagnostic): **73.54%** per rebalance (median 73.33%, 511 rebalances) — very high.
- Coverage 0.9921; factor stats as §2.
- **Neutralisation/normalisation limitation:** legacy `factor neutralize --factor signed_amount_imbalance_20 --controls cap,industry` and `factor evaluate --factor` / `factor correlate --factors` return `E_UNSUPPORTED_CAPABILITY` ("unknown registered factor ... available: 64 built-ins") because custom research factors are not in the built-in registry. Neutralised analytics are therefore obtained inside the portfolio backtest report (signal_neutralized) — §6.3. Errors saved: `factor_neutralize_cap_ind.json`, `factor_correlate_custom.json`, `factor_evaluate_custom.json`.

---

## 6. Portfolio backtests (custom-factor frozen values, generic Spec V2 engine)

All backtests: 2016-01-01..2025-12-31, data_version `dv_3d1780008440`, factor run `factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z` (values sha256 `2159e19288c646b90978292a84a6f333b4d7ca00612502ddec3fc35ee6fd0de8`), next-open, lots/T+1, commission 0.03% min 5 CNY, historical stamp duty & transfer fee, 5 bps slippage, initial capital 1,000,000 CNY, max_weight 0.10, cash_buffer 0.01, direction ascending (lowest SAI), horizon 20, seed 0. All EXPLORATORY.

### 6.1 Study inventory

| Study id | Purpose | spec_hash | plan_hash | Experiments | Status |
|---|---|---|---|---|---|
| `ql_accept_842_d` | Primary + robustness + cost sensitivity + raw variation | `419d55d85638f104` | `70de19b8a43f215a` | 7 | COMPLETED (59.7 s engine, peak 12,759 MB) |
| `ql_accept_842_d_liq` | Liquidity variant (cap+industry+liquidity neutralised) | `91b2484d8f6bdf52` | `542ef2a4fafecc2b` | 1 | COMPLETED (40.6 s engine, peak 10,756 MB) |
| `ql_accept_842_d_raw` | True raw unneutralised variant | `14618c36f383d825` | `1feaa374c22ad68a` | 1 | COMPLETED (35.5 s engine, peak 12,017 MB; 15m55s CLI wall under host load) |
| `ql_accept_842_d` (failed attempt) | Liquidity attempt on same research id | — | — | FAILED record | `E_SPEC_IMMUTABLE` |

### 6.2 Primary study results (`ql_accept_842_d`)

| Experiment | Cum return | Ann return | Vol | Sharpe | Sortino | Calmar | MaxDD | Costs (CNY) | Turnover (ann.) | Avg cash |
|---|---|---|---|---|---|---|---|---|---|---|
| **baseline** (Top30 weekly, cap+ind neutralised) | **-27.65%** | -3.30% | 23.03% | **-0.0296** | -0.0392 | -0.0495 | -66.68% | **687,112** | 70.16 | 0.031 |
| raw_unneutralized (variation — **no-op**, see §6.6) | -27.65% | -3.30% | 23.03% | -0.0296 | -0.0392 | -0.0495 | -66.68% | 687,112 | 70.16 | 0.031 |
| portfolio_top_n_20 | -49.52% | -6.84% | 23.61% | -0.1813 | -0.2396 | -0.0957 | -71.50% | 610,393 | 72.47 | 0.030 |
| portfolio_top_n_50 | -10.24% | -1.11% | 22.58% | +0.0643 | +0.0849 | -0.0183 | -61.05% | 698,583 | 67.37 | 0.047 |
| portfolio_rebalance_monthly | -27.96% | -3.34% | 22.62% | -0.0365 | -0.0484 | -0.0450 | -74.37% | 223,895 | 22.52 | 0.038 |
| costs_cost_multiplier_0_0 | **+79.67%** | +6.26% | 23.38% | +0.3777 | +0.5094 | +0.1431 | -43.77% | 0 | 71.93 | 0.020 |
| costs_cost_multiplier_2_0 | -74.69% | -13.28% | 22.43% | -0.5219 | -0.6722 | -0.1568 | -84.73% | 963,678 | 67.98 | 0.056 |

- Baseline details: final NAV 723,493.34; avg positions 30.53; trade_count 23,561; order_count 24,635; order rejection rate 4.36%; dividends received 48,208; exposure 0.9979; annualised turnover 70.16×.
- **Cost breakdown (baseline):** total 687,112.04 CNY = commission 171,681.05 + stamp duty 239,496.72 + transfer fee 8,945.53 + slippage 266,988.74; total fees (commission+stamp+transfer) 420,123.30; cost ratio of avg NAV 87.06%; cost ratio of traded notional 0.1287%. Policy: null means not tracked, never zero-filled.
- **Monthly rebalance** cuts costs to 223,895 (turnover 22.52×) but remains -27.96% — cost reduction alone does not rescue the strategy (holding-period drift is negative).
- **Yearly baseline returns:** 2016 +14.84%, 2017 -8.35%, 2018 -39.29%, 2019 +7.23%, 2020 +3.63%, 2021 +11.69%, 2022 -12.30%, 2023 -0.55%, 2024 -4.88%, 2025 +9.97%. (0× costs: 2016 +24.82% … 2025 +20.35%; 2× costs: all years negative except 2016/2021.)

### 6.3 Controls, benchmarks and neutralised factor analytics (primary study)

| Benchmark | Cum return | Ann return | Vol | Sharpe | MaxDD | Costs |
|---|---|---|---|---|---|---|
| **theoretical_equal_weight** (gross PIT universe) | **+56.93%** | +4.78% | 24.64% | +0.314 | -48.35% | null (gross) |
| csi500 (000905, price index) | **-1.97%** | -0.21% | 22.51% | +0.104 | -43.13% | null (gross) |
| random_top_n (seed 0, tradable) | **-68.16%** | -11.19% | 23.13% | -0.396 | -80.77% | 534,620 |

- Baseline underperforms theory EW by ~84.6 pp cumulative (arithmetic) and is far below CSI500; it beats the random-control only because random_top_n is also cost-destroyed.
- **Neutralised factor analytics (`signal_neutralized`, within primary backtest):** mean Rank IC **-0.034784** (HAC t **-6.6254**, p 3.46e-11, ICIR -0.4312, n=506, positive rate 0.338); yearly Rank IC negative every year (-0.0049 in 2023 to -0.0651 in 2022). 10-quantile: Q1 cum 45.35× vs Q10 0.06×; Q1-Q10 mean weekly 0.007741 (HAC t 4.172, p 3.02e-05); monotonicity Spearman -0.1173, positive rate 0.425. **Post-review backtest-report quantile caveat (artifacts unchanged; see `docs/PHASE8_4_2_CORRECTIONS.md`):** this report `factor_analysis.quantiles.signal_neutralized` block was produced by the pre-fix engine report path (which omitted label horizon/frequency, so its note said "5d forward returns" and it compounded overlapping 20-day forward returns at weekly signal dates). The Q1 cum 45.35× vs Q10 0.06× and "mean weekly" 0.007741 figures are **overlapping 20-day forward-return statistics for `label_horizon=20`, NOT weekly portfolio returns** (the executable primary study is -27.65%); spread direction and overlap-aware HAC t are unaffected. The corrected platform passes `label_horizon=20` and weekly spacing (5) into report quantiles, labels `20d forward returns`, nulls `group_mean_weekly_return`, computes level metrics on non-overlapping horizon-aligned periods and emits `overlap_warning`.
- **Attribution (rough ridge-style exposure decomposition, approximate, not a risk model):** mean weekly active return -0.1587%; contribution sums: log_market_cap +0.2254, amount_mean_20 +0.0579, industry -0.2969, volatility_20 -0.3013, market 0.0, specific -0.4945 (specific share of active sum 61.1%; "specific residual is unexplained, not alpha").
- **Industry exposure:** avg weight 46.7% C, 9.9% I, 7.1% F, 4.8% G, 4.4% D, 4.3% K, 4.1% B, 3.7% J.
- Capacity (model-conditional diagnostic, NOT real capacity): annualised one-way turnover ratio 676.6×; avg daily traded notional 219,744 CNY; max daily 2.14M CNY; note "no calibrated impact/auction volume".
- `style_exposure` fields empty in report (platform limitation/disclosure).

### 6.4 Liquidity-neutralised variant (`ql_accept_842_d_liq`)

Top30 weekly, neutralised on `log_market_cap`, `amount_mean_20`, PIT industry (`include_industry: true`); benchmarks EW + CSI500.

| Metric | Value |
|---|---|
| Cum return / Ann / Vol | **-26.18%** / -3.10% / 24.43% |
| Sharpe / Sortino / Calmar / MaxDD | -0.0057 / -0.0076 / -0.0487 / -63.65% |
| Costs / Turnover | 651,806 CNY (commission 163,729 + stamp 225,926 + transfer 8,408 + slippage 253,744) / 70.19× |
| Trades / Avg positions / Avg cash | 23,594 / 30.37 / 0.037 |
| Neutralised Rank IC (10 quantiles) | -0.03072, HAC t -6.088, ICIR -0.4007, n=506 |
| Yearly | 2016 +11.07%, 2017 -17.20%, 2018 -39.05%, 2019 +10.91%, 2020 +11.57%, 2021 +5.83%, 2022 -7.34%, 2023 +1.58%, 2024 -2.14%, 2025 +9.19% |
| Quality gate | FAIL (survivorship critical, delisting noncritical) |

### 6.5 True raw unneutralised study (`ql_accept_842_d_raw`)

Top30 weekly, **no neutralisation**, benchmarks EW + CSI500 + random_top_n.

| Metric | Value |
|---|---|
| Cum return / Ann / Vol | **-61.49%** / -9.42% / 23.56% |
| Sharpe / Sortino / Calmar / MaxDD | -0.3011 / -0.3964 / -0.1198 / -78.67% |
| Costs / Turnover | 497,827 CNY (commission 138,665 + stamp 169,331 + transfer 6,459 + slippage 183,371; 92.3% of avg NAV) / 70.51× |
| Trades / Avg positions / Avg cash | 23,193 / 29.79 / 0.069 |
| Raw signal Rank IC | -0.03717, HAC t -5.638, ICIR -0.358, n=506 |
| Raw 10-quantile Q1 vs Q10 | cum 46.90× vs 0.02×; Q1-Q10 mean weekly 0.007936 (HAC t 3.221, p 0.00128) — **post-review caveat: overlapping 20-day forward-return statistics at weekly signal dates, NOT weekly portfolio returns** (pre-fix engine report path omitted horizon; see §6.3 caveat and `docs/PHASE8_4_2_CORRECTIONS.md`); executable raw study return is -61.49% |
| Yearly | 2016 +5.18%, 2017 -24.52%, 2018 -39.35%, 2019 +13.62%, 2020 -27.98%, 2021 -2.53%, 2022 -5.02%, 2023 -0.84%, 2024 -6.69%, 2025 +14.09% |
| Quality gate | FAIL (survivorship critical, delisting noncritical) |

Neutralising on cap+industry improved net performance from -61.49% to -27.65% (raw factor exposed to small/high-volatility names), but neither is net positive; the return ordering is reversed in both cases (lowest-SAI would have been the long side only under the frozen sign, and the negative Rank IC is confirmed, yet the achievable long-only portfolio loses money after costs and is dominated by gross EW).

### 6.6 Platform defects and failed attempts (honest disclosure)

1. **`factor test` staging defect (pre-fix `7954fea`):** approved `tests/reference.py` was not staged into the test workdir → `ModuleNotFoundError`. Fixed in `e508243`; v1.0.0 test evidence retained.
2. **v1.0.0 test assertion errors (my authoring):** after the platform fix, 3 wrong assertions failed (`exec_20270102031531_5cdf8d04`); corrected in v1.0.1 with test-only changes and re-approval.
3. **`E_SPEC_IMMUTABLE` failed liquidity attempt:** first liquidity command reused `research_id=ql_accept_842_d`; it failed in 1.9 s with `E_SPEC_IMMUTABLE: research 'ql_accept_842_d' already registered with different content (v1); provide --parent-version and --reason...`. The attempt is retained as FAILED experiment record `ql_accept_842_d_sai20_neutralize_51e9d929f8` (lab experiment list); the retained pre-fix record error reads `RegistryError: research 'ql_accept_842_d' already registered with different content (v1); …` **without** `[code=E_SPEC_IMMUTABLE]` (the `[code=...]` tag was added by platform fix `5e78ce3`; see `docs/PHASE8_4_2_CORRECTIONS.md`). **Side effect defect:** before failing, the command overwrote the working file `research/ql_accept_842_d/configs/spec_v2.yaml` (now shows the liquidity variant while `metadata.id` remains `ql_accept_842_d`); the immutable registered spec v1 (`spec_hash 419d55d85638f104`) and all run/report artifacts were unaffected, as confirmed by cache/full reproduction. Rerun under new study id `ql_accept_842_d_liq` succeeded.
4. **Variation override no-op defect:** in `ql_accept_842_d`, the variation `{"name":"raw_unneutralized","overrides":{"transformations":[]}}` expanded to a separate experiment name but with **identical `config_hash` (`d6d1ddb467d8e71f`) and identical metrics to baseline** (final NAV 723,493.3449650275, 23,561 trades). The override did not alter the transform/signal (plan still uses `signal_neutralized`); therefore it is **not** a true unneutralised test. The true raw variant is the separate study `ql_accept_842_d_raw` (§6.5). Do not use `transformations` overrides on `e508243` (point-in-time; fixed generically on platform commit `5e78ce3`).
5. **Legacy factor CLI on custom factors:** `factor neutralize`, `factor evaluate --factor`, `factor correlate --factors` reject custom research factors with `E_UNSUPPORTED_CAPABILITY` (only 64 built-ins). Built-in correlations are available via `factor inspect`.
6. **Full-reproduce interruption:** the first `research reproduce --id ql_accept_842_d_liq --mode full` run recomputed the factor (`exec_20270102040144_5f6efaf1` SUCCEEDED) but its engine rerun was still running after ~30 min under severe host load (load avg ~10–14 from concurrent agents) and was killed by the agent tool's 30-minute background timeout. Retry completed cleanly in 86.65 s CLI / 50.76 s engine (results in §8).
7. **`raw` study CLI wall time:** 15m55s wall but only 35.5 s engine elapsed — host load/warehouse I/O contention, not study compute; completed SUCCEEDED.
8. **Quality audit reproducibility INCONCLUSIVE:** `lab quality audit` was run before full reproduction evidence existed; full reproduction was subsequently recorded (§8). Quality gate still FAIL on survivorship/delisting.

---

## 7. Experiment archive and lineage

- Workspace: `/tmp/ql_accept_842_D/research/ql_accept_842_d/` (`manifest.json`, `hypothesis.md`, `plan.json`, `factors/signed_amount_imbalance_20/{factor.py,metadata.yaml,versions/1.0.0,versions/1.0.1}`, `configs/`, `runs/`, `metrics/`, `reports/`, `logs/`, `experiments/`, `execution/`).
- `lab experiment list --research-id ql_accept_842_d` → 10 immutable records: **9 SUCCEEDED** (`ql_accept_842_d__baseline`, `__raw_unneutralized`, `__portfolio_top_n_20`, `__portfolio_top_n_50`, `__portfolio_rebalance_monthly`, `__costs_cost_multiplier_0_0`, `__costs_cost_multiplier_2_0`, — 7 backtest experiments — plus factor runs 1.0.1 and 1.0.0) and 1 FAILED (`ql_accept_842_d_sai20_neutralize_51e9d929f8` from the rejected same-id liquidity attempt). `ql_accept_842_d_liq` → 1 SUCCEEDED (`ql_accept_842_d_liq__baseline`); `ql_accept_842_d_raw` → 1 SUCCEEDED (`ql_accept_842_d_raw__baseline`).
- Phase 4.1 study artifacts: `research/phase4_1/{ql_accept_842_d,ql_accept_842_d_liq,ql_accept_842_d_raw}/{plan.json,experiments.json,run_summary.json,report/{report.html,report.md,report.json}}`; report JSON sections include 44 sections (answers, attribution, benchmark_validity, external_factor_provenance, factor_analysis, quality_gate, robustness, trading_cost, yearly_returns, …). Report regeneration: `lab report generate --id <study>` (byte-identical deterministic report; verified by cache reproduction `baseline_report_unchanged=true`).
- External factor provenance embedded in every Spec V2: factor_id/version/code_hash/metadata_hash/content_hash/approval_id/validation evidence sha256/values sha256/data_version/as_of/computed_at, `labels_included=false`, lookahead truncation/future-perturbation PASS, duplicate_factor_evidence (non-blocking PASS policy), validation_warnings.
- Execution records: **40** `record.json` files under `research/ql_accept_842_d/execution/` (38 SUCCEEDED + 2 FAILED test executions); details in `run_metrics` of the JSON report.

---

## 8. Reproducibility

| Check | Result | Evidence |
|---|---|---|
| `factor reproduce --run-id factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z` | **IDENTICAL** | `exec_20270102031928_c7e4ae80`; values_max_abs_diff 0.0; metrics_max_abs_diff 0.0 |
| `research reproduce --id ql_accept_842_d --mode cache_verification` | **IDENTICAL** | 20 nodes cached, 0 computed, 0.476 s; `baseline_report_unchanged=true`; `external_factor_recomputation=false` |
| `research reproduce --id ql_accept_842_d --mode full` | **NUMERICALLY_EQUIVALENT** | mode `full_uncached_recompute`; 33 nodes computed; engine elapsed 110.257 s; peak 9,568.2 MB; `diffs=[]`, `numeric_diffs=[]`, all 7 experiments' metrics equal to baseline (0 diffs > 1e-12); baseline report unchanged; reproduced dir `research/phase4_1/reproductions/ql_accept_842_d/full/` |
| ↳ `external_factor_reproduction` (primary) | **IDENTICAL** | `exec_20270102034049_0bcb92d9` (factor_run, wall 3.49 s, cpu 3.13 s, peak 978.0 MB); recomputed values sha256 `2159e19288c646b90978292a84a6f333b4d7ca00612502ddec3fc35ee6fd0de8` = recorded; values_max_abs_diff 0.0; metrics_max_abs_diff 0.0; n_mismatch 0; recomputation_performed true |
| `research reproduce --id ql_accept_842_d_liq --mode cache_verification` | **IDENTICAL** | 13 nodes cached, 0 computed, 0.222 s; baseline_report_unchanged true |
| `research reproduce --id ql_accept_842_d_liq --mode full` | **NUMERICALLY_EQUIVALENT** | retry after timeout kill: 26 nodes computed; engine elapsed 50.758 s; peak 12,155.42 MB; CLI 86.65 s; `diffs=[]`, `numeric_diffs=[]` |
| ↳ `external_factor_reproduction` (liq) | **IDENTICAL** | `exec_20270102043355_cef0fae9` (factor_run, wall 4.18 s, cpu 3.18 s, peak 986.81 MB); values_max_abs_diff 0.0; metrics_max_abs_diff 0.0; n_mismatch 0 |
| `research reproduce --id ql_accept_842_d_raw --mode cache_verification` | **IDENTICAL** | 14 nodes cached, 0 computed, 0.257 s; baseline_report_unchanged true |

`NUMERICALLY_EQUIVALENT` overall for `--mode full` reflects the full-recompute classifier (re-executed engine artifacts are not byte-identical) while every reported metric and external factor value is identical (zero diffs). Full reproduction does not validate alpha.

---

## 9. Quality gate, bias audit and limitations

- **Quality gate (`lab backtest results` / report):** overall **FAIL**; `formal_alpha_allowed=false`, `exploratory_allowed=false`; critical failures `["survivorship"]`; noncritical failures `["delisting"]`; inconclusive `["reproducibility"]` (at audit time, before full reproduction evidence); warning checks: selection, data_snooping, overfitting, train_test_leakage, pit_availability, liquidity, capacity, missing_data, holdout_used_check, tradability. Acceptance status `TEXTUAL_ONLY` (pre-registered criteria textual; 0 metric criteria passed/failed).
- **`lab quality validate --id ql_accept_842_d`:** valid (0 errors, 1 warning; 13 checks).
- **`lab quality audit --id ql_accept_842_d`:** FAIL — 13 PASS, 2 FAIL (`survivorship` critical; `delisting` noncritical), 1 INCONCLUSIVE (`reproducibility`, now superseded by full reproduction artifacts), 10 WARN.
- **`lab quality bias-check --id ql_accept_842_d`:** FAIL — 7 PASS, 2 FAIL, 1 INCONCLUSIVE, 6 WARN.
- **Known limitations (from report):** 2016–2025 (and 2019-07..2025-12) history viewed in earlier phases → EXPLORATORY, not true OOS; ST history legacy SZSE-only (SH/BJ unknown kept in research mode); float shares for 2016+ delisted SH/SZ use Tencent turnover-implied estimates (overlay, never official); historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable (capacity numbers model-conditional); true prospective shadow count 0; no broker/live orders; `style_exposure` empty; legacy `factor neutralize/correlate/evaluate` unavailable for custom factors; custom factors never enter built-in registry/paper trading/formal strategy library; OS container backend UNAVAILABLE (trusted subprocess is not an OS sandbox).
- **Negative results retained:** all 7 primary experiments (including negative returns and the no-op raw variation), the FAILED `E_SPEC_IMMUTABLE` record, factor-run and validation records for both versions, and superseded v1.0.0 failure evidence are preserved.

---

## 10. Conclusion against the frozen hypotheses

1. **H1 — SUPPORTED:** SAI has a strong, sign-consistent negative relation with 20-day forward returns (Rank IC -0.0373, HAC t -5.66; negative in every year 2016–2025; negative already at 5d and 10d, reversing to insignificant positive at 1d). The pre-registered direction `lower_is_better` is confirmed.
2. **H2 — PARTIALLY SUPPORTED:** lowest-SAI quintile strongly dominates highest-SAI quintile (Q1 42.80× vs Q5 1.70× cumulative theoretical; Q1−Q5 HAC t 2.87), but ordering is not strictly monotonic (Q2 highest; mean Spearman -0.096).
3. **H3 — SUPPORTED:** the negative Rank IC survives cap+industry neutralisation (-0.0348, t -6.63) and cap+industry+liquidity neutralisation (-0.0307, t -6.09).
4. **H4 — NOT SUPPORTED:** weekly Top30 long-only lowest-SAI loses 27.65% cumulatively at 1× costs (Sharpe -0.030), far below gross theoretical EW (+56.93%) and CSI500 (-1.97%); the frictionless 0× cost variant is +79.67% (Sharpe 0.378), showing the strategy's theoretical edge is consumed by ~70× annualised turnover (costs 87% of average NAV). Raw unneutralised (-61.49%) and liquidity-neutralised (-26.18%) variants confirm the conclusion. This is a statistically real but not net-tradable (under this specification) signal — consistent with a research factor that fails the tradability/quality gate, not an alpha claim.

**Final verdict:** A valid, novel, reproducible research factor with genuine cross-sectional predictive content, **not** a tradable net-alpha strategy on 2016–2025 exploratory data; quality gate FAIL (survivorship/delisting) and EXPLORATORY only.

---

## 11. Exact reproduction commands

All commands run from `<acceptance-worktree>/phase8-4-2-accept-d-novel` with:
`R="uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_D"`.

```bash
# Discovery
$R doctor --json
$R research execution backends --json
$R data catalog --json
$R data describe --dataset stock_bars --json
$R data quality --json
$R capabilities --json
$R factor list --json

# Workspace, factor, versions
$R research workspace create --research-id ql_accept_842_d --question "..." --hypothesis "..." --research-stage EXPLORATORY --json
$R factor init --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --definition-type python --name "Signed Amount Imbalance 20d" --description "..." --formula "..." --required-fields daily_return,amount --lookback 20 --parameters '{"window": 20, "min_observations": 15}' --direction lower_is_better --source-type AGENT_GENERATED --source-reference "independent acceptance D / Claude Code" --author-type agent --hypothesis "..." --json
$R factor register --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --json            # v1.0.0
$R factor register --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --version 1.0.1 --json
# Coordinator approval (never self-approved):
$R research execution approve --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --version 1.0.1 --approver coordinator-quantlab --review-hash <review-hash> --review-file /tmp/ql_accept_842_D/coordinator_review_D_v2.txt --notes "..." --json

# Test, validate, run, reproduce, inspect (v1.0.1)
$R factor test --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --version 1.0.1 --json
$R factor validate --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --version 1.0.1 --start 2016-01-01 --end 2025-12-31 --warmup-days 400 --horizon 5 --frequency weekly --json
$R factor run --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --version 1.0.1 --start 2016-01-01 --end 2025-12-31 --horizon 20 --decay-horizons 1,5,10,20 --quantiles 5 --frequency weekly --top-n 30 --direction ascending --min-names 30 --warmup-days 400 --json
$R factor reproduce --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --run-id factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z --json
$R factor inspect --research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --json

# Primary backtest (7 experiments)
$R lab backtest run --custom-factor --factor-research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --factor-version 1.0.1 --factor-run-id factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z --research-id ql_accept_842_d --name ql_accept_842_d_sai20_top30 --question "Does signed amount imbalance 20d predict 20d forward returns and is it tradable after A-share costs?" --hypothesis "H4: weekly long-only Top30 lowest-SAI beats gross EW and CSI500 after costs." --start 2016-01-01 --end 2025-12-31 --horizon 20 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --cash-buffer 0.01 --initial-capital 1000000 --neutralize cap,industry --benchmarks theoretical_equal_weight,csi500,random_top_n --robustness '[{"parameter":"portfolio.top_n","values":[20,50]},{"parameter":"portfolio.rebalance","values":["weekly","monthly"]},{"parameter":"costs.cost_multiplier","values":[0.0,2.0]}]' --variations '[{"name":"raw_unneutralized","overrides":{"transformations":[]}}]' --seed 0 --json

# Liquidity variant (separate study id)
$R lab backtest run --custom-factor --factor-research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --factor-version 1.0.1 --factor-run-id factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z --research-id ql_accept_842_d_liq --name ql_accept_842_d_sai20_neutralize_liq --start 2016-01-01 --end 2025-12-31 --horizon 20 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --neutralize cap,industry,liquidity --benchmarks theoretical_equal_weight,csi500 --seed 0 --json

# True raw unneutralised variant (separate study id)
$R lab backtest run --custom-factor --factor-research-id ql_accept_842_d --factor-id signed_amount_imbalance_20 --factor-version 1.0.1 --factor-run-id factor_signed_amount_imbalance_20_1.0.1_weekly_20270101T191912334428Z --research-id ql_accept_842_d_raw --name ql_accept_842_d_sai20_raw_unneutralized --question "Does signed amount imbalance 20d predict 20d forward returns and is it tradable after A-share costs without neutralization?" --hypothesis "Raw (unneutralized) robustness variant of H4: weekly long-only Top30 lowest-SAI beats gross EW and CSI500 after costs." --start 2016-01-01 --end 2025-12-31 --horizon 20 --direction ascending --top-n 30 --rebalance weekly --max-weight 0.10 --cash-buffer 0.01 --initial-capital 1000000 --benchmarks theoretical_equal_weight,csi500,random_top_n --seed 0 --json

# Results / quality / report
$R lab backtest results --id ql_accept_842_d --json
$R lab backtest results --id ql_accept_842_d_liq --json
$R lab backtest results --id ql_accept_842_d_raw --json
$R lab report inspect --id ql_accept_842_d --json
$R lab report inspect --id ql_accept_842_d_liq --json
$R lab report inspect --id ql_accept_842_d_raw --json
$R lab experiment list --research-id ql_accept_842_d --json
$R lab quality validate --id ql_accept_842_d --json
$R lab quality audit --id ql_accept_842_d --json
$R lab quality bias-check --id ql_accept_842_d --json
$R lab report generate --id ql_accept_842_d --json

# Reproducibility
$R research reproduce --id ql_accept_842_d --mode cache_verification --json
$R research reproduce --id ql_accept_842_d --mode full --json
$R research reproduce --id ql_accept_842_d_liq --mode cache_verification --json
$R research reproduce --id ql_accept_842_d_liq --mode full --json
$R research reproduce --id ql_accept_842_d_raw --mode cache_verification --json

# Known unsupported for custom research factors (recorded errors)
$R factor neutralize --factor signed_amount_imbalance_20 --controls cap,industry --start 2016-01-01 --end 2025-12-31 --horizon 20 --frequency weekly --min-names 30 --evaluate --json
$R factor correlate --factors signed_amount_imbalance_20,reversal_20 --start 2016-01-01 --end 2025-12-31 --frequency weekly --json
$R factor evaluate --factor signed_amount_imbalance_20 --start 2016-01-01 --end 2025-12-31 --horizon 20 --frequency weekly --json
```

---

## 12. Run metrics, process and artifact inventory

- **Model / session:** `deepseek-reasoner`, effort `medium`; Orca worker session `orca_session_id:a710dcec-6576-4ab2-a32d-1c5f60eb0d6c`; coordinator `orca_session_id:3e9a3264-6010-4ce4-9be2-d19a8c63043a`.
- **Elapsed phases (UTC):** Phase 1 (design + implementation + register + approval request) 16:36:47 → 16:39:51 = **184 s** (+ coordinator review/approval 16:56:13Z for v1.0.0). Phase 2: 17:12:12Z start; pre-fix validation 16m00s (cold warehouse load), factor run CLI 37.4 s, factor reproduce 29.3 s; platform-fix wait until 19:15:21Z (`e508243`); v1.0.1 test 10.1 s, validate 46.0 s, factor run 37.4 s, reproduce 32.2 s, inspect; backtests primary 75.1 s CLI (59.7 s engine), liquidity 42.7 s CLI (40.6 s engine), failed same-id attempt 1.9 s, raw 15m55s CLI (35.5 s engine; host load), full reproduce primary 110.3 s engine, full reproduce liq 86.7 s CLI after a 30-min interrupted attempt; light post-processing + final report writing to ~20:45Z. Total Phase 2 wall ≈ 3 h 30 min, largely host CPU/IO contention (load average 9–14 from other concurrent workloads) and two coordinator approval/platform-fix waits.
- **Tool calls:** not instrumented by the platform; approximately 100–120 Bash/file tool calls across both phases (estimation; every result is backed by saved JSON artifacts).
- **Source reads (isolation):** **zero reads of `src/quantlab`**; read Skills (`skills/quantlab/SKILL.md`, `skills/custom-factor-development/{SKILL.md,references/sdk.md,references/workflow.md,examples/example_trailing_zscore.py}`, `skills/factor-validation/{SKILL.md,references/checks.md}`, `skills/research-execution/{SKILL.md,references/approval_and_limits.md}`), docs excerpt `docs/RESEARCH_SPEC_V2.md` (lines 55–140), example spec `configs/research/v2/example_low_vol.yaml`, CLI `--help`/JSON outputs, and workspace-generated templates/artifacts. No platform source/skills/tests modified; worktree clean at `e508243`.
- **Human/coordinator interventions:** coordinator recorded approvals only (`apr_d1b5a66151da2d06` v1.0.0 at 16:56:13Z; `apr_5d86d7379d95742f` v1.0.1 at 19:17:27Z; review files `coordinator_review_D.txt`, `coordinator_review_D_v2.txt`), authorized the v1.0.1 test-only fix, the platform fix commit `e508243`, sequential heavy backtests/reproduce, and raw/liquidity variants. No self-approval, no bypass.
- **Failures and auto-fixes:** as listed in §6.6 (platform test staging defect → fixed in e508243; v1.0.0 test assertion errors → v1.0.1 test-only fix; legacy neutralize/correlate/evaluate unsupported; E_SPEC_IMMUTABLE liquidity retry under new study id + workspace config overwrite disclosure; variation transformations override no-op → separate raw study; first liq full-repro timeout → retry succeeded; quality audit INCONCLUSIVE before full evidence).
- **Code lines:** factor.py 107 (compute logic unchanged from v1.0.0), reference.py 61, test_factor.py 288 → **456** lines; no platform source generated/edited.
- **CPU / peak memory (from records):** validation v1.0.1 — 9 executions, sum wall 12.467 s, max peak 942.42 MB (engine elapsed 44.857 s); factor test 0.69 s / 77.9 MB; factor run v1.0.1 `exec_20270102031852_2d1f53e9` 5.22 s wall / 4.27 s CPU / 986.23 MB; factor reproduce `exec_20270102031928_c7e4ae80` 6.10 s / 4.63 s CPU / 989.98 MB; full-repro external factor `exec_20270102034049_0bcb92d9` 3.49 s / 3.13 s CPU / 978.0 MB (primary), `exec_20270102043355_cef0fae9` 4.18 s / 3.18 s CPU / 986.81 MB (liq); backtest peaks 12,759.42 MB (primary), 10,756.23 MB (liq), 12,016.66 MB (raw); full-repro peaks 9,568.2 MB (primary), 12,155.42 MB (liq). Host had concurrent workloads; all jobs run strictly sequentially.
- **Disk artifacts:** `/tmp/ql_accept_842_D` **1.7 GB**, 648 files (research 1.6 GB, of which `research/ql_accept_842_d` 1.2 GB including frozen values parquet; `research/phase4_1` 465 MB including reproductions and reports).
- **Key artifact SHA256:**
  - hypothesis.md `b72143b65b425fa97bed3b9a2ac2c145e3e5a86c64fa4a8b3da1c49db8386567`
  - approval_request_D.json `f00d9699565929596c053225f46f28db853d990ccd6358398ba9ed8b058754f8`
  - approval_request_D_v2.json `f09cc116c7f3b4dbdfe3236185e7ca011248d105758e5c1e4fbc0033122ab2b0`
  - diff_v100_to_v101.txt `70f98c36d25fe0009ce57acb8489ad088f5ee63b131033838ad290677660ea22`
  - factor_test_v101.json `1794ceef7789230048fc4c53521a756f34ea0685900719e706404aeb6f3f324e`; factor_validate_v101.json `d6c3119cb9a1dc804942f0fcaa5866ed6396ffe5723b077aa8d16e55b152f8e3`; factor_run_v101.json `35fd2e066d290ed629018beebfc7bbc66b96657830fed5c72f22a30e0dab88cc`; factor_reproduce_v101.json `e131fd2ae6b9b286f7bb08dac6b6cf1728f59c3d686ddafc3d36aeed8dad0fbc`; factor_inspect_v101.json `f97faede18159f6098adc9310b4e3ed0d9638344c0d9aa9d249b2f51cdbfe9a9`
  - backtest_primary.json `3a2277d82a477a6a693eea896561208426baa619a3b003e9caab3e919e0f8fb5`; backtest_liquidity.json `382c177ce0ced3469e844d0e33f2dfaba297c37c37264e15bccd4de260b614ee`; backtest_raw.json `d50e49ec992e26a945c8d24cab0ff80ac0de2ba80799b83c4b6aab764b4d546e`
  - backtest_results_primary.json `a163232dc3abd1f11871295a872168f600aa770358a665182174b2aaa03626ce`; backtest_results_liq.json `2a26d53f430964f60e127922e14c55e2e4c114aa6d7eefededb76083fbe8ac12`; backtest_results_raw.json `4fa855fa123746bab7c8d351c0aceba6b600632922ef8e78cc67c1c34ea69a3d`
  - reproduce_full_primary.json `85477a024b26bd3782c58bd80281f05d2f2f03776d2b753b08e1e6beabcba738`; reproduce_full_liq.json `914de1369abaa0f9c7222209ada47e890b0b349a77f4dfa03e7cd6b6bbdbaf23`
  - pre-fix / v1.0.0 evidence: factor_test.json `7c77130e6000f1fcf5d62d7acaa7eae4f8fdba11dc0f05273a036e5ef235dc60`; factor_test_postfix.json `da020d4ccfabc00ab32fa37b5bbe84d8c1a4fa33a752c296f1b61198ea12c369`; factor_validate.json `42c90561ba7d185ab94238e5dc718d4d5e643ed3bb219b9c76e8420c5e31ae44`; factor_validate_postfix.json `b90ca8b50cd8d6a0a7161a8a806378fade6a926a1ef01f902a57fe46b1d5eed5`
- **Reports in workspace (copied, untracked):** `docs/research/phase8_4_2/acceptance_D_novel.md` and `.json`; no git commit.

*Everything above is observed from saved QuantLab artifacts at `data_version dv_3d1780008440`; 2016–2025 history is EXPLORATORY and no result is a formal alpha or prospective validation claim.*
