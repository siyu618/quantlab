---
name: quant-factor-deduplication
description: Phase 6.4 factor deduplication. Use to detect expression/AST/sign/proportional/monotone equivalence and statistical similarity (Rank correlation, factor-return correlation, overlap, residual IC, exposures) on a common universe/time window; never delete differing records.
---
# quant-factor-deduplication

Commands:
```bash
uv run quantlab factor canonicalize --expression ... --json
uv run quantlab factor similarity --a "<expr or factor>" --b "<expr or factor>" --start 2016-01-01 --end 2025-12-31 --json
```
Structural relations: EXACT_IDENTICAL, CANONICAL_AST_EQUIVALENT, NEGATION, PROPORTIONAL, MONOTONE_EQUIVALENT, NONE. Example: `negate(x)` == `multiply(x, -1)` (canonical AST); `rank(x)` vs `zscore(x)` = MONOTONE_EQUIVALENT.

Statistical report fields: daily cross-sectional Spearman (mean/median), factor-return correlation, IC series correlation, signal Top-N overlap, marginal IC, residual IC (a orthogonal to b and vice versa), exposure similarity, family/cluster suggestion. Explicit common eligible universe and weekly window; selection on exploratory interval only (2016-2025; never use 2026+ future holdout). Statistical similarity ≠ mathematical equivalence: keep all differing records, record relationships/clusters/families only.

