# Paper Replication Protocol (Phase 5.5–5.6)

**Code**: `src/quantlab/papers/planner.py`, `spec_gen.py`, `compare.py`, `pipeline.py`; generic analytics `src/quantlab/engine/paper_methods.py`.

## Feasibility dimensions and statuses
EXACT / APPROXIMATE / PROXY / UNAVAILABLE / NOT_APPLICABLE across: `paper_market`, `universe`, `fields`, `frequency`, `sample_length`, `history_coverage`, `pit_availability`, `delisted_coverage`, `financial_coverage`, `industry_classification`, `trading_rules`, `costs`, `short_capability`, `formula_support`, `stats_support`, `model_training`, `data_licensing_access`.
Outputs per paper: `artifacts/papers/plans/<paper_id>/replication_plan.yaml`, `data_gap_report.json`, `capability_gap_report.json`, `methodology_diff.json`.

## Classification rules
- `NOT_FEASIBLE`: any of `fields` / `formula_support` / `data_licensing_access` UNAVAILABLE (includes missing legal full text or fundamentally unsupported fields). A capability gap for an ancillary method when other formulas translate lowers `formula_support` to PROXY, with the gap recorded.
- `EXTENSION`: explicit planning extension flag.
- `CROSS_MARKET_REPLICATION`: paper market ≠ A-share SH/SZ (e.g., US CRSP papers tested on A-shares). These NEVER replicate original-market results.
- Local market: `EXACT_REPLICATION` only if all core dimensions EXACT and no approximations; `CONCEPTUAL_REPLICATION` if any core dimension PROXY; else `CLOSE_REPLICATION`.
- `is_formal_original_market_replication` is true only for EXACT/CLOSE on a matching market.

## Long-short vs long-only accounting
If the paper is long-short and local engine is long-only: report `theoretical_long_short` (equal-weight quantile spread, evaluation analytics — NOT tradable), `tradable_long_only` (engine with next-open, lots, T+1, costs, limits, delisting settlement), and `short_theoretical_contribution` separately. Never call theoretical long-short tradable.

## Four Spec V2 variants per paper (`paper compile`)
1. `original_method`: original rules/parameters applied on local data (explicitly labelled A-share cross-market when market differs; US data unsupported by Spec V2 market enum).
2. `cross_market`: A-share adaptation (local universe/periods, monthly rebalance).
3. `tradable`: long-only top-N with local execution/costs/lot/T+1/next-open + random/EW/index benchmarks.
4. `robustness`: formation/holding/window/neutralization grid/comparisons.

Generated YAMLs live under `configs/research/phase5/<study_slug>__<variant>.yaml`; each is a full `apiVersion: quantlab/v2` Spec validated by `spec_v2` (strict unknown-key rejection). Provenance chain (Paper ID → Equation/evidence IDs → Factor Expression → Research ID → Plan hash → Spec hash → Experiment IDs → Artifact IDs → Report files) written to `artifacts/papers/provenance/<study_slug>__<variant>.json`.

## Execution & comparison
`paper run --config configs/papers/<study>.yaml --config-dir configs/research/phase5/<slug>`:
analyze (understanding + formula validation) → plan → compile → register immutable version (`engine.sqlite`) → execute generic engine (cache/lineage) → run generic methodology analyses → comparison (original claims evidence-verified; local values from artifact paths; explicit rule kinds sign/direction_with_threshold/numeric_tolerance/qualitative; missing local value → INCONCLUSIVE; claim types original_paper / quantlab_local / agent_inference / unverified_hypothesis) → deterministic 27-section report → KB rebuild.
No per-paper Python, no dispatch by paper id/DOI/title. Missing capability → generic operator + tests, or declared gap.

## Reporting discipline
- All historical 2016-2025 / aligned 2019-07..2025-12 results are EXPLORATORY; true prospective records = 0.
- Quality gate: reproducibility INCONCLUSIVE without independent recompute evidence; critical FAIL blocks formal Alpha; formal Alpha requires overall PASS + PROSPECTIVE protocol.
- Reproduce: `paper reproduce` (Spec cache verification class + deterministic methodology rerun hash) and `research reproduce --mode full` (isolated output).
