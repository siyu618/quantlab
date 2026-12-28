# Phase 4.1 Corrections (Phase 5.0) — before/after regression

**Scope**: Phase 5.0 fixes applied on top of Phase 4.1 (base `0f9aa4b`). Old artifacts are preserved (copied before rerun); new runs use the same configs under the updated code/data version `dv_2718f96460ed`.

## 1. Fixes

### 1.1 Quality gate trust (P0)
- `delisting`: derived from raw bias-audit data-quality level AND configured settlement policy separately; status = worst of both; raw metrics/level preserved; policy can never upgrade a data-quality FAIL to PASS. Missing evidence = INCONCLUSIVE.
- `tradability` (new additive QG check supplied by executor; legacy 20-check callers unchanged): derived from actual run/bias evidence — capital utilisation (avg cash/positions), fill-rate proxy, rejected orders + unfilled reasons, suspension handling, limit-price coverage from bias audit execution metrics, board lots/T+1, liquidity constraints (open_full flagged WARNING), cost model, delisting settlement; overall = worst component (FAIL > INCONCLUSIVE > WARNING > PASS).
- `reproducibility`: distinguishes traceable / artifacts_complete / cache_verification / independent_recompute / numerically_equal / fully_identical. plan_hash+spec_hash+data_version are traceability only → INCONCLUSIVE (critical) without independent recompute evidence; mismatched/different recompute → FAIL; incomplete artifacts → WARNING.
- `benchmark_validity`: status key mismatch fixed (`overall_status | status | level`); cross-validation recomputed per period from baseline experiment records (cached and multi-period studies now persist full+aligned CV); tradable-EW reference audits disclosed as WARNING not market-benchmark PASS/FAIL.
- matched-random report names include seed (`randomized_matched_sampling_seed{s}`) so seeded controls no longer collide; report payload carries mode/seed/sampling.
- holdout check: EXPLORATORY viewed history is WARNING (previously PASS); formal_alpha_allowed remains false for any non-PROSPECTIVE stage.
- empty-slice `np.nanmean` warnings suppressed in universe amount filters.
- Fault-injection tests: `tests/unit/test_phase5_0_fixes.py::test_quality_gate_real_statuses_and_fault_injection` (critical FAIL → overall FAIL + blocks formal/exploratory; non-critical FAIL preserved; missing evidence → INCONCLUSIVE; WARNING propagation; delisting/tradability/reproducibility component tests).

### 1.2 Effective-universe cross-section transforms (P1)
- Transform `reference_universe`: `effective` (default: current experiment's universe), `base` (plan base universe), `fixed` (base + explicit `fixed_universe` filters).
- `_universe_mask` now applies all engine filters including `min_avg_amount_20`, `min_market_cap`, `max_market_cap` (previously missing from transform/analytics eligibility).
- Variant experiments changing universe recompute transforms on the effective universe, with cache keys including `reference_universe_mode`, `reference_universe_signature`, `base_universe_signature`; lineage metadata and experiment `transform_reference` record both signatures, artifact id and universe stats. All cross-section ops (rank/percentile/zscore/normalize/winsorize/quantile_group/neutralize/residualize/industry_neutralize/market_cap_neutralize) restricted to the reference universe.
- Independent numpy verification and base/fixed-reference tests in `tests/unit/test_phase5_0_fixes.py`.

### 1.3 Composed factor expressions (P1)
- Features may reference previously defined features (string `negate(return_20)` or structured `{feature: ...}`/`{op: feature_ref}`); validation for undefined refs (`E_UNDEFINED_FEATURE`), cycles (`E_CYCLE`), name collisions with fields/functions, no-field constants; dependency order; expanded AST; provenance (fields, features, max lookback, available_at=close t, uses_future_data=false); time-dependency block; referenced features added to compiler dependencies and unused-reference checks.
- Evaluation in dependency order reuses referenced feature arrays; identical resolved ASTs share one content-addressed artifact (common-subexpression reuse); truncation test evaluates expanded AST.
- Added generic expressions `rolling_beta(y,x,window)` and `rolling_residual_std(y,x...,window,...)` (trailing OLS) plus field `market_return` (equal-weight local market proxy; documented, not an official factor).

## 2. Affected studies and before/after

Affected by the universe-neutralization fix: any study whose base universe used `min_avg_amount_20` / market-cap filters (previously not applied in transforms/analytics) or whose variant experiments changed market/liquidity/price/listing-age/cap filters while using cross-section transforms.
- **Affected**: `blind_test_r2_overnight_intraday` — base universe `min_price: 5`, `min_avg_amount_20: 20m`, `boards: [main, chinext]`; transforms (`neutralize`/`market_cap_neutralize`/`industry_neutralize`) previously ignored the 20m amount floor; variant `tug_20_liquid50m` changed `min_avg_amount_20` to 50m and previously reused transforms computed on the wider universe. Rerun after fix with old artifacts preserved.
- **Unaffected in numbers (base universe has no min_avg_amount_20/min_market_cap/max_market_cap; no transform variant universe changes)**: `study_001_low_amount_v2`, `study_002_single_vs_multifactor_v2`, `research_003_low_volatility`, `research_004_price_volume_corr` (no transformations; variant universe filters already applied by engine), `research_005_amihud`, `research_006_reversal_momentum`. Note: normalized transform specs now include default `reference_universe: effective` / `fixed_universe: null`, so spec hashes change; base-universe transform mask is identical (listing age, ST, suspension, price, boards, markets unchanged), so metrics/IC should be identical. Code fingerprint changes invalidate the artifact cache; reruns recompute.
- **Quality gate/report changes affect all studies regardless of numbers**: reproducibility becomes INCONCLUSIVE without independent recompute evidence; holdout check WARNING for EXPLORATORY; benchmark cross-validation per period; matched-random names include seeds; additive tradability check; report regeneration includes the new fields.

### Before/after regression results (old artifacts in `artifacts/research/phase4_1/pre_phase5_0/`)

**Affected: `blind_test_r2_overnight_intraday`** (rerun `uv run quantlab research run --study-id blind_test_r2_overnight_intraday --force --json`, 286.6 s / 11,037 MB vs old 182.3 s / 14,620 MB; spec hash unchanged `f2ddd7cfca79f882`, plan hash `467c4118db71a194` → `92a04e4520c49f47` due to code/spec normalization):
| metric | old | new |
|---|---:|---:|
| weekly mean names in Rank IC (`tug_20_style` / `intraday_20_style`) | 2,928 | **2,701** (effective-universe min_avg_amount_20=20m applied to transforms) |
| `tug_20_style` mean Rank IC / HAC t (full) | 0.03357 / 9.120 | **0.03410 / 9.291** |
| `tug_20_style` HAC t (aligned) | 7.155 | **7.252** |
| `tug_60_style` mean Rank IC / HAC t (full) | 0.02650 / 7.962 | 0.02642 / 7.946 |
| `intraday_20_style` mean Rank IC / HAC t (full) | −0.04526 / −9.514 | **−0.04613 / −9.738** |
| `tug_20_style_vol` mean Rank IC / HAC t (full) | 0.02816 / 7.539 | **0.02863 / 7.660** |
| baseline long-only cumulative (full / aligned) | −91.62% / −62.08% | **−91.41% / −61.52%** |
| acceptance | REJECTED (0/3 criteria) | **REJECTED (0/3 criteria; unchanged)** |
| quality gate | WARNING (no failed checks; benchmark_validity WARNING) | WARNING (failed non-critical `delisting` data-quality FAIL preserved; benchmark_validity PASS with per-period CV; reproducibility INCONCLUSIVE; holdout WARNING; tradability additive check present) |
72 experiment metrics changed (all 20 experiments × 2 periods partially; 108 numeric diffs incl. costs/turnover/drawdowns). Old artifacts/reports preserved; addendum appended to `docs/research/blind_test_report.md`. Conclusion unchanged.

**Unaffected control: `research_003_low_volatility`** (rerun `--force`, 327.9 s / 10,864 MB): **0 metric differences** across all 24 experiments × 2 periods (cumulative/annualized/Sharpe/MDD/costs/turnover exact match to old artifacts); spec hash unchanged `47caa3ab694999a0`, plan hash `f085b995b11dfcfa` → `10d643dc789d0c57` (code fingerprint/normalized defaults only). QG changes are the same policy changes (failed `delisting`, benchmark CV PASS, reproducibility INCONCLUSIVE, holdout WARNING, liquidity WARNING, additive tradability check).

**Other Phase 4.1 studies (001/002/004/005/006)**: not rerun in this cycle due runtime; code inspection + the 003 control show base-universe transform masks and backtest math unchanged, so metrics are expected identical; their quality-gate posture under the new rules is the same as 003 (reproducibility INCONCLUSIVE without independent recompute evidence; known raw delisting FAIL preserved). This is stated as an expectation/inspection result, not as a measured rerun — measured reruns are limited to blind round 2 and study 003 (both reported above).

## 3. Conclusions changes
- No Phase 4.1 acceptance-study numerical conclusion is expected to change (base-universe masks identical); QG statuses become stricter/honest (reproducibility INCONCLUSIVE; tradability evidence-derived; delisting raw FAIL preserved).
- Blind test round 2: conclusion must be re-checked after rerun because its transforms previously ignored the base 20m amount floor and the 50m variant reused base transforms. Old artifacts/report preserved; correction addendum appended to `docs/research/blind_test_report.md` / PHASE4_1_CORRECTIONS.

## 4. Remaining issues
- Effective-universe fix scope: transforms and experiment backtests use effective variant universe; engine analytics/rank IC/quantiles/attribution/matched-random still use the plan base spec universe (no variant-specific analytics). Current studies share one base universe so numbers unaffected; design claim narrowed accordingly.
- Report determinism: report payloads no longer embed `generated_at`; dashboard/comparison timestamps removed; large hand-example arrays compacted in reports.
- Cache reuse after code changes requires recomputation (fingerprints cover code).
- Independent recompute evidence for reproducibility PASS is produced by `research reproduce --mode full` / `paper reproduce`; routine QG remains INCONCLUSIVE without it (by design).
- `statistics.params` etc. previously removed fields remain rejected; some Phase 4.1 operator documentation notes persist.
