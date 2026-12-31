---
name: quant-ai-assistant
description: Use when working with the QuantLab Phase 8.3 AI Research Assistant & Job Center — running real Claude Code / Codex CLI agents through the structured tool-request gateway, managing sessions/context/plans, using the 47 audited local tools, submitting/approving/cancelling isolated research jobs, debugging SSE/notifications, or verifying security, permissions, budgets and acceptance evidence.
---

# quant-ai-assistant — Phase 8.3 Web AI Assistant & Job Center

Extends the read-only Phase 8 workspace with a local authenticated execution layer.
Existing GET APIs stay strictly read-only; write/execution APIs are separate and require
local session + CSRF.

## Commands

```bash
uv run quantlab web --mode FORWARD_PAPER --port 8787   # auto-starts embedded job worker
uv run quantlab web --demo --port 8790                 # isolated synthetic DEMO, Mock runtime
uv run quantlab web doctor --json
uv run quantlab agent doctor --json [--require-real]
uv run quantlab jobs list --json
uv run quantlab jobs status [job_id] --json
uv run python scripts/benchmark_phase83.py --mode FORWARD_PAPER --json
# frontend
cd web && npm run typecheck && npm run lint && npm test && npm run build
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost npx playwright test
# screenshots (DEMO server on 8792 with QUANTLAB_MOCK_STREAM_DELAY_S=0.14)
QL_BASE_URL=http://127.0.0.1:8792 node e2e/capture_phase83.mjs docs ../docs/screenshots/phase8_3
```

## Hard rules

* Never bypass permissions (`--dangerously-skip-permissions`, codex bypass flags); never
  expose shell/SQL/file tools to models; never copy credentials into app DB/logs.
* Never silent-fallback to Mock in real modes; unavailable runtime → explicit UNAVAILABLE.
* Never fabricate numbers, fills, progress, jobs, tool calls or Agent output; tools compute
  numbers locally and every answer cites tool_call_id/data_mode/data_version/as_of.
* Research writes (`submit_*_job`) only create a plan; execute requires explicit user
  approval (and budget ack if over 30 configs / 60 min / 20 GB / concurrency 1). Jobs run in
  isolated `artifacts/web_agent/jobs/<id>/` and never modify paper accounts, frozen
  predictions, production reports or research memory.
* Modes FORWARD_PAPER / HISTORICAL_REPLAY / DEMO are strictly isolated; context is rebuilt
  server-side from trusted read-only sources (never trust frontend numbers).
* Do not modify production DBs; verify SHA-256 unchanged after real acceptance. Use alternate
  ports / isolated dirs for tests (keep 8787 untouched).

## Where to look

* Docs: `docs/PHASE8_3_DESIGN.md`, `PHASE8_3_RESULTS.md` (28 answers), `PHASE8_3_REVIEW.md`,
  `PHASE8_3_GALLERY.md`, `PHASE8_CORRECTIONS.md`, `AGENT_RUNTIME_AUDIT.md`,
  `AGENT_ADAPTERS.md`, `AGENT_GATEWAY.md`, `AGENT_CONTEXT.md`, `AGENT_TOOLS.md`,
  `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`,
  `AGENT_PERFORMANCE.md`, `AI_ASSISTANT_USER_GUIDE.md`, `docs/acceptance/*`.
* Code: `src/quantlab/assistant/*`, `src/quantlab/web/routers/assistant.py`,
  `src/quantlab/web/app.py`, `src/quantlab/paper/daily_observation.py`;
  frontend `web/src/state/AssistantState.tsx`, `api/assistant.ts`,
  `components/{AssistantChat,AssistantPanel,Markdown,NotificationsBell,AIBriefing}.tsx`,
  `pages/{JobsPage,AssistantWorkspacePage}.tsx`.
* Tests: `tests/unit/test_phase8_3_assistant.py`, `web/src/components/assistant.test.tsx`,
  `web/src/pages/JobsPage.test.tsx`, `web/e2e/assistant.spec.ts`.

## Phase 8.3.1 performance/integrity extensions
- Tool result cache (READ/ANALYZE, mode+data_version+fingerprint+tool+args, TTL 30 s, audited), compact catalog, parallel batch `quantlab_tool_requests` (≤3 safe read tools); `timings.breakdown` in session meta; UI elapsed/progress/provenance strip.
- Real acceptance: `uv run python scripts/phase83_1_ai_acceptance.py --data-dir ... --artifacts-dir ...` (temp runtime, production data read-only, 8 questions, sanitized records); `scripts/benchmark_phase83_1.py` cold/warm tool+HTTP; docs `PHASE8_3_1_PERFORMANCE.md`, `docs/acceptance/phase8_3_1_ai_acceptance.*`.
- Paper CLI: `uv run quantlab paper reconcile|audit|execution-audit|benchmark-check|execution-migrate` (Markdown/JSON, non-zero exit, dry-run copy migration only); `docs/PHASE8_3_1_*.md`.

