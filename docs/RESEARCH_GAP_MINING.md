# Research Gap Mining (Phase 6.2)

Code: `src/quantlab/phase6/gaps.py`; CLI: `quantlab gap discover|list|show|search|prioritize|resolve [--json]`; ledger: `artifacts/research/phase6/phase6.sqlite` (table `gaps`), export `artifacts/research/phase6/artifacts/gaps.json`.

## Inputs
- Paper Knowledge Base (`artifacts/papers/knowledge.sqlite`: entities/relations/ResearchGap/Replication/Limitation)
- Research Memory (`artifacts/research/phase4/research.sqlite`: memory_items failure_reasons/future_suggestions/conclusions)
- Phase 4.1 V2 reports (`artifacts/research/phase4_1/*/report/report.json`: rank_ic_table, headline_metrics, yearly, QG)
- Cross-paper summary (`artifacts/papers/cross_paper/cross_paper_summary.json`: factor-return correlations/clusters, aligned vs full t-stats)
- Recorded warehouse gaps (`data/meta.sqlite:gaps`) and documented Phase 2/3/3.2 gaps
- Paper replication entities/configs and (optional) comparison JSONs

Complex semantic synthesis can be written back by an external Agent through structured records; the deterministic miner never fabricates evidence.

## Schema (`ResearchGap`)
`gap_id`, `signature`, `title`, `description`, `gap_type`, `source_research_ids`, `source_paper_ids`, `source_experiment_ids`, `evidence_refs`, `affected_factors`, `possible_explanations`, `required_data`, `required_operators`, `estimated_cost`, `confidence`, `priority`, `priority_components`, `status`, `resolution`, `created_at`, `updated_at`.

12 gap types: `CONTRADICTION`, `UNEXPLAINED_RESULT`, `STATISTICAL_TRADING_GAP`, `CROSS_MARKET_DIFFERENCE`, `RESIDUAL_SIGNAL`, `REDUNDANT_FACTOR`, `RISK_EXPOSURE`, `CAPACITY_LIMITATION`, `DATA_QUALITY_GAP`, `METHODOLOGY_GAP`, `REGIME_DEPENDENCE`, `REPLICATION_GAP`.

## Deterministic extraction rules
1. **KB contradictions**: each explicit `CONTRADICTS` relation with claim type/evidence ids.
2. **KB replication gaps**: `NOT_FEASIBLE`/`ACCESS_BLOCKED`; cross-market studies with `is_formal_original_market_replication=false`; unique KB dimensions (`fields`, `data_licensing_access`, etc.) grouped (not duplicated per paper).
3. **KB limitations** that require local tests (liquidity, shorting, look-ahead, turnover).
4. **Memory items** with failure reasons/future suggestions: classified into data quality / capacity / cost methodology / forward validation / replication / risk / unexplained by keyword rules.
5. **V2 reports**: one `STATISTICAL_TRADING_GAP` per study group (original/cross_market/tradable/robustness collapsed) when significant RankIC variants coexist with tradable underperformance vs EW; one `REGIME_DEPENDENCE` per study group when yearly RankIC signs flip; global reproducibility-INCONCLUSIVE and delisting-alignment gaps from QG evidence.
6. **Cross-paper summary**: one `REDUNDANT_FACTOR` per high-correlation cluster per window (not every pair); aligned-vs-full t-stat weakening → `REGIME_DEPENDENCE`; cross-market comparison files aggregated per paper.
7. **Recorded warehouse gaps** (excluding codes duplicated by known gaps) + documented known gaps (delisted float shares, historical limits, auction/impact, SH/BJ ST, FF3/VIX/RF, calendar-month MAX proxy, long-only constraint, viewed history, model-conditional capacity).
8. **Residual signal** text rules over memory (explicit residual/neutralization language).

Priority = 0.35×type_weight + 0.20×confidence + 0.15×evidence_weight + 0.15×cost_weight + 0.15×prior_base; **historical backtest return is never used** to prioritize. Duplicate signatures merge updates while preserving `gap_id`, status, resolution and created_at.

## Observed result on real quantlab artifacts (2026-12-29)
`gap discover` produced **80 distinct evidence-backed gaps** (no duplicates after variant/group collapsing):
CONTRADICTION 2, STATISTICAL_TRADING_GAP 9, CROSS_MARKET_DIFFERENCE 5, RESIDUAL_SIGNAL 3, REDUNDANT_FACTOR 4, RISK_EXPOSURE 1, CAPACITY_LIMITATION 4, DATA_QUALITY_GAP 19, METHODOLOGY_GAP 18, REGIME_DEPENDENCE 9, REPLICATION_GAP 6, UNEXPLAINED_RESULT 0 (memory failure gaps classified into more specific types). Full list and evidence refs: `artifacts/research/phase6/artifacts/gaps.json`.

Examples:
- `gap_d1c433817143`/`gap_e6d60cedb91d`: correlated cluster {Amihud 21/252, low amount, small cap} max |corr| 0.935 full / 0.939 aligned.
- `gap_5eb65ecd2ce7`/`gap_e0798feed815`: {IVOL proxy, low vol} corr 0.926 full / 0.941 aligned.
- `gap_1d2d4c0eb5b4`: Jegadeesh 1990 reversal RankIC significant but tradable underperforms EW.
- `gap_584f0fade94c`: delisting alignment 0.6443 needs per-stock diagnosis (resolved by `docs/PHASE5_CORRECTIONS.md`).
- `gap_037a7a870ba6`: 22 reports reproducibility INCONCLUSIVE without independent recompute.
- `gap_044f805b3ad7`: 253/253 delisted SH/SZ float shares missing (estimated overlay only).

## Tests
`tests/unit/test_phase6_platform.py::test_gap_extraction_real_sources_and_idempotent` (synthetic memory/KB/cross-paper/report fixtures): extraction across types, evidence refs required, idempotent rerun preserves IDs/status/resolution, search/prioritize.
