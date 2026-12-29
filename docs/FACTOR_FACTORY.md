# Factor Factory (Phase 6.4)

Code: `src/quantlab/phase6/factor_factory.py`; CLI: `quantlab factor generate|validate|canonicalize|lineage|candidates [--json]`; ledger table `factor_candidates`, export `artifacts/research/phase6/artifacts/factor_candidates.json`.

## Safety
Only the Phase 4.1 safe expression parser/evaluator (`src/quantlab/engine/expressions.py`) is used. Every operator is checked against registered fields/functions; arbitrary Python (`__import__`, `open`, `eval`, `lambda`, etc.) is rejected by the parser and validation tests. No Agent-generated code is executed.

## Generation modes (12)
`base`, `transform`, `cross_section_standardize`, `time_window`, `interaction`, `residual`, `conditional`, `segmented`, `style_neutralize`, `nonlinear`, `risk_filter`, `combination`.

Two structured paths:
1. `recipes`: explicit list of `{mode, expression|base, factor_id?, economic_rationale?, expected_direction?, ...}`;
2. `--base` + `--modes`: deterministic built-in templates per mode (e.g., rank/zscore, rolling_mean windows, residual neutralize on size/amount/vol, conditional filters, z-score combination, style neutralization with industry, power/clip).

## Budgets (configurable, enforced)
Defaults: `max_depth=6`, `max_nodes=25`, `max_windows=3`, `max_variants=12`, `max_candidates=30`; `allow_random_enumeration=false`, `allow_genetic=false` (requests for them return `REJECTED` — no default brute-force/genetic/random enumeration). Exceeding depth/nodes/windows rejects a candidate with reason; variant/candidate caps stop generation and record `skipped` reasons.

## Canonicalization & metadata
- Algebraic canonical AST: flatten/sort commutative add/multiply (and maximum/minimum), fold constants, `negate(x)` → `multiply(-1,x)`, double-negation cancellation, `subtract(a,b)` → `add(a,-b)`, `divide(a,const)` → `multiply(1/const,a)`.
- `canonical_expression` is a deterministic function string (e.g. `multiply(pct_change(close, n=20), -1)`); `ast_hash` is SHA-256 of canonical JSON AST (16 hex).
- Metadata: `factor_id`, `factor_version`, `mode`, `expression`, `canonical_expression`, `canonical_ast`, `ast_hash`, `expression_hash`, `required_fields`, `required_datasets`, `required_history` (`max_trailing_lookback`, recommended warmup `ceil(1.6*L)+20`), `dependencies` (functions/existing_factors/feature_refs), `economic_rationale`, `expected_direction`, `source_hypothesis`, `source_papers`, `complexity` (nodes/depth/windows/max_window/operators), `known_limitations`.

## Lineage
`factor lineage --factor <id|ast_hash|expression>` traces expression → canonical expression → AST hash → candidate metadata → source hypothesis status/papers.

## Tests
`test_factor_generation_safe_parser_canonicalization_and_budget` covers injection rejection, canonical equivalence, proportional/negation/monotone relations, budget caps/skips, brute-force rejection, persistence and lineage. CLI test covers validate/generate/candidates/lineage. Canonicalization examples: `negate(pct_change(close,20))` == `multiply(pct_change(close,20), -1)`.
