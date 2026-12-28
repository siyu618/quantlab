# Phase 4.1 Design — Declarative Generic Quant Research Engine

**Branch**: `phase4-1-generic-research-engine` (base `main` @ `4f23f46`)
**Data version**: `dv_2718f96460ed` · **Artifacts**: `/Users/zhiyutian/quantlab/artifacts`
**Research stage**: all 2016–2025 / 2019-07..2025-12 studies are **EXPLORATORY**.

## 1. Goal

Make new research within existing platform capability a matter of writing a valid Research Spec
V2 YAML/JSON — no new Python module or script. Replace the `research_id` dispatch in
`agent/runner.py` with a generic pipeline:

```
Research Spec V2 (YAML/JSON, strict typed schema)
  → Parse → Schema Validation → Semantic Validation → Capability Resolution
  → Data Dependency Resolution → Experiment Expansion → DAG Construction
  → Execution Plan (stable hash, parameter-binding trace) → Execution
  → Artifact Lineage / Cache → Analytics → Quality Gate → Report → Memory
```

Layers are separated: description (`engine/spec_v2.py`), compiler (`engine/compiler.py`),
operators (`engine/operators.py`, `engine/expressions.py`), execution (`engine/executor.py`),
data+artifacts (`engine/lineage.py`, `experiments/low_liquidity_research.py`), review
(`agent/review.py`, `agent/quality_gate.py`).

## 2. Package layout (`src/quantlab/engine/`)

| Module | Responsibility |
|---|---|
| `spec_v2.py` | `apiVersion: quantlab/v2`, `kind: Research`; strict metadata/spec schema; per-field type/range/default/required/consuming operator; defaults expansion; unknown keys rejected; semantic checks (cycles/unused refs/duplicate defs/period ranges/look-ahead/warm-up/experiment budget); stable spec hash |
| `expressions.py` | Safe factor expression parser (tokenizer + recursive descent → typed AST) and structured YAML AST; no `eval`/`exec`; typed field registry (dimensions, units, adjustment, `available_at`, missing policy); evaluator over daily PIT panel; truncation-safe (trailing windows only); NaN/inf/divide-by-zero policy |
| `operators.py` | Unified `OperatorRegistry` (no duplicate registry): name, category, version, description, input/output schema, param schema, data/time deps, cache policy, resource estimate, reproducibility requirement, examples, `available` + reason. Wraps existing implementations; unimplemented capabilities are `available=False` |
| `expander.py` | Experiment expansion: `baseline`, `grid`, `one_factor_at_a_time`, `paired_comparison`, `ablation`, `seed_repetition`, `parameter_sensitivity`, `walk_forward`; dedupe, stable IDs, bounded Cartesian product, budget check, reuse count |
| `lineage.py` | Content-addressed artifact store + `artifacts/research/phase4_1/lineage.sqlite`: artifact id, content hash, producer operator+version, input artifact ids, data version, config hash, code fingerprint, schema version, created_at; dependency-aware cache keys; verify/corrupt/missing detection |
| `compiler.py` | Spec → validated plan: nodes {node_id, operator_id, operator_version, inputs, outputs, deps, effective_params, cache_key, estimated_resources, data_deps, quality_requirements}; parameter binding trace (config JSON path → consuming operator); stable plan hash; `compile`, `explain` |
| `executor.py` | Executes a compiled plan: loads panel once (shared), evaluates features, neutralization, runs experiments through `BatchContext`/engine, computes analytics/benchmarks/matched random/quality gate/report/memory; writes artifacts + lineage; node-level cache reuse; checkpointing/resume; runtime + peak RSS |
| `matched_random.py` | Distinguishes `deterministic_nearest_match` and `randomized_matched_sampling` (seeded sampling from eligible candidate pool with distance tolerance, match error, candidate counts, effective independent draws, duplicate detection) |
| `report.py` | Generic V2 report payload + HTML/Markdown/JSON (deterministic, offline) built only from artifacts |

## 3. Research Spec V2 (summary; full reference in `docs/RESEARCH_SPEC_V2.md`)

```yaml
apiVersion: quantlab/v2
kind: Research
metadata: {id, name, version, description, tags, parent_research, created_at}
spec:
  question: ...
  hypothesis: ...
  null_hypothesis: ...
  economic_rationale: ...
  research_stage: EXPLORATORY
  data: {dataset, version, start, end, warmup_days, markets, label_horizon, adjustment}
  universe: {markets, exclude_st, st_mode, exclude_suspended, min_listing_days, min_avg_amount_20, ...}
  features: {name: expression | {expr|op, ...}}
  transformations: [{op, input, controls, output, ...}]
  signals: {primary: {feature, direction}, ...}
  portfolio: {method, top_n, weighting, rebalance, max_weight, cash_buffer, ...}
  execution: {initial_capital, price, lot_size, fill_model, ...}
  costs: {commission_rate, min_commission, stamp_duty, transfer_fee, slippage_bps, multiplier}
  benchmarks: [theoretical_equal_weight, csi500, random_top_n, ...]
  experiments: {type, baseline, variations, ...}
  validation: {walk_forward: {...}, purge: ..., embargo: ...}
  statistics: [rank_ic, icir, hac_t, quantile_analysis, ...]
  attribution: {...}
  robustness: [...]
  quality_gates: [...]
  acceptance_criteria: [...]
  rejection_criteria: [...]
  resources: {max_experiments, max_total_backtests, threads, memory_budget_mb}
  reporting: {formats, include_sections}
```

Unknown parameters, unsupported operators/features, and unavailable data raise
`UNSUPPORTED_CAPABILITY` / `INVALID_SPEC` / `DATA_UNAVAILABLE`; nothing is silently ignored or
degraded. Every computing field is validated and appears in the execution plan's parameter
binding trace.

## 4. Operator registry

Categories: data, universe, time_series, cross_section, arithmetic, alpha, portfolio, execution,
analytics, validation. Every operator name requested by the Phase 4.1 requirements is registered;
`available=true` only where a real implementation is wired to this engine or an existing module.
Unimplemented operators (e.g. exposure-naive industry classification where data unavailable, or
not-yet-wrapped optimizers) are listed `available=false` with reason, and any spec referencing
them fails capability resolution with `UNSUPPORTED_CAPABILITY`.

## 5. Artifact lineage & cache

Artifacts: raw input manifest, universe, features (per expression & transform), signals, target
portfolio, actual portfolio (NAV/trades), metrics, attribution, report. Each node's cache key
hashes: operator id + version, effective params, input artifact content hashes, data version,
adjustment/trading-rule version, seed, and code fingerprint (`engine` package + engine core).
Changing costs only changes execution-node keys (factor artifacts reused); changing a factor
window changes that feature and all downstream nodes; changing report style changes only the
report node. Corrupted/missing artifacts are detected by hash/schema verification and recomputed.

## 6. Execution semantics

- Data loaded once per process via `load_research_panel` (Phase 3.5 panel: daily adjusted/open/
  close/amount/volume, PIT ST tri-state, PIT industry, share capital, float overlay).
- Features evaluated on daily trailing data then sampled at signal dates (weekly/monthly/etc.).
- Portfolio runs use the existing Phase 2/3 engine via `BatchContext` with factor override panels
  (same next-open fills, lots, T+1, fees/stamp duty/transfer, suspension/limit, delisting
  settlement, corporate actions). Base config matches the frozen Phase 3.3 base (1M CNY, top30,
  weekly, max weight 10%, cash buffer 1%, commission 3bp min 5, historical stamp/transfer, 5bp
  slippage, theoretical limit model, research universe).
- Analytics: weekly Rank IC/ICIR/HAC (lag 4), quantile groups, yearly/rolling, attribution/
  exposures, benchmarks (theoretical EW + CSI500 price index + random + matched random),
  multiple-testing BH-FDR, truncation look-ahead test, bias audit, 20-check quality gate.
- All results labelled EXPLORATORY; no parameter tuning on out-of-sample data; failed cells kept.

## 7. Migration & fixes

- Phase 4 P0: remove `research_id` dispatch; V2 spec compiled generically; 001/002 re-expressed as
  V2 YAML run through the generic engine into `artifacts/research/phase4_1/` (old artifacts kept).
- Phase 4 P1: parameter binding trace in execution plan; reproduce classes
  `IDENTICAL | NUMERICALLY_EQUIVALENT | DIFFERENT | MISSING_ARTIFACT | INVALID | FAILED` with
  separate cache verification / report regeneration / full uncached recompute into a distinct dir;
  matched-random modes separated; benchmark doc tables generated from artifacts.


## 8. Implementation notes (as built)

- Implemented package `src/quantlab/engine/`: `spec_v2.py`, `expressions.py`, `operators.py`,
  `expander.py`, `lineage.py`, `compiler.py`, `executor.py`, `analytics.py`, `matched_random.py`,
  `report.py`, `registry.py`.
- Operator registry: 109 operators, 94 available, 15 unavailable with explicit reasons
  (`ic_weight`, `icir_weight`, `linear_regression`, `ridge`, `lasso`, `elasticnet`, `lightgbm`,
  `inverse_volatility`, `minimum_variance`, `risk_parity`, `mean_variance`,
  `cost_aware_optimization`, `industry_constraint`).
- Matched random: legacy engine nearest implementation is deterministic (1e-9 jitter); generic
  `deterministic_nearest_match` vs `randomized_matched_sampling` separated with match error,
  candidate pool, effective independent draws, duplicate prevention and Jaccard diagnostics.
- Reproduce classes/modes implemented in `engine/registry.py`; full recompute isolated under
  `artifacts/research/phase4_1/reproductions/<id>/full` and never overwrites baseline.
- Benchmark doc single source: `scripts/generate_benchmark_tables.py` recomputes from
  `artifacts/experiments/phase3_5_benchmark_v2/` (both volatility conventions explained: 24.64%
  incl. first-day return vs 24.47% NAV-only) and updates `docs/BENCHMARK_TABLES_GENERATED.md`,
  `docs/BENCHMARK_AUDIT.md`, `docs/PHASE4_RESULTS.md` marked blocks.
- Migration: 001 core A–F exact parity (metrics + daily parquet fields); 002 single-factor leg exact,
  ML leg (C1/C5/Ridge/LightGBM) documented capability gap (unavailable generic operators).
- Studies 003–006 executed via Spec V2 only; results in `docs/GENERIC_ENGINE_ACCEPTANCE.md` and
  `docs/research/003..006.md`.
