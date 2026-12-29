---
name: quant-autonomous-research
description: Unified Phase 6 autonomous alpha research entry point. Use when the user asks in natural language to autonomously research new quantitative hypotheses, find the most valuable gaps, review recent alphas, run forward observation, continue unfinished research, or generate the daily research digest.
---
# quant-autonomous-research — unified entry

Read `docs/AUTONOMOUS_RESEARCH.md`, `docs/PHASE6_DESIGN.md`, `docs/PHASE6_PROGRESS.md`, and `skills/_shared/research-agent-core.md` first. All historical 2016–2025 results are EXPLORATORY; never relabel viewed history as OOS or claim true forward validation.

Default loop (finite, budgeted):
1. **Observe** — `quantlab gap discover`, `quantlab memory list`, `quantlab knowledge contradictions/gaps`, `quantlab alpha leaderboard`, `quantlab forward status`.
2. **Identify gap** — `quantlab gap list --min-priority 0.7 --json`; use `quant-gap-mining`.
3. **Propose hypothesis** — full schema + falsifiable metric/op/threshold; use `quant-hypothesis-generation`; never "find a higher-return strategy".
4. **Criticize** — independent pre-critic (`quantlab critic pre`); duplicate check via `quantlab hypothesis validate`.
5. **Register** — `quantlab hypothesis register`; append trial ledger pre-registration (`ledger`); immutable afterwards.
6. **Generate factor / dedup** — `quant-factor-discovery` / `quant-factor-deduplication`; safe expression parser only, no arbitrary Python.
7. **Execute** — spec V2 YAML only → `research validate/compile/register/run` (generic engine, next-open, lots, T+1, costs, delisting). Or submit to `quantlab queue submit` and run `quantlab autonomous run --max-hypotheses 5 --max-experiments 60 --max-runtime-minutes 120 --max-memory-gb 24`.
8. **Evaluate / falsify** — `quant-research-critic` post checklist + negative controls; read quality gate `critical_failures/noncritical_failures/inconclusive_checks/warnings`.
9. **Remember / library / digest** — memory auto-written; `quantlab alpha register --research-id <id>` (never auto FORWARD_VALIDATED); `quantlab research digest`.

Platform boundaries:
- No broker/live trading; no timers installed without owner approval.
- External LLM reasoning enters only via structured handoff / `WAITING_FOR_AGENT`; token budget `unknown` if runtime does not expose it.
- `autonomous run` flag caps are enforced; no infinite default loop.
- Keep `docs/PHASE6_PROGRESS.md` updated and commit small logical changes.

Natural language map:
- “今天自主研究五个新的量化假设” → `autonomous plan` → structured work package → propose/critic/register → queue/autonomous run (≤5 hypotheses, ≤60 configs, ≤120 min).
- “找出之前研究中最值得继续调查的问题” → `gap discover/list --json` + priority.
- “帮我寻找低成交额之外的独立因子” → gap list/search → hypothesis → Factor Factory → dedup → Spec V2.
- “审查最近产生的所有 Alpha” → `alpha list/candidates/leaderboard` + `critic post`.
- “为什么最近的策略都在亏钱” → memory + reports + gap list + critic negative controls (costs/tail/matched random).
- “查看真实前瞻观察结果” → `forward status/report/audit` (check TRUE_PROSPECTIVE count; stale data is INSUFFICIENT_DATA).
- “继续上次未完成的研究” → `research status` / `queue list` / `autonomous status` / `research resume`/reproduce.
- “生成今天的研究日报” → `quantlab research digest` + `quantlab dashboard generate`.

