---
name: quant-hypothesis-generation
description: Phase 6.3 hypothesis protocol. Use to turn a gap into a falsifiable, pre-registered research hypothesis with full schema, immutable versions, duplicate check and lifecycle.
---
# quant-hypothesis-generation

Full schema fields are in `src/quantlab/phase6/hypotheses.py:REQUIRED_FIELDS` (title, research_gap_ids, question, economic_rationale, hypothesis, null_hypothesis, alternative_explanations, expected_direction, factor_definitions, required_controls, required_data, predicted_behavior, falsification_conditions, primary_metric, secondary_metrics, acceptance_criteria, rejection_criteria, statistical_method, multiple_testing_family, experiment_budget, compute_budget, novelty, similarity_to_existing, dependencies, status, parent_hypothesis, source).

Sources: PAPER_DERIVED, FAILURE_DRIVEN, CONTRADICTION_DRIVEN, ECONOMIC_INTUITION, FACTOR_COMBINATION, CROSS_MARKET, REGIME_DEPENDENCE, AGENT_PROPOSED.

Workflow:
```bash
uv run quantlab hypothesis propose --file configs/research/phase6/hypotheses/h.json --json
uv run quantlab hypothesis validate --id <hyp_id> --json   # schema + falsifiability + duplicate similarity
uv run quantlab critic pre --hypothesis-id <hyp_id> --independent-context --json
uv run quantlab hypothesis register --id <hyp_id> --json   # immutable after registration
uv run quantlab hypothesis list|show|compare|reject ...
```
Acceptance/rejection criteria must include structured `{metric, op, value, period}` or quantitative textual thresholds; vague "higher return strategy" is rejected. Registered hypotheses cannot be edited; create a new hypothesis_id / version with parent_hypothesis linkage.

