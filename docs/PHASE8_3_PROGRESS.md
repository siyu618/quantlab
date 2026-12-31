# Phase 8.3 Progress

Branch: `siyu618/phase8-3-ai-research-assistant` (base `main` e2c70e7). Updated continuously.

## Completed

- [x] Step 1 audit: `docs/AGENT_RUNTIME_AUDIT.md` (Claude Code 2.1.358 / Codex 0.180.0 live probes).
- [x] P0 daily factor observation path: `src/quantlab/paper/daily_observation.py`, pipeline step 12
  independent daily hook, CLI `forward daily-generate|daily-evaluate|daily-status`; 9 legitimate
  `TRUE_PROSPECTIVE V3` observations generated for signal 2026-12-30 on 2026-12-31 09:14 CST
  before 09:30 open (data_version `dv_5d0a2d11d41b`, 5,028 eligible); legacy 9 predictions untouched;
  steps 13/14 still `SKIPPED_NOT_REBALANCE_DAY`; MISSED_SIGNAL path tested.
- [x] P1 adj_factor + 210 order audit: `docs/PHASE8_CORRECTIONS.md` (agent audit, read-only;
  exact -38,234.21 reconciliation; 4 missing adj factors root cause = resume-skipped tasks;
  23 fills above day high caveat; theoretical-open not real fillability).
- [x] Backend: `src/quantlab/assistant/` — store, security, runtime adapters (Claude/Codex/Mock/OpenCode),
  context builder (13 types), tool registry (47 tools), event store + SSE, Notification Center,
  Job Manager + isolated `job_exec` worker, research spec protocol/budget, session/turn loop,
  service orchestration; router `web/routers/assistant.py`; `web/__init__` lazy import fix;
  CLI `agent doctor`, `jobs list/status`.
- [x] Frontend: AssistantProvider, Markdown+KaTeX safe renderer, Assistant Panel (resizable,
  non-modal, shrinks main content, overlay drawer on narrow, Cmd/Ctrl+J), fullscreen `/assistant`
  workspace, `/jobs` + `/jobs/:id` Job Center, Notification bell/dropdown, Overview AI Briefing,
  zh/en i18n, dark mode. 21 screenshots + 0 overflow after fixes.
- [x] Tests: backend Phase 8.3 unit tests (17); frontend Vitest 42 total; Playwright 24 total
  (14 existing + 10 new assistant flows); existing Phase 8 read-only tests preserved.
- [x] Real acceptance: first-day PnL through real Claude Code (3 turns, 20 real tool calls,
  exact reconciliation, CSI500 market reference) → `docs/acceptance/first_day_pnl_analysis.md`;
  real Claude-created research plan → approved → real Phase 4.1 engine job succeeded (~10.6 s,
  artifacts report.html/md/json, plan_hash c4470f49aabb70ca); real job cancel verified with
  zero lingering subprocesses; server restarts preserved session/resume.
- [x] Performance: `scripts/benchmark_phase83.py`, `docs/AGENT_PERFORMANCE.md`.
- [x] Natural-language scenarios 1–15 executed with real Claude Code + local tools; write-up `docs/acceptance/natural_language_scenarios.md` (honest gaps recorded).
- [x] Docs finalization: `PHASE8_3_RESULTS.md` (28 answers), `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `PHASE8_3_DESIGN.md`, gateway/adapter/context/tools/permissions/job/notification/performance/guide docs, README/AGENTS/CLAUDE, skill `quant-ai-assistant`.
- [x] Final test sweep: pytest 580 passed/2 skipped, ruff clean, frontend typecheck/lint 0 errors/42 tests/build, Playwright 24/24; production 8 DB hashes unchanged; pushed branch.

## Engineering notes / issues found & fixed

- Session status race (READY set before runtime availability check) → fixed; unavailable runtime
  now deterministically marks FAILED with `RUNTIME_UNAVAILABLE`.
- `AssistantStore.execute()` returned lastrowid for UPDATE (0) → job worker skipped claims;
  fixed to return rowcount for UPDATE/DELETE.
- Circular import via `quantlab.web.__init__` when importing assistant modules directly →
  web package now lazily exposes `create_app`.
- Model output quirks from local CLI backend: occasional XML/DSML pseudo tool calls and nested
  `arguments` wrappers handled by strict parser/argument normalization; system prompt strengthened
  to call `submit_backtest_job` directly and avoid repeated `list_factors`.
- Codex `exec resume` rejects `--sandbox/-C`; adapter now uses `-c sandbox_mode="read-only"` +
  isolated cwd (verified with remembered-number test).
- Visual review round 1: fullscreen overflow (timings JSON), job detail overflow (resource JSON),
  factor context overflow (plan card cost text / topbar), narrow 58px overflow, waiting job
  progress 100% bug → all fixed; recapture reports 0 overflow.
- Missing `index_bars` access in tools discovered during real follow-up → added deterministic
  `market_reference` (CSI500/CSI300/CSI2000 open→close & prev-close→close from local index_bars)
  to account/performance/compare tools and re-asked real agent (turn 3) for CSI500 comparison.
