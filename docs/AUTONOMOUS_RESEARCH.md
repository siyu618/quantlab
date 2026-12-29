# Autonomous Research (Phase 6)

Phase 6 adds a deterministic research operating system around the existing QuantLab warehouse, Spec V2 generic engine, quality gate, memory, KB and shadow/forward machinery. It does not build a generic LLM agent framework, does not bind to a model vendor, and never connects to a broker or places real orders.

## Closed loop

```
Observe (memory/KB/registry/QG/failures/forward)
  → Identify Gap            quantlab gap discover/list/show/search/prioritize/resolve
  → Propose Hypothesis      quantlab hypothesis propose/validate/list/show/compare/register/reject
  → Pre-Critic              quantlab critic pre
  → Register (immutable)    hypothesis register + trial ledger pre-registration
  → Factor Factory / Dedup  quantlab factor generate/validate/canonicalize/similarity/lineage/candidates
  → Schedule / Execute      quantlab queue submit/run + autonomous plan/run/status/report
                            Spec V2 → compiler → generic executor → lineage
  → Quality Gate / Critic   quality gate summary + critic post + negative controls
  → Remember / Library      memory auto-write + alpha library (no auto promotion)
  → Digest / Dashboard      quantlab research digest + quantlab dashboard generate
```

## Boundary between platform and Agent

| Platform (deterministic code) | External Agent (Claude Code / Codex / Orca via Skills) |
|---|---|
| Gap extraction rules, schemas, IDs, evidence refs | Economic interpretation and new mechanism proposals |
| Hypothesis schema validation, duplicate similarity, immutability, lifecycle | Writing the actual falsifiable hypothesis and criteria |
| Safe expression parser/evaluator, AST canonicalization, budgets | Choosing recipes/expressions outside deterministic templates |
| SQLite queue/DAG, locks, retries, budgets, finite runner | Structured work package reasoning via `WAITING_FOR_AGENT` |
| Backtests, costs, QG, statistical corrections, reports, ledgers | Independent review judgment and deciding what deserves human attention |

When no external Agent output exists, `autonomous plan/run/status` explicitly reports `WAITING_FOR_AGENT`; it never fakes autonomous reasoning. `token_budget` is `"unknown"` because the runtime does not expose token accounting.

## Budgets and discipline

- Default heavy backtest concurrency 1; queue `max_workers` configurable, memory budget default 24 GB (`--max-memory-gb`).
- Round 1 (A–F) designed for 124 independent experiment configs (≤240 budget); see `docs/PHASE6_RESULTS.md`.
- Round 2 designed for ≤5 hypotheses / ≤60 configs / ≤120 minutes; see `docs/research/phase6_autonomous_discovery.md`.
- All finite caps (`--max-hypotheses`, `--max-experiments`, `--max-runtime-minutes`, `--max-memory-gb`, queue `--max-jobs`) are enforced by code; there is no infinite default loop.
- 2016–2025 (and loaded 2026) history is viewed: every study is `EXPLORATORY`; true prospective validation requires real forward observation (`quantlab forward`).
- Trial ledger tracks every attempt/failure/rejection/conclusion change; correlated experiments use effective-trial disclosure; DSR/PBO/HAC/bootstrap/block bootstrap/permutation/BH/Holm return `INSUFFICIENT_EVIDENCE` when assumptions fail.

## Operating commands

```bash
uv run quantlab gap discover --json
uv run quantlab hypothesis propose --file <h.json> --json
uv run quantlab critic pre --hypothesis-id <id> --json
uv run quantlab hypothesis register --id <id> --json
uv run quantlab factor generate --base "..." --modes ... --max-candidates ... --json
uv run quantlab factor similarity --a ... --b ... --json
uv run quantlab queue submit --kind research_spec --title ... --research-id ... --json
uv run quantlab autonomous plan --max-hypotheses 5 --max-experiments 60 --max-runtime-minutes 120 --max-memory-gb 24 --json
uv run quantlab autonomous run  --max-hypotheses 5 --max-experiments 60 --max-runtime-minutes 120 --max-memory-gb 24 --json
uv run quantlab critic post --research-id <id> --independent-context --json
uv run quantlab alpha register --research-id <id> --json
uv run quantlab research digest --json
uv run quantlab dashboard generate --json
```

## What agents must not do

- Never invent data, predictions, timestamps, test results or reviews.
- Never use arbitrary Python or edit platform source to run a study; use Spec V2 YAML or structured APIs.
- Never modify registered hypotheses or frozen forward predictions; create a new version/id.
- Never relabel viewed 2016–2025 results as out-of-sample or true prospective.
- Never auto-promote historical success to `FORWARD_VALIDATED`; never connect to broker/live trading; never install system timers without explicit owner approval.
