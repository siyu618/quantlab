> **SUPERSEDED — round-1 blind test (pre-fix platform hash `a8b085c4...`).** It passed the source-hash/no-source-edit check, but independent review found P1 defects (report benchmark wiring, cache-key universe/periods, universe-filtered theoretical EW) and a blind report benchmark-attribution error. Platform fixes were applied, frozen under a new source hash, and a brand-new blind question was required per protocol. See `docs/research/blind_test_report.md` (round 2) and `docs/PHASE4_1_FREEZE.md`.

# Independent Blind Test Report — Generic Research Engine (Phase 4.1)

- **Reviewer context**: independent-context blind acceptance reviewer (not involved in platform development; worked only from repository docs/CLI/observed artifacts).
- **Research ID**: `blind_test_vol_asymmetry` (Research Spec V2, generic engine; no Python module, no source edit).
- **Spec path**: `configs/research/v2/blind_test_vol_asymmetry.yaml` (new file, the only repository source/config addition besides this report).
- **Stage**: **EXPLORATORY** — 2016–2025 and 2019-07..2025-12 history was already viewed in earlier phases; no pristine holdout, no true OOS/prospective claim; true prospective shadow records = 0. Not investment advice.
- **Data version**: `dv_2718f96460ed` (confirmed via `uv run quantlab data status --json`; warehouse `/Users/zhiyutian/quantlab/data`, read-only).
- **Spec hash**: `92ca78c677992d50` · **Plan hash**: `95d6c2991df91833`
- **Run ID**: `run_blind_test_vol_asymmetry_20261228T075316Z_c4b91d` · **Status**: `COMPLETED`
- **Experiments**: 18 (9 variants × 2 periods), 64 plan nodes, 121 parameter bindings; budget within limits (18/40 experiments, 18/80 backtests, 0 duplicates, 0 unrun).
- **Elapsed / peak memory**: 180.307 s (engine-reported; 183.05 s wall with `/usr/bin/time`), engine peak memory 12,024.62 MB (process max RSS 12,608,733,184 bytes ≈ 12,024.6 MiB). Node counts: 143 cached, 58 computed. Domain timings (s): experiments 49.076, analytics 48.277, benchmarks 46.011, features 6.184, panel_load 6.367, data 6.371, validation 4.634, universe 0.742, transforms 0.370.
- **Reports**:
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_vol_asymmetry/report/report.html`
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_vol_asymmetry/report/report.md`
  - `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_vol_asymmetry/report/report.json`
- **Study artifacts**: `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_vol_asymmetry/{plan.json,experiments.json,run_summary.json}`; benchmark/analytics/validation payloads under `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/artifacts/analytics/*.json` (artifact IDs recorded in `run_summary.json`).

## 1. Question, hypothesis, null, rationale (pre-registered in the spec before run)

- **Question**: Among liquid SH/SZ stocks above a price and market-cap floor, does a positive asymmetry between upside and downside return volatility predict lower subsequent cross-sectional returns, and does any negative relation survive PIT market-cap, liquidity and CSRC industry neutralisation as well as window and portfolio parameter sensitivity?
- **H1** (primary statistical hypothesis): high upside-vs-downside volatility asymmetry `(upside_semideviation − downside_semideviation) / (upside_semideviation + downside_semideviation)` predicts lower subsequent 5-day returns (negative Rank IC), consistent with a lottery-preference / overpricing channel.
- **H2**: the negative relation survives PIT `log_market_cap`, `amount_mean_20` and CSRC industry neutralisation (independent component, not just size/liquidity/industry).
- **H3**: a low-asymmetry long-only equal-weight top30 weekly portfolio is robust across 20/60/120-day windows and top_n 15/30, and differs from a symmetric low-volatility control and matched-random controls after costs.
- **Null (H0)**: asymmetry has zero cross-sectional Rank IC after size/liquidity/industry controls, and a low-asymmetry long-only portfolio earns no significant net excess return after costs relative to benchmarks/controls.
- **Economic rationale**: retail lottery preference/attention can overprice stocks whose volatility is concentrated on the upside, predicting lower subsequent returns; downside volatility may embed a risk premium. Sign-trimmed semivariances separate upside and downside volatility while holding total volatility roughly constant, distinguishing this construct from total low volatility (study 003), price-volume correlation (004), Amihud illiquidity (005) and reversal/momentum combinations (006). New universe floors (price, 20d average amount, PIT market cap) reduce microstructure/shell noise; PIT size/liquidity/industry controls test whether residual asymmetry is independent of known styles. This question does not copy 001–006.

**Specification highlights actually compiled and executed**
- Composite factor expressions (string expressions, NaN-preserving sign masking): `upward_part = multiply(conditional(daily_return, daily_return, 0), abs(sign(daily_return)))`, `downward_magnitude = multiply(conditional(negate(daily_return), negate(daily_return), 0), abs(sign(daily_return)))`, then `asym_W = divide(subtract(rolling_std(upward_part, W), rolling_std(downward_magnitude, W)), add(rolling_std(upward_part, W), rolling_std(downward_magnitude, W)))` for W = 20/60/120, plus symmetric control `vol_60 = rolling_std(daily_return, 60)`.
- Transformations: PIT rank-OLS `neutralize` with controls `[log_market_cap, amount_mean_20, industry]` + `include_industry: true` (style-neutral); `market_cap_neutralize`; `industry_neutralize`; same style-neutralisation for the `vol_60` control.
- New universe filters (beyond default SH+SZ/exclude_st/min_listing_days=250): `min_price: 5.0`, `min_avg_amount_20: 10,000,000.0`, `min_market_cap: 3,000,000,000.0` (PIT selection-layer mask). Mean eligible names in window = 3,123.6 (2016 mean 2,328; 2025 mean 4,366).
- Portfolio/execution: top_n 30, equal weight, weekly rebalance, max_weight 0.10, cash_buffer 0.01, next-open execution (lag_days 1), board lots/T+1, commission 0.0003/min 5, historical stamp duty (sell) & transfer fee, slippage 5 bps, delisted policy settle_last_close (haircut 0.0).
- Experiments: `parameter_sensitivity` over 9 variants × 2 periods (full 2016-01-01..2025-12-31; aligned 2019-07-08..2025-12-31): baseline `asym_60_style_neutral`; windows `asym_20_style_neutral`, `asym_120_style_neutral`; neutralisation `asym_60_raw`, `asym_60_cap_neutral`, `asym_60_industry_neutral`; control `low_vol_60_style_neutral_control`; portfolio/universe sensitivity `asym_60_top15`, `asym_60_liquid30m` (min_avg_amount_20 30,000,000). Long low-asymmetry signal direction = `ascending` (lowest asymmetry).
- Benchmarks/controls: `theoretical_equal_weight`, `csi500`, `random_top_n` (30, seed 0), `deterministic_nearest_match` (match variables market_cap/industry/amount_mean_20, target_feature asym_60, max_distance 0.25, top_n 30), `randomized_matched_sampling` seeds 0 and 1 (same matching params, `sampling: random_eligible`).
- Statistics: rank_ic, ic, icir, hac_t, quantile_analysis, multiple_testing, bootstrap, permutation_test. Attribution enabled (style controls log_market_cap, log_float_market_cap, amount_mean_20, volatility_20, momentum_20, reversal_20; industry true; rolling_months 12). Quality gates `[all]`; truncation test true; purge/embargo configured (walk_forward disabled). Reporting formats html/markdown/json with EXPLORATORY caveat in `reporting.note`.

## 2. Exact CLI commands run

All commands were run from the worktree with:
```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
```
```bash
uv run python scripts/phase41_source_hash.py --json            # BEFORE: a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c
uv run quantlab data status --json                             # confirmed dv_2718f96460ed
uv run quantlab capabilities --json
uv run quantlab research examples --json
uv run quantlab operator describe filter_market --json
uv run quantlab operator describe filter_liquidity --json
uv run quantlab operator describe filter_market_cap --json
uv run quantlab operator describe neutralize --json
uv run quantlab operator describe rolling_std --json
uv run quantlab factor list --json
uv run quantlab research validate --config configs/research/v2/blind_test_vol_asymmetry.yaml --json
uv run quantlab research compile --config configs/research/v2/blind_test_vol_asymmetry.yaml --json
uv run quantlab research register --config configs/research/v2/blind_test_vol_asymmetry.yaml --json
/usr/bin/time -l uv run quantlab research run --study-id blind_test_vol_asymmetry --json
uv run quantlab research status --id blind_test_vol_asymmetry --json
uv run quantlab research report --id blind_test_vol_asymmetry --json
uv run quantlab research reproduce --id blind_test_vol_asymmetry --mode cache_verification --json
uv run quantlab artifact verify --json
uv run quantlab memory search --query "blind_test_vol_asymmetry volatility asymmetry" --json
uv run quantlab memory show --id 24 --json
uv run python scripts/phase41_source_hash.py --json            # AFTER: a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c
```
Workflow observations: validate `valid` (spec_hash `92ca78c677992d50`); compile `compiled` (64 nodes, 18 experiments, plan_hash `95d6c2991df91833`); register `REGISTERED`; run `COMPLETED`; report regenerated (26 sections); reproduce `--mode cache_verification` classification **IDENTICAL** (elapsed 0.809 s, nodes_cached 33, nodes_computed 0, diffs [], numeric_diffs [], baseline_report_unchanged true); artifact verify `ok=True n=1185 missing=0 corrupted=0`.

## 3. Observed experiment results (from `experiments.json`; all 18 status `ok`)

All variants retained, including losses. Cumulative/Ann/MaxDD/Vol in %, costs CNY, turnover annualised (one-way ratio), trades count.

| Variant | Period | Cumulative | Ann | Sharpe | Max DD | Vol | Costs (CNY) | Turnover ann | Trades | Avg cash |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (`asym_60_style_neutral`, top30) | full | -36.74% | -4.64% | -0.082 | -64.99% | 23.64% | 304,164 | 38.02 | 14,789 | 0.073 |
| baseline | aligned | -7.97% | -1.32% | 0.060 | -57.00% | 23.29% | 263,513 | 40.32 | 10,315 | 0.075 |
| asym_20_style_neutral | full | -59.09% | -8.85% | -0.270 | -73.71% | 23.75% | 410,781 | 62.30 | 21,010 | 0.080 |
| asym_20_style_neutral | aligned | -11.10% | -1.86% | 0.040 | -54.06% | 23.67% | 469,848 | 67.68 | 14,755 | 0.062 |
| asym_120_style_neutral | full | -22.75% | -2.64% | 0.004 | -59.33% | 23.45% | 238,280 | 29.43 | 12,565 | 0.066 |
| asym_120_style_neutral | aligned | +39.22% | +5.43% | 0.345 | -42.22% | 23.14% | 269,345 | 31.26 | 9,339 | 0.049 |
| asym_60_raw | full | -16.32% | -1.83% | 0.038 | -60.03% | 23.25% | 357,721 | 41.98 | 15,818 | 0.042 |
| asym_60_raw | aligned | +50.24% | +6.73% | 0.405 | -38.16% | 22.18% | 362,277 | 42.70 | 11,076 | 0.034 |
| asym_60_cap_neutral | full | -9.22% | -1.00% | 0.058 | -42.81% | 20.99% | 375,114 | 38.58 | 15,070 | 0.044 |
| asym_60_cap_neutral | aligned | +29.83% | +4.26% | 0.308 | -34.45% | 20.20% | 345,281 | 40.43 | 10,552 | 0.044 |
| asym_60_industry_neutral | full | -4.50% | -0.48% | 0.099 | -60.66% | 23.56% | 373,046 | 42.06 | 16,111 | 0.041 |
| asym_60_industry_neutral | aligned | +48.45% | +6.52% | 0.393 | -42.64% | 22.62% | 345,907 | 44.30 | 11,290 | 0.038 |
| low_vol_60_style_neutral_control (symmetric control) | full | -51.50% | -7.23% | -0.347 | -59.75% | 17.28% | 185,138 | 23.19 | 10,384 | 0.084 |
| low_vol_60_style_neutral_control | aligned | -0.45% | -0.07% | 0.079 | -38.53% | 16.59% | 193,188 | 23.03 | 7,583 | 0.070 |
| asym_60_top15 | full | -47.94% | -6.55% | -0.145 | -71.22% | 24.96% | 303,666 | 41.20 | 8,502 | 0.045 |
| asym_60_top15 | aligned | -21.73% | -3.84% | -0.032 | -62.43% | 24.88% | 249,127 | 44.39 | 5,859 | 0.046 |
| asym_60_liquid30m | full | -37.67% | -4.78% | -0.087 | -65.02% | 23.72% | 304,505 | 37.92 | 14,781 | 0.073 |
| asym_60_liquid30m | aligned | -8.87% | -1.47% | 0.053 | -57.06% | 23.30% | 261,799 | 40.21 | 10,258 | 0.076 |

Interpretation of the long-only leg: every full-period variant loses money; aligned-period returns are positive for raw/cap/industry/120d variants (+29.8% to +50.2%) but still far below the theoretical EW benchmark (+127.96%) and deterministic matched control (+77.26%). Turnover is high (29–68× annualised) and costs CNY 185k–470k over the period.

## 4. Factor analysis — weekly Rank IC / ICIR / Newey-West HAC t (lag 4), both periods (from IC artifacts)

| Feature | Period | Mean RankIC | ICIR | HAC t | p (approx) | Positive rate | Dates |
|---|---|---:|---:|---:|---:|---:|---:|
| asym_20_style_neutral | full | -0.0375 | -0.449 | -10.39 | 0.0 | 0.335 | 510 |
| asym_20_style_neutral | aligned | -0.0314 | -0.390 | -8.17 | 4.4e-16 | 0.355 | 332 |
| asym_60_style_neutral (primary) | full | -0.0308 | -0.402 | -8.80 | 0.0 | 0.339 | 510 |
| asym_60_style_neutral (primary) | aligned | -0.0299 | -0.410 | -8.21 | 2.2e-16 | 0.340 | 332 |
| asym_120_style_neutral | full | -0.0256 | -0.354 | -7.71 | 1.3e-14 | 0.357 | 510 |
| asym_120_style_neutral | aligned | -0.0270 | -0.383 | -7.23 | 4.7e-13 | 0.346 | 332 |
| asym_60 (raw) | full | -0.0476 | -0.436 | -9.28 | 0.0 | 0.331 | 510 |
| asym_60 (raw) | aligned | -0.0474 | -0.442 | -8.14 | 4.4e-16 | 0.340 | 332 |
| asym_60_cap_neutral | full | -0.0437 | -0.479 | -10.60 | 0.0 | 0.327 | 510 |
| asym_60_cap_neutral | aligned | -0.0425 | -0.474 | -9.19 | 0.0 | 0.334 | 332 |
| asym_60_industry_neutral | full | -0.0461 | -0.457 | -9.56 | 0.0 | 0.304 | 510 |
| asym_60_industry_neutral | aligned | -0.0459 | -0.467 | -8.44 | 0.0 | 0.310 | 332 |
| vol_60_style_neutral (symmetric control) | full | -0.0326 | -0.269 | -6.24 | 4.3e-10 | 0.375 | 510 |
| vol_60_style_neutral (symmetric control) | aligned | -0.0338 | -0.280 | -5.04 | 4.5e-07 | 0.392 | 332 |

- The negative sign is stable across 20/60/120d windows and raw/cap/industry/style neutralisation; all HAC t are strongly negative (-5.04 to -10.60).
- The symmetric low-volatility control (`vol_60` style-neutral) has a negative IC of similar magnitude to the primary style-neutral asymmetry (-0.0326 vs -0.0308 full), so the residual asymmetry IC does not clearly separate from a total-low-volatility relation after style neutralisation; raw asymmetry is somewhat stronger (-0.0476, t -9.28).
- Multiple testing: Benjamini-Hochberg FDR, 16 labels / 14 finite, 14 significant at q ≤ 0.05 (the two `active_vs_ew:random_top_n` labels are null). Bootstrap (block 8, 500 draws) for primary `asym_60_style_neutral`: rank_ic t = -9.12 full / -8.98 aligned, p_two_sided 0.0; ic t = -4.68 / -3.74. Permutation test (two-sided sign-flip, 500 perms, seed 0, full): observed mean -0.0003456, p = 0.006.

## 5. Quantile analysis (theoretical frictionless equal-weight groups; group 1 = lowest feature = lowest asymmetry; from quantile artifacts)

| Feature | Period | Monotonicity Spearman | Group1−last HAC t (p) | Group cumulative theoretical returns 1→10 (%) |
|---|---|---:|---:|---|
| asym_60_style_neutral (primary) | full | -0.107 | 3.13 (0.0017) | 128.3, 255.2, 189.1, 179.4, 105.2, 73.9, 33.2, -7.0, 23.3, 1.2 |
| asym_60_style_neutral (primary) | aligned | -0.082 | 2.11 (0.0353) | 149.3, 235.8, 201.6, 196.9, 164.1, 137.9, 87.7, 53.1, 93.3, 63.4 |
| asym_60 (raw) | full | -0.144 | 4.38 (1.2e-5) | 315.6, 271.6, 218.5, 146.7, 91.4, 86.4, 54.5, 23.5, -12.4, -52.4 |
| asym_20_style_neutral | full | -0.129 | 5.66 (1.5e-8) | 164.8, 169.1, 238.1, 153.0, 148.0, 112.9, 68.7, 23.5, -7.6, -46.7 |
| asym_60_cap_neutral | full | -0.122 | 4.06 (4.9e-5) | 165.9, 252.5, 233.1, 150.7, 108.8, 116.1, 38.9, 29.8, 2.1, -45.8 |
| asym_60_industry_neutral | full | -0.159 | 4.44 (9.0e-6) | 329.7, 274.1, 215.4, 133.4, 106.5, 72.4, 36.8, 16.3, -8.6, -42.8 |
| vol_60_style_neutral (control) | full | -0.045 | 0.36 (0.720) | 93.0, 164.0, 177.2, 107.8, 76.0, 86.1, 38.7, 26.9, 46.6, 39.1 |

- Directionally consistent with H1 (highest-asymmetry group 10 underperforms lowest-asymmetry group 1; group1−last HAC t positive and significant for asymmetry variants, not for the low-vol control).
- Strict monotonicity is **not** clean: Spearman is negative but modest (-0.08 to -0.16), group ordering is imperfect (e.g., group 2 is above group 1 for style/cap/120d-neutral variants; group 9 is above group 8 in some groups).

## 6. Benchmarks and matched-random / control results (artifact payloads; see note about blank report fields in §9)

| Control | Seed | Period | Cumulative | Sharpe | Max DD | Match rate / notes |
|---|---:|---|---:|---:|---:|---|
| theoretical_equal_weight (standalone benchmark artifact) | — | full | +56.93% | 0.314 | -48.35% | independent default-universe EW (see §9) |
| theoretical_equal_weight | — | aligned | +127.96% | 0.683 | -32.30% | |
| csi500 (price index) | — | full | -1.97% | 0.104 | -43.13% | |
| csi500 | — | aligned | +48.46% | 0.404 | -41.81% | |
| random_top_n (top30) | 0 | full | -65.92% | -0.352 | -80.83% | |
| random_top_n (top30) | 0 | aligned | -16.21% | -0.0003 | -59.79% | |
| deterministic_nearest_match | 0 (recorded) | full | +6.08% | 0.147 | -54.44% | match rate 0.9866; mean match error 0.0414; effective independent draws 0; Jaccard vs deterministic 1.0 |
| deterministic_nearest_match | 0 | aligned | +77.26% | 0.510 | -37.28% | match rate 0.9889; mean match error 0.0372; effective draws 0 |
| randomized_matched_sampling | 0 | full | -29.05% | -0.030 | -67.55% | match rate 0.9868; mean match error 0.1491; effective draws 14,815; Jaccard vs deterministic 0.0639 |
| randomized_matched_sampling | 0 | aligned | +46.00% | 0.376 | -47.54% | match rate 0.9891; mean match error 0.1482; effective draws 9,697; Jaccard 0.0574 |
| randomized_matched_sampling | 1 | full | -46.37% | -0.156 | -70.20% | effective draws 14,815; Jaccard 0.0639 |
| randomized_matched_sampling | 1 | aligned | +18.49% | 0.233 | -41.86% | effective draws 9,697; Jaccard 0.0566 |
| control variant `low_vol_60_style_neutral` (portfolio) | — | full | -51.50% | -0.347 | -59.75% | symmetric low-volatility control |
| control variant `low_vol_60_style_neutral` | — | aligned | -0.45% | 0.079 | -38.53% | |

Matched-random modes are distinct as required: `deterministic_nearest_match` is deterministic (seed recorded, 0 effective independent draws, Jaccard 1.0 with itself); `randomized_matched_sampling` draws from the eligible matched pool with seed (two seeds produce different paths, mean Jaccard vs deterministic ≈ 0.06). Long-only baseline full-period (-36.74%) beats `random_top_n` (-65.92%) and randomized seed 1 (-46.37%), but loses to `theoretical_equal_weight` (+56.93%), `deterministic_nearest_match` (+6.08%), randomized seed 0 (-29.05%) and CSI500 (-1.97%); aligned baseline (-7.97%) loses to all of EW (+127.96%), CSI500 (+48.46%), deterministic matched (+77.26%) and both randomized matched seeds (+46.00% / +18.49%) (it beats random_top_n -16.21%). Attribution (approximate, weekly ridge on rank exposures) for `asym_60_style_neutral`: total weekly active return sum -0.1116, specific residual -0.2631 (specific share 2.36; note specific residual is unexplained, not alpha), largest contributions amount_mean_20 -0.4288, momentum_20 +0.2428, reversal_20 +0.2428, log_market_cap -0.1477, log_float_market_cap +0.1337, industry +0.0377, volatility_20 +0.0710, market 0.0.

## 7. Acceptance / rejection evaluation

Pre-registered structured criteria and engine evaluation (`acceptance` in artifacts):
- **Metric criteria**:
  1. `analytics.asym_60_style_neutral.ic.rank_ic.hac_t <= -2.0` (period full): observed **-8.7982** → passed.
  2. `analytics.asym_60_style_neutral.ic.rank_ic.hac_t <= -2.0` (period aligned): observed **-8.2148** → passed.
- **Engine status**: **ACCEPTED** (2 metric passed / 0 failed; 1 textual recorded; rejection metric `aligned HAC t > -2.0` not triggered).
- **Secondary textual criteria evaluation (reviewer judgement; not auto-scored)**:
  - Sign stability across windows/neutralisation: **supported** (all six asymmetry features negative RankIC, HAC t -7.23 to -10.60 aligned/full; raw/cap/industry/style all negative).
  - Quantile monotonicity: **partially supported / not strictly monotone** — group1−last spread positive and significant (HAC t 2.11–5.66, control 0.36), but Spearman only -0.08..-0.16 and group ordering is imperfect.
  - Long-only portfolio vs theoretical EW and matched-random controls after costs: **not supported** — baseline and every full-period variant are negative; baseline loses to EW, CSI500 (aligned), deterministic nearest match, and randomized matched seed 0 (beats random_top_n and randomized seed 1 only). This textual rejection condition ("if the long-only low-asymmetry portfolio fails to beat theoretical EW and matched-random controls after costs") is therefore triggered in substance, even though the engine's metric-only status is ACCEPTED.
- **Bottom line**: H1/H2 (negative residual rank predictability) is statistically robust and survives PIT size/liquidity/industry controls; H3 (profitable, robust long-only implementation vs controls after costs) is **not** supported. Symmetric low-volatility control shows a similar negative residual IC, so the asymmetry construct is not clearly independent of low-volatility after style neutralisation. No formal Alpha claim is made.

## 8. Quality gate / validation / reproducibility

- **Quality gate overall**: **WARNING** — 20 checks: 13 PASS, 7 WARNING, 0 FAIL, 0 INCONCLUSIVE; `critical_failures: []`; `formal_alpha_allowed=false`, `exploratory_allowed=true`. Warning checks: `selection`, `data_snooping`, `overfitting`, `pit_availability`, `benchmark_validity`, `capacity`, `missing_data`. PASS checks include look_ahead, survivorship, train_test_leakage, label_leakage, transaction_cost, liquidity, delisting, corporate_actions, multiple_testing, reproducibility, target_vs_actual_portfolio, data_version_consistency, holdout_used_check.
- **Anti-look-ahead truncation test**: **passed** (cutoff 2020-12-29, 1,485 rows compared per feature; max abs diff: asym_20 1.25e-06, asym_60 3.73e-09, asym_120 1.49e-08, vol_60 0.0; tolerance 1e-5; NaN pattern mismatches 0).
- **Bias/benchmark audit**: theoretical EW cross-validation status **FAIL** (see §9). No truncation/look-ahead failure.
- **Reproducibility**: `research reproduce --mode cache_verification` → **IDENTICAL** (0.809 s, 33 nodes cached, 0 computed, no diffs; baseline report unchanged). `artifact verify` → ok=True (1185 artifacts, 0 missing, 0 corrupted). Report regeneration succeeded (26 sections, html/md/json). The plan hash is stable (`95d6c2991df91833`); spec hash `92ca78c677992d50`.

## 9. Issues / capability gaps found (reported honestly; no source modified)

1. **`theoretical_equal_weight` benchmark and its cross-validation ignore custom universe filters.** With the new universe filters (`min_price`, `min_avg_amount_20`, `min_market_cap`), benchmark cross-validation `theoretical_ew_cross_validation:full` is **FAIL**: engine embedded EW cumulative return **42.34%** vs independent theoretical EW **56.93%**, diff **14.59 pp** (fail threshold 5 pp; daily-return correlation 0.9979, mean abs daily diff 0.000738). In study 004 (default universe) the same audit passed with diff 1.08 pp. Reading `src/quantlab/engine/executor.py` shows the standalone theoretical EW benchmark is built with only `markets` and `min_listing_days`, ignoring `min_price`/`min_avg_amount_20`/`min_market_cap` (and other universe filters), whereas the experiment's embedded `ew_nav_values` uses the filtered engine universe. Consequence: `benchmark_validity` is WARNING in the quality gate, the report headline shows `theoretical_ew_cumulative_return` blank (`—`), and the benchmark table in `report.md` has nulls for theoretical EW / CSI500 / random_top_n / matched random (benchmark numbers had to be read from the artifact payloads in §6). This is a platform limitation for any spec with custom universe filters; not fixed by the reviewer.
2. **Report generation metadata bugs (pre-existing; also observed in 003–006).** `report.md`/`report.json` section "Failed Experiments" lists all 18 experiments as `{"reason": "not produced"}` even though `experiments.json` shows all 18 with `status: "ok"` and complete metrics. The NAV and Robustness tables contain duplicated `MISSING` rows per experiment (one row per period, but every combination appears twice). These are rendering/metadata defects; raw artifacts (`experiments.json`, per-node artifacts) are complete and all checks/reproduce pass.
3. **Non-fatal NumPy RuntimeWarning**: `RuntimeWarning: All-NaN slice encountered` (numpy `_nanmedian`) appeared on stderr during the run (likely in analytics); exit code 0, all artifacts complete.
4. **Memory duplicate check**: `memory search --query "blind_test_vol_asymmetry volatility asymmetry" --json` returned `duplicate_risk: "high"` because broad keyword FTS matched the newly created item (id 24) plus prior generic conclusions (ids 1, 3, 4, 5, 7, 8, 9), not because an identical prior study exists. The new question differs from 001–006 (total low-vol, price-volume corr, Amihud, reversal+momentum, low-amount/size); note this honestly as keyword overlap.
5. **No blocking capability gap for this study**: all required constructs (composite expression, three neutralisations, new universe filters, parameter sensitivity, matched-random controls, full backtest, quality audit, attribution, html/md/json report) executed with available operators only. Unavailable operators (ridge, lightgbm, icir_weight, risk_parity, minimum_variance, etc.) were not used. Documented limitation confirmed: feature expressions cannot reference previously defined feature names, so the upside/downside components had to be inlined in the string expressions.
6. **Data gaps** (labelled): ST history legacy SZSE only (SH/BJ unknown kept in `st_mode=research`); PIT CSRC industry snapshots early coverage limited; float shares for delisted SH/SZ are Tencent turnover-implied estimates (overlay, never official); historical limit prices, opening-auction volume, delisting announcement dates and calibrated market impact unavailable; true prospective shadow record count = 0.

## 10. Memory item confirmation

- `uv run quantlab memory search --query "blind_test_vol_asymmetry volatility asymmetry" --json` returned the study's own memory item as the top match: **memory_id 24**, kind `Conclusion`, title `blind_test_vol_asymmetry: Blind Test — Upside/Downside Volatility Asymmetry (lottery-like volatility premium)`.
- `uv run quantlab memory show --id 24 --json` confirms: created_at `2026-12-28T07:53:16+00:00`, artifact_refs = `report.html`, data_used = `dv_2718f96460ed; 2016-01-01..2025-12-31; spec V2 95d6c2991df91833`, confidence `low`, factors include asym_20/asym_60/asym_120/vol_60 and their neutralised transforms; conclusion records baseline cumulative -36.74%, RankIC values, metric acceptance ACCEPTED, truncation passed, quality gate WARNING, exploratory-only caveat.

## 11. Source hash before/after

| Measurement | Source hash | n_files / dirs | Matches frozen hash? |
|---|---|---:|---|
| Before run (`phase41_source_hash.py --json`) | `a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c` | 241 files (`src/quantlab`, `scripts`, `skills`) | **YES** (equals frozen `a8b085...6c9c`) |
| After run and report (`phase41_source_hash.py --json`) | `a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c` | 241 files (`src/quantlab`, `scripts`, `skills`) | **YES — unchanged** |

Frozen platform commit record at HEAD `1d77e679ec95a0843fa8f9f57b1a384eeed3a687` (records frozen commit `747c5e4`). `git status --short` shows only the new `configs/research/v2/blind_test_vol_asymmetry.yaml` (plus this new report); no edits to `src/quantlab/**`, `scripts/**`, `skills/**`, `tests/**` or existing configs; no `git commit`; artifacts written only under `/Users/zhiyutian/quantlab/artifacts/research/phase4_1/blind_test_vol_asymmetry/` (and shared artifact store). Only the standard CLI was used; no Python/execution script was added and no question prompts were used.

## 12. Explicit exploratory statement

**All results in this report are EXPLORATORY.** 2016–2025 and 2019-07..2025-12 history was already viewed in earlier phases; there is no pristine holdout, no true out-of-sample validation, and true prospective shadow records = 0. The findings are historical simulations on viewed data; they are not formal Alpha and not investment advice. All 18 experiment cells (including losing/failed cells) were retained; no parameter was tuned on out-of-sample data and no post-hoc deletion was done.
