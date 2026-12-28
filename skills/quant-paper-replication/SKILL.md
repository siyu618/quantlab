---
name: quant-paper-replication
description: Plan feasibility and replication level, generate the four Spec V2 configs (original-method, A-share cross-market, tradable-constraint, robustness), run generic engine + paper methods, compare to original results, reproduce and report. Use to execute a paper replication study end-to-end.
---
> Docs: `docs/REPLICATION_PROTOCOL.md`, `PAPER_AGENT.md`, `docs/papers/*.md`, `CROSS_PAPER_ANALYSIS.md`.

## Steps
1. **Feasibility** (`paper feasibility|plan|gaps`): dimensions EXACT/APPROXIMATE/PROXY/UNAVAILABLE/NOT_APPLICABLE; classification EXACT_REPLICATION/CLOSE_REPLICATION/CONCEPTUAL_REPLICATION/CROSS_MARKET_REPLICATION/EXTENSION/NOT_FEASIBLE. A-share study of a US paper = CROSS_MARKET_REPLICATION. Full text missing/formula unsupported → NOT_FEASIBLE (never abstract-only formal replication).
2. **Generate Spec V2** (`paper compile --config configs/papers/<study>.yaml --config-dir configs/research/phase5/<slug>/`): four variants (original-method rules; cross-market A-share; tradable-constraint long-only with lots/T+1/next-open/costs; robustness grid). No per-paper Python; configs are pure data; provenance Paper ID → Equation ID → Factor Expression → Research ID → Plan hash → Experiment ID → Artifact ID → Report ID written under `artifacts/papers/provenance/`.
3. **Run** (`paper run`): analyze → plan → compile → register immutable version → execute generic engine → run methodology (overlapping_long_short, univariate_sort, bivariate_sort independent/conditional, fama_macbeth with HAC, monotonicity, rolling stability, subperiods; cap_weight/equal_weight) → comparison → 27-section report → KB update.
4. **Long-short vs long-only**: theoretical long-short spread is evaluation analytics only, never labelled tradable in A-shares; tradable long-only results reported separately; short theoretical contribution separate.
5. **Comparison**: every comparison distinguishes original_paper / quantlab_local / agent_inference; rules explicit (sign/direction_with_threshold/numeric_tolerance/qualitative); missing local data → INCONCLUSIVE; never flip direction post hoc.
6. **Reproduce**: `paper reproduce --paper-id ID --config ... --json` (Spec cache verification classes + deterministic methodology rerun) and `research reproduce --id <research_id> --mode full`.
7. **Report & dashboard**: `paper report --paper-id ID --config ...`; `paper dashboard --config-dir configs/papers`; inspect HTML in browser; conclude exploratory vs formal.

## Commands
```bash
uv run quantlab paper validate|compile|run|compare|reproduce|report --config configs/papers/<study>.yaml --json
uv run quantlab paper feasibility|plan|gaps --paper-id ID --config configs/papers/<study>.yaml --json
uv run quantlab paper method --config <methodology.yaml> --json
uv run quantlab paper cross-compare --configs "configs/papers/a.yaml,configs/papers/b.yaml" --json
```
