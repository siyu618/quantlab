# Phase 4 Design — AI Quant Research Agent

**Branch**: `phase4-ai-research-agent` (base `main` @ `b7e93e8`)
**Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data`, never modified)
**Artifacts**: `/Users/zhiyutian/quantlab/artifacts`
**Research stage**: all 2016–2025 results are **EXPLORATORY** (already viewed in Phases 2–3.5); true prospective shadow count = 0 unless a post-cutoff record is generated before its target open. Nothing here is investment advice.

## 1. Positioning

QuantLab stays a **personal, single-machine, AI-native quant research platform**:
the human/AI agent (Claude Code / Codex / Orca) does natural-language understanding,
hypothesis formation, interpretation and writing; QuantLab supplies deterministic
tools, workflows, experiment registry, memory, quality gates and reports.
No custom agent framework, no K8s/Ray/microservices/web admin, no vector DB or
embeddings, no mandatory external LLM API, no broker/live trading.
New Phase 4 code is a thin deterministic layer in `src/quantlab/` reusing the
existing Phase 2–3.5 engine, data portal, factor library, alpha/risk/optimization,
bias audit, shadow ledger, model registry and report tooling.

## 2. Architecture overview

```
Natural-language question (agent runtime)
        │  research memory recall + duplicate check
        ▼
ResearchSpec YAML (strict schema) ── validate/register (immutable versions)
        │
        ▼
ResearchWorkflow (lightweight DAG, checkpoints, resume/retry/cache)
  Data Audit → Universe → Factor Analysis → Bias Audit → Portfolio Construction
  → Backtest → Risk → Attribution → Robustness → Statistical Validation
  → Independent Review → Report → Memory
        │
        ├── deterministic tools (JSON envelope, discovery via `quantlab tools`)
        ├── benchmark system + benchmark audit (P0 correction)
        ├── research quality gate (20 checks)
        └── artifacts: JSON/Markdown/HTML/parquet + SQLite research memory
```

### New modules (`src/quantlab/agent/`)

| Module | Role |
|---|---|
| `envelope.py` | Machine-readable JSON contract: success/status/summary/warnings/errors/metrics/artifacts/next_actions + stable error codes |
| `tools.py` | Tool registry + descriptions for discovery without reading source (`quantlab tools list/describe`) |
| `spec.py` | Research specification schema, strict validation, study statuses, immutable plan versions, registration metadata |
| `store.py` | SQLite state (`artifacts/research/phase4/research.sqlite`): studies, plan versions, runs, workflow steps, reviews, memory tables + FTS5 |
| `workflow.py` | Lightweight DAG executor: dry-run, resume, retry, timeout, cancel, checkpoint, parallel independent steps, cache reuse/invalidation |
| `benchmark.py` | Benchmark series (theoretical EW + independent cross-validation, tradable EW, CSI300/500/1000, random TopN, style-matched random, cash) and benchmark audit with configurable thresholds |
| `memory.py` | Structured research memory: FTS5 + Chinese substring search, relations, evidence classes, duplicate detection, historical import (idempotent) |
| `quality_gate.py` | 20-check quality gate (PASS/WARNING/FAIL/INCONCLUSIVE/NOT_APPLICABLE) with evidence |
| `review.py` | Independent review protocol & records; pending state if no independent agent |
| `report.py` | Self-contained offline HTML/Markdown/JSON report (26 sections) |
| `runner.py` | Study orchestration: wires spec → workflow → existing experiments/engine → gate/review/report/memory |
| `study_001.py`, `study_002.py` | Real research 001 (low-amount independent alpha) & 002 (single vs multi-factor/ML) definitions and experiments |

### Benchmark correction (P0)

Phase 3.5 A3 "EW universe gross" (+4.00%, vol 0.63%) and A4 "EW tradable"
(−0.75%, vol 0.57%) applied integer 100-share lots to ~4,000 stocks with
1,000,000 CNY initial capital. Target value per stock ≈ 250 CNY < one lot, so
~98% of capital stayed idle as cash. The true fractional-share gross EW
benchmark (`benchmark_ew_nav` in the engine) over 2016–2025 is +55.85% with
~24.6% annualized volatility. Old artifacts are preserved; corrected benchmarks
are a new experiment version (`artifacts/experiments/phase3_5_benchmark_v2/`),
with `docs/BENCHMARK_AUDIT.md` and `docs/PHASE35_CORRECTIONS.md`.

## 3. Research specification protocol

See `docs/RESEARCH_SPEC.md`. Strict YAML/JSON with all required fields
(`research_id`, title, question, hypothesis/null/economics, universe, data
version/cutoff, datasets, factors, transformations, neutralization, selection,
construction, rebalance, execution, costs, benchmark, risk constraints,
train/validation/test, walk-forward, robustness, statistical tests, acceptance/
rejection, budget, max experiments, seed, stage, limitations). Statuses:
DRAFT, REGISTERED, RUNNING, BLOCKED, COMPLETED, REVIEWED, REJECTED,
INCONCLUSIVE, ARCHIVED. Registered plan immutable; changes create a new version
with same `research_id`, `parent_version`, reason. Research stage separately
EXPLORATORY / HISTORICAL_VALIDATION / PROSPECTIVE; viewed history is never
relabelled as independent holdout.

## 4. Workflow

See `docs/RESEARCH_WORKFLOW.md`. Lightweight DAG in Python (no scheduler),
each step has name, inputs/outputs, state, deps, duration, error, data version,
artifacts, recoverable flag, gate. Supports dry-run, resume, retry, checkpoint,
timeout, cancel, parallel independent steps, cache reuse and invalidation on
code/config/data-version change.

## 5. Agent tools & skills

See `docs/AGENT_TOOLS.md` and `skills/quant-*`. CLI reuses existing commands and
adds `quantlab research|benchmark|memory|tools|shadow ...`, all supporting
`--json` with the common envelope. Skills: `quant-research` (unified entry),
`quant-data-audit`, `quant-factor-analysis`, `quant-backtest`,
`quant-risk-analysis`, `quant-research-review`, `quant-research-memory`,
`quant-research-report`.

## 6. Research memory

See `docs/RESEARCH_MEMORY.md`. SQLite + FTS5 (no embeddings), Chinese substring
search via LIKE fallback, evidence classes Observation / Hypothesis / Evidence /
Conclusion / Limitation, relations SUPPORTS/CONTRADICTS/EXTENDS/DUPLICATES/
SUPERSEDES/DEPENDS_ON, confidence, overturned conclusions, attempted parameter
ranges, artifact links. Historical import covers Phase 2–3.5 failed and key
studies, idempotent.

## 7. Quality gate & independent review

See `docs/RESEARCH_QUALITY_GATE.md`. 20 checks with evidence; FAIL on critical
bias prevents formal Alpha claims; WARNING allows exploratory disclosure;
unavailable data = INCONCLUSIVE. All attempts retained. Independent Reviewer
protocol can be executed by a separate agent context; when unavailable the
study remains `pending-review`, never fabricated.

## 8. Real studies

- `docs/research/001_low_amount.md` — low-amount independent Alpha (experiments A–L).
- `docs/research/002_single_vs_multifactor.md` — single-factor vs multi-factor/ML
  aligned 2019-07..2025-12 decomposition.

## 9. Shadow forward validation

Extends Phase 3.5 shadow ledger (`quantlab shadow status/generate/evaluate/report`)
with true prospective / backfilled / missed / invalid classes and write-once
records; no simulated time, no broker orders, no timers installed.

## 10. Non-goals & known constraints

- Free-float shares, historical limit prices, opening-auction volume, delisting
  announcement dates, calibrated market impact, BJ ST remain unavailable/estimated.
- 2016–2025 history already viewed; no pristine holdout exists.
- All performance/capacity statements are model-conditional historical simulations.
