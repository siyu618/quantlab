# Phase 8.4.2 — Factor Extension Mechanism Audit (Step 0)

Audit date: 2027-01-01 (base commit `9b41591`, Phase 8.4.1 merged; implementation on
`siyu618/phase8-4-2-agent-generated-factors`). Scope: how a user or Agent could add a new
factor *before* Phase 8.4.2, grounded in the existing source (`src/quantlab/factors/`,
`engine/`, `lab/`, `phase6/`, `portfolio/`, `experiments/`, `operations/`), docs and CLI.

## The 12 audit questions

| # | Question | Answer before Phase 8.4.2 (base `9b41591`) | Evidence | Phase 8.4.2 status |
|---|---|---|---|---|
| 1 | Dynamic factor registration? | **No runtime dynamic registration of user code.** 8 legacy `FACTOR_SPECS` + 39 built-in `FactorDefinition`s are loaded at import time in `FactorRegistry` (`factors/base.py`, `factors/library/`); Phase 6 factor candidates are expression-only records in `phase6.sqlite`; Phase 5 paper methods/expressions can be evaluated but not registered as a new factor id. | `factors/base.py` (`get_default_registry`, YAML loading), `factors/library/__init__.py`, `phase6/factor_factory.py` | **Added**: versioned custom factor asset store under `artifacts/research/<research_id>/factors/<factor_id>/versions/<version>/` (`lab/custom_factor.py`) with immutable content/code hashes. Deliberately **not** merged into the built-in `FactorRegistry`; never auto-enters paper trading. |
| 2 | User custom Python? | **No.** Custom factor evaluation required a safe expression (`engine.expressions`) or Spec V2 YAML features; arbitrary Python had no SDK/execution path into factor evaluation. Phase 8.4.1 explicitly documented "directory isolation is not an OS sandbox; no arbitrary Python factor support". | `docs/FACTOR_EXPRESSION.md`, `docs/PHASE8_4_1_CAPABILITY_AUDIT.md` | **Added**: `CustomFactor` SDK + restricted runner (`lab/custom_factor.py`, `custom_factor_runner.py`), executed only through a replaceable execution backend with explicit approval when no container runtime exists. |
| 3 | Need platform source edits? | **Yes.** Adding a factor meant editing `src/quantlab/factors/...` / registry and caches (core source changes), or staying within the safe expression grammar. | `factors/base.py`, `factors/compute_engine.py` | **No** for research custom factors: declarative expression or workspace Python class via CLI/SDK; no `src/` edits, no `research_id` dispatch. |
| 4 | Different data frequencies? | **Daily only.** `FactorDefinition.__post_init__` raises `FactorError("only daily frequency is supported")`; forward returns/IC/quantiles are trading-day based; some reports use weekly/monthly *signal sampling* (not a different data frequency). | `factors/base.py:150`, `engine/analytics.py` | Daily supported; other frequencies explicitly **UNAVAILABLE** in metadata validation and docs (never faked). |
| 5 | Cross-sectional / time-series / multi-input? | **Time-series**: `lag`, `delta`, `rolling_*`, `exponential_mean`, trailing-only. **Cross-sectional**: `rank`, `zscore`, `winsorize`, `quantile_group`, `neutralize`. **Multi-input**: expressions take multiple fields/factors (`rolling_corr`, `rolling_beta`, `rolling_residual_std`, `conditional`, arithmetic). Window modes `valid_observations` vs `trading_days` in `FactorWindowConfig`. | `engine/expressions.py` (`FIELDS`, `FUNCTIONS`), `factors/base.py` | Reused unchanged for expression path. Python path receives dense `[n_days, n_syms]` arrays for any subset of declared PIT fields → supports arbitrary time-series, cross-sectional, multi-input, rolling, conditional, multi-parameter, custom statistics. |
| 6 | Industry / size neutralization? | Safe expression `neutralize(...)` / `neutralize_arrays` with PIT controls (`log_market_cap`, `log_float_market_cap`, `industry`, registered factor controls); `factor neutralize` CLI. Market-cap/industry exposures remain partially unavailable (delisted float overlay estimated; PIT CSRC from 2015-01-30; no historical risk-model exposures). | `engine/expressions.py` (`neutralize_arrays`), `lab/factor_tools.py` (`build_expression`, `neutralize_factor`) | Expression path reuses `factor neutralize` unchanged. Python factors can standardize/neutralize cross-sectionally inside `compute` using `data.eligible` and declared fields (e.g. market cap fields) or wrap results in an expression path; the platform does not silently apply neutralization to Python factor arrays (disclosed in docs). |
| 7 | PIT constraints? | Shared `load_research_panel` (DataPortal: bars, adj factors, dividends, PIT share capital/float shares + overlay, PIT ST/tradable, PIT industry); `eligible_mask` (min listing days, ST, suspension); expression engine trailing invariants; `_truncate_panel` look-ahead test; forward returns are evaluation-only. Data gaps (ST SH/BJ unknown, suspension/limit history, delisted float estimated, no calibrated impact) recorded and surfaced by `lab/catalog.py`. | `experiments/low_liquidity_research.py`, `engine/expressions.py`, `engine/analytics.py` | Python factor computation receives only a bounded PIT slice: declared fields, calendar ending at the requested `end` date (no label buffer, no forward returns, `labels_included=false`); PIT eligibility mask; `as_of`; `data_version`. Platform evaluation runs separately with `evaluate_dense_on_panel` (labels never enter factor code). |
| 8 | Validation of external factors? | **No generic validation.** Expression parse/look-ahead truncation check existed (`factor evaluate --check-lookahead`, Spec V2 quality gates); no schema/NaN/determinism/permutation/reference/duplicate/resource validation for user factors. | `lab/factor_tools.py:_lookahead_check`, `engine/executor.py` | **Added**: unified validation (`lab/factor_validation.py`) with 18 structured checks (incl. 3-way truncation + future perturbation, symbol permutation, determinism, NaN injection, short history, duplicate vs built-ins, independent reference, resource limits, advisory static scan). |
| 9 | Cache / version pollution avoidance? | `FactorDefinition.implementation_hash` (16-hex) + `factor_version_id` (data version, input hash, window) key `artifacts/factors/cache/`; V2 study/spec hashes + artifact lineage; lab experiment records immutable with fingerprint check. | `factors/base.py`, `factors/compute.py`, `engine/registry.py`, `lab/workspace.py` | Custom factor assets use full sha256 `code_hash` + `metadata_hash` + `content_hash`; `factor_id@version` immutable (conflict → `E_FACTOR_VERSION_CONFLICT`); runs/experiments/values stored under the version/workspace; built-in factor cache is not touched by custom runs (tested); completed experiment records cannot be overwritten (tested). |
| 10 | Reusable modules? | `engine.expressions` (safe parser/evaluator, fields), `engine.analytics` (Rank IC/HAC/quantiles), `lab.factor_tools` (panel load, `evaluate_factor`), `lab.experiment_tools` (immutable experiment + run manifest mirror), `lab.workspace` (path guards), `lab.reproduction_tools`, `engine.registry` (reproduce), `operations.run_manifest`. | module inventory | Refactored `factor_tools.evaluate_factor` into shared `evaluate_dense_on_panel` (used by expression + Python custom factors); reused panel loader, experiment records, run manifest, workspace guards, reproduction record structure; **no duplicate factor registry / experiment registry / backtest engine**. |
| 11 | Controlled execution / isolation? | None in factor workflow; Phase 7/8.3 job execution ran platform code; Phase 8.4.1 documented directory-only isolation, no OS sandbox. | `docs/PHASE8_4_1_CAPABILITY_AUDIT.md`, `lab/workspace.py` | **Added**: `TrustedSubprocessBackend` (reviewed approved code only, NOT OS sandbox) + `IsolatedContainerBackend` interface with live Docker/Podman probe, honest `UNAVAILABLE` on this host, hardened command builder; approvals bound to exact content hashes; limits/timeout/RSS poll/cancel/cleanup. |
| 12 | Backtest / paper trading integration? | Portfolio/backtest engine consumes Spec V2 YAML features (expressions/registered factors); paper trading uses frozen strategies only; no custom user factor auto-promotion. | `engine/compiler.py`, `portfolio/`, `forward/`, `paper/` | **Unchanged**: custom factor runs produce factor-evaluation metrics + experiment records only; custom factors never enter paper trading/formal strategy library (promotion intentionally not implemented). Declarative expressions remain usable with `lab backtest run --expression ...`. |

## Current extensibility capability matrix (after Phase 8.4.2)

| Capability | Built-in registry | Declarative expression | Python CustomFactor SDK |
|---|---|---|---|
| Add factor without editing core source | No (platform maintainers) | Yes | Yes |
| Versioned immutable definition | implementation hash | expression hash + metadata hash | sha256 code + metadata + content hash |
| Arbitrary statistics/loops/conditionals | No (fixed code) | No (fixed operator grammar) | Yes |
| Multi-field / rolling / cross-sectional | Yes (fixed 64) | Yes (operators) | Yes (numpy/polars on dense PIT arrays) |
| PIT slice isolation / no labels | platform code | platform code | bounded PIT slice, no labels |
| 3-way truncation / future perturbation validation | n/a (platform tested) | Yes (in-process) | Yes (via execution backend) |
| Determinism / permutation / NaN / short-history checks | n/a | Yes | Yes |
| Independent reference comparison | n/a | Optional (requires approval for reference code) | Yes (workspace `tests/reference.py`) |
| Duplicate vs built-in check | n/a | Yes (small-sample rank correlation) | Yes |
| Execution approval | n/a | Not required (safe engine) | Explicit content-hash approval (no bypass) |
| OS-level isolation for untrusted code | n/a | n/a (no Python) | Interface implemented → **UNAVAILABLE on this host** (Docker/Podman not running); reviewed trusted subprocess only |
| Factor IC/RankIC/decay/quantile/turnover evaluation | Yes | Yes | Yes (shared analytics) |
| Portfolio backtest / paper trading | Yes | Yes (`lab backtest run --expression`) | **No** (factor-evaluation asset only; documented) |
| Asset queries (versions/diff/restore/experiments/reproduce) | partial | versions via expression workspace | Yes (`factor inspect/versions/diff/restore/reproduce`) |

## Reuse map (no duplicated engines)

| New module | Reuses |
|---|---|
| `lab/custom_factor.py` | `engine.expressions` fields/parser/hash, `factors.base`/`registry` id collision checks, `lab.workspace` path guards, `timeutil.now_iso` |
| `lab/research_data.py` | `engine.expressions.EvalContext` field semantics, `experiments.low_liquidity_research.load_research_panel` + overlay, `engine.analytics.eligible_mask`, `factors.compute.compute_factor_panel` |
| `lab/factor_validation.py` | `engine.expressions.evaluate_dense`, `factor_tools.evaluate_dense_on_panel` (analytics), `lab.research_data` slices, `lab.research_execution` |
| `lab/custom_factor_tools.py` | `factor_tools.evaluate_factor/evaluate_dense_on_panel`, `lab.experiment_tools.create_experiment`, `lab.workspace`, `lab.custom_factor` store, `lab.research_execution` |
| `lab/research_execution.py` | `lab.custom_factor` hashes/versions, `lab.research_data.write_input_slice`, `operations` artifact layout conventions |
| `lab/custom_factor_runner.py` | `lab.custom_factor` SDK types only (no warehouse/labels access) |

## Existing behavior preserved

- All Phase 1–8.4.1 tests unchanged; legacy `factor validate --expression ... --max-depth ...`
  behavior kept (unified validation only when `--unified`/`--research-id`/`--factor-id` is used).
- No changes to `FactorRegistry` built-ins, `artifact` caches, paper/forward DBs, scheduler,
  production artifacts.
