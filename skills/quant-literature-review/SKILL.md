---
name: quant-literature-review
description: Cross-paper literature synthesis and knowledge-base analysis. Use when the user asks which papers study momentum/illiquidity, which factors fail in A-shares, whether papers contradict QuantLab experiments, which anomalies share risk exposures, or what research gaps remain.
---
> Docs: `docs/PAPER_KNOWLEDGE_BASE.md`, `docs/CROSS_PAPER_ANALYSIS.md`, `docs/papers/*.md`.

## Knowledge base (SQLite, no vector DB)
Entities: Paper, Author, ResearchQuestion, Hypothesis, Equation, Factor, Dataset, Methodology, Experiment, Result, Evidence, Limitation, Replication, ResearchGap.
Relations: CITES, EXTENDS, CONTRADICTS, SUPPORTS, REPLICATES, USES_FACTOR, USES_DATASET, DERIVED_FROM, SUPERSEDES, RELATED_TO.
Every entity/relation carries `claim_type` (original_paper / quantlab_local / agent_inference / unverified_hypothesis) and evidence ids where applicable.

## Commands
```bash
uv run quantlab knowledge rebuild --config-dir configs/papers --json
uv run quantlab knowledge search --query "momentum" [--type Factor] --json
uv run quantlab knowledge show --entity <id/name> --json
uv run quantlab knowledge related --entity <id/name> [--rel CONTRADICTS] --json
uv run quantlab knowledge factors --json
uv run quantlab knowledge contradictions --json
uv run quantlab knowledge gaps --json
uv run quantlab paper cross-compare --configs "configs/papers/001_jegadeesh_titman_1993.yaml,configs/papers/002_amihud_revisit.yaml,configs/papers/003_ang_volatility.yaml,configs/papers/004_jegadeesh_1990.yaml" --json
uv run quantlab paper dashboard --config-dir configs/papers --json
```

## Cross-paper comparison rules
- Compare (A) original-method cross-market results and (B) standardized QuantLab conditions (2016-2025, aligned 2019-07..2025-12, common A-share universe, same capital/execution/cost/benchmark, PIT limits).
- Metrics: Rank IC, ICIR, HAC t, monotonicity, theoretical long-short mean/HAC t, monthly return correlations, tradable annual return/excess/Sharpe/MDD, fill rate, cost drag, cap/industry/liquidity exposures.
- Judge independence by return correlation (`|corr| >= 0.7` clusters) and incremental predictive ability after controls — never by factor name. Preserve failures.
- Answer questions with claim types and evidence ids; say "insufficient evidence" when gaps exist; never fabricate citations/numbers.
