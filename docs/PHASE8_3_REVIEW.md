# Phase 8.3 Review — Technical, Security, Data-Honesty & Visual

Date: 2026-12-31. Reviewers: implementation worker self-review + two independent visual
review rounds over real-browser screenshots; automated test evidence.

## 1. Scope reviewed

* Backend: `src/quantlab/assistant/*`, `web/routers/assistant.py`, `app.py`, CLI additions,
  `paper/daily_observation.py`, pipeline step 12 hook.
* Frontend: Assistant panel/workspace/Job Center/Notification bell/AI briefing, Markdown
  renderer, state/SSE handling, i18n, dark mode, styles.
* Data honesty: first-day PnL acceptance, index market reference, attribution, benchmark
  placeholder, daily observation P0, P1 adj_factor and order audit.
* Security: auth bootstrap, CSRF, Host/Origin, size limit, tool permissions/validation,
  subprocess isolation/cancel, artifact path containment, secret scrubbing, markdown safety.

## 2. Independent technical review findings (issues found → fixed)

| # | Finding | Severity | Resolution / evidence |
|---|---|---|---|
| T1 | Session status was set `READY` before runtime availability check, allowing a race where an unavailable runtime appeared READY | important | Removed premature update; unavailable branch sets `FAILED` + explicit `RUNTIME_UNAVAILABLE`; unit test `test_runtime_unavailable...` |
| T2 | `AssistantStore.execute()` returned `lastrowid` for UPDATE (0) so the job worker skipped claimed jobs (`STARTING` forever) | important | Return `rowcount` for UPDATE/DELETE; real DEMO + real engine jobs and cancel verified |
| T3 | Circular import when importing `quantlab.assistant.service` directly (`quantlab.web.__init__` eagerly imported app) | important | `quantlab.web` now lazy-exposes `create_app`; tests + `python -c` import verified |
| T4 | `create_app()` created `artifacts/web_agent` eagerly, breaking existing read-only hash-invariance test | important | AssistantService is lazy; only startup handler / first execution API initializes runtime dir; existing Phase 8 tests pass |
| T5 | Real model backend emitted XML/DSML-style tool calls and nested `arguments` wrappers; some rounds errored `unknown argument 'arguments'` and looped to max rounds | important | Strict XML/DSML fallback parser (only whitelisted tool schema), nested `arguments`/aliases normalization, stronger prompt efficiency guidance, 20-round cap with honest failure; rerun scenarios succeeded |
| T6 | `codex exec resume` rejected `--sandbox/-C` used by new-session args | important | Adapter uses `codex exec resume <id> --json -c sandbox_mode="read-only" -c approval_policy="never" -` (verified with remembered-number resume) |
| T7 | Real follow-up exposed no tool access to index bars, so CSI500 comparison initially reported as gap | important | Added deterministic `market_reference` (000905/000300/932000 open/close/prev close returns from local `index_bars`) to account/performance/compare tools; real turn 3 retrieved CSI500 numbers with citations |
| T8 | Execution audit min-cash included benchmark accounts (cash 0), and attribution ALL mapping missed first-day PnL | minor | Restricted to PAPER accounts; fallback to account daily PnL when attribution `NO_PRIOR_DAY` |
| T9 | Demo `WAITING_FOR_USER` job progress jumped to 100% | minor | `job_exec` no longer forces 1.0 on waiting; manager handles `WAITING_FOR_USER` result explicitly; screenshot shows 40% + waiting banner |
| T10 | Session crash recovery not implemented for leftover active turns | important | `recover_interrupted_sessions()` marks FAILED/CANCELLED, message ERROR + note, emits events, tested; jobs have separate recovery |
| T11 | Job Center table/list stale after navigation when panel kept open covering notification dropdown | minor | Topbar z-index raised above panel; assistant shift applies to main content only; job screenshots recaptured cleanly |
| T12 | Mock keyword matching looked at tool catalog and answered wrong tool for backtest prompt | minor | Mock matches user-message segment only; plan flow works in DEMO/tests |

Residual technical risks (accepted & documented):
* Real model quality/formatting varies (local backend `deepseek-reasoner`); parser and
  argument coercion are defensive but models may still make redundant tool calls within the
  20-round cap. All tool calls are local, validated and audited.
* Codex built-in shell cannot be fully disabled via CLI flag; mitigation is empty read-only
  sandbox + no approval bypass + structured protocol.
* Job memory budget (20 GB) is advisory/plan-level; engine peak RSS is reported when
  available, no OS cgroup enforcement.
* Session idle TTL cleanup is soft (`EXPIRED` status) rather than deleting history; no
  unbounded process spawning (max 2 agent turns, 1 heavy worker).

## 3. Security review

Verified by tests and code inspection:
* Existing GET API unchanged → 405 `read_only_violation` for non-safe methods; execution
  routes hidden from read-only OpenAPI.
* Local session HMAC token (secret `0600`, not in DB/logs), HttpOnly SameSite=Strict cookie,
  CSRF required on all writes (401 missing auth, 403 bad CSRF/cross-origin/bad Host,
  413 oversized body).
* No arbitrary SQL/shell/file endpoints; 47 whitelisted tools; unknown tools rejected and
  audited; `SYSTEM_ADMIN` not exposed; `FORBIDDEN` tools absent; argument schema strict.
* CLI sandboxes: empty isolated cwd, process groups, timeouts, no permission bypass flags
  (unit assertion), cancellation kills group. Artifact download confined by job+artifact id
  and resolved path containment; HTML served as attachment with sandbox CSP.
* Untrusted content: sanitizer strips active HTML/js URLs/control chars/paths; markdown
  rendered as React nodes (no raw HTML injection; KaTeX `trust:false`; links restricted);
  prompt treats data as untrusted; secrets scrubbed before persistence.
* Data minimisation: model sees compact sanitized context + bounded tool results; no raw
  holdings/orders/ticker lists; raw data stays local.

## 4. Data honesty review

* First-day PnL exact reconciliation (-38,234.21) from real tools, not model math. Caveats
  explicitly reported: attribution `NO_PRIOR_DAY`, benchmark B001/B002 placeholder 0 (not
  marked-to-market), 23 theoretical fills above day high, 4 stale adj factors, `index_bars`
  STALE at step 2 (later updated), theoretical-open 100% filled ≠ real fillability.
* CSI500 reference is computed from local index_bars and labelled open→close vs
  prev-close→close; page `relative_csi500_return` explicitly called not a real excess return.
* Daily factor observation for 2026-12-30 generated legitimately at 09:14 CST before open;
  no backfill if missed; MISSED_SIGNAL tested. Legacy 9 predictions/forward ledger untouched.
* Research jobs: EXPLORATORY label, isolated dir, no memory-node writes, no paper/forward
  modification; production DB SHA-256 hashes identical before/after real acceptance.
* Scenario gaps (MAX/ivol not literal registry factors, 318% not retrievable via generic
  search, no precomputed paper feasibility plan, no resumable blocked research) reported
  honestly as gaps.

## 5. Visual review — two independent rounds

**Round 1** (21 screenshots captured at 1440×900, 1920×1080, 1280×800, 390×844; DEMO
synthetic; automated overflow check):
* Found overflow: fullscreen `/assistant` `overflowX=515` (unwrapped timings JSON + long plan
  cost text), job detail/waiting `overflowX=48` (raw resource JSON + topbar with long
  breadcrumb when panel open), factor context `overflowX=44` (topbar), narrow 390px
  `overflowX=58` (topbar items + code/markdown width).
* Visual issues: plan card cost-model text broke awkwardly into narrow columns; wait job
  progress showed 100%; job detail resource JSON raw/clipped; topbar shrank with assistant
  offset causing hidden buttons; DEMO panel showed Claude Code selected while backend would
  create a Mock session; plan card screenshot clipped at top.
* Fixes: markdown `overflow-wrap:anywhere`/min-width 0/panel overflow guards; PlanCard
  min-width/wrap + full-width cost row; formatted session timings and job resources with
  break-all; topbar not shrunk (panel starts below DataModeBar at 82px; main content alone
  shifts ≥1280px); narrower breadcrumb max width; responsive topbar padding/select at ≤430px;
  status glyphs/variants for new states; waiting job progress fix; DEMO default agent now
  Mock; capture scrolls plan card to top and closes panel for clean Job Center shots.
* Re-capture after fixes: **21 screenshots, issues=0** (`_capture_report.json`).

**Round 2** (re-inspection of updated images: 02 panel open, 06 plan, 08 fullscreen, 10 job
detail, 13 waiting job, 14 notifications, 17 dark, 18 English, 22 narrow):
* Confirmed: panel does not block main content (main shrunk, no overlay on desktop); tables
  and markdown scroll inside cards without page overflow; plan card validation/budget/limits
  visible and buttons accessible; waiting-for-user job banner + 40% progress + notification
  highlighted; fullscreen workspace 3-column layout fits; dark/English complete; narrow
  drawer full width with close button; notification center readable with action highlight.
* Remaining cosmetic observations (non-blocking): plan card can start above the visible
  chat scroll position because chat auto-scrolls to bottom (user can scroll; capture now
  scrolls card to top); English mock demo answer text is Chinese because Mock is a synthetic
  fixture (clearly labelled); long job titles truncate with tooltip/subtitle.

## 6. Test & verification evidence (acceptance snapshot at d5f59f0)

* Backend: `uv run pytest` → **580 passed, 2 skipped** (live tests skipped as configured);
  `uv run ruff check .` clean.
* Frontend: `npm run typecheck` pass; `npm run lint` 0 errors (warnings only); `npm test` 42
  passed; `npm run build` pass.
* E2E: `npx playwright test` **24 passed** (14 existing Phase 8 + 10 assistant flows).
* Real acceptance: first-day PnL 3 turns / 20 tool calls / exact -38,234.21; real engine job
  10.6 s succeeded with artifacts; real cancel; scenarios 1–15; 8 production DB hashes
  unchanged; 09:14 CST daily observation 9 TRUE_PROSPECTIVE V3.


## 7. Independent technical/security/acceptance review response (post-d5f59f0)

An independent review at `d5f59f0` returned **FIX REQUIRED** (0 P0, 2 P1, 12 P2) with an independent review report (not
committed). All P1s and concrete P2s were addressed; see
`docs/PHASE8_3_RESULTS.md` §8 for the detailed fix list and regression tests.

* **P1-1** direct `/jobs` plan/budget bypass fixed: `plan_id` rejected on direct POST
  (409 `plan_approval_required`), atomic plan approval (`WAITING_FOR_USER → APPROVING →
  EXECUTED`), `JobManager` defense-in-depth (`PLAN_NOT_APPROVED` if enqueued unapproved),
  server-side spec validation/compile/estimate on all BACKTEST/RESEARCH paths, hard caps
  (30 configs, 20480 MB memory, 3600 s runtime) and recorded soft-budget acknowledgement.
  Tests: `tests/unit/test_phase8_3_review_fixes.py` (unapproved plan, pre-inserted unapproved
  job, >30 configs, memory, runtime, ack flow, direct spec).
* **P1-2** daily observation: index `index_bars` evaluation branch; future payloads include
  index level/symbol and semantics; random full-universe permutation scores; EW/index
  constant-score Rank IC explicitly non-evaluable; legacy constant payloads flagged and
  immutable payload bytes verified unchanged. Tests included.
* **P2**: tool result depth/truncation compaction preserving key numerics (tested);
  isolated Playwright config (port 8796, fresh temp dirs, no server reuse) and cleanup of
  DEMO test rows from production `assistant.sqlite` (backup kept outside the repository,
  not committed; real session title restored; real acceptance
  sessions/jobs/plans/notifications intact); message idempotency; frontend SSE seq dedupe +
  Last-Event-ID reconnect (Vitest test); distinct 11-job-timeline screenshot; doc counts
  (16 assistant tests, 10 assistant component tests, 9.22 s job wall) and retry disclosure;
  absolute paths sanitized; Mock restricted to DEMO/explicit test env; cancel persists
  partial text; retry clears logs/artifacts for all jobs; streaming request-size limit;
  positions summary defect disclosed (stored evidence not rewritten).

Residual disclosed limitations remain those in §2/§4 plus the immutable historical
2026-12-30 daily observation caveats (csi500 payload empty/unevaluable until index_bars
evaluation runs when matured; old EW/random constant scores) and Codex sandbox/protocol
caveats.


## 8. Independent visual/UX review response (post-d5f59f0)

An independent visual/UX review at `d5f59f0` returned **FIX REQUIRED** (0 P0, 11 P1,
11 P2). All P1s and actionable P2s were addressed; `docs/PHASE8_3_RESULTS.md` §9 lists
the implementation details.

| # | Visual review finding | Resolution / evidence |
|---|---|---|
| V1 (P1) | Notification/deep links did not open the target workspace session/plan; job back-to-chat lost the session | `?session_id=&plan_id=` deep links load session and focus+highlight plan; notification links navigate to workspace; job back link returns to session; E2E 25 |
| V2 (P1) | Action notifications stayed pending after plan decision | plan/job resolution updates `resolved_at`; counts exclude resolved; UI shows resolved; unit test + E2E 26 |
| V3 (P1) | AI Briefing facts truncated (`2026-1…`, `¥6,961,…`) | responsive `.ai-facts-grid`, values nowrap/labels wrap, no truncation; capture check at 1440 |
| V4 (P1) | PnL/analysis tables wrapped into unreadable columns | `nowrap` + horizontally scrollable `.md-table-wrap`; Markdown test + capture 05 |
| V5 (P1) | False context-change banner after attaching/opening same page context | `contextsEquivalent` compares real type/entity; banner only on actual change; unit test + E2E/capture checks |
| V6 (P1) | Papers quick prompts missed (`/paper` matched before `/papers`) | ordered matching; unit test `quickPromptsFor`; E2E 27 |
| V7 (P1) | Raw strategy IDs (`reversal_20`, aligned_… ) shown to users | central zh/en business-name map (`lib/strategies.ts`); ID secondary/tooltip; unit test + E2E 27 |
| V8 (P1) | Raw DSML/XML pseudo-tool markup rendered in answers/history | server-side + client-side `strip_tool_markup`/`sanitize_assistant_content` with hidden-output notice; unit tests (backend + Vitest) |
| V9 (P1) | Job Detail DAG panel empty for real plan schema | DAG renders `dag.nodes`, `dag.order`/topological order, category counts, `n_nodes` fallback, data version; seed fixture + JobsPage test + capture 10 |
| V10 (P1) | Screenshots mismatched/inaccurate/duplicated (plan actions not visible, timeline duplicate, dense job views) | capture script rewritten with assertions; seeded synthetic DEMO job fixtures; 26 unique hashes, 26/26 distinct, timeline element crop validated; gallery rewritten |
| V11 (P1) | Mobile notification popover overflowed 390 px | `.notif-panel-mobile` fixed within viewport; capture bounding-box check + E2E 27 |
| P2 | Density/toolbar, mobile workspace layout, KPI truncation, streaming duplicate/raw codes, job step/event localization and states, panel collapse, error details, topbar narrow width, citation links, English Mock persistence | compact toolbar; workspace chat-first mobile layout with composer reachable; KPI auto-fit grid; single localized streaming status row; localized job step/event names, running-state capture and count auto-fit; 48 px collapse rail; localized error details; narrow topbar select; clickable `tc_` citation → tool-card highlight; Mock language cache + English table; E2E/Vitest/capture evidence |

Final post-review verification: backend **595 passed / 2 skipped** (597 collected),
ruff clean; frontend typecheck pass, lint **0 errors / 84 warnings**, Vitest **50 passed**
(11 files), build pass; Playwright **28 passed** (14 existing + 14 assistant); capture
**26 screenshots (26 unique), issues=0, failedChecks=0, 28/28 checks**; production
paper/forward/papers/research DBs hash-unchanged; `data/meta.sqlite` and
`data/quantlab.duckdb` were touched at 10:38 CST by a separate process (not by this
worker, not restored); production server on 8787 untouched.


## 9. Round-2 independent visual review response (post-7fb4f4e)

Round-2 review returned **FIX REQUIRED** (0 P0, 1 remaining P1, 6 new P2s, 1 doc count
note); technical round-2 passed with the doc-count note. All items were fixed without
modifying production data, acceptance sessions or the production assistant DB.

| # | Finding | Resolution / evidence |
|---|---|---|
| P1-R1 | Stray unpaired `</｜｜DSML｜｜ calls>` rendered in legacy `ses_0a9b99e636da4772` and its history preview | `strip_tool_markup` and frontend `sanitizeAssistantMarkdown` now remove standalone/unpaired `<...DSML...>` tags incl. full-width bars before deciding the hidden-output notice; previews sanitized at read time; backend exact-payload message+preview test and Vitest test added |
| P2-N1 | Real DAG `stages` objects rendered `[object Object]` ×8 | `formatDagStage` renders `stage: OK · N nodes/ops/datasets/steps`; seeded DEMO DAG uses object shape; JobsPage test + capture check |
| P2-N2 | KPI truncation at 1920 Overview panel-open and Paper 1440 panel-open | Paper grid switched to `kpi-auto-grid`; container-query value font (`16px` ≤1320px, `14.5px` ≤860px) and 176px min column; real-Chrome measurements + capture 19 check |
| P2-N3 | Legacy read EXECUTED-plan notification kept orange action badge/pending body; resolved item kept orange type badge; legacy message header showed 等待你的操作 | read-time `_effective_row` derives resolved/reworded body for legacy rows without DB write; resolved badges neutral (计划确认 · 已处理); legacy WAITING_FOR_USER header shows decided badge; backend DB-unchanged test + capture 14 |
| P2-N4 | 390px topbar hid language toggle; FORWARD_PAPER clipped | Removed hiding rule; icon-only language toggle stays visible/clickable at 390; mode select fits FORWARD_PAPER (93.8px text vs 128px client), gap tightened for 0 overflow; E2E 28 + capture assertions |
| P2-N5 | 1440 workspace history below fold | ≥1360px shows 238px history rail beside chat (top ~198px), right status rail remains ≥1536; E2E 28 + capture check |
| P2-N6 | Screenshot 10 node pills / 08 rail below fold; 19 truncated KPI; captions overclaimed | 10 is full-page (stage+node pills), 08 shows history rail + chat with accurate caption, 19 recaptured with untruncated KPI and assertion; gallery rewritten |
| Doc count | Scenario doc claimed 6 failed attempt sessions | corrected to 5 FAILED rows (s4×2, s5, s6, s7); s1/s3 early READY attempts noted as DSML sanitized at render |

Round-2 verification: pytest **595 passed / 2 skipped** (597 collected), ruff clean;
frontend typecheck pass, lint 0 errors / 84 warnings, Vitest **50 passed**, build pass;
Playwright **28 passed** (14 existing + 14 assistant); capture **26 unique, issues=0,
failedChecks=0, 28/28 checks**; production paper/forward/papers/research DBs
hash-unchanged; production assistant DB untouched; production 8787 untouched.

## 10. Round-3 independent visual re-review (at 9001082) — PASS

Round-3 re-review of `9001082` returned **PASS**: P0=0, remaining P1=0, new issues=0.
P1-R1 FIXED (legacy `ses_0a9b99e636da4772` panel and workspace history/preview show no raw
DSML markup; clean hidden-output notice); DAG stage list readable (no `[object Object]`,
19 nodes/27 badges intact); zero KPI truncation at Overview 1920 open and Paper 1440 open;
legacy EXECUTED-plan notification resolved/neutral (`resolved=true`, unread 0); 390px
language toggle and FORWARD_PAPER mode readable with no overflow; 1440 workspace history
rail 238px beside chat 934px with visible input; gallery screenshots/captions 08/10/19
accurate; 26 unique PNG hashes, 28/28 capture checks, no private paths/tokens, no
console/page/HTTP errors. Technical round-2 at `7fb4f4e` also returned PASS (0 P0/P1; all
prior P1/P2 FIXED except a minor scenario-count note corrected in `9001082`). Coordinator
merged `9001082` to `main`, reran full verification on merged main: ruff clean, pytest
**595 passed / 2 skipped**, frontend typecheck, Vitest **50 passed**, lint 0 errors (84
warnings), production build passed; restarted local read-only server on 8787 from main.
