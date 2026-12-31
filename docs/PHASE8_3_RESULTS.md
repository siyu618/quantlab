# Phase 8.3 Results — AI Research Assistant & Job Center

Date: 2026-12-31 (Asia/Shanghai). Branch `siyu618/phase8-3-ai-research-assistant`, base
`main` e2c70e7. Production web server on 8787 and the production paper/forward/papers/
research DBs were not modified; during the review window `data/meta.sqlite` and
`data/quantlab.duckdb` were updated at 10:38 CST by a separate process while this worker
was idle (not by fix-round commands; not restored). Assistant runtime writes only new isolated files under
`artifacts/web_agent/` (test DEMO rows created in the assistant SQLite before the isolated
Playwright config were removed and the real session title restored — see §8).

## 1. Delivered artifacts

| Area | Location |
|---|---|
| Step 1 corrections / audit | `docs/PHASE8_CORRECTIONS.md`, `docs/AGENT_RUNTIME_AUDIT.md`, `src/quantlab/paper/daily_observation.py`, pipeline step 12 hook, CLI `forward daily-*` |
| Backend execution layer | `src/quantlab/assistant/` (`store`, `security`, `runtime`, `context`, `tools`, `events`, `notifications`, `jobs`, `job_exec`, `research_spec`, `service`), `src/quantlab/web/routers/assistant.py`, `app.py` separate execution layer, `config.py` runtime_dir |
| CLI | `agent doctor`, `jobs list`, `jobs status [job_id]`, `forward daily-generate|daily-evaluate|daily-status`, `web doctor` unchanged |
| Frontend | `web/src/api/assistant.ts`, `state/AssistantState.tsx`, `components/{Markdown,AssistantChat,AssistantPanel,NotificationsBell,AIBriefing}.tsx`, `pages/{JobsPage,AssistantWorkspacePage}.tsx`, `lib/strategies.ts`, Layout/App/Overview/Paper/AccountDetail/styles/i18n updates |
| Tests | `tests/unit/test_phase8_3_assistant.py` (16 tests), `tests/unit/test_phase8_3_review_fixes.py` (14 review-regression tests), `web/src/components/assistant.test.tsx` (10), `web/src/api/assistant.test.ts` (1), `web/src/pages/JobsPage.test.tsx` (4), `web/e2e/assistant.spec.ts` (13 E2E), `scripts/benchmark_phase83.py`, `web/e2e/capture_phase83.mjs`, `scripts/seed_phase83_capture_demo.py` |
| Acceptance evidence | `docs/acceptance/first_day_pnl_analysis.md`, `first_day_pnl_tool_calls.json`, `natural_language_scenarios.md` |
| Visual QA | `docs/screenshots/phase8_3/` (26 PNGs + `_capture_report.json`), `docs/PHASE8_3_GALLERY.md` |
| Docs | `PHASE8_3_DESIGN.md`, `PHASE8_3_PROGRESS.md`, `PHASE8_3_RESULTS.md`, `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `AGENT_RUNTIME_AUDIT.md`, `AGENT_ADAPTERS.md`, `AGENT_GATEWAY.md`, `AGENT_CONTEXT.md`, `AGENT_TOOLS.md`, `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`, `AGENT_PERFORMANCE.md`, `AI_ASSISTANT_USER_GUIDE.md`, skill `skills/quant-ai-assistant/`; README/AGENTS/CLAUDE updated |

## 2. Step 1 legacy corrections (summary)

* **P0 daily observation**: added independent daily full-cross-section factor observation
  (isolated `artifacts/paper/daily_observation/`, data cutoff/version/code version, full
  eligible universe 5,028 symbols, frozen scores, v3 two-phase proof, MISSED_SIGNAL never
  backfilled). On 2026-12-31 **09:14 CST** (before 09:30 open) it legitimately generated
  **9 TRUE_PROSPECTIVE / PERSISTENCE_CONFIRMED_V3** observations for signal 2026-12-30
  (target 2026-12-31 09:30 CST, `persistence_confirmed_at` 01:14:24–25Z), data_version
  `dv_5d0a2d11d41b`. Legacy 9 2026-12-29 predictions untouched; steps 13/14 remain
  `SKIPPED_NOT_REBALANCE_DAY`. Caveats (disclosed after independent review; immutable
  2026-12-30 payloads not rewritten): the 4 stale-adj symbols appear in the frozen
  cross-section with stale adj close; the 2026-12-30 `csi500_index` payload has 0 targets and
  no index level (evaluation now supports it from local `index_bars`, while payloads stay
  immutable), and `theoretical_ew_market`/`random_top30_seed20260101` old cross-sections are
  constant `1.0` placeholder vectors (future observations fix random permutation scores and
  disclose EW/index non-evaluable Rank IC); see `PHASE8_CORRECTIONS.md` P1-2 follow-up.
* **P1 adj_factor 000688/000833/600909/603100**: root cause = `adj_factors` stale since
  2026-12-24; incremental update skipped tasks via resume due identical checkpoints; all 4
  have implemented 2026-12-30 cash dividends in `stock_dividends`; **0 current positions /
  orders / trades / ledger rows affected**; corporate actions step applied none (first
  day); factor cross-section affected for 4 symbols; legal repair command documented, not
  executed on production; no fabricated factors.
* **P1 210 orders/fills audit**: 210 BUY, all FILLED, 180 unique symbols, 2,054,155 shares,
  notional 6,841,860.56 CNY; commission 2,052.62, transfer fee 68.35, stamp duty 0.00,
  slippage 3,428.36, statutory cost 2,120.97; 7 PAPER daily PnL sums **exactly -38,234.21**
  and reconciles to nav_history (0.00 diff); cash+market value identities pass; 0 rejected,
  0 lot/fee violations, 23 fills marginally above day high (uncapped 5 bps open slippage;
  0 below low); theoretical-open simulation is **not** evidence of real-market fillability.

## 3. Real acceptance evidence (production read-only + isolated new artifacts)

### 3.1 First-day PnL — real Web AI Assistant + Claude Code + QuantLab tools

Exact user question asked through the real API/session (`claude_code` 2.1.358, observed
model `deepseek-reasoner`, FORWARD_PAPER, data_version `dv_5d0a2d11d41b`, 3 real turns,
**20 real local tool calls**, session `ses_9736edb557704d5c`):

> “2026年12月30日为什么亏了38234.21元？请分析每个策略和交易费用的影响，检查是否存在异常成交或数据错误。”

Outcome (see `docs/acceptance/first_day_pnl_analysis.md` + sanitized tool records):
* 7 account PnLs returned by tools: P001 -10,558.23; P002 -16,159.46; P003 +5,611.18;
  P004 -4,215.90; P005 +5,581.59; P006 -4,420.29; P007 -14,073.10; **sum -38,234.21**
  (accounts table vs nav_history diff 0.00; identities ok).
* Fees: commission 2,052.62; transfer 68.35; stamp 0.00; slippage 3,428.36; statutory
  2,120.97 (5.5% of loss); total friction incl. slippage 5,549.33 (14.5%).
* Abnormal check: 210 filled / 0 rejected; 0 fee mismatch; 0 lot violation; 23 fills above
  day high (theoretical open +5 bps); 0 below low; attribution `NO_PRIOR_DAY` (no prior
  close; residual=daily PnL).
* CSI500 reference from local `index_bars`: 000905 open 6284.892 / close 6311.386 /
  prev close 6316.007 → open→close **+0.4216%**, prev-close→close **-0.0732%**; 7-account
  absolute -0.5462% vs open→close benchmark -0.9678 pp (model computation cited tools).
  Benchmark accounts B001/B002 placeholder `daily_return=0, nav=1.0` (not updated) —
  page `relative_csi500_return` is not a real excess return.
* Data quality: latest run `COMPLETED_WITH_WARNINGS`, step 4 anomalies 2 (4 missing
  traded symbols; corporate_actions PARTIAL), steps 13/14 skipped.

### 3.2 Real research plan + real isolated research job

Real Claude session called `submit_backtest_job` for low-vol + MAX (2024-01-01..2024-03-31,
top30, weekly) → `WAITING_FOR_USER` plan `plan_20261231014520_turn_6c8cb6a4b73d46`
(`valid=true`, `compiled=true`, 2 experiments, estimated 0.45 min, within budget,
EXPLORATORY limitations). User approval via API created job `job_20261231014521_131516a4`;
real Phase 4.1 engine subprocess **SUCCEEDED** with recorded job wall 9.22 s (submit→complete 9.26 s; engine elapsed 8.55 s) in isolated
`artifacts/web_agent/jobs/<id>/out/`: `plan.json` (102 KB), `report/report.html` (117 KB),
`report/report.md` (36 KB), `report/report.json` (89 KB), `spec.yaml`, `run_summary.json`,
`experiments.json`; `plan_hash=c4470f49aabb70ca`.

### 3.3 Real job cancellation

Submitted a longer real BACKTEST job via API; status `RUNNING` → `POST /jobs/{id}/cancel`
→ `CANCELLING` → `CANCELLED` in <1 s; logs show "job cancelled; subprocess group
terminated"; 0 lingering `quantlab.assistant.job_exec` processes. Also verified by real
Claude scenario 14: agent called `get_job_status` → `cancel_research_job` →
`get_job_status` and stopped a running job.

### 3.4 Natural-language scenarios 1–15

All 15 scenarios executed against real Claude Code + local tools; 14 via separate real
sessions (1 tool plan/job scenario executed through real plan approval) — see
`docs/acceptance/natural_language_scenarios.md` for prompts, statuses, tool lists, elapsed
times and sanitized answers. Unsupported capabilities (MAX/ivol not literally in factor
registry, un-precomputed paper feasibility plan, no resumable blocked research, low-amount
318% not retrievable via generic search) were reported as **honest gaps**, not fabricated.
Real stop-current-task scenario: job `job_20261231021055_8e728d8a` cancelled by the agent.

## 4. Tests & verification

| Suite | Result |
|---|---|
| Backend pytest (full) | **580 passed, 2 skipped** (baseline 564 + 16 new; skip live tests as before) |
| Ruff | `ruff check .` clean |
| Frontend typecheck | passed |
| Frontend lint | 0 errors (warnings only; existing warnings + 1 hook dependency warning) |
| Frontend Vitest | **42 passed** (34 baseline + 8 new) |
| Frontend build | passed (`web/dist`) |
| Playwright E2E | **24 passed** (14 existing + 10 new assistant flows) |
| Visual capture | 21 unique screenshots, `overflowX=0` on all (11-job-timeline is a distinct timeline-panel crop) |
| Production DB hashes | 8 production DBs unchanged before/after real acceptance (see §6) |

New backend tests cover: auth/CSRF/Host/Origin/size/read-only preservation, agent discovery &
allowlist/no-bypass flags, unavailable runtime (no Mock fallback), mock tool loop/event ordering/
SSE reconnect, context trusted refetch/mode isolation/traversal, 47-tool registry/permissions/
validation/audit/secret scrubbing, synthetic financial reconciliation + tool shapes, research
spec validate/compile/cost/budget, plan WAITING_FOR_USER/approval/idempotency/over-budget ack/
notifications, job persistence/cancel/retry/crash recovery/artifact path guard, process-group
kill, Quick Query latency, DSML/XML fallback parser, interrupted session recovery, daily
observation MISSED_SIGNAL never backfilled.

## 5. Performance (real measurements)

See `docs/AGENT_PERFORMANCE.md`. Highlights: Quick Query median 0.42 ms / max 1.87 ms on
production metadata (target <500 ms); real Claude first-day PnL turn 1: first_event 127 ms,
first_tool 2,634 ms, first_visible_token 63,859 ms, end_to_end 86,108 ms (10 tools, 11
rounds); research plan 4.6 s (1 tool); real engine job 9.22 s recorded wall (8.55 s engine); DEMO job ~0.2–0.3 s.

## 6. Production read-only verification

SHA-256 recorded before acceptance for `paper.sqlite`, `forward.sqlite`, `meta.sqlite`,
`quantlab.duckdb`, papers `registry.sqlite`/`knowledge.sqlite`, research
`phase4_1/engine.sqlite`, `phase6/phase6.sqlite` and re-checked after all real acceptance,
scenario, plan/job and cancel runs: **all identical**. New files exist only under
`artifacts/web_agent/` (assistant DB, sandbox, isolated job dirs) and the new
`artifacts/paper/daily_observation/` (P0). Main web server on 8787 untouched.

## 7. Acceptance questions (28) — with strict distinction

Legend: **CODE** = implemented; **MOCK-TEST** = verified by synthetic/mock automated tests;
**REAL-AGENT** = real Claude Code CLI connected through the adapter; **REAL-TOOL** = real
local QuantLab tool executions recorded; **REAL-JOB** = real research engine job executed;
**REAL-DATA** = validated against real production read-only data; **GAP** = honest limitation.

| # | Question | Answer | Evidence class |
|---:|---|---|---|
| 1 | P0 daily factor observation fixed and running every trading day? | Yes; independent isolated path in pipeline step 12; 9 legitimate TRUE_PROSPECTIVE V3 observations for 2026-12-30 generated before 09:30 CST; MISSED_SIGNAL path tested; paper rebalance stays weekly | CODE, MOCK-TEST, REAL-DATA |
| 2 | Legacy P1 adj_factor + orders audited? | Yes (read-only); root cause and legal repair documented; 210 fills audited; -38,234.21 exact reconciliation; caveats stated | REAL-DATA |
| 3 | Real agent runtime connected? | Yes: Claude Code 2.1.358 via restricted tool-free stream-json; Codex 0.180.0 JSON exec verified incl. resume; OpenCode unavailable explicit | REAL-AGENT, MOCK-TEST |
| 4 | Adapter interface complete (discover/health/capabilities/session/send/stream/resume/cancel/status/close)? | Yes for all four adapters; no silent Mock fallback | CODE, MOCK-TEST, REAL-AGENT |
| 5 | Session manager states/resume/metrics/recovery? | Yes; sessions vs agent sessions/processes/jobs separated; resume across turns and server restart; crash recovery marks interrupted never success | CODE, MOCK-TEST, REAL-AGENT |
| 6 | Context builder types/trusted refetch/mode isolation? | 13 types; backend re-fetches; frontend values ignored; traversal rejected; mode mismatch rebuilt with warning; page change banner | CODE, MOCK-TEST |
| 7 | Tool registry full required list (47 tools)? | Yes: 9 account, 5 forward, 7 factor, 8 research, 5 papers, 7 data/ops, 6 research-exec; metadata for all | CODE, MOCK-TEST, REAL-TOOL |
| 8 | Any empty/stub tools? | No; all handlers read real local sources; real acceptance invoked 10 account/ops/audit tools and research validate/compile/submit | REAL-TOOL |
| 9 | Permission model enforced? | READ/ANALYZE/RESEARCH_WRITE only; SYSTEM_ADMIN not exposed; FORBIDDEN/unknown rejected; research writes require approval | CODE, MOCK-TEST |
| 10 | Job Center persistent queue + embedded worker? | Yes; SQLite queue, one embedded worker, heavy concurrency 1, job subprocesses; browser close independent | CODE, MOCK-TEST, REAL-JOB |
| 11 | Controlled cancellation kills subprocess groups? | Yes; real job RUNNING→CANCELLING→CANCELLED <1 s, 0 lingering processes; process-group kill unit-tested | REAL-JOB, MOCK-TEST |
| 12 | Retry / idempotency / restart recovery? | Yes; retry budget, idempotency keys, requeue recoverable / INTERRUPTED otherwise; tested | CODE, MOCK-TEST |
| 13 | Event store + SSE reconnect/replay/ordering? | Yes; monotonic sequence, dedupe, Last-Event-ID replay, heartbeat, coalesced deltas; SSE reconnect tested | CODE, MOCK-TEST |
| 14 | Notification Center in-app only/dedupe/action highlight? | Yes; 8 types, unread/action counts, all/unread, mark read/all, click navigate; no noisy success | CODE, MOCK-TEST, E2E |
| 15 | First-day PnL exact reconciliation through real assistant? | Yes: 7 strategy PnL sum -38,234.21 exactly; fees/valuation/abnormal/data warnings; 20 real tool calls; sanitized doc produced | REAL-AGENT, REAL-TOOL, REAL-DATA |
| 16 | Real multi-turn session + context/mode handling? | Yes: 3-turn real session with resume across restart; context attach/update/remove and mode isolation E2E | REAL-AGENT, E2E |
| 17 | Real tool query / PnL attribution? | Yes; attribution returned NO_PRIOR_DAY honestly; per-strategy PnL/fees/risk/positions/orders/data-quality real tools used | REAL-TOOL, REAL-DATA |
| 18 | Real historical research/backtest job isolated & within budget? | Yes; real Claude plan → approval → real engine job succeeded 9.22 s recorded wall; isolated output/lineage; 2 configs ≤30, memory/timing within budget | REAL-AGENT, REAL-JOB, REAL-DATA |
| 19 | Real job cancellation tested? | Yes (API cancel + real agent cancel scenario 14) | REAL-JOB, REAL-AGENT |
| 20 | WAITING_FOR_USER flow? | Yes; real Claude plan paused `WAITING_FOR_USER`; plan card Execute/Modify/Cancel; notification; DEMO job waiting banner; over-budget ack tested | REAL-AGENT, MOCK-TEST, E2E |
| 21 | Browser refresh + agent process crash recovery? | Yes; session/panel restored across refresh (E2E), interrupted session recovery marks FAILED with note, job restart recovery tested, real server restart preserved session+resume | MOCK-TEST, E2E, REAL-AGENT |
| 22 | Quick Query latency <500 ms? | Yes measured median 0.42 ms / max 1.87 ms on production metadata; ambiguous routed to agent | REAL-DATA |
| 23 | Agent cold/warm/background performance reported separately? | Yes; real numbers in `AGENT_PERFORMANCE.md` (cold first tool 2.6 s, first visible 63.9 s, e2e 86.1 s; plan 4.6 s; job 9.22 s); no fabricated latency | REAL-AGENT, REAL-JOB |
| 24 | Research protocol budget/validation/approval enforced? | Yes; deterministic spec gen → validate_spec_v2 → compile_spec_v2 → estimate; limits 30 configs/60 min/20GB/1 concurrency; over-budget requires ack (409 tested) | CODE, MOCK-TEST, REAL-JOB |
| 25 | Frontend complete (panel/workspace/job center/notifications/overview briefing/i18n/dark/context)? | Yes; 14 assistant E2E flows + 26 screenshots; main content shrinks no overlay; resize/persist/restore; deep links, plan focus, notification resolution, safe Markdown/DSML/citations, strategy names, DAG, collapse, 1440 history rail and mobile layouts verified post-review | E2E, VISUAL |
| 26 | Security tests (CSRF/origin/host/traversal/size/permissions)? | Yes; 401/403/413/405, cross-origin, bad Host, path traversal, tool permissions, arg validation, secret scrub, no bypass flags, path containment | MOCK-TEST |
| 27 | Full test suite & visual QA? | Current post-review: backend 595 passed/2 skipped (597 collected), ruff clean, frontend 50 passed, typecheck/lint 0 errors/build, Playwright 28/28, capture 26 unique/0 issues/28 checks; prior d5f59f0 acceptance was 580/42/24/21 | TESTS, VISUAL |
| 28 | Honest gaps/limitations? | Codex cannot fully disable built-in shell (read-only sandbox + empty cwd + protocol); Codex streams item-level; model selection limited to verified models; benchmark B001/B002 placeholder (not marked-to-market 12-30); attribution NO_PRIOR_DAY; 4 stale adj factors; 23 theoretical fills > day high; current data 12-30 pending/research exploratory; some scenario queries return no matches and are reported as gaps | GAP |


## 8. Post-review fixes (independent technical/security/acceptance review at d5f59f0)

Review verdict was FIX REQUIRED (0 P0, 2 P1, 12 P2). All P1s and concrete P2s were fixed:

* **P1-1 approval/budget bypass**: direct `POST /api/v1/jobs` now rejects `plan_id`
  (`409 plan_approval_required`); plan execution only happens through the approve endpoint,
  which atomically claims `WAITING_FOR_USER → APPROVING → EXECUTED` and validates the frozen
  spec server-side. `JobManager.submit_job`/`_execute` refuse unapproved plans
  (`PLAN_NOT_APPROVED`, never success). All BACKTEST/RESEARCH paths (direct spec_yaml,
  approved plan, internal callers) run `validate_spec_v2` + compile-based planned config
  count + `estimate_cost`; hard caps ≤30 configs, declared max ≤30, memory ≤20480 MB,
  `max_runtime_s` ≤3600 are rejected (`400 budget_cap_exceeded` / `runtime_cap_exceeded`);
  soft over-budget (e.g. heuristic >60 min) requires recorded explicit
  `budget_acknowledged=true` (409 `budget_ack_required` otherwise); job params/plan store the
  server estimate and ack. Regression tests cover unapproved plan, internal bypass,
  idempotent approval repeat, >30 configs, memory cap, runtime cap, over-budget ack, direct
  spec validation/estimate.
* **P1-2 daily observation**: index evaluation branch using `index_bars`; future payloads
  include `index_symbol/index_level/index_level_date/target_kind` and non-applicable
  cross-section semantics; future random observations freeze seeded permutation-position
  scores over the full eligible universe (same selection permutation, selected members
  unchanged); theoretical EW constant scores are explicitly non-evaluable for Rank IC;
  evaluation flags legacy constant payloads without rewriting them. Tests cover index
  evaluation (legacy-shaped and frozen-level payloads), unchanged payload bytes, random
  non-constant alignment, constant-score semantics.
* **P2 fixes**: (1) tool results to model now preserve nested dicts up to depth 12 and use a
  12,000-char smart compaction preserving totals/fee_summary/reconciliation/
  execution_audit/market_reference/citations (tested); (2) Playwright defaults to isolated
  port 8796 + fresh temp dirs + `reuseExistingServer:false`, DEMO test sessions/jobs/plans
  were removed from production `assistant.sqlite` (backup kept outside the repository,
  not committed) and the renamed real acceptance session title restored to
  “首日盈亏验收 2026-12-30”;
  (3) message `idempotency_key` enforced (JSON meta lookup, same turn/message replay, no
  duplicate messages; tested); (4) frontend SSE resumes from persisted last sequence,
  dedupes by sequence/event_id, does not resubscribe on status refreshes, and has a
  reconnect unit test; (5) distinct 11-job-timeline screenshot (timeline-panel element crop)
  — all 26 screenshots now unique; (6) doc counts/claims corrected (current: 16 backend
  assistant tests + 15 review regression tests, 10 assistant component tests + 1 SSE API
  test + 5 JobsPage tests, 50 Vitest, 28 E2E, 595 backend passed), real job wall 9.22 s (submit→complete 9.26 s, engine 8.55 s), all failed/retried
  scenario attempts disclosed (5 FAILED rows: s4×2, s5, s6, s7; s1/s3 early attempts remain READY with DSML output sanitized at render),
  text deltas are now actually coalesced (~400 chars/80 ms, not per token; historical
  acceptance events predate batching); (7) absolute `/Users/...` paths sanitized to
  `$HOME`/`~` across docs/skills; (8) Mock runtime restricted server-side to DEMO or
  explicit `QUANTLAB_ALLOW_MOCK_RUNTIME=1` test-only mode, UI disables Mock in non-DEMO;
  (9) cancel persists partial assistant text + stopped note in the message (tested with a
  fake streaming adapter); (10) `retry_job` clears old logs/artifacts for every job
  regardless of session (tested); (11) positions summary bug was already fixed after
  acceptance and is disclosed in the acceptance doc (stored evidence not rewritten);
  (12) `_json_body` enforces the 256 KiB limit while streaming chunks before reading the
  full body (tested with a fake chunked request).


## 9. Post-review visual/UX fixes (independent visual review at d5f59f0)

Independent visual/UX review returned FIX REQUIRED (0 P0, 11 P1, 11 P2). All P1s and
actionable P2s were fixed and re-verified in real Chrome:

* **Deep links & navigation**: workspace reads `?session_id=&plan_id=`, loads the target
  session, scrolls to and highlights the referenced plan; notification action links open
  the target workspace/session/plan; Job Detail “返回对话” returns to the session.
* **Notification lifecycle**: plan decisions (EXECUTE/MODIFY/CANCEL) and terminal job
  states resolve matching pending notifications (`resolved_at`, counts exclude resolved);
  the bell/panel shows a resolved state instead of a stale pending action highlight.
* **Overview & tables**: AI Briefing facts use a responsive grid with no truncation;
  Markdown/analysis tables are nowrap inside horizontally scrollable wrappers; KPI grids
  auto-fit; strategy display names are business names in zh/en with canonical IDs
  secondary/tooltip (Overview, Paper, Account Detail, job/plan summaries).
* **Context & prompts**: page-change banner only appears on real context type/entity
  change; context names localized (e.g. account D001 → readable label); Papers quick
  prompts no longer misrouted (`/papers` checked before `/paper`).
* **Safety/rendering**: DSML/XML pseudo tool-request blocks are stripped from stored,
  streamed and rendered assistant text with an explicit hidden-output notice; `tc_`
  citation tokens jump to and highlight the matching tool card; Markdown tables scroll
  safely.
* **Job Center**: DAG panel renders the real schema (`dag.nodes`, `dag.order`, category
  counts, `n_nodes` fallback, data version); step/event names localized; running-state
  detail captured; waiting banner wraps within 390 px (fixes 78 px mobile overflow);
  count cards auto-fit; mobile scroll hint; progress 0 bar aligned; waiting states styled
  as warnings.
* **Assistant UI & responsive**: panel collapses to a 48 px rail and restores; mobile
  workspace puts chat first with composer reachable; notification popover fits 390 px;
  streaming shows one localized status row with no raw progress codes and no duplicate
  placeholder; quick prompts scroll horizontally; failed/error bubbles expose localized
  details; compact toolbar.
* **Mock/DEMO**: server-side Mock restriction to DEMO or explicit test env; Mock preserves
  requested language across tool-result rounds and answers in English with a Markdown
  table when asked in English; DEMO fixtures are clearly labelled synthetic.
* **Capture & docs**: `capture_phase83.mjs` rewritten with assertions, overflow checks,
  unique-hash check and 26 distinct shots across 1440/1920/1280/390 in light/dark zh/en;
  seeded synthetic DEMO job fixtures via `scripts/seed_phase83_capture_demo.py`; capture
  result **26 screenshots (26 unique), issues=0, failedChecks=0, 28/28 checks**;
  `PHASE8_3_GALLERY.md` rewritten; no raw production holdings/private paths.

Final verification (post-fix): `uv run pytest -q` → **594 passed, 2 skipped**
(596 collected) at round 1; after round 2 see §10 (**595 passed, 2 skipped**, 597
collected). `uv run ruff check .` clean; frontend typecheck pass, lint 0 errors / 84
warnings, `npm test` **50 passed** (11 files), `npm run build` pass; Playwright
`npx playwright test` **28 passed** (14 existing + 14 assistant); capture **26 unique,
issues=0, 28/28 checks**; production paper/forward/papers/research DBs hash-unchanged;
`data/meta.sqlite` and `data/quantlab.duckdb` were touched at 10:38 CST by a separate
process (not by this worker, not restored); production web server on 8787 untouched.


## 10. Round-2 visual review fixes (post-7fb4f4e)

Independent round-2 visual review at `7fb4f4e` returned FIX REQUIRED with 1 remaining
P1 (partial DSML fix), 6 new P2s and one doc-count note. All were addressed without
modifying production data, acceptance sessions or the production assistant DB:

* **P1-R1 stray DSML closing tag**: backend `strip_tool_markup` now strips standalone /
  unpaired `<...DSML...>` tokens (including full-width `｜` bars) after block cleanup;
  frontend `sanitizeAssistantMarkdown` applies the same standalone-tag stripping. Legacy
  payloads from `ses_0a9b99e636da4772` (and paired sessions) render only the hidden-output
  notice; message previews are sanitized at read time (no stored-message rewrite). Tests
  cover the exact stray payload in backend message/preview and Vitest.
* **P2-N1 DAG stages**: `formatDagStage` renders object-shaped real plan stages as
  `stage: OK · N nodes / ops / datasets / steps` (no `[object Object]`); seeded DEMO DAG
  uses the same object shape; JobsPage test + capture check added.
* **P2-N2 KPI truncation**: Paper list uses `kpi-auto-grid`; KPI grid is a container
  query lowering value font by container width (16px ≤1320px, 14.5px ≤860px) with
  176px min columns, so values stay untruncated at 1920 Overview with panel open and
  Paper 1440 with panel open (capture 19 check plus real-Chrome measurements).
* **P2-N3 legacy notification/message status**: `list_notifications` derives effective
  `resolved`/non-action state and reworded body for legacy plan notifications whose
  linked plan is already EXECUTED/MODIFIED/CANCELLED, **without writing the DB**; UI uses
  neutral type/status badges for resolved items (e.g. 计划确认 · 已处理) and excludes
  resolved items from unread; legacy WAITING_FOR_USER message headers show the decided
  plan badge instead of 等待你的操作. Backend test verifies DB bytes/columns unchanged.
* **P2-N4 narrow topbar**: removed the CSS rule hiding the language button on ≤480px;
  language toggle stays visible as an icon (text ≥450px) and clickable at 390px; mode
  select keeps a 132px max with ellipsis and full `FORWARD_PAPER` fits (measured
  93.8px text vs 128px client); gap reduced to keep document overflow 0. E2E 28 + capture
  assertions cover language toggle, mode fit and overflow.
* **P2-N5 workspace history rail**: at ≥1360px the workspace grid shows a 238px history
  rail beside chat (right status rail remains ≥1536px); history is above the fold at
  1440 (top ~198px), while <1360px retains chat-first mobile ordering. E2E 28 + capture
  check added.
* **P2-N6 screenshots/gallery**: 10-job-detail is now a full-page capture showing all
  stage and node pills; 08-assistant-fullscreen shows the 1440 history rail + chat and
  captions state the right rail is ≥1536px; 19 shows untruncated KPIs with a capture
  assertion. Recapture: **26 screenshots (26 unique), issues=0, failedChecks=0,
  28/28 checks**; gallery captions updated.
* **Minor doc count**: scenario doc corrected to **5 FAILED rows** (s4×2, s5, s6, s7);
  s1/s3 early attempts remain READY with DSML sanitized at render.

Round-2 verification: `uv run pytest -q` → **595 passed, 2 skipped** (597 collected;
16 assistant + 15 review-fix tests); `uv run ruff check .` clean; frontend
`npm run typecheck` pass, `npm run lint` 0 errors / 84 warnings, `npm test` **50 passed**
(11 files), `npm run build` pass; Playwright `npx playwright test` **28 passed**
(14 existing + 14 assistant); DEMO visual capture **26 screenshots (26 unique),
issues=0, failedChecks=0, 28/28 checks**; production paper/forward/papers/research DBs
hash-unchanged; production assistant DB untouched (read-only derivation); production
web server on 8787 untouched.
