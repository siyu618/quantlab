# Agent Tools — Phase 8.3 Web Agent Tool Registry

Code: `src/quantlab/assistant/tools.py` (`ToolRegistry`, `ToolSpec`). Discovery:
`GET /api/v1/assistant/tools` (47 tools), `POST /api/v1/assistant/tools/<name>` is not exposed
(execution happens inside audited agent turns or service tests). Every tool returns structured
JSON + concise `summary` + `citations` + `data_mode`/`data_version`/`as_of`.

## Contract

* `tool_name`, `description`, `input_schema` (strict JSON schema, additionalProperties=false),
  `output_schema`, `permission_level`, `timeout_s`, `estimated_cost`, `side_effect`,
  `required_context`, `audit_policy` are exposed for every tool.
* Permission levels: `READ`, `ANALYZE`, `RESEARCH_WRITE`, `SYSTEM_ADMIN` (not exposed to Web
  Agent), `FORBIDDEN` (never registered — no shell/SQL/filesystem/Python tool exists).
* Argument validation rejects unknown arguments, wrong types and missing required args;
  wrappers like `{"arguments": {...}}` and `query→q` aliases are tolerated for model quirks.
* Every invocation writes `tool_invocations` (arguments sanitized/bounded, result JSON bounded,
  summary, permission, status, error_code, started/completed timestamps, duration_ms, trace_id)
  and an `audit_log` row. Secrets/absolute paths are scrubbed before storage.
* No stub/empty tools: all 47 handlers read real local read-only sources (or create/inspect
  job state). Numbers are never fabricated.

## Tools (47)

| Group | Tools (permission) |
|---|---|
| Account (9) | `get_account_summary` (READ), `get_account_positions` (READ), `get_account_performance` (ANALYZE), `get_account_daily_pnl` (ANALYZE), `get_account_attribution` (ANALYZE; supports `account_id=ALL`), `get_account_risk` (READ), `get_order_details` (READ; includes deterministic execution audit), `get_rejected_orders` (READ), `compare_accounts` (ANALYZE) |
| Forward (5) | `get_forward_summary` (READ), `get_forward_observations` (READ), `get_forward_evaluations` (READ), `get_prediction_lineage` (READ), `get_forward_quality` (ANALYZE) |
| Factor (7) | `list_factors` (READ), `describe_factor` (READ), `get_factor_metrics` (ANALYZE), `compare_factors` (ANALYZE), `get_factor_correlation` (ANALYZE), `get_factor_lineage` (READ), `get_factor_research` (ANALYZE) |
| Research (8) | `search_research` (READ; also returns matching experiment run ids), `get_research_details` (READ), `search_memory` (READ), `find_related_research` (ANALYZE), `list_hypotheses` (READ), `get_research_gaps` (READ), `get_experiment_details` (READ), `compare_experiments` (ANALYZE) |
| Papers (5) | `search_papers` (READ), `get_paper_summary` (READ), `get_paper_equations` (READ), `get_replication_status` (READ), `check_replication_feasibility` (ANALYZE) |
| Data/Ops (7) | `get_data_coverage` (READ), `get_data_quality` (ANALYZE; includes latest pipeline step anomalies), `get_pipeline_status` (READ), `get_job_status` (READ), `get_system_health` (READ), `get_backup_status` (READ), `get_execution_parity` (READ) |
| Controlled research (6) | `validate_research_spec` (ANALYZE), `compile_research_spec` (ANALYZE), `estimate_research_cost` (ANALYZE), `submit_research_job` (RESEARCH_WRITE; plan-only, requires user approval), `submit_backtest_job` (RESEARCH_WRITE; plan-only), `cancel_research_job` (RESEARCH_WRITE) |

## Research write behaviour and budget

* `submit_*_job` creates a deterministic Research Plan (spec generator → `validate_spec_v2`
  → `compile_spec_v2` → `estimate_cost`) and stops the turn in `WAITING_FOR_USER`. No job is
  created until the user clicks Execute (`POST /assistant/research/plans/{id}/approve`);
  the approve endpoint atomically claims the plan, re-validates the frozen spec and
  enforces hard/soft budget rules. Direct `POST /jobs` cannot execute a plan_id and
  validates every direct `spec_yaml` through the same server-side validators/caps.
* Default budget: **max 30 backtest configs / run, max 60 min runtime, heavy concurrency 1,
  max memory 20 GB**. Hard caps (always rejected): ≤30 planned/declared configs, memory
  ≤20480 MB, `max_runtime_s` ≤3600 s. Soft over-budget (heuristic >60 min / >20 GB) requires
  recorded explicit `budget_acknowledged=true` on the approve endpoint or direct API
  (HTTP 409 `budget_ack_required` otherwise). The job stores the server-side estimate and
  acknowledgement in `params_json`/`plan_json`. Estimates are deterministic heuristics,
  not measured promises.
* Research jobs run in isolated subprocesses with isolated output dirs and isolated lineage;
  the memory-write node is removed so production research memory is never modified. Paper
  accounts, frozen predictions and production reports are never touched.

## Example outputs

`get_account_summary` returns per-account PnL/NAV/cash, fee aggregates (commission, transfer
fee, stamp duty, slippage, total), execution audit (order status counts, lot/fee checks,
fill-vs-day-high/low counts, theoretical-open caveats), index `market_reference`
(CSI500/CSI300/CSI2000 open→close & prev-close→close from `index_bars`), and exact
accounts-vs-nav_history reconciliation. `get_order_details` includes the same deterministic
execution audit. `get_data_quality` includes latest `run_steps` anomalies/corporate-action
application counts (read-only).

---

# Agent Tools — Phase 4 Interface (preserved)

Stable Python API + CLI for an agent runtime (Claude Code / Codex / Orca). Discovery
without reading source: `uv run quantlab tools list --json`,
`uv run quantlab tools describe <name> --json`.

## Response contract
Every Phase 4 agent-callable command supports `--json` and returns:
`{success, status, summary, warnings, errors:[{code,message,detail}], metrics, artifacts,
next_actions, ...command-specific}`. Stable error codes live in
`src/quantlab/agent/envelope.py` (`E_INVALID_SPEC`, `E_SPEC_IMMUTABLE`,
`E_SPEC_VERSION_CONFLICT`, `E_SPEC_NOT_FOUND`, `E_DATA_UNAVAILABLE`, `E_BENCHMARK_INVALID`,
`E_WORKFLOW_FAILED`, `E_WORKFLOW_BUDGET_EXCEEDED`, `E_MEMORY_NOT_FOUND`,
`E_QUALITY_GATE_FAILED`, `E_REVIEW_PENDING`, `E_INTERNAL`). Non-zero exit on
`success=false`. Tools return summaries/statistics/artifact refs, never raw OHLCV dumps.

## Command map

| Area | Commands | Wrapper / notes |
|---|---|---|
| Research | `research init/validate/register/plan/run/status/resume/review/reproduce` (+ `list --scope study`, `show`, `compare`, `report --study-id`) | `agent/spec.py`, `agent/runner.py`, `agent/workflow.py` |
| Factor research (legacy) | `research list/show/compare/replay/report/overview/export/search --id <factor_research_id>` | unchanged |
| Data | `data inspect`, `data coverage --report`, `data audit`, `data status` | `data inspect` summary only (rows/symbols/date range/datasets/gaps) |
| Factor | `factor list`, `factor describe --factor X`, `factor analyze`, `factor compare` | `factor describe` = metadata + formula + implementation + cached coverage + limitations |
| Benchmark | `benchmark audit [--run-id X] [--scope phase35]` | `agent/benchmark.py`, `agent/phase35_corrections.py` |
| Memory | `memory search/show/list/import/duplicates/relate` | `agent/memory.py` |
| Tools | `tools list/describe` | `agent/tools.py` |
| Shadow | `shadow init/generate/validate/evaluate/status/compare/report` | `shadow evaluate` = Phase 4 classification/evaluation (`agent/shadow_eval.py`) |
| Legacy | `backtest`, `portfolio`, `phase32/33/35`, `audit`, `alpha`, `risk`, `model`, `walkforward`, `shadow`, `experiment`, reports | preserved |

## Typical agent loops
- Understand → `memory search`/`memory duplicates` → `research validate` → `research register`
  → `research plan` → `research run --background` → `research status` → read artifacts ->
  `research review` (independent context) → `research report` → `memory search` verify.
- Numeric fields come from artifacts (`metrics`, `strength`, `quality_gate`); never invent.
- For long jobs use detached background (`--background`) with checkpoints under
  `artifacts/research/phase4/checkpoints/<study>/v<version>/` and status in
  `artifacts/research/phase4/research.sqlite`.

## Optional MCP adapter
Not a core dependency; an MCP server can wrap the same CLI/Python functions and emit the
same JSON envelope. No external LLM API, vector DB or web service is required.
