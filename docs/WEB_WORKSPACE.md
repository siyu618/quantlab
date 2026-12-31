# QuantLab Web Workspace

QuantLab Web Workspace is the Phase 8 read-only web product of QuantLab — an
AI-native quantitative research workspace. It exposes the real local production
state (data warehouse, paper trading, forward observation ledger, research
artifacts, papers and operations) through a FastAPI read-only API and a Chinese-
first / English React UI.

## At a glance

* **Default mode:** `FORWARD_PAPER` — real read-only production state. Today the 7
  tradable paper accounts are `PENDING_START` (total simulated assets
  ¥7,000,000.00 = 7 × ¥1,000,000 initial capital, 2 theoretical benchmarks
  excluded; 0 orders/trades; returns `—`); the forward ledger has 9
  TRUE_PROSPECTIVE pending predictions and 9 BACKFILLED legacy
  `INSUFFICIENT_DATA` evaluations → **0 valid realised returns**.
* **Other modes:** `HISTORICAL_REPLAY` (60d / 250d replay DB, labelled simulated
  history, never forward evidence) and `DEMO` (isolated synthetic dataset,
  labelled DEMO / 合成测试数据, never reads production DBs).
* **Pages:** Overview, Paper Trading (7 tabs), Forward Validation, Research Center
  (6 tabs), Alpha Library (64 factors + compare + 16-section detail + Phase 6
  alpha candidates), Experiments (compare), Papers (KaTeX, original vs A-share
  results, controlled PDF), Data Center (8 tabs incl. read-only K-line query),
  Operations (7 tabs incl. 17-step pipeline, scheduler, logs, health, backups,
  L1–L10 parity), Settings, System Health, global search palette.
* **Safety:** strictly read-only; `127.0.0.1` only; no writes, no SQL/path
  endpoints; production DB hash-verified unchanged; SQLite read-only URI handles
  unmerged WAL correctly; CSP + sanitisation for untrusted text.

## Start

```bash
uv sync
cd web && npm ci && npm run build && cd ..
uv run quantlab --data-dir /path/to/data --artifacts-dir /path/to/artifacts web
# → http://127.0.0.1:8787
uv run quantlab web doctor
```

## Documentation map

| Document | Content |
|---|---|
| `PHASE8_DESIGN.md` | Product design, brand/design system, IA, modes, page design, counting fixes |
| `PHASE8_DATA_MAPPING.md` | Every page/field → real data source or explicit N/A |
| `WEB_ARCHITECTURE.md` | Backend/frontend architecture, read-only guarantees, cache, CLI |
| `WEB_API.md` | Full `/api/v1` reference, envelopes, errors, examples |
| `WEB_USER_GUIDE.md` | End-user guide, modes, pages, deep links, troubleshooting |
| `WEB_PERFORMANCE.md` | Measured API + real-browser timings, cache & concurrency |
| `WEB_VISUAL_REVIEW.md` | Two visual QA rounds, findings and fixes, coverage matrix |
| `PHASE8_GALLERY.md` | Sanitized screenshots with provenance labels |
| `PHASE8_RESULTS.md` | Results, tests, real-data verification, 22 acceptance answers |
| `PHASE8_REVIEW.md` | Self-review findings, fixes and residual limitations |
| `PHASE8_PROGRESS.md` | Build progress log |

## Phase 8.3 addendum — AI Research Assistant & Job Center

Phase 8.3 extends the workspace with a local AI research assistant and persistent job
center while preserving the existing read-only GET API and production data guarantees:

* **UI:** right-side non-modal resizable AI panel (`⌘/Ctrl+J`, collapses to a 48 px rail,
  overlay drawer on narrow screens), fullscreen `/assistant` workspace, `/jobs` and
  `/jobs/:id` Job Center (queue, detail, timeline, logs, tool calls, DAG), in-app
  notification bell, and an Overview AI Research Briefing. zh/en, light/dark/system.
* **Execution layer:** a separate authenticated layer (`/api/v1/auth/bootstrap`,
  `/api/v1/assistant/*`, `/api/v1/jobs/*`, `/api/v1/notifications/*`) with loopback
  Host/Origin allow-list, session cookie + CSRF, 256 KiB streaming body limit, hidden
  from the read-only OpenAPI. Existing GET endpoints remain strictly read-only (non-safe
  methods → 405); the web server on 8787 is not restarted by capture/test tooling.
* **Runtime data:** `<artifacts>/web_agent/` (assistant SQLite, sandbox, isolated job
  directories); daily factor observations under `<artifacts>/paper/daily_observation/`.
  No broker/live orders, no timers installed.
* **Real runtimes:** Claude Code CLI (restricted tool-free structured mode) and Codex CLI
  (`read-only` sandbox); Mock is restricted server-side to DEMO or explicit test env.
  Models never receive shell/SQL/file tools; 47 whitelisted local tools are validated and
  audited server-side.
* **Docs:** `PHASE8_3_DESIGN.md`, `PHASE8_3_RESULTS.md`, `PHASE8_3_REVIEW.md`,
  `PHASE8_3_GALLERY.md`, `AGENT_GATEWAY.md`, `AGENT_ADAPTERS.md`, `AGENT_TOOLS.md`,
  `AGENT_PERMISSIONS.md`, `JOB_CENTER.md`, `NOTIFICATION_CENTER.md`,
  `AI_ASSISTANT_USER_GUIDE.md`; skill `skills/quant-ai-assistant/`.
* **Verification (current):** backend 595 passed/2 skipped (597 collected), ruff clean;
  Vitest 50; Playwright 28/28; visual capture 26 unique DEMO screenshots with 0
  overflow/errors and 28/28 assertions.
