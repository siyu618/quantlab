# Phase 8.4.2 Independent Acceptance A — Amihud Illiquidity Custom Factor

> **Post-review note (2027-01-02):** this report is preserved as produced during independent acceptance (commit `e508243`/`7954fea`). Explanatory corrections made after independent review round 1 are listed in `docs/PHASE8_4_2_CORRECTIONS.md`; platform defects found here were fixed on the branch (`e508243`, `5e78ce3`, and review-round-1 fixes). Acceptance artifacts were not regenerated.


- **Role:** independent quantitative researcher, fresh Orca worker session/worktree (no prior development context)
- **Research ID:** `ql_accept_842_a` (study engine id `ql_accept_842_a`; liquidity-neutral variant `ql_accept_842_a_liq`)
- **Factor:** `amihud_illiq_20` v1.0.0 (python custom factor)
- **Research stage:** **EXPLORATORY** (2016–2025 history was already viewed platform-wide; NOT independent OOS/holdout; no prospective validation)
- **Data version:** `dv_3d1780008440` (warehouse read-only `<QUANTLAB_DATA_DIR>`; artifacts `/tmp/ql_accept_842_A`)
- **Period:** 2016-01-01 … 2025-12-31
- **Platform commit:** `e508243` (post-fix); pre-fix attempts retained honestly below
- **Configured model / runtime:** `deepseek-reasoner` effort `medium`, Orca worker / Claude Code agent SDK
- **Final artifacts:** `/tmp/ql_accept_842_A/final/acceptance_A_amihud.{md,json}` (copies also in worktree `docs/research/phase8_4_2/`)

> Bottom line: raw 20-day Amihud illiquidity has a positive, statistically significant cross-sectional RankIC (+0.0352, HAC t 4.78) and a positive theoretical high-minus-low spread, but it is **not an independent illiquidity premium**: after adding liquidity (`amount_mean_20`) on top of cap+industry, the residual RankIC **reverses sign to −0.0301 (HAC t −7.85)**; a long-only Top30 highest-ILLIQ portfolio loses **−38.50%** after costs vs theoretical EW **+56.93%** and CSI500 **−1.97%**, and the cap+industry+liquidity residual portfolio loses **−98.56%**. Quality gate **FAIL** (critical `survivorship`, non-critical `delisting`, 10 warnings). The factor is an **exact duplicate of built-in `amihud_20`** on the validation sample (rank corr 1.0), disclosed as a non-blocking WARN. Nothing here is formal alpha.

---

## 1. Frozen question, hypothesis and economic sign (pre-registered before execution)

- **Question:** Does cross-sectional Amihud illiquidity (20-trading-day mean of |daily_return| / daily_amount, scaled by 1e9) predict forward stock returns in the A-share cross-section over 2016-01-01..2025-12-31, and does the relation survive size, industry and liquidity controls and long-only trading after costs?
- **Hypothesis (frozen 2026-12-31T16:38:52Z, before any factor code execution):** `H_amihud`: Higher 20-day Amihud illiquidity (`ILLIQ_20 = scale * mean(|daily_return| / amount)` over trailing 20 trading days, requiring ≥15 valid days) predicts higher forward returns in the 2016–2025 A-share cross-section (standard Amihud 2002 illiquidity-premium prior, **direction `higher_is_better`**). **Falsification:** mean weekly cross-sectional Rank IC with 5-day forward return ≤ 0 or HAC t < 2.0; **or** the raw relation disappears or reverses sign after market-cap/industry/amount controls.
- **Result vs falsification:** Raw primary test passes the sign/t threshold (+0.0352, t 4.78), but the falsification clause is **met**: after cap+industry+liquidity controls the relation **reverses sign** (−0.0301, t −7.85 expression-equivalent; −0.0286, t −8.56 in the backtest engine) and net long-only performance is deeply negative.
- **Protocol note:** direction was fixed before seeing results (`higher_is_better` → backtest `--direction descending`, highest ILLIQ Top30); no direction or parameter tuning was done after observing results. All attempts/results (including failures and pre-fix attempts) are retained.

## 2. Data, coverage and data-quality disclosures

- `doctor`: data_version `dv_3d1780008440`; 5 required datasets; 217 recorded gaps (WARN); isolated artifacts dir PASS.
- `stock_bars`: 2015-01-05 .. 2026-12-31; 5,842 symbols; 12,070,747 rows; unadjusted OHLCV, amount in CNY; completeness 97.6945% of listed-window stock-days (missing days = unknown/non-tradable, never fabricated).
- Observed inputs in 2016–2025: 10,163,280 stock_bars rows; **0 null amount**, **35 zero-amount** rows (2019:7, 2020:12, 2022:1, 2024:3, 2025:12), 0 negative amount; median amount 74,461,746 CNY; max 90,037,647,344 CNY.
- Field basis (from `capabilities --json` / `docs/FACTOR_EXPRESSION.md`, no platform source read): `daily_return` = total-return decimal fraction adjusted for corporate actions + dividends, available close of t; `amount` = raw CNY daily turnover, available close of t; `volume` raw shares.
- Backtest panel: 2,725 days × 5,565 symbols; warmup start 2014-11-27; window 2,430 days; label_end 2026-02-09.
- **Known data limitations (disclosed, not hidden):** ST history legacy SZSE-only (SH/BJ unknown; `st_mode=research` keeps unknown as its own state and flags it); historical suspensions/limit prices incomplete; missing bars treated as non-tradable; float shares for 2016+ delisted SH/SZ are Tencent turnover-implied estimates (overlay, never official); PIT CSRC industry snapshots start 2015-01-30; CSI indices are price indices excluding dividends; capacity diagnostics are model-conditional (no calibrated market impact or opening-auction volume); true prospective shadow count = 0; no broker/live orders; no timers.

## 3. Frozen factor definition, parameters and edge-case policy

- **Factor ID:** `amihud_illiq_20`; **name:** Amihud Illiquidity 20-Day; **version** 1.0.0; definition type `python`; frequency `daily`; lookback 20; source type `AGENT_GENERATED`; source reference `independent acceptance A / Claude Code`; author type `agent`.
- **Formula:**
  `ILLIQ_{i,t} = scale * mean_{d ∈ valid(t)} ( |daily_return_{i,d}| / amount_{i,d} )`
  over trailing 20 trading-day rows `d ∈ [t−19, t]`; `scale = 1e9`; output unit = return fraction per 1e9 CNY.
- **Parameters (frozen):** `window=20`, `min_valid_obs=15`, `scale=1000000000.0`.
- **Valid day:** `daily_return` finite **and** `amount` finite **and** `amount > 0` **and** ratio×scale finite.
- **Zero amount:** excluded as invalid (never divided by, never zero-filled, never counted in the denominator).
- **Missing/suspended days:** NaN inputs excluded as invalid (never zero-filled/forward-filled); if fewer than 15 valid days in the window → `NaN`.
- **Full window:** row t requires t ≥ 19 (a full 20-row trailing window) else `NaN`.
- **Outliers/extremes:** no winsorization/clipping inside the factor; extreme ratios preserved as observed; non-finite results converted to `NaN` (never ±Inf). Validation inspects extremes without clipping.
- **PIT/no look-ahead:** strictly trailing rows ≤ t only; future rows never influence past values.
- **Parameter validation:** rejects non-integer window, window < 1, min_valid_obs outside [1, window], scale ≤ 0/non-finite, bool values.

## 4. Code, independent reference, tests and approval

| File | Lines | SHA-256 |
|---|---:|---|
| `factors/amihud_illiq_20/factor.py` | 127 | `d45381c779a4688832599804d244e21ad43bae952b69bef5ff0175bbe888eaf1` |
| `factors/amihud_illiq_20/metadata.yaml` | 28 | `afcedee307937419ae2c39c4106d5d8a438efecd7b087008fa0a8757764d27d4` |
| `tests/reference.py` | 46 | `d1526734e09ebd80b86da1bd9ff5ec87f817d141629f5d22c95ed0c1e9915e43` |
| `tests/test_factor.py` | 282 | `35b82580c06266ef60f27a091fb7befcb9ec483c93e810d045745f2dad3085ea` |

- Generated code: 127 (factor.py) + 46 (reference.py) + 282 (test_factor.py) + 28 (metadata.yaml) = 483 lines.
- **Registration hashes:** `code_hash` `d45381c779a4688832599804d244e21ad43bae952b69bef5ff0175bbe888eaf1`; `metadata_hash` `f489218219d6d189cd4c45318354ecdfbca74eef76f292e5c61569d4465ceab0`; `content_hash` `a988c5839ebb9836a99c059bb738db661a02dba3081743f34434edaabf6c8d5c` (registered 2027-01-01T16:39:44Z).
- **Approval:** `apr_d6678c651e557020`, approver `coordinator-quantlab`, approved 2027-01-01T16:56:13Z, review hash `fe10253ed829fa56d4f57b306ddddd7f4ee27cc8da4205c88eeffcce61ba15ea`, review file `/tmp/ql_accept_842_A/coordinator_review_A.txt`, scope `TRUSTED_SUBPROCESS_REVIEWED_CODE`, backend allowed `trusted_subprocess`, `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` (NOT an OS sandbox). Auxiliary hashes match `tests/reference.py` and `tests/test_factor.py` above.
- Approved files were **not** edited after approval; author never self-approved or bypassed approval. Isolated container backend is **UNAVAILABLE** on this host (Docker daemon not running; Podman no VM); only reviewed trusted subprocess ran (filesystem/network isolation not enforced — disclosed WARN).
- **Independent reference (`tests/reference.py`):** plain per-symbol/per-day loop implementation with `math.fsum`; does **not** import `factor.py`. Validation `reference_comparison`: **PASS**, 100×10 sample, n_compared=648, **max_abs_diff = 2.220446049250313e-16**.
- **Workspace tests (`tests/test_factor.py`, synthetic TEST DATA only):** 9 tests — metadata contract, parameter validation, compute contract, hand-computed known sample (two symbols × five days with exact expected values), zero/missing-amount not zero-filled, full-window requirement, scale/default parameters, matches independent reference on deterministic synthetic grid, trailing-only no-lookahead (future perturbation leaves rows ≤ cutoff exact).

## 5. Verification results (on fixed commit `e508243`)

### 5.1 `factor test` (v1.0.0) — **PASS**
- Static checks: metadata_contract PASS, workspace_test_file PASS, workspace_reference_file PASS, python_syntax PASS, static_safety_scan PASS (advisory only, not a sandbox).
- Workspace tests: **9 passed in 0.51s**; smoke compute SUCCEEDED.
- Executions: `exec_20270102031529_f072d513` (factor_test, SUCCEEDED, wall 0.9466s, peak 99.44 MB), `exec_20270102031531_4494c6c4` (smoke, SUCCEEDED, wall 0.4353s, cpu 0.2142s, peak 81.72 MB).

### 5.2 `factor validate` (2016-01-01..2025-12-31) — **PASS: 17 PASS / 2 WARN / 0 FAIL**
- Elapsed 30.866s; 9 trusted-subprocess executions, all SUCCEEDED; max peak memory 1,116.88 MB; lifecycle → **VALIDATED** (2027-01-01T19:16:06Z).
- Key PASS evidence:
  - `metadata_contract`, `dependency_code_version`, `input_fields` (`daily_return`, `amount`) PASS.
  - `output_schema`: dense (2708, 5565) float64 aligned to slice PASS.
  - `time_index`: calendar 2014-11-14..2025-12-31 strictly increasing/unique PASS.
  - `nan_inf`: no ±Inf; NaN ratio 0.3131 (full grid incl. warmup/early rows) PASS.
  - `coverage`: finite ratio **0.9923** over 9,107,799 eligible stock-days PASS.
  - `constant_factor`: varies (overall std 254.482; max cross-sectional std 3,832.84) PASS.
  - `extreme_values`: none > 1e12 PASS (not clipped).
  - `repeat_determinism`: identical (n=648, max_abs_diff **0.0**) PASS.
  - `symbol_alignment`: symbol-order invariant (n=10, max_abs_diff **0.0**) PASS.
  - `missing_value_handling`: NaN injected 3×5 cells, no crash/Inf PASS.
  - `window_boundary`: 19-row short history (<lookback 20) handled, finite=0, no crash/Inf PASS.
  - `truncation_check`: PASS — 1,493 rows ≤ 2020-12-28; full-vs-truncated **0.0**, full-vs-perturbed **0.0**.
  - `future_data_perturbation`: PASS — max_abs_diff **0.0**; no diff samples/mismatches.
  - `reference_comparison`: PASS — max_abs_diff 2.22e-16 (n=648).
  - `static_safety_scan`: PASS (advisory only).
- **WARN `duplicate_factor` (non-blocking built-in duplicate disclosure, policy `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`):** exact/near-identical to built-in **`amihud_20`** — `exact_match=true`, `pearson=0.9999999999999998`, `rank_corr=1.0`, `n_overlap=560`. Other high correlations: `float_market_cap` −0.985 (rank), `log_market_cap` −0.980, `amihud_60` 0.968, `amount_mean_60` −0.958, `amount_median_20` −0.901, `amount_mean_20` −0.898. This is an honest duplicate disclosure (the mandated 20-day Amihud definition coincides with built-in `amihud_20`); the formula was **not** changed to evade duplicate detection.
- **WARN `resource_limits`:** all executions within limits; trusted subprocess enforces wall timeout, RLIMIT_CPU, RLIMIT_FSIZE, RSS-poll kill, concurrency lock, sanitized env, process-group cleanup; **filesystem & network isolation NOT enforced** (no OS sandbox).

## 6. Factor evaluation (`factor run`, weekly, horizon 5, EXPLORATORY)

- **Run ID:** `factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z` (experiment record same id; execution `exec_20270102031623_e355e60e`, SUCCEEDED, wall 3.8914s, cpu 2.9638s, peak 1,079.7 MB, shape 2708×5565). Lifecycle → **RESEARCHED** (exploratory evaluation, not an alpha verdict).
- **Frozen values sha256:** `b5e09b2000312ca3ff67cb858751b37e8e43c1d606a9638ffebc513cd86fdf87` (long-format values parquet + meta in version dir).
- **Universe (factor run):** SH/SZ; exclude ST, suspended, zero-volume; min_listing_days=250; st_mode=research; no neutralization.
- **Coverage:** eligible stock-days 9,107,799; valid 9,037,702; **coverage ratio 0.99230**; missing ratio 0.00770; dates with min names 2,430; mean valid names/date 3,300.84.
- **Factor stats:** n=9,842,253; mean 1.29873; std 246.228; p01 0.01051; p50 0.21982; p99 2.32797.

### 6.1 IC / RankIC and decay (horizons 1, 2, 5, 10, 20 days; HAC lag 4)

| Horizon | n dates | mean RankIC | RankIC HAC t | p | RankIC ICIR (weekly) | RankIC pos rate | mean IC | IC HAC t | ICIR |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 511 | 0.000604 | 0.0827 | 0.9341 | 0.0042 | 0.5127 | −0.002932 | −0.8648 | −0.0416 |
| 2 | 511 | 0.015162 | 2.1685 | 0.0301 | 0.1042 | 0.5695 | 0.002236 | 0.6035 | 0.0298 |
| **5 (primary)** | **510** | **0.035168** | **4.7797** | **1.755e-6** | **0.2378** | **0.6255** | **0.010971** | **2.8247** | **0.1464** |
| 10 | 509 | 0.047080 | 4.8126 | 1.49e-6 | — | 0.6582 | 0.015815 | 3.1781 | 0.2042 |
| 20 | 507 | 0.064680 | 5.0830 | 3.715e-7 | — | 0.6903 | 0.024513 | 4.0086 | 0.3054 |

- RankIC rises with horizon (near zero at 1d → 0.0647 at 20d), consistent with a slow-moving illiquidity characteristic rather than short-term reversal.
- Yearly 5d RankIC: 2016 +0.0864, 2017 −0.0134, 2018 +0.0378, 2019 +0.0202, 2020 +0.0040, 2021 +0.0713, 2022 +0.0359, 2023 +0.0657, 2024 −0.0030, 2025 +0.0490.
- Turnover (factor run, ascending top30): mean one-way 9.725%/rebalance (median 10.0%), 511 rebalances.

### 6.2 Quantile monotonicity and theoretical long-short (frictionless)

Ascending factor: group 1 = lowest ILLIQ (most liquid), group 5 = highest ILLIQ (most illiquid). Theoretical equal-weight weekly portfolios using execution-aware next-open 5-day forward returns; **no costs, no lots, no tradability constraints** — theoretical only.

| Group | Mean weekly | Cumulative (theo) | Annualized | Sharpe | MDD |
|---|---:|---:|---:|---:|---:|
| G1 (lowest ILLIQ) | 0.0132% | −18.38% | −2.05% | 0.029 | −45.22% |
| G2 | 0.0842% | +12.49% | +1.21% | 0.175 | −43.44% |
| G3 | 0.1871% | +87.66% | +6.63% | 0.381 | −39.16% |
| G4 | 0.3026% | +237.04% | +13.19% | 0.613 | −37.87% |
| G5 (highest ILLIQ) | 0.3948% | +430.36% | +18.54% | 0.781 | −33.38% |

- Monotonicity: Spearman mean +0.2188, positive rate 61.18%.
- G1−G5 spread: mean weekly −0.3816%, HAC t −3.6427, p 2.70e-4 ⇒ **high-minus-low (G5−G1) ≈ +0.38%/week theoretical**, supporting the raw illiquidity-premium direction. This is frictionless theoretical and is **not** tradable after costs/controls (see §7–§9).

## 7. Neutralization evidence (and capability limitation)

- `quantlab factor neutralize --factor amihud_illiq_20` and `factor correlate --factors amihud_illiq_20` do **not** accept custom factor ids: `E_UNSUPPORTED_CAPABILITY` ("unknown registered factor 'amihud_illiq_20'"; custom factors are not in the built-in `FactorRegistry`). Recorded honestly; not bypassed.
- Neutralization was therefore evaluated through the **safe expression engine** with the mathematically equivalent expression `multiply(rolling_mean(divide(abs(daily_return), amount), 20, min_observations=15), 1000000000)` (same trailing 20-day window, min 15 observations, divide-by-zero→NaN, scale 1e9). Raw expression output is **exactly equivalent** to the custom factor run (RankIC +0.035168, IC +0.010971, decay and quantiles identical; look-ahead truncation PASS, max_abs_diff 0.0, 1,485 rows).
- PIT controls: `cap` = `log_market_cap`; `industry` = PIT CSRC level-1 dummies (snapshots from 2015-01-30; missing controls dropped per date, never backfilled); `liquidity` = `existing_factor(factor="amount_mean_20")`.

| Variant (controls) | Mean RankIC | HAC t | p | ICIR (weekly) | Positive rate | Mean IC | IC HAC t | Lookahead |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| raw (none) | **+0.035168** | +4.7797 | 1.755e-6 | 0.2378 | 0.6255 | +0.010971 | +2.8247 | PASS (0.0) |
| industry | +0.034436 | +4.7065 | 2.52e-6 | 0.2342 | 0.6196 | +0.026154 | +4.2252 | PASS (0.0) |
| cap | +0.022582 | +4.9602 | 7.04e-7 | 0.2409 | 0.6294 | +0.007535 | +1.9241 | PASS (0.0) |
| cap + industry | +0.022594 | +5.1232 | 3.00e-7 | 0.2493 | 0.6255 | +0.007728 | +2.0433 | PASS (0.0) |
| **cap + industry + liquidity** | **−0.030127** | **−7.8507** | **4.2e-15** | **−0.3553** | **0.3529** | **−0.008743** | **−2.6213** | PASS (0.0) |

**Finding:** the raw positive relation is largely a liquidity/size proxy; adding the liquidity control on top of cap+industry flips the residual relation significantly negative (frozen falsification criterion met).

## 8. Primary portfolio backtest (Top30 highest ILLIQ, cap+industry neutralized, weekly)

**Frozen strategy:** long-only Top30 highest ILLIQ (`--direction descending`, consistent with frozen `higher_is_better`), weekly rebalance, 2016-01-01..2025-12-31, horizon 5; max weight 0.10, cash buffer 0.01, initial capital 1,000,000 CNY; commission 0.0003 (min 5 CNY), historical sell stamp duty, historical transfer fee, adverse slippage 5 bps; next-open execution, A-share board lots, T+1; PIT universe filters (SH/SZ, exclude ST/suspended/zero-volume, min_listing_days 250, st_mode research); neutralization cap+industry (PIT rank-OLS). Benchmarks: theoretical EW, CSI500, random_top_n. Robustness: top_n 20/50; variations: monthly rebalance, cost_2x.

- **Study / report:** `ql_accept_842_a` — `acceptance_A_amihud_illiq_top30`; spec_hash `f858df5c0560829b`, plan_hash `0ccccb29be6df9f2`, dry-run n_nodes 27; 5 experiments; elapsed **61.864s**, peak memory **12,771.44 MB**.
- **External factor lineage:** approval `apr_d6678c651e557020`; `validation_status=PASS`; look-ahead PASS (`truncation_check`, `future_data_perturbation`); duplicate evidence embedded; factor_values_sha256 `b5e09b200031…` matches frozen artifact exactly; factor code hash `d45381c7…`.
- **Universe:** 9,107,799 eligible stock-days; mean eligible names/date 3,748.07; filtered out: not-listed/delisted/no-bar 4,246,152; listing-age 651,092; ST 168,976; suspended/zero-volume 23; total stock-days 13,522,950.

### 8.1 Baseline performance and risk (after costs)

| Metric | Value |
|---|---:|
| Cumulative return | **−38.50%** |
| Annualized return | −4.92% |
| Annualized volatility | 21.07% |
| Sharpe | −0.1335 |
| Sortino | −0.1802 |
| Calmar | −0.0776 |
| Max drawdown | **−63.38%** |
| Avg positions / avg cash weight | 29.68 / 6.17% |
| Trade count | 11,790 |
| Annualized turnover | 22.64× |
| Total costs | **217,295.87 CNY** |

Cost breakdown (baseline): commission 69,795.41; stamp duty 68,813.83; transfer fee 2,602.93; slippage cost 76,083.70; total fees 141,212.17; total cost ratio of avg NAV 31.18%; of traded notional 0.1428%.

Yearly baseline returns: 2016 +6.38%, 2017 −7.64%, 2018 −40.59%, 2019 +6.30%, 2020 −11.60%, 2021 +26.27%, 2022 −17.45%, 2023 +4.60%, 2024 −9.35%, 2025 +13.45%.

### 8.2 Benchmarks and excess return (full period, 2016–2025)

| Series | Cumulative | Annualized | Volatility | Sharpe | MDD | Costs |
|---|---:|---:|---:|---:|---:|---:|
| Strategy baseline | −38.50% | −4.92% | 21.07% | −0.1335 | −63.38% | 217,296 |
| Theoretical EW (gross) | **+56.93%** | +4.78% | 24.64% | 0.3141 | −48.35% | — (gross) |
| CSI500 (000905, price index, excludes dividends) | −1.97% | −0.21% | 22.51% | 0.1040 | −43.13% | — |
| random_top_n (seed 0, after costs) | −68.16% | −11.19% | 23.13% | −0.3963 | −80.77% | 534,620 |

- EW cross-validation PASS: engine cumulative +55.85% vs independent +56.93% (diff 1.083pp, daily-return correlation 0.9999965, mean abs daily diff 3.2e-6; threshold PASS).
- Excess vs EW (report table, annualized): baseline −11.42%, tracking error 10.66%, IR −1.071, hit rate 0.451.
- Strategy beats random_top_n (−38.50% vs −68.16% cumulative; both deeply negative) but loses to EW (+56.93%) and CSI500 (−1.97%) and has worse drawdown than both.

### 8.3 Robustness and cost-sensitivity variants

| Experiment | Period | Status | Cumulative | Annualized | Sharpe | MaxDD | Vol | Costs (CNY) | Turnover | Avg cash | Trades |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | full | ok | −38.50% | −4.92% | −0.134 | −63.38% | 21.07% | 217,296 | 22.64 | 0.062 | 11,790 |
| monthly | full | ok | −1.38% | −0.14% | 0.098 | −49.83% | 20.98% | 139,756 | 11.85 | 0.044 | 4,642 |
| cost_2x | full | ok | −55.24% | −8.00% | −0.300 | −71.31% | 20.63% | 384,843 | 22.39 | 0.074 | 11,356 |
| portfolio_top_n_20 | full | ok | −36.35% | −4.58% | −0.094 | −64.01% | 22.58% | 228,625 | 23.90 | 0.041 | 8,884 |
| portfolio_top_n_50 | full | ok | −25.95% | −3.07% | −0.057 | −55.57% | 19.85% | 238,553 | 21.07 | 0.081 | 17,236 |

Excess vs EW: baseline −11.42% (IR −1.071), monthly −6.05% (IR −0.513), cost_2x −14.80% (IR −1.381), top_n20 −10.73% (IR −0.873), top_n50 −9.74% (IR −1.043). All variants remain negative; none beats EW or CSI500.

### 8.4 Engine signal analytics (neutralized signal, 10 quantile groups)

- `signal_neutralized` 5d RankIC **0.020643**, HAC t 5.152, p 2.573e-7, ICIR 0.2536, positive rate 61.30%, n=509; yearly RankIC 2016 +0.0467, 2017 +0.0152, 2018 +0.0313, 2019 +0.0176, 2020 +0.0222, 2021 +0.0251, 2022 +0.0174, 2023 +0.0298, 2024 −0.0061, 2025 +0.0077. BH-FDR: 1 of 2 tests significant (q=2.57e-7).
- 10-group theoretical means: G1 0.115%, G2 0.194%, G3 0.184%, G4 0.196%, G5 0.239%, G6 0.270%, G7 0.296%, G8 0.334%, G9 0.270%, G10 0.179% (per week); monotonicity Spearman +0.0694, positive rate 55.99%; G1−G10 weekly −0.064%, t −0.818. Quantile monotonicity is weak/non-monotonic and the top group does not dominate.
- Attribution (weekly cross-sectional ridge rank exposures; approximate, not a risk model): total weekly active return sum −0.7135; market 0.000; log_market_cap −0.3026; amount_mean_20 +0.2984; industry +0.1119; volatility_20 −0.0389; specific −0.7824 (specific share 1.0965; unexplained residual, not alpha).
- Industry exposure concentrated: average weight C 64.99%, I 7.05%, F 4.63%, B 4.07%, K 4.03%, D 3.67%, J 2.74%, G 2.07%. Style exposure: not available/empty (`{}`).
- Capacity (model-conditional, not real capacity): avg daily traded notional 62,620 CNY, max 959,255 CNY, annualized one-way turnover ratio 218.3.

### 8.5 Liquidity-neutralized variant backtest (`ql_accept_842_a_liq`)

Same frozen strategy and costs, but neutralization `cap,industry,liquidity` (liquidity = `existing_factor(factor="amount_mean_20")`); single baseline experiment.

- Dry-run spec_hash `a421b8382d5636ea`; full run elapsed 60.408s, peak memory 7,455.42 MB; report spec_hash `a421b8382d5636ea`, plan_hash `e5bd80d5b9e666a1`.
- **Result:** cumulative **−98.56%**, annualized −35.57%, vol 21.06%, Sharpe **−1.9794**, Sortino −2.4427, Calmar −0.3609, max drawdown −98.56%, total costs 131,748.61 CNY (commission 54,295.98; stamp 37,703.37; transfer 1,522.59; slippage 38,226.67), trades 10,067, turnover 43.08×, avg cash **42.28%**, avg positions **19.97**.
- Benchmarks identical to primary: EW +56.93%, CSI500 −1.97%, random_top_n −68.16%. Excess ann vs EW −50.31%, TE 17.77%, IR −2.832, hit rate 0.394.
- Yearly: 2016 −36.86%, 2017 −37.40%, 2018 −67.47%, 2019 −42.05%, 2020 −30.58%, 2021 −19.40%, 2022 −39.87%, 2023 −23.81%, 2024 −16.67%, 2025 −9.42%.
- Engine residual RankIC **−0.028616**, HAC t **−8.557**, ICIR −0.390, positive rate 33.40%, n=509; 10-group monotonicity Spearman −0.0011.
- Note: with cap+industry+liquidity residualization the long side is thin (avg ~20 positions, 42% cash), and it loses nearly all capital — an honest, severe negative result.

## 9. Experiment archive (all attempts retained)

`lab experiment list` summary: 8 experiment records:

| Experiment record ID | Study | Status | Cumulative |
|---|---|---|---:|
| `ql_accept_842_a__baseline` | ql_accept_842_a | SUCCEEDED | −38.50% |
| `ql_accept_842_a__monthly` | ql_accept_842_a | SUCCEEDED | −1.38% |
| `ql_accept_842_a__cost_2x` | ql_accept_842_a | SUCCEEDED | −55.24% |
| `ql_accept_842_a__portfolio_top_n_20` | ql_accept_842_a | SUCCEEDED | −36.35% |
| `ql_accept_842_a__portfolio_top_n_50` | ql_accept_842_a | SUCCEEDED | −25.95% |
| `ql_accept_842_a_liq__baseline` | ql_accept_842_a_liq | SUCCEEDED | −98.56% |
| `factor_amihud_illiq_20_1.0.0_weekly_20270101T175720525216Z` | ql_accept_842_a | SUCCEEDED (pre-fix run, retained) | — |
| `factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z` | ql_accept_842_a | SUCCEEDED (fixed run) | — |

Backtest experiment IDs: `exp_248a7461939b` (baseline), `exp_512263371be0` (monthly), `exp_6e66c10200dc` (cost_2x), `exp_5cd215321f48` (top_n20), `exp_7474d80772e7` (top_n50), `exp_9379d185ba5f` (liq baseline). `failed_experiments=[]`; no failed backtest experiments.

## 10. Reproduction

- **Factor reproduce** (`factor reproduce ... --run-id factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z`): **IDENTICAL** — 9,842,253 values compared, `n_mismatch_exact=0`, `n_mismatch_tolerance=0`, `max_abs_diff=0.0`; metric diffs all 0.0 (coverage_ratio, hac_t, icir_weekly, mean_one_way_turnover, mean_rank_ic, n_dates); recomputation executed (exec `exec_20270102031651_a6b0928c`, wall 3.7877s, cpu 3.0889s, peak 1,106.64 MB; total 29.55s incl overhead). Artifact: `.../versions/1.0.0/reproductions.json`.
- **Factor inspect:** lifecycle **RESEARCHED**, validation **PASS**, latest reproduction **IDENTICAL**, 12 correlated built-ins with duplicate evidence embedded.
- **Research reproduce `--mode cache_verification`:** **IDENTICAL** — 0.78s, 18 nodes cached, 0 computed, baseline report unchanged; record `reproduce_cache_verification_20270101T194229363508Z.json`.
- **Research reproduce `--mode full`:** classification **NUMERICALLY_EQUIVALENT** (not byte-IDENTICAL; `numeric_diffs=[]`, `diffs=[]`, `additive_fields=[]`, baseline report unchanged).
  - External factor recomputation: **IDENTICAL** — approved factor code re-executed via trusted subprocess `exec_20270102034314_b166fab3` (wall 3.2182s, cpu 2.7476s, peak 1,103.59 MB), recomputed values sha256 `b5e09b2000312ca3ff67cb858751b37e8e43c1d606a9638ffebc513cd86fdf87` matches frozen artifact, `values_max_abs_diff=0.0`, `values_n_mismatch=0`, `metrics_max_abs_diff=0.0`.
  - Engine re-execution in isolated dir: 31 nodes computed, 5 experiments, internal elapsed **62.617s**, peak memory **12,181.34 MB**; observed wall ~17 min under concurrent multi-agent host contention (other acceptance jobs running). Record `reproduce_full_uncached_recompute_20270101T200002134830Z.json`.
- **Outputs are deterministic and reproducible; full recomputation confirms no numeric difference** (classification is NUMERICALLY_EQUIVALENT rather than byte-IDENTICAL, reported as observed).

## 11. Quality gate, limitations and honest negative results

- **Quality gate overall: FAIL** — `formal_alpha_allowed=false`, `exploratory_allowed=false`.
  - **Critical failure:** `survivorship` (PIT universe includes delisted names in principle, but data alignment/coverage gap flagged FAIL; delisted holdings settled at last close, haircut 0.0; raw alignment failure not upgraded by settlement policy).
  - **Non-critical failure:** `delisting` (data=FAIL, policy=PASS settle_last_close haircut 0.0).
  - **Inconclusive:** `reproducibility` at backtest report time (no independent recompute evidence supplied then; full-reproduce evidence was generated afterwards with NUMERICALLY_EQUIVALENT/IDENTICAL and stored separately; gate not re-scored here).
  - **Warnings (10):** selection, data_snooping, overfitting, train_test_leakage, pit_availability, liquidity, capacity, missing_data, holdout_used_check, tradability.
  - **PASS:** look_ahead (truncation/future invariance), label_leakage, benchmark_validity, transaction_cost, corporate_actions, multiple_testing, target_vs_actual_portfolio, data_version_consistency.
- **Exploratory disclosure:** all 2016–2025 history was already viewed in earlier platform phases → EXPLORATORY, not OOS/holdout, not formal alpha, not prospective. Custom factors never auto-enter paper trading or the formal strategy library; no broker/live orders; no timers.
- **Negative results retained:** (§7 sign reversal after liquidity control; §8 negative Top30 portfolio across all variants; §8.5 −98.56% liquidity-neutral residual portfolio; duplicate built-in factor disclosure; quality gate FAIL).

## 12. Earlier pre-fix attempts (retained honestly)

- **Pre-fix `factor test` (v1.0.0) FAILED** (`E_FACTOR_TEST_FAILED`, execution `exec_20270102011226_2a30472d`, exit 2, `ModuleNotFoundError: No module named 'reference'`): platform test-mode staging copied only `test_factor.py` + `factor.py`, not approved `tests/reference.py`. **Platform defect**, fixed on `e508243`; approved files were not edited or inlined. Evidence: `/tmp/ql_accept_842_A/phase2/step1_factor_test.json`.
- **Pre-fix `factor validate` (v1.0.0) FAILED** with 17 PASS / 1 WARN / 1 FAIL (`duplicate_factor` exact `amihud_20` blocking). Honest duplicate disclosure; formula not changed to evade. Fixed platform policy on `e508243` makes built-in duplicate a non-blocking WARN with full evidence; re-ran PASS. Evidence: `/tmp/ql_accept_842_A/phase2/step2_validate_v100.json`.
- **Pre-fix `factor run`** succeeded with identical metrics (run `factor_amihud_illiq_20_1.0.0_weekly_20270101T175720525216Z`); retained alongside fixed run `...191639073136Z`. Evidence: `/tmp/ql_accept_842_A/phase2/step3_factor_run_v100.json`.
- **Pre-fix backtest dry-run** rejected with `E_FACTOR_NOT_VALIDATED` on `duplicate_factor`; resolved after platform fix.

## 13. Run metrics

- **Model/runtime:** configured `deepseek-reasoner` effort `medium`, Orca worker / Claude Code agent SDK (configured settings; underlying served model not independently observable).
- **Elapsed (wall, UTC):** phase 1 start 16:36:34Z → approval request 17:12:16Z = **2,142s** (includes coordinator review/approval recorded 16:56:13Z); phase 2 pre-fix 17:12:28Z → 17:57:23Z = **2,695s** (paused awaiting platform fix); phase 2 resume 19:15:32Z → 20:00:02Z = **2,670s**; total wall **12,208s ≈ 3.39h** (full reproduce spent ~17 min wall under concurrent host contention).
- **Tool calls (from session transcript):** 97 tool uses — Bash 78, Read 13, Write 5, Edit 1. Substantive CLI commands listed in §14.
- **Source reads:** **no `src/quantlab` source files read**; only skills, docs, CLI help and two example Spec V2 config files were read (full list in JSON `code_and_approval.source_reads`).
- **Temp scripts:** only `/tmp/ql_accept_842_A/report_build.py` (report assembly); no factor-related temp scripts; inline shell/python3 parsing only.
- **Human/coordinator interventions:** (1) explicit approval `apr_d6678c651e557020` bound to exact hashes (review note `/tmp/ql_accept_842_A/coordinator_review_A.txt`); (2) platform fix commit `e508243`; (3) serialized heavy-backtest go-ahead. Author never self-approved, never edited approved files after approval, never modified platform source/skills/tests, no Git commit.
- **Failures and fixes:** platform test staging (`reference.py` not staged) → fixed in `e508243`; duplicate policy blocking exact built-in → fixed in `e508243` to non-blocking WARN; no factor-code failures; no OOM; full reproduce slow under contention but completed.
- **Code lines:** 483 total (factor.py 127; reference.py 46; test_factor.py 282; metadata.yaml 28).
- **Execution resources (trusted subprocess factor runs):** 26 execution records under workspace `execution/`; all post-fix SUCCEEDED; max peak memory among factor executions 1,116.88 MB; factor run `exec_20270102031623_e355e60e` wall 3.8914s, cpu 2.9638s, peak 1,079.7 MB; reproduction factor `exec_20270102034314_b166fab3` wall 3.2182s, cpu 2.7476s, peak 1,103.59 MB.
- **Backtest resources:** primary 61.864s / peak 12,771.44 MB; liquidity variant 60.408s / peak 7,455.42 MB; research full reproduce internal 62.617s / peak 12,181.34 MB.
- **Disk artifacts:** ~1.1 GB total (`/tmp/ql_accept_842_A`): factor workspace ~803 MB, engine `phase4_1` ~285 MB, phase-2 JSON evidence ~2.3 MB.

## 14. Exact reproduction commands

```bash
R(){ uv run quantlab --data-dir <QUANTLAB_DATA_DIR> --artifacts-dir /tmp/ql_accept_842_A "$@"; }
R doctor --json
R research execution backends --json
R research workspace create --research-id ql_accept_842_a --question "..." --hypothesis "..." --research-stage EXPLORATORY --json
R factor init --research-id ql_accept_842_a --factor-id amihud_illiq_20 --definition-type python \
  --name "Amihud Illiquidity 20-Day" --description "..." --formula "..." \
  --required-fields daily_return,amount --lookback 20 \
  --parameters '{"window": 20, "min_valid_obs": 15, "scale": 1000000000.0}' \
  --direction higher_is_better --source-type AGENT_GENERATED \
  --source-reference "independent acceptance A / Claude Code" --author-type agent --json
R factor register --research-id ql_accept_842_a --factor-id amihud_illiq_20 --json
# reviewer only (never author):
R research execution approve --research-id ql_accept_842_a --factor-id amihud_illiq_20 --version 1.0.0 \
  --approver coordinator-quantlab --review-file /tmp/ql_accept_842_A/coordinator_review_A.txt \
  --notes "..." --json
R factor test --research-id ql_accept_842_a --factor-id amihud_illiq_20 --version 1.0.0 --json
R factor validate --research-id ql_accept_842_a --factor-id amihud_illiq_20 --version 1.0.0 \
  --start 2016-01-01 --end 2025-12-31 --json
R factor run --research-id ql_accept_842_a --factor-id amihud_illiq_20 --version 1.0.0 \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 \
  --frequency weekly --quantiles 5 --top-n 30 --min-names 30 --json
R factor reproduce --research-id ql_accept_842_a --factor-id amihud_illiq_20 --version 1.0.0 \
  --run-id factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z --json
R factor inspect --research-id ql_accept_842_a --factor-id amihud_illiq_20 --json
R factor evaluate --expression 'multiply(rolling_mean(divide(abs(daily_return), amount), 20, min_observations=15), 1000000000)' \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --decay-horizons 1,2,5,10,20 --quantiles 5 \
  --frequency weekly --top-n 30 --direction descending --min-names 30 --check-lookahead --json
R factor neutralize --expression 'multiply(rolling_mean(divide(abs(daily_return), amount), 20, min_observations=15), 1000000000)' \
  --controls cap,industry --start 2016-01-01 --end 2025-12-31 --horizon 5 --frequency weekly \
  --min-names 30 --check-lookahead --json
# also --controls cap ; --controls industry ; --controls cap,industry,liquidity

# primary backtest (first with --dry-run, then without)
R lab backtest run --custom-factor --factor-research-id ql_accept_842_a --factor-id amihud_illiq_20 \
  --factor-version 1.0.0 --factor-run-id factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z \
  --research-id ql_accept_842_a --name acceptance_A_amihud_illiq_top30 \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --top-n 30 --rebalance weekly \
  --max-weight 0.10 --cash-buffer 0.01 --initial-capital 1000000 \
  --commission-rate 0.0003 --min-commission 5.0 --slippage-bps 5.0 --cost-multiplier 1.0 \
  --direction descending --neutralize cap,industry \
  --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --robustness '[{"parameter":"portfolio.top_n","values":[20,50]}]' \
  --variations '[{"name":"monthly","overrides":{"portfolio":{"rebalance":"monthly"}}},{"name":"cost_2x","overrides":{"costs":{"cost_multiplier":2.0}}}]' \
  --seed 0 --min-listing-days 250 --st-mode research --json

# liquidity-neutral variant
R lab backtest run --custom-factor --factor-research-id ql_accept_842_a --factor-id amihud_illiq_20 \
  --factor-version 1.0.0 --factor-run-id factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z \
  --research-id ql_accept_842_a_liq --name acceptance_A_amihud_illiq_top30_liq_neutral \
  --start 2016-01-01 --end 2025-12-31 --horizon 5 --top-n 30 --rebalance weekly \
  --max-weight 0.10 --cash-buffer 0.01 --initial-capital 1000000 \
  --commission-rate 0.0003 --min-commission 5.0 --slippage-bps 5.0 --cost-multiplier 1.0 \
  --direction descending --neutralize cap,industry,liquidity \
  --benchmarks theoretical_equal_weight,csi500,random_top_n \
  --seed 0 --min-listing-days 250 --st-mode research --json

R lab backtest results --id ql_accept_842_a --json
R lab report inspect --id ql_accept_842_a --json
R lab experiment list --json
R research reproduce --id ql_accept_842_a --mode cache_verification --json
R research reproduce --id ql_accept_842_a --mode full --json
```

## 15. Artifact index (all under `/tmp/ql_accept_842_A`)

| Item | Path |
|---|---|
| Phase-1 approval request | `/tmp/ql_accept_842_A/approval_request_A.json` |
| Phase-2 JSON evidence | `/tmp/ql_accept_842_A/phase2/` (`fix_step1…`–`fix_step6…`, `step1…`–`step3…` pre-fix) |
| Factor workspace | `/tmp/ql_accept_842_A/research/ql_accept_842_a/` |
| Validation record | `.../research/ql_accept_842_a/factors/amihud_illiq_20/versions/1.0.0/validation.json` (sha256 `ad978b7a…`) |
| Frozen factor values | `.../versions/1.0.0/values/factor_amihud_illiq_20_1.0.0_weekly_20270101T191639073136Z.parquet` (sha256 `b5e09b20…`) + `.meta.json` |
| Primary Spec V2 | `.../research/ql_accept_842_a/configs/spec_v2.yaml` (sha256 `b8fe8fbb…`) |
| Primary report | `.../research/phase4_1/ql_accept_842_a/report/report.{html,md,json}` |
| Primary run summary / experiments | `.../research/phase4_1/ql_accept_842_a/{run_summary.json,experiments.json,plan.json}` |
| Liquidity variant Spec/report | `.../research/ql_accept_842_a_liq/configs/spec_v2.yaml`; `.../research/phase4_1/ql_accept_842_a_liq/report/report.{html,md,json}` |
| Reproductions | `.../research/phase4_1/reproductions/ql_accept_842_a/reproduce_{cache_verification_…,full_uncached_recompute_…}.json` |
| Coordinator review note | `/tmp/ql_accept_842_A/coordinator_review_A.txt` |
| Final report (this file + JSON) | `/tmp/ql_accept_842_A/final/acceptance_A_amihud.{md,json}` (copied to worktree `docs/research/phase8_4_2/`) |

**Reproducibility hashes:** validation.json `ad978b7a97a58bebdadcbdac50a224b7a63f5b1d9440b23ef8c55d714aa2f0af`; factor values parquet `b5e09b2000312ca3ff67cb858751b37e8e43c1d606a9638ffebc513cd86fdf87`; primary spec `b8fe8fbb0fc3fa21821ad8b591907e24a439e6b6c15d8bf70b1a5a001146ddda`; primary report.json `ab0df562bcc64c381815a80527cdbaf546e34e3c84bd4866e312157980ac18a9`; primary report.md `a0745e0f9e20164a527769474717020bd609a4cc9ef2e53f44de66445d31d11d`; primary report.html `176ac588faa92b83bfb424d1a969e21b34305198b44803005aafc59e1bfd65e2`; liq spec `4d1d1d8d8a6335142a01fd8192b2e68229baac2c6e2824fe790aaa439dc21b06`; liq report.json `b778873fdd91612133b4d049898a9b6d6d1510e46d15b4984c5c2c71d23a0849`.
