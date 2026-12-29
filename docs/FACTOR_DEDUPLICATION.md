# Factor Deduplication (Phase 6.4)

Code: `src/quantlab/phase6/dedup.py`; CLI: `quantlab factor similarity --a ... --b ... [--start --end] [--json]` (plus `canonicalize`).

## Structural / mathematical equivalence (`compare_expressions`)
Relations:
- `EXACT_IDENTICAL`: same expression string.
- `CANONICAL_AST_EQUIVALENT`: canonical AST equal (commutative sorting, constant folding, subtract/negate/multiply(-1) normalization). Example: `negate(pct_change(close,20))` vs `multiply(pct_change(close,20),-1)`.
- `NEGATION`: same base with negative scalar ratio (or opposing monotone wrappers). Example: `pct_change(close,20)` vs `multiply(pct_change(close,20),-1)`.
- `PROPORTIONAL`: same base with positive scalar ratio ≠ 1. Example: multiply by 2.
- `MONOTONE_EQUIVALENT`: same base under increasing monotone wrappers (`rank`, `percentile`, `zscore`, `normalize`, `winsorize`, `log`, `clip`, `exponential_mean`). Example: `rank(rolling_std(daily_return,20))` vs `zscore(rolling_std(daily_return,20))`.
- `NONE`: no structural equivalence found (statistical similarity may still exist).

## Statistical similarity (`statistical_similarity`, `cluster_factors`)
Explicit common universe and time window (default 2016-01-01..2025-12-31 weekly, horizon 5, PIT eligible mask; never uses 2026+ future holdout for selection). Outputs:
- daily cross-sectional Spearman distribution (mean/median/min/max/p10/p90, n dates);
- factor-return correlation (top_n minus bottom_n equal-weight forward returns per date);
- IC series correlation and mean IC for each factor;
- signal overlap: mean Top-N and Bottom-N Jaccard;
- marginal/residual IC: per-date cross-sectional rank-OLS residual of a on b (and b on a), IC vs forward returns;
- exposure similarity: mean cross-sectional Spearman with style factors `log_market_cap`, `amount_mean_20`, `volatility_20`, `momentum_20`; across-style exposure profile correlation;
- classification: `MATHEMATICALLY_EQUIVALENT` (structural) or statistical `HIGHLY_SIMILAR` (>=2 signals: high rank corr >=0.9, high factor-return corr >=0.8, high Top-N overlap >=0.7, small residual IC) / `MODERATELY_SIMILAR` / `DISTINCT`.

`cluster_factors` builds pairwise structural+statistical similarity on the common grid, clusters with deterministic connected components at threshold (default 0.85), assigns `family_i` labels and records all pairs; **records_deleted = 0** — statistical similarity never deletes/deduplicates records.

Statistical similarity is explicitly not mathematical equivalence: two factors can be highly correlated statistically without being algebraically equal; both records are retained with relation metadata.

## Observed real cross-paper similarity (Phase 5 artifacts)
From `cross_paper_summary.json` (used by gap miner): monthly long-short correlations |ρ|≥0.85 clusters:
- {ivol_market_model_21_proxy, low_volatility_21}: 0.926 full / 0.941 aligned.
- {amihud_illiq_21, amihud_illiq_252, low_amount, small_cap}: max 0.935 full / 0.939 aligned (Amihud 21–252 0.916/0.927; Amihud 21–small_cap 0.918/0.920; 252–small_cap 0.939/0.935; low_amount–Amihud21 0.875/0.896; low_amount–small_cap 0.675/0.714).

## Tests
`test_factor_generation_safe_parser_canonicalization_and_budget` (structural), `test_statistical_similarity_arrays_and_common_universe` (collinear high similarity, independent distinct, residual IC, shape mismatch INVALID, insufficient dates INSUFFICIENT_EVIDENCE). Synthetic scenario test verifies collinear factors are classified HIGHLY_SIMILAR.
