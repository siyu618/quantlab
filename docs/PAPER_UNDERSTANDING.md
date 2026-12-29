# Paper Understanding Schema (Phase 5.3)

**Code**: `src/quantlab/papers/understanding.py`. Stored per paper under `artifacts/papers/understanding/<paper_id>.json`; authored in `configs/papers/<study>.yaml` (`understanding.fields`) and validated by `paper analyze`.

## 30 required fields
1 `basic_info`, 2 `research_question`, 3 `economic_rationale`, 4 `hypotheses`, 5 `null_hypothesis`, 6 `market`, 7 `universe`, 8 `sample_period`, 9 `data_sources`, 10 `filters`, 11 `factor_definitions`, 12 `original_formulas`, 13 `variable_explanations`, 14 `units`, 15 `windows`, 16 `information_availability`, 17 `sorting`, 18 `grouping`, 19 `portfolio_construction`, 20 `holding_period`, 21 `rebalance_frequency`, 22 `long_short_definition`, 23 `costs`, 24 `risk_adjustment`, 25 `regression`, 26 `statistical_tests`, 27 `original_main_results`, 28 `robustness`, 29 `paper_limitations`, 30 `local_replication_prerequisites`.

Every field carries `value`, `status`, `evidence_ids`, `evidence_refs`, `notes`, `claim_type`.

## Statuses and claim typing
- `EXTRACTED`: present in paper; requires evidence ids/refs.
- `VERIFIED`: checked against rendered page / original table; requires evidence ids/refs.
- `AMBIGUOUS`: paper text unclear or incomplete in verified evidence.
- `INFERRED`: agent inference (must have `claim_type: agent_inference`); never presented as original.
- `MISSING`: not reported / not extractable.
- `CONFLICTING`: evidence disagrees (record both in notes).
- Validation rejects: unknown/missing evidence ids, `VERIFIED`/`EXTRACTED` without evidence, `agent_inference` labelled `VERIFIED`/`EXTRACTED`, non-30 fields.
- `replication_assumptions` is a separate list (status `ASSUMPTION`, claim_type `agent_inference`) so assumptions are never mixed with paper content.
- `formula_crosscheck_protocol` stores the 12-item checklist (signs, lags, sort/group direction, numerator/denominator, return/amount units, variable definitions, price adjustment, rebalance, holding, skip period, information timing, cost treatment). Each paper study config supplies the actual per-item checks (`understanding.crosscheck_protocol`) with `checked: true`, status `CHECKED`, a note and evidence ids where applicable; `normalize_crosscheck_protocol` fills missing items as PENDING/false (never silently checked) and rejects unknown items/invalid statuses; `validate_understanding` requires a note or evidence id for every checked item and validates evidence ids against the paper. Papers without a supplied protocol keep the explicitly unexecuted PENDING template.

## Formula cross-check protocol
Before translation acceptance, independently check signs, lags, sort/group direction, numerator/denominator, return/amount units, variable definitions, adjustment, rebalance, holding, skip and information timing against referenced pages/equations/tables; reference implementation + hand example + numerical consistency + truncation tests must be recorded (`FORMULA_TRANSLATION.md`).

## Real batch status (summary from understanding artifacts)
- `jegadeesh_titman_1993`: 30 fields; VERIFIED for abstract, sample, universe, sorting/grouping, overlapping 3-12 month design, Table I 6/6 and 12/3 returns; MISSING costs in extracted pages; AMBIGUOUS risk decomposition beyond abstract.
- `amihud_2019_revisit`: describes ILLIQ and revisit results from the legal open revisit; original `amihud_2002` full text unavailable (no understanding fields claimed from original text).
- `ang_hodrick_xing_zhang_2006`: 2003 working paper verified (Eq. 12, 1/0/1 design, Table 8 results/robustness, sample July 1963-Dec 2000); costs MISSING; FF-3 factors/VIX declared unavailable locally.
- `jegadeesh_1990`: agent-vision transcriptions verified for abstract, eq. (2), eq. (3), S0/S1/S12 design, results (2.49%/month, 1.99%, 0.93%, Jan/outside Jan), costs 0.5%, 91% turnover; exact universe filters AMBIGUOUS due to scanned pages not fully transcribed.

See `quantlab paper analyze --paper-id ID --config configs/papers/<study>.yaml --json` (add `--validate-on-panel` for real-panel reference checks; Ang residual-vol validation took ~154 s / 7.9 GB on the full panel).
