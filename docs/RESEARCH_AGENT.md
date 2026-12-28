# Research Agent Guide (Phase 4)

QuantLab is a personal AI-native quant research platform: natural-language question →
memory recall → falsifiable hypothesis → registered plan → deterministic workflow (data QC,
factor, strategy, backtest, risk, attribution, robustness, statistics, quality gate,
independent review, report, memory) → next directions. The AI runtime (Claude Code / Codex
/ Orca) does understanding/hypotheses/interpretation; QuantLab supplies deterministic
tools, workflow, memory, gates, reports. No custom agent framework, K8s/Ray/microservices,
web admin, vector DB, mandatory external LLM API, or live trading.

## New in Phase 4
- `src/quantlab/agent/` — `envelope.py`, `tools.py`, `spec.py`, `store.py`, `workflow.py`,
  `memory.py`, `benchmark.py`, `phase35_corrections.py`, `quality_gate.py`, `review.py`,
  `report.py`, `shadow_eval.py`, `study_common.py`, `study_001.py`, `study_002.py`,
  `runner.py`.
- CLI: research init/validate/register/plan/status/resume/review/reproduce (+ `run
  --study-id`, `list --scope study`, `show/compare/report` study auto-detect); `data
  inspect`; `factor describe`; `benchmark audit`; `memory ...`; `tools ...`; `shadow
  evaluate`.
- Skills: `quant-research` unified entry, `quant-data-audit`, `quant-factor-analysis`,
  `quant-backtest`, `quant-risk-analysis`, `quant-research-review`,
  `quant-research-memory`, `quant-research-report`; shared core
  `skills/_shared/research-agent-core.md`.
- Studies: 001 low-amount independent Alpha, 002 single vs multi-factor/ML aligned.
- Docs: `PHASE4_DESIGN.md`, `PHASE4_PROGRESS.md`, `PHASE4_RESULTS.md`, `PHASE4_REVIEW.md`,
  `RESEARCH_SPEC.md`, `RESEARCH_WORKFLOW.md`, `RESEARCH_MEMORY.md`,
  `RESEARCH_QUALITY_GATE.md`, `AGENT_TOOLS.md`, `BENCHMARK_AUDIT.md`,
  `PHASE35_CORRECTIONS.md`, `research/001_low_amount.md`,
  `research/002_single_vs_multifactor.md`.

## Core rules
- 2016–2025 history already viewed → all studies EXPLORATORY; never relabel as holdout.
- No look-ahead, no survivorship bias, delisting settlement, raw execution prices,
  adjusted signals only, historical costs/lots/T+1, cash ≥ 0, no leverage.
- Benchmark system classes (theoretical EW, tradable EW, indices, random, style-matched,
  cash) strictly separated and audited; legacy A3/A4 equal_weight_all@1M is NOT market EW.
- Independent review real; pending if unavailable. True prospective shadow count = 0.
- All attempts retained; no fabrication; no paid data; no broker/live orders; timers only
  with explicit owner approval (`configs/shadow/schedule.example.yaml` is example only).
