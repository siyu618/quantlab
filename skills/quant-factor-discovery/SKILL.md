---
name: quant-factor-discovery
description: Phase 6.4 Factor Factory. Use to generate bounded, safe-expression factor candidates with canonical AST, metadata, lineage and budgets (no arbitrary Python, no brute force/genetic search by default).
---
# quant-factor-discovery

Commands:
```bash
uv run quantlab factor generate --base "negate(pct_change(close, 20))" --modes base,residual,combination --max-candidates 10 --hypothesis-id <id> --json
uv run quantlab factor validate --expression "rolling_std(daily_return, 20)" --json
uv run quantlab factor canonicalize --expression "negate(pct_change(close,20))" --json
uv run quantlab factor lineage --factor <factor_id> --json
uv run quantlab factor candidates --json
```
12 generation modes: base, transform, cross_section_standardize, time_window, interaction, residual, conditional, segmented, style_neutralize, nonlinear, risk_filter, combination.
Budgets: max_depth, max_nodes, max_windows, max_variants, max_candidates; genetic/random enumeration disabled unless explicitly rejected by policy. Only existing safe expression parser/evaluator (`src/quantlab/engine/expressions.py`) is allowed; never execute Agent Python. New factors must record rationale, expected direction, required fields/history, source hypothesis/papers, limitations. All factors still need Spec V2 execution and Critic/QG before Alpha Library promotion.

