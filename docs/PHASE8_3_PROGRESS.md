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
  zh/en i18n, dark mode. Visual fixes included deep-link plan focus, notification resolution,
  DAG schema rendering, safe DSML stripping/citation links, strategy business names, panel
  collapse and responsive layout. 26 unique screenshots + 0 overflow after fixes.
- [x] Tests: backend Phase 8.3 unit tests (30 across assistant + review-fix suites); frontend
  Vitest 49 total; Playwright 27 total (14 existing + 13 assistant flows); existing Phase 8
  read-only tests preserved.
- [x] Real acceptance: first-day PnL through real Claude Code (3 turns, 20 real tool calls,
  exact reconciliation, CSI500 market reference) → `docs/acceptance/first_day_pnl_analysis.md`;
  real Claude-created research plan → approved → real Phase 4.1 engine job succeeded (~10.6 s,
  artifacts report.html/md/json, plan_hash c4470f49aabb70ca); real job cancel verified with
  zero lingering subprocesses; server restarts preserved session/resume.
- [x] Performance: `scripts/benchmark_phase83.py`, `docs/AGENT_PERFORMANCE.md`.
- [x] Natural-language scenarios 1–15 executed with real Claude Code + local tools; write-up `docs/acceptance/natural_language_scenarios.md` (honest gaps recorded).
- [x] Docs finalization: `PHASE8_3_RESULTS.md` (28 answers), `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `PHASE8_3_DESIGN.md`, gateway/adapter/context/tools/permissions/job/notification/performance/guide docs, README/AGENTS/CLAUDE, skill `quant-ai-assistant`.
- [x] Final test sweep (post-round-2, current): pytest 595 passed/2 skipped (597 collected),
  ruff clean, frontend typecheck/lint 0 errors/50 tests/build, Playwright 28/28, visual
  capture 26 unique/0 issues/28 checks; production paper/forward/papers/research DBs
  unchanged (separate process touched `data/meta.sqlite`/`quantlab.duckdb` at 10:38 CST
  while idle); pushed branch.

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


## Post-review fixes (independent review at d5f59f0)

- [x] P1-1: direct `/jobs` plan approval & budget bypass closed; atomic plan approval, server-side
  spec validation/compile/estimate, hard caps (30 configs / 20480 MB / 3600 s) and recorded
  over-budget acknowledgement; regression tests.
- [x] P1-2: csi500 index evaluation via `index_bars`; future index payloads include index level;
  random full-eligible permutation scores; EW/index constant-score Rank IC explicitly N/A;
  legacy 2026-12-30 payloads immutable and flagged; caveats documented in PHASE8_CORRECTIONS.
- [x] P2: tool result compaction preserves key numerics; isolated Playwright config (8796,
  fresh temp, no reuse) + production assistant DB DEMO cleanup + real session title restored;
  message idempotency enforced; frontend SSE seq dedupe/Last-Event-ID reconnect + test;
  distinct timeline screenshot; doc counts/timings/retry disclosures corrected; absolute paths
  sanitized; Mock restricted to DEMO/explicit test env; cancel persists partial text; retry
  cleanup unconditional; streaming body size guard; positions summary defect disclosed.
- [x] Full test sweep rerun after round 1: backend 594 passed/2 skipped, Vitest 49,
  Playwright 27/27; round-2 sweep: backend 595 passed/2 skipped, Vitest 50, Playwright
  28/28, capture 26 unique, issues=0, failedChecks=0, 28/28 checks (see RESULTS §8–§10).

## Post-review visual/UX fixes (independent visual review at d5f59f0)

- [x] Deep links (`?session_id=&plan_id=`) open the target workspace/session and focus+highlight
  the plan; job "返回对话" returns to the session; E2E covered.
- [x] Notification lifecycle: decision (EXECUTE/MODIFY/CANCEL) and terminal job states resolve
  pending action notifications (`resolved_at`); counts exclude resolved; UI shows resolved state.
- [x] AI Briefing facts use responsive grid, no truncation; PnL/Markdown tables nowrap inside
  horizontally scrollable wrappers; KPI grids auto-fit without truncating values.
- [x] Context banner only appears on real type/entity change; localized context display names;
  Papers quick prompts fixed; strategy business names localized with canonical ID secondary.
- [x] DSML/XML pseudo tool output stripped with an explicit hidden-output notice; `tc_` citation
  tokens link to and highlight the corresponding tool card; safe table/code rendering.
- [x] Job Center renders real DAG schema (`nodes`, `order`, category counts, `n_nodes` fallback);
  localized step/event names; running state captured; waiting banner wraps at 390 px; mobile
  scroll hint; count grid auto-fit.
- [x] Assistant panel collapse rail; mobile workspace chat first with composer reachable;
  notification popover fits 390 px; localized streaming status row without raw progress codes.
- [x] Capture script rewritten with seeded synthetic DEMO fixtures, assertions, unique-hash
  check and 26 distinct shots at 1440/1920/1280/390, light/dark, zh/en; `issues=0`.


## Round-2 visual review fixes (post-7fb4f4e)

- [x] P1-R1 stray/unpaired DSML tags (full-width `｜` variants) stripped in backend
  `strip_tool_markup` (messages + previews) and frontend Markdown renderer; exact legacy
  payload tests added; no stored-message rewrite.
- [x] P2-N1 DAG `stages` objects formatted (`stage: OK · N nodes/ops/datasets/steps`), no
  `[object Object]`; seeded DEMO job uses object stage shape.
- [x] P2-N2 KPI truncation fixed via `kpi-auto-grid` on Paper list + container queries;
  1920 panel-open and Paper 1440 panel-open values fit (capture 19 check).
- [x] P2-N3 legacy EXECUTED-plan notification derived resolved/reworded at read time
  (DB untouched); resolved badges neutral; legacy message header shows decided badge.
- [x] P2-N4 390px language toggle visible/clickable, FORWARD_PAPER fits, zero overflow.
- [x] P2-N5 workspace history rail shown at ≥1360px (above fold at 1440); right status
  rail remains ≥1536px.
- [x] P2-N6 screenshots recaptured: 10 full-page DAG, 08 history rail + chat, 19
  untruncated KPI; gallery captions corrected; 26 unique, 28/28 checks.
- [x] Minor doc count fixed: 5 FAILED scenario rows (s4×2, s5, s6, s7); s1/s3 early
  READY attempts sanitized at render.
