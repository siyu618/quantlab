---
name: quant-paper-extraction
description: Build the structured 30-field paper understanding with evidence references, statuses, claim types and formula cross-check protocol. Use after reading a paper to capture question, rationale, hypotheses, data, formulas, design, costs, results, limitations and local prerequisites.
---
> Docs: `docs/PAPER_UNDERSTANDING.md`, `docs/FORMULA_TRANSLATION.md`.

## Schema (30 fields)
basic_info, research_question, economic_rationale, hypotheses, null_hypothesis, market, universe, sample_period, data_sources, filters, factor_definitions, original_formulas, variable_explanations, units, windows, information_availability, sorting, grouping, portfolio_construction, holding_period, rebalance_frequency, long_short_definition, costs, risk_adjustment, regression, statistical_tests, original_main_results, robustness, paper_limitations, local_replication_prerequisites.

## Statuses (per field)
`EXTRACTED` / `VERIFIED` / `AMBIGUOUS` / `INFERRED` / `MISSING` / `CONFLICTING`.
- `EXTRACTED`/`VERIFIED` require `evidence_ids` or `evidence_refs` (evidence must belong to the same paper).
- `INFERRED` must be `claim_type: agent_inference` and is never presented as the paper's original content.
- Missing methods/data → `MISSING` or `AMBIGUOUS`; assumptions go only in `replication_assumptions` (separate list, claim_type agent_inference).
- Every field carries claim type: original_paper / agent_inference / missing.

## Formula cross-check protocol (before translation accepted)
Check and record: signs, lags, sort/group direction, numerator/denominator, return/amount units, variable definitions, price adjustment, rebalance frequency, holding period, skip period, information timing, cost treatment. Use the independent reference implementation (`reference_eval`), hand-checkable example, numerical consistency vs engine, and truncation test; never silently alter formulas; missing capability → capability gap.

## Commands
```bash
uv run quantlab paper analyze --paper-id ID --config configs/papers/<study>.yaml --json
uv run quantlab paper formula --paper-id ID --json
uv run quantlab paper plan --paper-id ID --config configs/papers/<study>.yaml --json
```
Store JSON understanding in `configs/papers/<study>.yaml` under `understanding.fields`; translated formulas under `formulas` with evidence_ids, variable map (field/units/available_at/adjustment), expression, hand_example, declared capability_gaps/assumptions.
