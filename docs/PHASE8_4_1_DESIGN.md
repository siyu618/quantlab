# Phase 8.4.1 — Agent-Native Quant Research: Design

## Goal

Make a fresh Agent (Claude Code / Codex CLI / human) able to discover and complete
real quantitative research through **CLI + Skills only**, without reading QuantLab
source, while reusing the existing deterministic engines and preserving full
reproducibility and data-honesty guarantees.

Development method (strict): Stage 1 real baseline study on base `376949b`
committed first (`c7fe52a` protocol, `16ce59e` evidence) → Stage 2 capability audit →
Stage 3 generic capabilities → Stage 4 composable Skills → Stage 5 tests/docs.
No platform code or Skill was changed before the baseline was committed.

## Non-goals / prohibitions honoured

- No new AI researcher business system, no multi-agent orchestration framework, no
  new agent framework, no MCP server (CLI + Skills proved sufficient), no large Web
  features, no new task-specific Python modules or `research_id` dispatch.
- No low-volatility/reversal/factor-specific branches: all research flows use generic
  safe expressions, Spec V2 compiler/executor, and existing registries.
- No production data/DB changes, no paper/forward writes, no broker, no timers.
- Existing Phase 1–8.3.2 commands/artifacts/tests/backups remain backward compatible; nine pre-existing source files were modified additively (see `docs/PHASE8_4_1_CORRECTIONS.md`) with intentional stricter duplicate-benchmark rejection, report cost components, reproduction evidence records and read-only store access; no existing test file modified/deleted.

## Architecture (thin wrappers over existing engines)

New package `src/quantlab/lab/` (~1,700 lines total including CLI), no new registry:

| Module | Responsibility | Reuses |
|---|---|---|
| `lab/catalog.py` | compact data catalog/describe/quality | `data/status.py`, `data/audit.py`, `schemas.py` |
| `lab/factor_tools.py` | arbitrary safe expression evaluate / neutralize / correlate | `engine/expressions.py`, `experiments/low_liquidity_research.load_research_panel` + `execution_aware_forward_returns`, `engine/analytics.py`, `engine/executor._truncate_panel` |
| `lab/backtest_tools.py` | generic V2 backtest run/status/results/compare; expression→Spec V2 defaults | `engine/spec_v2.py`, `engine/registry.py`, `engine/compiler.py`, `engine/executor.py`, `engine/report.py` |
| `lab/workspace.py` | `artifacts/research/<research_id>/` scaffold, path guards, immutable experiment files | `operations/run_manifest.py` via `lab/experiment_tools.py` |
| `lab/experiment_tools.py` | experiment create/fail/list/show/compare/reproduce/import-study | existing Run Manifest (`record_run_manifest`) + engine registry (`reproduce_research`) |
| `lab/report_tools.py` | report generate/inspect/export (compact, avoids multi-MB dump) | `engine/registry.regenerate_report`, report artifacts |
| `lab/quality_tools.py` | structural validate + evidence-based audit/bias-check findings | existing V2 quality gate/report JSON, workspace records, data version |
| `lab/doctor.py` | top-level read-only preflight | warehouse status, operator/factor/tool registries |
| `lab/cli.py` | Typer commands attached to existing CLI (`doctor`, `data catalog/describe/quality`, `factor evaluate/neutralize/correlate`, `lab ...`) | `agent/envelope.py` (uniform JSON envelope) |

Existing files touched: `src/quantlab/cli.py` (one attach call + `capabilities`
extra field), `src/quantlab/agent/tools.py` (23 tool descriptors appended),
`skills/*` (new router/references + pointers in existing skills), docs, tests.

## CLI surface

- `quantlab doctor [--json] [--require-real]`
- `quantlab data catalog|describe --dataset NAME|quality [--json]`
- `quantlab factor evaluate [--expression ...|--factor ...] [--neutralize ...]
  [--check-lookahead] [--decay-horizons ...] [--frequency ...] [--json]`
- `quantlab factor neutralize --expression ... --controls cap,industry,liquidity [--json]`
- `quantlab factor correlate --expressions 'a;b' [--factors f1,f2] [--json]`
- `quantlab lab workspace init|show`
- `quantlab lab backtest run|status|results|compare`
- `quantlab lab experiment create|fail|list|show|compare|reproduce|import-study`
- `quantlab lab report generate|inspect|export`
- `quantlab lab quality validate|audit|bias-check`

Discovery: top-level `--help`, `doctor --json`, `capabilities --json`,
`tools list|describe --json`, per-command `--help`; Skills router
`skills/quantlab/SKILL.md` + `references/*.md`.

## JSON envelope & errors

Every new command emits the existing Phase 4 envelope plus `run_id` and
`data_version` at top level:
`{success, status, run_id, data_version, summary, metrics, warnings, errors, artifacts, next_actions, ...command detail}`.
Errors return non-zero exit code with stable code: `E_INVALID_INPUT`,
`E_INVALID_SPEC`, `UNSUPPORTED_CAPABILITY`, `E_DATA_VERSION_MISMATCH`,
`E_ARTIFACT_MISSING`, `E_SPEC_NOT_FOUND`, `E_WORKFLOW_FAILED`,
`E_LOOKAHEAD_FAILED`, `E_DOCTOR_FAILED`, `E_INVALID_RESEARCH`,
`E_QUALITY_GATE_FAILED`. Large data is never dumped: catalog/describe/quality return
aggregates, factor evaluation returns summary metrics, report inspect is compact,
report export defaults to a summary JSON (`--full` explicit), data samples require
`data query --limit`.

## Generic factor semantics

- Any safe expression from `docs/FACTOR_EXPRESSION.md` (`rolling_*`, cross-section,
  `neutralize(...)`, `existing_factor(factor="...")`) is evaluated on the shared PIT
  research panel (raw bars for execution/valuation, total-return adjusted closes for
  signals, PIT industry/float-cap overlay, no backfill).
- `--neutralize cap,float_cap,industry,liquidity` maps to
  `log_market_cap`, `log_float_market_cap`, PIT CSRC `industry`, registered
  `amount_mean_20`; residual expression hash is recorded. Missing PIT controls drop
  that stock-date and emit a zero-coverage warning if nothing remains.
- Forward labels are execution-aware next-open entry (evaluation only, never signals).
- Truncation check recomputes the expression on a midpoint-truncated panel and compares
  all prior rows (tolerance 1e-5); failure returns `E_LOOKAHEAD_FAILED`.

## Generic backtest semantics

`lab backtest run --expression ...` constructs a valid Research Spec V2 from generic
parameters (period, warmup, direction, TopN/rebalance/max weight/cash buffer,
neutralization, costs, benchmarks, seed, listing age, ST mode, walk-forward flag,
attribution flag), validates it strictly, writes the exact YAML under the workspace
`configs/spec_v2.yaml`, registers it immutably in the existing V2 registry, executes via
the generic compiler/executor (next-open, lots/T+1, historical fees/stamp/transfer,
slippage, delisting settlement, benchmarks, capacity/multiple-testing diagnostics,
truncation test, quality gate), then ingests every expanded experiment as an immutable
lab experiment record. Failure during registration/execution records a `FAILED`
experiment and returns the error.

## Experiment records

Fields (all always present; `fields_missing` lists every required field whose value is null/empty except `warnings`, since an empty warnings list is valid; warnings also record unspecified fields):
`research_id, experiment_id, parent_experiment_id, question, hypothesis,
factor_definition, dataset_version, universe_definition, code_version,
strategy_parameters, transaction_cost_model, benchmark, random_seed, train_period,
validation_period, test_period, execution_time_seconds, status, metrics, warnings,
artifacts, conclusion, error, config_hash, study_id, research_stage`.
Stored at `artifacts/research/<id>/experiments/<experiment_id>.json`; mirrored into the
existing `artifacts/run_manifests/<id>.json` via `record_run_manifest` (no new
registry). Identical re-creation is idempotent (fingerprint ignoring timestamps);
different content under an existing id is rejected.

## Workspace isolation (explicit boundary)

`artifacts/research/<research_id>/` layout: `manifest.json`, `hypothesis.md`, `code/`,
`configs/`, `runs/`, `metrics/`, `reports/`, `logs/`, `experiments/`. Guards reject path
traversal/reserved ids and artifacts_dir == data_dir. Engine-generated study artifacts
stay in existing `artifacts/research/phase4_1/<id>/`.

**This is directory isolation by code convention, NOT an OS-level security sandbox.**
Research scripts can still access the filesystem/network if run directly; only run
reviewed research code and controlled operators. Formal market data is read-only in all
new commands; paper/forward DBs, frozen signals and completed experiments are never
written by lab commands. Resource budgets (`max_experiments`, `max_total_backtests`)
are enforced by the existing compiler; `timeout_seconds`/`memory_budget_mb` remain
recorded but not hard-enforced (known gap).

## Compatibility

- Outputs append-only; no existing command/schema changed semantically.
- Backend tests appended; frontend untouched (no Web changes).
- Skills are plain Markdown + `uv run quantlab` commands; no Orca-specific APIs.

## Post-acceptance generic fixes (design notes)

Acceptance sessions A/B/C on `c93f117` surfaced defects that were fixed generically:

- **Reproduction evidence** (`lab/reproduction_tools.py`): `reproduce_research` writes
  append-only `artifacts/research/phase4_1/reproductions/<id>/reproduce_<mode>_<stamp>.json`
  (schema `quantlab.reproduction_record.v1`, provenance `engine_registry`); lab study-linked
  reproduce also writes `artifacts/research/<id>/metrics/reproduce_<mode>_<stamp>.json`.
  `lab quality validate|audit|bias-check` discover evidence from canonical, workspace,
  shallow legacy artifact JSON and optional `--reproduce-evidence` paths and validate
  provenance structurally (engine/study-linked output with genuine mode; presence-only
  or unproven files are rejected as UNVERIFIED and never yield PASS). Provenance is
  self-asserted JSON metadata, not cryptographic signing: trust boundary is the local
  artifacts directory/filesystem ownership; use only trusted research workspaces and
  treat hand-editable evidence files as untrusted claims pending recomputation. The latest genuine record
  (explicit `recorded_at`, else file mtime; ties prefer full>cache>report) decides PASS/
  FAIL; older failures remain in `history_failures`. Non-study-linked
  `lab experiment reproduce` returns `PRESENCE_ONLY` (recomputation_performed=false) and
  is not persisted as evidence. No genuine evidence -> INCONCLUSIVE/UNVERIFIED.
- **Matched-random uniqueness**: `engine/report.py` disambiguates duplicate
  `matched_random` report keys deterministically (match_variables/top_n/target_feature
  suffix, then numeric suffix), records collisions in
  `benchmark_validity.matched_random_key_collisions`; exact duplicate benchmark
  definitions in `spec_v2._norm_benchmarks` raise `E_INVALID_SPEC` with a repair hint.
- **Sub-period benchmark results**: `lab/backtest_tools.py` reads
  `benchmark_validity.all_benchmark_metrics` per period and `indices[<name>][<period>]`,
  returns primary-period flat metrics plus `by_period`, and explicit
  `available=false`+`reason`+`next_actions` when an index period has no metrics.
- **Cost components**: `agent/study_common.summarize_result` retains cost component
  and order-count fields; `engine/report.py` `trading_cost` contains canonical totals
  (`total_costs`, `total_fees`, `total_commission`, `total_stamp_duty`,
  `total_transfer_fee`, `total_slippage_cost`, ratios) and legacy aliases
  (`commission`, `stamp_duty`, `transfer_fee`, `slippage_cost`), plus
  `components_available`, `components_note`, and top-level `trading_cost_policy`.
  Missing components are null with a reason, never zero-filled.
- **Spec V2 usability**: `REBALANCE_FREQUENCIES` includes `every_n` (engine already
  supported it); `_normalize_control_token` accepts `existing_factor(factor="...")` in
  transformation/attribution controls; unknown control errors list allowed forms;
  `capabilities` exposes operator/field/benchmark/control/rebalance names.
- **CLI**: `--output` added to factor correlate/neutralize and lab status/results/
  experiment list/show/report inspect/quality validate/audit/bias-check; `report generate
  --output` writes the requested format by extension (.html/.md/.json) and never
  overwrites it with the JSON envelope; `lab backtest run --dry-run` compiles in memory
  only (no workspace/config/registry side effects); errors preserve stable codes
  (`E_SPEC_IMMUTABLE`, `E_DATA_VERSION_MISMATCH`, ...); `--benchmarks` parses JSON
  objects/arrays with commas; `operator describe/examples/search` resolve benchmark names
  with hints; `_emit_error` maps stable error codes to recovery actions.
- **Read-only access & data quality**: `AppState.read_store()` avoids `DataStore.init()`
  (no gap upsert / DuckDB refresh) for documented read-only discovery/research paths:
  data status/coverage/readiness/audit/versions/inspect/query/catalog/describe/quality,
  universe list/show/stats/audit, research validate/reproduce/list/show/status/compare/
  review/compile/explain, artifact list/show/lineage/verify, factor evaluate/neutralize/
  correlate/describe/compare/correlation/decay/quantile/extreme, memory search/show/list/
  duplicates, benchmark audit, audit universe/factor/strategy/all and read-only lab
  commands. Warehouse-writing commands (data sync/validate/restore, backtest/portfolio/
  research runs, paper/forward write commands) still initialize metadata as needed and
  are not claimed read-only. `data quality` defaults to compact (~19 KB real) with
  `--full` for detail; `factor evaluate` passes the eligibility mask to expression
  neutralization, emits overlap-aware HAC lags (`max(4, ceil(horizon/spacing))`) and
  monotonicity fields, and `factor correlate` uses average-tie ranks.
