# Research Compiler (Phase 4.1)

Implementation: `src/quantlab/engine/compiler.py` (+ `engine/expander.py`, `engine/spec_v2.py`).
Compilation turns a validated **Research Spec V2** into an immutable, inspectable **Execution Plan**.
It never touches data files; it only resolves capabilities, dependencies, experiments and a typed DAG.
Execution is separate (`engine/executor.py`).

## Stages (all recorded in `plan["stages"]`)

1. **Parse** — YAML/JSON via duplicate-key-rejecting loader (`spec_v2.load_spec_v2`).
2. **Schema Validation** — `spec_v2.validate_spec_v2`: strict keys, types, ranges, defaults expanded,
   safe expression parsing, transformation/benchmark/statistics/quality-gate enums, periods inside data window.
3. **Semantic Validation** — data version check against warehouse (`E_DATA_VERSION_MISMATCH`),
   warm-up vs max daily lookback (`ceil(1.6*w)+20`), periods inside data window, signal/feature/transform
   reference checks (including all experiment variation signals), unused feature/transform definitions
   rejected, capability availability checks, safety checks.
4. **Capability Resolution** — every referenced operator resolved through `engine/operators.py` and
   checked `available=true`; unavailable/unknown capability fails with `UNSUPPORTED_CAPABILITY`
   (e.g. weighting `risk_parity`, benchmark `not_a_benchmark`, transformation `magic_factor_op`).
5. **Data Dependency Resolution** — required datasets collected from fields (`stock_bars`,
   `adj_factors`, `stock_dividends`, share references, `industry_csrc`, `trade_calendar`, `index_bars`, ...);
   when a store is supplied, missing datasets fail with `E_DATA_UNAVAILABLE`.
6. **Experiment Expansion** — `engine/expander.py`: baseline / grid / one_factor_at_a_time /
   paired_comparison / ablation / seed_repetition / parameter_sensitivity / walk_forward; expands
   `experiments.baseline`/`variations` + `robustness` sweeps × periods; dedupes by content hash;
   stable experiment IDs `exp_<sha256(spec_hash+period)[:12]>`; budget check
   (`max_experiments`, `max_total_backtests`; error by default, `prioritize` keeps order and marks
   `unrun` with reason `budget_exceeded`); reports planned raw / unique / duplicates / cache-reusable
   estimate / estimated resources before execution.
7. **DAG Construction** — typed nodes:
   - `data.load_market_data` (params: dataset/version/start/end/warmup/markets/overlay)
   - `feature.<name>` (operator `factor_expression`, effective AST + deps + missing policy)
   - `transform.<output>` (operator = transform op, controls/include_industry/rank/min_names/scale)
   - `universe.filter_market|filter_st|filter_suspended|filter_listing_age|filter_liquidity|filter_market_cap`
     + `universe.intersection`
   - `signal.<name>` (feature + direction binding)
   - `experiment.<exp_id>` per experiment×period (effective portfolio/execution/costs/universe/signals/period/seed;
     deps feature/transform/universe/data; cache key binds effective params + input node keys + data version +
     adjustment/trading-rule versions + engine code fingerprint + seed — excludes benchmarks/statistics/
     attribution/reporting so those changes do not rerun backtests)
   - `analytics.ic.<feature>`, `analytics.quantile.<feature>` (for every feature/transform used by any experiment signal),
     `analytics.attribution`, `analytics.capacity`, `analytics.multiple_testing`
   - `benchmark.<name>.<idx>` (`load_benchmark` or `matched_random`)
   - `validation.truncation_test`, `validation.bias_audit`, `validation.quality_gate`
   - `report`, `memory`
   Each node records: `node_id`, `operator_id`, `operator_version`, `category`, `description`,
   `inputs`, `outputs`, `deps`, `effective_params`, `cache_key`, `estimated_resources`,
   `data_deps`, `quality_requirements`.
8. **Execution Plan** — topological order (deterministic Kahn with lexical tie-break), stable
   `plan_hash` over spec hash + plan version + order + node semantics (excluding volatile `cache_key`
   values and cache preview stats so the plan hash is stable across code/cache-state changes for the
   same spec/compiler), parameter binding trace, outputs mapping, `artifacts_dir_rel =
   research/phase4_1/<id>`.

## Parameter binding trace

`spec_v2.parameter_consumers(spec)` flattens every config field (including expanded defaults, feature
expressions, transformation rows, experiment/benchmark entries) into rows:

```json
{"path": "spec.portfolio.top_n", "value": 30, "consuming_operator": "top_n / bottom_n", "consuming_node": "experiment.*"}
```

Visible via `quantlab research compile --config <yaml> --json` and `quantlab research explain`.
`FIELD_CONSUMERS` documents the consuming operator for every field family.

## Cache keys

`engine/lineage.cache_key` hashes: schema version, node type, operator id/version, effective params,
input artifact/node keys, data version, config hash, per-component code fingerprint, seed,
adjustment version, trading-rule version. Component fingerprints: `expression` (expressions.py),
`transform` (executor.py + expressions.py), `engine` (Phase 2/3 engine/factor/data/benchmark core),
`analytics` (analytics.py + executor.py), `validation` (executor.py + bias_audit + quality_gate),
`report` (engine/report.py + agent/report.py). Changing reporting style changes only the report node;
costs change only experiment/downstream; a feature window change invalidates feature + transform +
signal + experiment + analytics; benchmark change leaves experiment cached.

## CLI

```bash
uv run quantlab research compile --config configs/research/v2/003_low_volatility.yaml --json
uv run quantlab research explain --config configs/research/v2/003_low_volatility.yaml          # or --json
uv run quantlab research plan --id research_003_low_volatility --json
```
