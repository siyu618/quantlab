# Phase 8.3 Results — AI Research Assistant & Job Center

Date: 2026-12-31 (Asia/Shanghai). Branch `siyu618/phase8-3-ai-research-assistant`, base
`main` e2c70e7. Production web server on 8787 and production data/DBs were not modified;
assistant runtime writes only new isolated files under `artifacts/web_agent/`.

## 1. Delivered artifacts

| Area | Location |
|---|---|
| Step 1 corrections / audit | `docs/PHASE8_CORRECTIONS.md`, `docs/AGENT_RUNTIME_AUDIT.md`, `src/quantlab/paper/daily_observation.py`, pipeline step 12 hook, CLI `forward daily-*` |
| Backend execution layer | `src/quantlab/assistant/` (`store`, `security`, `runtime`, `context`, `tools`, `events`, `notifications`, `jobs`, `job_exec`, `research_spec`, `service`), `src/quantlab/web/routers/assistant.py`, `app.py` separate execution layer, `config.py` runtime_dir |
| CLI | `agent doctor`, `jobs list`, `jobs status [job_id]`, `forward daily-generate|daily-evaluate|daily-status`, `web doctor` unchanged |
| Frontend | `web/src/api/assistant.ts`, `state/AssistantState.tsx`, `components/{Markdown,AssistantChat,AssistantPanel,NotificationsBell,AIBriefing}.tsx`, `pages/{JobsPage,AssistantWorkspacePage}.tsx`, Layout/App/Overview/styles/i18n updates |
| Tests | `tests/unit/test_phase8_3_assistant.py` (17 tests), `web/src/components/assistant.test.tsx` (6), `web/src/pages/JobsPage.test.tsx` (3), `web/e2e/assistant.spec.ts` (10 E2E), `scripts/benchmark_phase83.py` |
| Acceptance evidence | `docs/acceptance/first_day_pnl_analysis.md`, `first_day_pnl_tool_calls.json`, `natural_language_scenarios.md` |
| Visual QA | `docs/screenshots/phase8_3/` (21 PNGs + `_capture_report.json`), `docs/PHASE8_3_GALLERY.md` |
| Docs | `PHASE8_3_DESIGN.md`, `PHASE8_3_PROGRESS.md`, `PHASE8_3_RESULTS.md`, `PHASE8_3_REVIEW.md`, `PHASE8_3_GALLERY.md`, `AGENT_RUNTIME_AUDIT.md`, `AGENT_ADAPTERS.md`, `AGENT_GATEWAY.md`, `AGENT_CONTEXT.md`, `AGENT_TOOLS.md`, `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`, `AGENT_PERFORMANCE.md`, `AI_ASSISTANT_USER_GUIDE.md`, skill `skills/quant-ai-assistant/`; README/AGENTS/CLAUDE updated |

## 2. Step 1 legacy corrections (summary)

* **P0 daily observation**: added independent daily full-cross-section factor observation
  (isolated `artifacts/paper/daily_observation/`, data cutoff/version/code version, full
  eligible universe 5,028 symbols, frozen scores, v3 two-phase proof, MISSED_SIGNAL never
  backfilled). On 2026-12-31 **09:14 CST** (before 09:30 open) it legitimately generated
  **9 TRUE_PROSPECTIVE / PERSISTENCE_CONFIRMED_V3** observations for signal 2026-12-30
  (target 2026-12-31 09:30 CST, `persistence_confirmed_at` 01:14:24–25Z), data_version
  `dv_5d0a2d11d41b`. Legacy 9 2026-12-29 predictions untouched; steps 13/14 remain
  `SKIPPED_NOT_REBALANCE_DAY`. Caveat: the 4 symbols with stale adj factors appear in the
  frozen cross-section with stale adj close (documented in `PHASE8_CORRECTIONS.md`).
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
real Phase 4.1 engine subprocess **SUCCEEDED** in 10.6 s in isolated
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
| Visual capture | 21 screenshots, `overflowX=0` on all |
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
rounds); research plan 4.6 s (1 tool); real engine job 10.6 s; DEMO job ~0.2–0.3 s.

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
| 18 | Real historical research/backtest job isolated & within budget? | Yes; real Claude plan → approval → real engine job succeeded 10.6 s; isolated output/lineage; 2 configs ≤30, memory/timing within budget | REAL-AGENT, REAL-JOB, REAL-DATA |
| 19 | Real job cancellation tested? | Yes (API cancel + real agent cancel scenario 14) | REAL-JOB, REAL-AGENT |
| 20 | WAITING_FOR_USER flow? | Yes; real Claude plan paused `WAITING_FOR_USER`; plan card Execute/Modify/Cancel; notification; DEMO job waiting banner; over-budget ack tested | REAL-AGENT, MOCK-TEST, E2E |
| 21 | Browser refresh + agent process crash recovery? | Yes; session/panel restored across refresh (E2E), interrupted session recovery marks FAILED with note, job restart recovery tested, real server restart preserved session+resume | MOCK-TEST, E2E, REAL-AGENT |
| 22 | Quick Query latency <500 ms? | Yes measured median 0.42 ms / max 1.87 ms on production metadata; ambiguous routed to agent | REAL-DATA |
| 23 | Agent cold/warm/background performance reported separately? | Yes; real numbers in `AGENT_PERFORMANCE.md` (cold first tool 2.6 s, first visible 63.9 s, e2e 86.1 s; plan 4.6 s; job 10.6 s); no fabricated latency | REAL-AGENT, REAL-JOB |
| 24 | Research protocol budget/validation/approval enforced? | Yes; deterministic spec gen → validate_spec_v2 → compile_spec_v2 → estimate; limits 30 configs/60 min/20GB/1 concurrency; over-budget requires ack (409 tested) | CODE, MOCK-TEST, REAL-JOB |
| 25 | Frontend complete (panel/workspace/job center/notifications/overview briefing/i18n/dark/context)? | Yes; 10 E2E flows + 21 screenshots; main content shrinks no overlay; resize/persist/restore | E2E, VISUAL |
| 26 | Security tests (CSRF/origin/host/traversal/size/permissions)? | Yes; 401/403/413/405, cross-origin, bad Host, path traversal, tool permissions, arg validation, secret scrub, no bypass flags, path containment | MOCK-TEST |
| 27 | Full test suite & visual QA? | Backend 580 passed/2 skipped, ruff clean, frontend 42 passed, typecheck/lint 0 errors/build, Playwright 24/24; 2 visual review rounds with fixes and 0 final overflow | TESTS, VISUAL |
| 28 | Honest gaps/limitations? | Codex cannot fully disable built-in shell (read-only sandbox + empty cwd + protocol); Codex streams item-level; model selection limited to verified models; benchmark B001/B002 placeholder (not marked-to-market 12-30); attribution NO_PRIOR_DAY; 4 stale adj factors; 23 theoretical fills > day high; current data 12-30 pending/research exploratory; some scenario queries return no matches and are reported as gaps | GAP |
