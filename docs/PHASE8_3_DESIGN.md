# Phase 8.3 Design — AI Research Assistant & Job Center

Branch: `siyu618/phase8-3-ai-research-assistant` (base `main` e2c70e7). Date: 2026-12-31.
This phase extends the read-only Phase 8 web workspace with an authenticated local
execution layer: AI Assistant (panel + workspace), Agent Gateway, Context Builder, Tool
Registry, persistent Job Center, Event Store/SSE and Notification Center.

## 1. Goals & non-goals

**Goals**
* A local, auditable AI research assistant that answers quantitative questions using real
  QuantLab local tools (never fabricated numbers), supports multiple real agent runtimes
  (Claude Code / Codex CLI), and can propose → validate → compile → execute controlled
  historical research/backtest jobs in isolated directories.
* Job Center with persistent queue, live progress, cancellation, retry, restart recovery.
* Strict security: local session auth + CSRF, Host/Origin checks, request limits, no
  arbitrary SQL/shell/file path, tool allowlist, untrusted content sanitization, isolated
  process groups.
* Preserve the existing Phase 8 read-only GET API and UI behaviour byte-for-byte in intent.

**Non-goals / explicitly not done**
* No real broker integration, no real-money orders, no live trading.
* No permanent launchd/cron/system services installed; no timers installed.
* No raw holdings/orders/ticker lists sent to external models by default.
* No arbitrary shell/SQL/file tools exposed to models; no permission bypass flags.
* No hidden chain-of-thought display; only real events/progress.
* Mock runtime is DEMO/tests only and never a silent fallback.
* No historical (2016–2025 / loaded 2026) result claimed as true out-of-sample.

## 2. Architecture

```
Browser (React 18, Phase 8 design language)
  ├─ Topbar: AI Assistant button (Cmd/Ctrl+J), Notification bell
  ├─ Right non-modal resizable Assistant Panel (shrinks main content ≥1280, drawer <1280)
  ├─ /assistant fullscreen workspace (history + chat + agent/session info)
  ├─ /jobs Job Center list/detail (progress, timeline, logs, tool calls, DAG, artifacts)
  └─ Overview AI Research Briefing
        │  fetch (cookie + X-QuantLab-CSRF; SSE EventSource for events)
        ▼
FastAPI execution layer (hidden from read-only OpenAPI)
  ├─ /api/v1/auth/bootstrap              (signed local session cookie + CSRF)
  ├─ /api/v1/assistant/*                 (agents, tools, quick-query, context,
  │                                       sessions/messages/stop/regenerate/events SSE,
  │                                       research plans approve/modify/cancel, metrics)
  ├─ /api/v1/jobs/*                      (list/submit/detail/cancel/retry/logs/events/artifacts)
  └─ /api/v1/notifications/*             (in-app only)
        │
        ▼
AssistantService (src/quantlab/assistant/service.py)
  ├─ SecurityManager (HMAC session token, CSRF, Host/Origin allow-list, size/rate limit)
  ├─ Session Manager + agent turn loop (max 2 concurrent agents, 20 tool rounds, timeouts)
  ├─ Context Builder (trusted re-fetch, 13 types, mode isolation, layers 1–4)
  ├─ Tool Registry (47 tools; READ/ANALYZE/RESEARCH_WRITE; audited; validated)
  ├─ RuntimeManager → ClaudeCodeAdapter / CodexAdapter / MockAdapter / OpenCodeAdapter
  ├─ JobManager (SQLite queue, 1 embedded worker, heavy concurrency 1, subprocess groups)
  ├─ Event Store (SQLite monotonic sequence, dedupe, SSE replay/heartbeat)
  └─ Notification Center (dedupe, action highlight, in-app)
        │
        ▼
Isolated runtime dir  <artifacts>/web_agent/
  assistant.sqlite, session_secret.key, sandbox/, jobs/<job_id>/{request.json,out/,logs}
        │ read-only
        ▼
Existing QuantLab data/artifacts: paper.sqlite, forward.sqlite, warehouse Parquet/meta,
research/experiment/paper artifacts (never written by the assistant layer)
```

## 3. Key decisions

1. **One-process-per-turn + CLI session resume.** Each model round spawns the CLI in an
   isolated sandbox with its own process group; continuation uses `--resume` (Claude) /
   `codex exec resume` (Codex). This makes cancellation/timeout/crash handling simple and
   robust (kill process group) while preserving multi-turn conversation context.
2. **Structured tool-request gateway.** Models have no direct QuantLab tools; they output
   whitelisted JSON requests (strict XML/DSML fallback) that the server validates and
   executes locally. This also satisfies Codex's lack of a full tool-disable flag.
3. **Single SQLite DB + embedded worker.** No external infrastructure. Heavy research
   jobs run in an isolated child process (`python -m quantlab.assistant.job_exec`) so HTTP
   and browser lifecycles are decoupled and cancellation kills the whole group.
4. **Separate execution permission layer.** Existing `/api/v1/*` GET routes remain
   read-only; execution routes require local session + CSRF + Host/Origin; they are hidden
   from the read-only OpenAPI doc and existing read-only hash-invariance test still passes
   because the assistant service initializes lazily only on first execution API access.
5. **Tool-derived deterministic numbers.** Tools compute aggregates from trusted local
   sources (including exact fee/reconciliation/execution-audit calculations, index market
   reference from local `index_bars`); the model only writes the narrative with citations.
6. **Research protocol with explicit approval.** `submit_*_job` returns a Research Plan
   card (hypothesis, range, universe, factors, controls, experiments, cost model, runtime
   estimate, limitations, spec YAML validation/compilation) and parks the turn in
   `WAITING_FOR_USER`. Execute requires user approval (and budget acknowledgement when
   over the default 30 configs / 60 min / 20 GB budget).
7. **Lazy runtime init.** `create_app()` constructs `AssistantService` without touching
   disk; startup handler (real server) or first execution API call initializes
   `web_agent/` and recovers interrupted sessions/jobs. Keeps old read-only tests intact.

## 4. Step 1 corrections (P0/P1)

* **P0 daily factor observation** (`src/quantlab/paper/daily_observation.py`, pipeline
  step 12): independent every-trading-day full-cross-section factor observation in isolated
  `artifacts/paper/daily_observation/`, v3 persistence proof, full eligible universe
  (5,028 on 2026-12-30), data cutoff/version/code version, frozen values, MISSED_SIGNAL
  when proof impossible (never backfilled). On 2026-12-31 09:14 CST (before 09:30 open)
  it legitimately generated 9 `TRUE_PROSPECTIVE` `PERSISTENCE_CONFIRMED_V3` observations
  for signal 2026-12-30 (target 2026-12-31 09:30 CST, confirmed 01:14:24–25Z). Frozen
  paper trading schedule remains weekly (steps 13/14 `SKIPPED_NOT_REBALANCE_DAY`); the 9
  legacy predictions untouched. Independent review caveats (disclosed, not rewritten):
  existing 2026-12-30 csi500 payload has no index level and old EW/random cross-sections are
  constant 1.0 vectors; evaluation now supports index_bars for csi500 and future payloads
  freeze index level, random permutation scores and explicit EW/index non-evaluable Rank IC
  semantics (see `PHASE8_CORRECTIONS.md` P1-2 follow-up).
* **P1 adj_factor** + **P1 210-order audit**: see `docs/PHASE8_CORRECTIONS.md` (read-only
  investigation; no production data modified; 7-account PnL reconciles exactly to
  -38,234.21 CNY; caveats on theoretical-open fills and 23 fills above day high).

## 5. Mode isolation

* `FORWARD_PAPER` / `HISTORICAL_REPLAY` / `DEMO` are carried by session, context, job
  params and every tool result envelope. Context is rebuilt from trusted sources in the
  session mode; page-mode change triggers a warning and a fresh session on send. DEMO
  uses synthetic services/Mock runtime/synthetic jobs only; every response carries
  `synthetic_demo` where applicable. HISTORICAL_REPLAY jobs read replay data only; jobs
  never touch production forward/paper ledgers.
