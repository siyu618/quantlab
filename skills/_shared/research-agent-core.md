# QuantLab Research Agent — Shared Core Protocol (runtime adapter: Claude Code / Codex / Orca)

This shared protocol is used by all Phase 4 quant-research skills. Runtime adapters
only change how the agent is invoked; they never change rules or evidence standards.

## Agent vs platform boundary
- **Agent runtime** (Claude Code / Codex / Orca): natural-language understanding,
  question decomposition, hypothesis formation, duplicate-memory recall, interpretation,
  writing, and calling deterministic CLI/Python tools.
- **QuantLab deterministic layer**: data access, factors, backtests, risk, attribution,
  robustness, statistical tests, workflow DAG, quality gate, memory, report.
- **Never** let the LLM invent data, metrics, coverage, test results or review records.
  Every number in a report must trace to an artifact under `QUANTLAB_ARTIFACTS_DIR`.

## Phase 4.1 default (declarative generic engine)
New research within existing capability = Research Spec V2 YAML/JSON only (`apiVersion: quantlab/v2`,
`kind: Research`; `configs/research/v2/*.yaml`); no new Python module or per-study script; no
`research_id` dispatch. Pipeline: memory search → capabilities/operators → data coverage → Spec V2 →
validate → compile/explain/plan budget → register immutable version → execute → quality gate/acceptance →
report → independent review → memory. Commands: `quantlab capabilities`, `quantlab research
validate|compile|explain|examples|register|plan|run|status|report|reproduce`, `quantlab operator
list|describe|search|examples`, `quantlab artifact list|show|lineage|verify` (all `--json`).
Unsupported capability fails with `UNSUPPORTED_CAPABILITY`; unavailable operators are marked
`available=false` with a reason, never faked. Reproduce classes: IDENTICAL / NUMERICALLY_EQUIVALENT /
DIFFERENT / MISSING_ARTIFACT / INVALID / FAILED; modes cache_verification / report / full (isolated dir).

## Standard pipeline (legacy Phase 4 V1 workflow)
`Data Audit → Universe → Factor Analysis → Bias Audit → Portfolio Construction →
Backtest → Risk Analysis → Attribution → Robustness → Statistical Validation →
Quality Gate → Independent Review → Report → Memory`

Use the standardized CLI/workflow, not one-off scripts:
```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab tools list --json
uv run quantlab memory search --query "<question / factor>" --json
uv run quantlab research validate --config configs/research/<id>.yaml --json
uv run quantlab research register --config configs/research/<id>.yaml --json
uv run quantlab research plan --id <research_id> --json
uv run quantlab research run --study-id <research_id> --background --json
uv run quantlab research status --id <research_id> --json
uv run quantlab research report --study-id <research_id> --json
```
All agent-callable commands accept `--json` and return the envelope
`{success, status, summary, warnings, errors, metrics, artifacts, next_actions}` with
stable error codes (`E_INVALID_SPEC`, `E_SPEC_IMMUTABLE`, `E_SPEC_NOT_FOUND`,
`E_WORKFLOW_FAILED`, `E_BENCHMARK_INVALID`, ...). Prefer summaries/artifact paths over
dumping raw OHLCV into context.

## Hard rules
- Research stage: 2016–2025 (incl. 2019-07..2025-12) was already viewed in Phases 2–3.5 →
  every new study is **EXPLORATORY** unless a holdout was pre-registered. Never relabel
  viewed history as independent out-of-sample/holdout.
- No look-ahead: signals at close t use data ≤ t; execution at next open; truncation test.
- No survivorship bias: include delisted names, settle at last close; float overlay
  `rem_phase35_v1` is **estimated**, never official.
- Benchmark validity: theoretical EW (fractional, gross), tradable EW (lots/costs, may be
  cash-constrained), index price vs total return conventions must be stated; audit before
  comparing. Never use legacy A3/A4 equal_weight_all@1M as a market benchmark.
- All attempts (including failed/negative cells) are retained; no post-hoc best pick;
  no parameter tuning on evaluation returns.
- Quality gate: critical FAIL blocks formal Alpha claims; unavailable data = INCONCLUSIVE
  never PASS; WARNING allows exploratory disclosure with limitations.
- Independent review must be real (independent agent context). If unavailable leave
  `pending-review`; never fabricate review records.
- True prospective shadow records only if generated_at < target execution open 09:30 CST
  and inputs ≤ signal date. Current true prospective count = 0 as of 2026-12-28.
- No broker/live orders, no paid data, no system timers installed without owner approval.

## Output format
Final answer should summarize: research_id/version/plan_hash, data version, period,
headline metrics, quality gate status, independent review status, artifact paths, and
explicit limitations/next actions. Claude Code / Codex / Orca all consume the same JSON
envelope and artifacts; Orca workers report via their coordinator protocol.
## Phase 8.4.1 agent-native research lab (generic, preferred when no Phase-specific spec exists)
Start at `skills/quantlab/SKILL.md` + `references/{data-discovery,factor-research,backtesting,experiment-management,research-validation,research-report}.md`.
Generic commands (same JSON envelope everywhere, `--json`): `quantlab doctor`; `quantlab data catalog|describe|quality`;
`quantlab factor evaluate|neutralize|correlate` (safe expressions/PIT controls); `quantlab lab backtest run|status|results|compare`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study`; `quantlab lab report generate|inspect|export`;
`quantlab lab quality validate|audit|bias-check`; `quantlab lab workspace init|show`. Workspace isolation is
`artifacts/research/<research_id>/` and is directory isolation only (NOT an OS sandbox). Presence-only
reproduction is never PASS (genuine engine/study-linked evidence required); legacy commands
(`factor list/validate`, `data readiness/status`) keep legacy JSON shapes; read-only paths avoid
warehouse metadata writes. See `docs/AGENT_RESEARCH_GUIDE.md` and `docs/PHASE8_4_1_CORRECTIONS.md`.
