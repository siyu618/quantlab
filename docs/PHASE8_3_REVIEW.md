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

## 6. Test & verification evidence

* Backend: `uv run pytest` → **580 passed, 2 skipped** (live tests skipped as configured);
  `uv run ruff check .` clean.
* Frontend: `npm run typecheck` pass; `npm run lint` 0 errors (warnings only); `npm test` 42
  passed; `npm run build` pass.
* E2E: `npx playwright test` **24 passed** (14 existing Phase 8 + 10 assistant flows).
* Real acceptance: first-day PnL 3 turns / 20 tool calls / exact -38,234.21; real engine job
  10.6 s succeeded with artifacts; real cancel; scenarios 1–15; 8 production DB hashes
  unchanged; 09:14 CST daily observation 9 TRUE_PROSPECTIVE V3.
