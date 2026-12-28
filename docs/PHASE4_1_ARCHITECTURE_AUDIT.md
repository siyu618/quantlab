# Phase 4.1 Architecture Audit — Generic Research Engine

**Branch**: `phase4-1-generic-research-engine` (base `main` @ `4f23f46`)
**Data version**: `dv_2718f96460ed` · **Artifacts**: `/Users/zhiyutian/quantlab/artifacts`
**Date**: 2026-12-28
**Scope**: audit of `src/quantlab/agent/`, `research/`, `factors/`, `alpha/`, `backtest/`,
`portfolio/`, `risk/`, `optimization/`, `experiments/`, `analytics/`, Phase 3.5/4 scripts and
docs, ahead of the Phase 4.1 declarative generic engine.

All 2016–2025 and 2019-07..2025-12 results are **EXPLORATORY** (history was viewed in
Phases 2–3.5). Nothing here is investment advice.

## 1. Hardcoded study dispatch / study logic

| Location | What is hardcoded | Impact |
|---|---|---|
| `src/quantlab/agent/runner.py:23-31` | `study_steps()` branches on `research_id == "study_001_low_amount"` / `"study_002_single_vs_multifactor"` and imports dedicated modules | Adding a research question requires a new Python module and a new branch |
| `src/quantlab/agent/runner.py:218-225` | `regenerate_report()` branches on `research_id` to call `study_001.build_report_payload` / `study_002.build_report_payload` | Report regeneration depends on study identity, not artifacts |
| `src/quantlab/agent/study_001.py` | `RESEARCH_ID`, `PERIODS`, `RESIDUAL_VARIANTS`, `CORE_VARIANTS`, robustness sweep parameters (window/topN/frequency/liquidity/capital/cost), report narrative, memory item, DAG step list are module constants | Changing a hypothesis/parameter requires editing Python |
| `src/quantlab/agent/study_002.py` | Fixed model list (low_amount, min_total_cap, min_float_cap, C1/C5/Ridge/LightGBM), aligned dates `2019-07-05`/`2019-07-08`, decomposition, cause diagnosis, report payload | Same: research description is code |
| `src/quantlab/agent/study_common.py:438-565` | `StudyEngine` base `BatchContext` window (`2016-01-01..2025-12-31`), frozen Phase 3.3 base config (`load_phase33_config()._base`) | Any new study implicitly inherits 2016–2025 and Phase 3.3 defaults |
| `configs/research/001_low_amount.yaml`, `002_single_vs_multifactor.yaml` | 33-field V1 spec is validated/registered metadata only; **no execution code reads most fields** | Spec fields are descriptive, not executable; parameter binding untraceable |

## 2. Reusable components (keep, wrap as operators)

| Component | Module | Reuse as |
|---|---|---|
| Portfolio engine (`run_portfolio_backtest`, `BatchContext`) | `portfolio/engine.py`, `experiments/batch.py` | Backtest execution, next-open fills, costs, lots, T+1, delisting, corporate actions |
| PIT universe / eligibility | `universe/`, `experiments/low_liquidity_research.load_research_panel` | `load_market_data`, `filter_*` universe operators (panel holds daily matrices: adj_close/open, close, amount, volume, valid, tradable, ST tri-state, industry PIT, list/delist) |
| Factor registry + 39+ factors | `factors/registry.py`, `factors/base.py`, `factors/compute_engine.py` | `existing_factor` operator; factor metadata (formula, window, direction, availability) |
| Weekly factor cache (511 dates × 5,565 symbols) + risk cache PIT industry | `artifacts/research/phase3_5/` | Fast `existing_factor` reads where cache covers the factor; generic expressions compute from daily panel |
| Forward returns (execution-aware) | `experiments/low_liquidity_research.execution_aware_forward_returns` | IC / quantile / analytics evaluation-only labels |
| Research analytics | `research/ic.py`, `research/quantile.py`, `research/forward_returns.py`, `research/robustness.py`, `agent/study_common.py` | `ic`, `rank_ic`, `icir`, `hac_t`, `quantile_analysis`, `bootstrap`, `permutation_test` |
| Benchmarks & audit | `agent/benchmark.py` (`independent_theoretical_ew`, `index_benchmark`, `cash_benchmark`, `cross_validate_ew`, `audit_benchmark_series`), engine `benchmark_ew_nav` | Benchmarks + benchmark audit operators |
| Risk / attribution / optimization | `risk/{exposures,attribution,covariance,factor_risk}`, `optimization/{equal_weight,minimum_variance,risk_parity,mean_variance,turnover,cost_model}` | portfolio weighting/constraint operators (real implementations exist) |
| Alpha combination / ML | `alpha/{combination,weighting,ml,selection}` (Ridge, LightGBM, ICIR/equal weight exist in Phase 3.5 pipeline) | `ridge`, `lightgbm`, `equal_weight_factor`, `icir_weight` operators (wrapped where generic interface exists) |
| Bias audit | `validation/bias_audit.BiasAuditEngine`, `bh_fdr`, `newey_west_t` | `bias_audit`, `multiple_testing`, truncation/look-ahead test |
| Phase 4 infrastructure | `agent/{spec,store,workflow,memory,quality_gate,review,report,envelope,codefp}` | Spec registry/status, workflow checkpoints, memory, 20-check gate, review protocol, 26-section report |
| Model registry / shadow | `models/registry.py`, `experiments/phase35_shadow.py`, `agent/shadow_eval.py` | kept unchanged; true prospective count still 0 |

## 3. Duplicate / fragmented implementations

| Capability | Copies | Resolution in Phase 4.1 |
|---|---|---|
| Cross-sectional neutralisation | `agent/study_common.neutralize_matrix` (rank-OLS per date, industry one-hot); `factors/preprocessing.preprocess_panel`; `research/neutralization.py` (reports unavailable without aux) | Single `neutralize` / `residualize` / `industry_neutralize` / `market_cap_neutralize` operator over the daily panel's PIT industry + market-cap fields |
| Rank IC / ICIR / HAC | `agent/study_common.rank_ic_series`, `research/ic.py`, `alpha/evaluation.py`, `validation/bias_audit.newey_west_t`, `research/common.newey_west_tstat` | One `ic`/`rank_ic`/`icir`/`hac_t` operator family reusing the numerically identical vectorised implementation |
| Quantile analysis | `agent/study_common.quantile_analysis`, `research/quantile.py` | One `quantile_analysis` operator |
| BH-FDR | `study_001._bh_fdr`, `validation/bias_audit.bh_fdr`, `research/common.benjamini_hochberg` | `multiple_testing` operator on `bias_audit.bh_fdr` |
| Theoretical EW benchmark | `agent/benchmark.independent_theoretical_ew` vs engine `benchmark_ew_nav` | Both kept; cross-validation is an explicit operator/artifact; doc tables generated from one artifact source |
| Engine-run cache / checkpoint | `StudyEngine.run` (`study_common.py:438`), `phase32.run_full_artifact`, `BatchJobRunner`, `workflow.py` | Engine artifact cache (`lineage.py`) keyed by operator version + effective params + input artifact hashes + data version + code fingerprint; workflow keeps step checkpoints |
| Study runner & report | `study_001`/`study_002` each own report payload + report; `agent/report.py` is generic 26-section renderer | One generic `engine/report.py` payload builder from artifacts; generic `regenerate_report` |
| Parameter definitions | Phase 3.3 frozen `base_config` in YAML; `PortfolioConfig` defaults; Phase 4 V1 spec text | Spec V2 defaults expand into an explicit execution plan; every field has one consuming operator |

## 4. Configs not actually consumed

- `configs/research/001_low_amount.yaml` and `002_single_vs_multifactor.yaml`: only validated
  and stored via `agent/spec.py`; `study_001.py` / `study_002.py` never read the YAML.
- `agent/spec.py` `REQUIRED_FIELDS` accepts free-form strings/dicts (`universe`, `factor_definitions`,
  `neutralization`, `selection_rules`, …) with no semantic binding to any operator. Unknown keys are
  not rejected, so a typo silently does nothing.
- `configs/experiments/phase3_*.yaml` are consumed by their dedicated Phase 3 scripts only, not by
  the Phase 4 agent path.
- `configs/shadow/schedule.example.yaml` is an example (no scheduler installed).

## 5. Module dependencies & coupling

```
cli.py
 ├── research/*            (Phase 3 factor research; own config/engine/report)
 ├── experiments/*         (Phase 3.1–3.5 study orchestrators, frozen configs)
 ├── agent/*               (Phase 4)
 │     ├── runner.py ──(research_id dispatch)──> study_001 / study_002
 │     ├── study_common.py ──> experiments.batch / phase33 frozen config / factor cache
 │     ├── benchmark.py ──> data.portal + raw Parquet (independent EW)
 │     └── report/quality_gate/memory/review (reusable, not research-specific)
 ├── portfolio/* ──> factors/*, strategies/*, universe/*, execution/accounting
 ├── alpha/risk/optimization ──> independent libraries, lightly wired to studies
 └── validation/*          (bias audit, walk-forward, purged split)
```

Study/platform coupling: `study_common.StudyEngine` imports `experiments.phase33` to obtain the
frozen base config, so study defaults are coupled to a specific historical phase. `runner.py` is the
only dispatch point; report regeneration also branches on `research_id`.

## 6. Phase 4 issues confirmed from code

1. **P0 research_id dispatch** — `runner.py` lines above.
2. **P0 parameter binding trace** — no code maps a spec field to the consuming operator; V1 spec
   values are largely unused; `PortfolioConfig` is assembled in study code with hardcoded defaults.
3. **P1 reproduce classification** — `runner.reproduce_study` returns `identical=True` whenever
   before/after diffs are empty, including when the report/backtest artifact is missing (it
   compares `None` and treats no diff as identical). Cache-read verification, report regeneration
   and full recompute are not separated; `--force` overwrites baseline artifacts in place.
4. **P1 matched random** — engine `matched_random_pick_nearest` (`portfolio/selection.py:318`)
   adds only a `1e-9` seeded jitter, so the chosen peer is effectively deterministic and seed
   changes do not produce a new random sample; buckets method (`matched_random_pick:205`) samples
   without replacement from a bucket. Neither is a general randomized matched sampler, and match
   diagnostics (candidate pool size, effective independent draws, match error) are not reported
   uniformly. Doc/study 002 note "seed 1 equals seed 0 (deterministic nearest matching)".
5. **P1 benchmark doc inconsistency** — `docs/PHASE4_RESULTS.md` / `PHASE4_DESIGN.md` /
   `BENCHMARK_AUDIT.md` hand-maintain theoretical EW +55.85% (vol 24.64%, engine `benchmark_ew_nav`)
   and +56.93% (vol 24.47%, independent raw-Parquet implementation). Both are real but different
   implementations/conventions; the tables are hand-written and not generated from artifacts.

## 7. Backward compatibility risks

- `tests/integration/test_phase4_cli.py` asserts V1 spec validation accepts the 33-field YAML and
  `research plan --id <legacy synthetic id>` fails cleanly; V1 behavior must be preserved.
- SQLite `artifacts/research/phase4/research.sqlite` schema (`studies`, `plan_versions`, `runs`,
  `workflow_steps`, `experiment_attempts`, `reviews`, `memory_items`) and CLI `--json` envelopes
  are used by tests and existing artifacts; keep them.
- Existing artifact directories `artifacts/research/phase4/study_001_low_amount` and
  `study_002_single_vs_multifactor` and Phase 3.5 benchmark correction artifacts must not be
  overwritten. Phase 4.1 new outputs go under `artifacts/research/phase4_1/`; legacy V1 artifacts
  stay intact.
- Legacy factor research CLI (`quantlab research run --config <factor yaml>`) and Phase 3
  experiment CLIs must continue working.
- `agent/study_001.py` / `study_002.py` remain on disk as historical baseline code but are removed
  from the production dispatch path.

## 8. Logic to sink into generic operators

Universe filters (`filter_market`, `filter_st`, `filter_suspended`, `filter_listing_age`,
`filter_liquidity`, `filter_market_cap`), factor expressions (daily rolling/cross-section/AST
evaluator over `LLResearchPanel`), neutralisation, portfolio selection/weighting config mapping,
execution/cost config mapping, engine run + NAV/trades artifacts, benchmarks, matched random
(deterministic nearest vs randomized matched sampling), IC/quantile/HAC/BH-FDR, walk-forward
splits, truncation look-ahead test, bias audit, quality gate, generic report, memory write.

## 9. Migration plan

1. Add `src/quantlab/engine/` layers: `spec_v2` (strict schema/defaults), `expressions` (safe
   AST factor expressions), `operators` (unified registry with availability), `expander`
   (experiment matrix), `lineage` (artifact lineage + dependency cache), `compiler` (spec → typed
   DAG + execution plan), `executor` (plan execution), generic report/matched-random helpers.
2. CLI: add `research compile/explain`, `operator list/describe/search/examples`, `capabilities`,
   `research examples`, `artifact list/show/lineage/verify`; route V2 specs from existing
   `research validate/register/plan/run/status/reproduce/report` commands.
3. Remove `research_id` branching in `agent/runner.py`; V1 plans without a generic spec produce an
   explicit error; V2 plans execute through the compiler/executor only.
4. Fix Phase 4 P0/P1 issues (parameter binding trace, reproduce classes, matched random
   distinction, generated benchmark tables).
5. Migrate research 001/002: author V2 YAML specs reproducing core variants with the generic
   engine; compare old vs new artifacts with tolerances declared in advance; keep old artifacts.
6. Write V2 specs + run 003–006 with the generic engine (budget ≤60 backtest configs per study).
7. Freeze platform source hash; independent blind test by a separate-context reviewer using only
   YAML + CLI; verify source hash unchanged.
8. Parameter mutation tests, full tests/lint, docs, final 18-question report.
