# Research Memory

SQLite structured memory at `artifacts/research/phase4/research.sqlite` (created by
`src/quantlab/agent/store.py`), implemented in `src/quantlab/agent/memory.py`. No vector
DB, no embeddings. Full-text search via FTS5 **plus** substring search fallback for
Chinese queries without spaces.

## What is stored
research question, hypothesis, economic rationale, data used, factors, strategy params,
results, risk metrics, failure reasons, data biases, known defects, suitable/unsuitable
market regimes, conclusion, future suggestions, linked experiments, evidence sources,
confidence, overturned conclusions, attempted parameter ranges, artifact references,
evidence class (`Observation` / `Hypothesis` / `Evidence` / `Conclusion` / `Limitation`),
research stage. Never stores agent speculation as verified fact.

Relations (`memory_relations`): `SUPPORTS`, `CONTRADICTS`, `EXTENDS`, `DUPLICATES`,
`SUPERSEDES`, `DEPENDS_ON`, each with note; traceable to experiment artifacts.

## Commands
```bash
uv run quantlab memory import --json
uv run quantlab memory search --query "20日反转 为什么亏损" --json
uv run quantlab memory search --query "低成交额 独立 Alpha" --relations --json
uv run quantlab memory show --id 1 --json
uv run quantlab memory list --kind Conclusion --json
uv run quantlab memory duplicates --question "..." --factors reversal_20 --json
uv run quantlab memory relate --src 5 --dst 1 --relation EXTENDS --note "..." --json
```
`memory search` also returns a `duplicate_check` with `duplicate_risk` and prior-failure
context (e.g. asking about 20d reversal surfaces severe losses, causes, regimes, biases).

## Historical import (idempotent)
`memory import` writes 14 structured records with `source_key` idempotency and 10 historical relations,
reading real artifacts when present:
20d reversal failure, momentum failure, random selection loss, low-amount performance,
min-float-cap survivorship bias (756.57% → 115.93%), delisted share remediation (253/253
estimated overlay), multi-factor combos C1–C7, Ridge, LightGBM, risk model, portfolio
optimization E1–E8, cost impact, capacity, shadow prospective count = 0. Original
experiment ids and artifact paths are preserved. Re-running import adds 0 records.
