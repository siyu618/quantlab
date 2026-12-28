# Agent Tools (Phase 4)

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
