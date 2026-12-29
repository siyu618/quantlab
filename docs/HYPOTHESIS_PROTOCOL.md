# Hypothesis Protocol (Phase 6.3)

Code: `src/quantlab/phase6/hypotheses.py`; CLI: `quantlab hypothesis propose|validate|list|show|compare|register|reject [--json]`. Storage: `phase6.sqlite` tables `hypotheses` (immutable payload + content_hash + status) and `hypothesis_events` (append-only lifecycle log).

## Required schema
`hypothesis_id`, `version`, `title`, `research_gap_ids`, `question`, `economic_rationale`, `hypothesis`, `null_hypothesis`, `alternative_explanations`, `expected_direction` (`POSITIVE|NEGATIVE|TWO_SIDED|NON_MONOTONIC|NONE`), `factor_definitions`, `required_controls`, `required_data`, `predicted_behavior`, `falsification_conditions`, `primary_metric`, `secondary_metrics`, `acceptance_criteria`, `rejection_criteria`, `statistical_method`, `multiple_testing_family`, `experiment_budget`, `compute_budget`, `novelty`, `similarity_to_existing`, `dependencies`, `status`, `parent_hypothesis`, `source`, `created_at`.

Sources (8): `PAPER_DERIVED`, `FAILURE_DRIVEN`, `CONTRADICTION_DRIVEN`, `ECONOMIC_INTUITION`, `FACTOR_COMBINATION`, `CROSS_MARKET`, `REGIME_DEPENDENCE`, `AGENT_PROPOSED`.

## Falsifiability gate
Validation rejects:
- missing required fields (nullable exceptions: `parent_hypothesis`, `similarity_to_existing`, `dependencies`, `alternative_explanations`);
- empty `falsification_conditions`;
- vague statements matching "try to find a higher-return strategy" / "测试策略是否有效" style without metric/op/threshold;
- criteria with neither structured `{metric, op, value}` nor textual quantitative comparator (`<=`, `>=`, `<`, `>`, `≤`, `≥` + number);
- invalid direction/source/status or malformed structured criterion ops.

Structured criteria are evaluated by the generic engine against real result paths (`analytics.<feature>.ic.rank_ic.hac_t`, `metrics.sharpe`, `experiments.<name>.metrics.sharpe`, etc.).

## Lifecycle & immutability
`DRAFT → CRITICIZED → REGISTERED → QUEUED → RUNNING → SUPPORTED / REJECTED / INCONCLUSIVE → SUPERSEDED → ARCHIVED` (invalid transitions rejected; transitions logged).
- `propose` creates DRAFT v1; modifying a DRAFT creates a new version with `parent_hypothesis`; modifying a REGISTERED/other non-DRAFT hypothesis raises `E_HYPOTHESIS_IMMUTABLE` — create a new `hypothesis_id` with `parent_hypothesis` linkage.
- `register` requires validation pass, duplicate check below threshold (or explicit `allow_duplicate` disclosure), and a passing pre-research critic review (`E_CRITIC_REQUIRED`/`E_CRITIC_FAILED`). Registered payloads are immutable.
- Duplicate check: weighted similarity 0.5×text Jaccard + 0.25×factor Jaccard + 0.15×gap Jaccard + 0.10×same primary metric; default threshold 0.72; excludes other versions of the same `hypothesis_id`. Raising `E_DUPLICATE_HYPOTHESIS` is recorded; duplicate rejections are kept.
- `reject` requires non-empty reason; preserves record and event history.

## Real round-1 registration
Six hypotheses (`configs/research/phase6/hypotheses/phase6_h_{a..f}_payload.json`) were proposed from real gap IDs, passed independent-style pre-critic checklist (`PASS`), and registered as v1 immutable with pre-registration recorded in the trial ledger. Study F first failed validation (empty controls and non-structured criteria) and was corrected before registration; the failed attempt remains in the ledger.

## Tests
`test_hypothesis_schema_falsifiability_immutability_and_duplicates` covers vague rejection, valid schema, critic requirement, registration, immutability error, duplicate detection error, version/parent lineage, reject lifecycle, comparison. CLI test covers propose/validate/critic/list/show/compare/register/reject.
