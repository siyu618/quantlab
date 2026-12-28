---
name: quant-research-memory
description: Use when asked what was researched before, whether a question is duplicate, why a past factor failed, what biases/limitations were recorded, or to import/search/link research memory. SQLite + FTS5 + Chinese substring; no vector DB.
---
Read `skills/_shared/research-agent-core.md` first.

## When to use
- "之前研究过哪些反转因子？为什么反转亏了 98%？"
- "低成交额 / 最小流通市值 756% / 随机选股 / ML / 成本 / 容量 以前结论是什么？"
- "这个新问题是不是重复研究？"
- "哪些数据问题影响可信度？有多少真实前瞻记录？"

## Steps / CLI
```bash
uv run quantlab memory import --json                          # idempotent Phase 2–3.5 import
uv run quantlab memory search --query "20日反转 为什么亏损" --json
uv run quantlab memory search --query "低成交额 独立 Alpha" --relations --json
uv run quantlab memory show --id <memory_id> --json
uv run quantlab memory list --kind Conclusion --json
uv run quantlab memory duplicates --question "..." --factors reversal_20 --json
uv run quantlab memory relate --src <id> --dst <id> --relation SUPERSEDES --note "..." --json
```
Evidence classes: Observation / Hypothesis / Evidence / Conclusion / Limitation.
Relations: SUPPORTS, CONTRADICTS, EXTENDS, DUPLICATES, SUPERSEDES, DEPENDS_ON.
DB: `artifacts/research/phase4/research.sqlite`; never record speculation as verified fact.

## Constraints / failure handling
- Import is idempotent (source_key); preserve original experiment references/artifact paths.
- If query returns high duplicate risk, surface prior severe losses, conditions, failure
  reasons and incremental value before running a new study.
- `E_MEMORY_NOT_FOUND` → run `memory import` / check id.

## Output format
Matching memory items with kind, conclusion, failure reasons, biases, regimes, confidence,
artifact refs and relations; duplicate risk advice.

> **Phase 4.1**: generic-engine studies auto-write memory `phase4_1:<research_id>`; search/duplicates before writing a Spec V2; failed/negative pre-registered criteria are retained and recorded.
