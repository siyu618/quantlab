# Research Specification Protocol

Standard YAML/JSON spec with strict validation (`src/quantlab/agent/spec.py`). CLI:
`quantlab research init|validate|register|plan`.

## Required fields (33)
`research_id`, `title`, `research_question`, `hypothesis`, `null_hypothesis`,
`economic_rationale`, `universe`, `data_version`, `data_cutoff`, `required_datasets`,
`factor_definitions`, `feature_transformations`, `neutralization`, `selection_rules`,
`portfolio_construction`, `rebalance_frequency`, `execution_model`, `transaction_costs`,
`benchmark`, `risk_constraints`, `train_period`, `validation_period`, `test_period`,
`walk_forward`, `robustness_tests`, `statistical_tests`, `acceptance_criteria`,
`rejection_criteria`, `compute_budget`, `max_experiments`, `random_seed`, `research_stage`,
`known_limitations`.

Validation checks presence, non-empty values, types, ISO date cutoff, `max_experiments>=1`,
`random_seed>=0`, `research_stage ∈ {EXPLORATORY, HISTORICAL_VALIDATION, PROSPECTIVE}`;
`PROSPECTIVE` requires a `prospective_protocol`; `research_id` must be a slug.

## Study statuses (process state, separate from conclusion)
`DRAFT`, `REGISTERED`, `RUNNING`, `BLOCKED`, `COMPLETED`, `REVIEWED`, `REJECTED`,
`INCONCLUSIVE`, `ARCHIVED`. Conclusion (from independent review): `SUPPORTED` /
`REJECTED` / `INCONCLUSIVE` — never decided only by profitability.

## Immutability & versioning
- Registration stores full config JSON, `plan_hash` (sha256 of canonical plan), Git commit,
  data version, registration time, runtime environment/dependency versions.
- Re-registering identical content is idempotent; changed content on an existing
  registered plan raises `E_SPEC_IMMUTABLE`.
- Changes require a new version with `--parent-version <latest> --reason "<why>"`;
  parent version is preserved for audit; `compare_studies` shows differing fields.

## Research stage
- `EXPLORATORY`: 2016–2025 (including 2019-07..2025-12) already viewed in Phases 2–3.5.
- `HISTORICAL_VALIDATION`: historical period with explicit pre-registration protocol.
- `PROSPECTIVE`: future-only, requires `prospective_protocol` (generated at < target open
  09:30 CST, inputs ≤ signal date, write-once).
Already-viewed history can never be re-labelled as independent holdout.

## Example configs
`configs/research/001_low_amount.yaml`, `configs/research/002_single_vs_multifactor.yaml`;
legacy factor research configs (`reversal_20_baseline.yaml`, etc.) remain unchanged.
