# QuantLab Web Workspace — User Guide

## 1. Start the workspace

From the repository root (Python 3.11 + `uv`, Node 22 for frontend build):

```bash
uv sync

# One-time frontend build (production bundle served by FastAPI)
cd web && npm ci && npm run build && cd ..

# Real read-only environment (default): FORWARD_PAPER
uv run quantlab web                        # http://127.0.0.1:8787

# With explicit data/artifacts directories
uv run quantlab --data-dir $HOME/quantlab/data \
                --artifacts-dir $HOME/quantlab/artifacts \
                web --port 8787

# Other modes
uv run quantlab web --demo                 # isolated synthetic DEMO dataset
uv run quantlab web --mode HISTORICAL_REPLAY --replay-window 60d
uv run quantlab web --dev                  # Vite dev proxy origins + backend reload
# in another terminal: cd web && npm run dev  (http://127.0.0.1:5173, /api proxied)

# Pre-flight diagnostics (read-only)
uv run quantlab web doctor
uv run quantlab web doctor --json
```

The server binds `127.0.0.1` only. Stop with `Ctrl+C`; no timer or service is
installed by these commands. Self-hosted API docs: `http://127.0.0.1:8787/api/docs`
(local HTML index, no external CDN, works under the strict CSP; `/api/redoc`
redirects there; also linked from **Settings → About**).

> If your shell sets an HTTP/SOCKS proxy, add `127.0.0.1,localhost` to `NO_PROXY`
> (or use `curl --noproxy '*'`) so localhost requests are not routed through it.

## 2. Data modes and honesty rules

The top toolbar has a **data mode** selector and the strip below it states the
active mode in full. Each mode is visually distinct and recorded in the URL
(`?mode=`):

| Mode | Meaning | What you will see today |
|---|---|---|
| **FORWARD_PAPER** | Real local forward paper environment (read-only; no broker, no real money). | 7 tradable accounts `PENDING_START`; total assets ¥7,000,000.00 (initial capital); returns `—` (not yet generated); 0 orders/trades; forward ledger 9 TRUE_PROSPECTIVE pending, 9 BACKFILLED legacy `INSUFFICIENT_DATA`, **0 valid realised returns**. |
| **HISTORICAL_REPLAY** | Historical replay DB (60d or 250d window) — simulated history. **Never forward evidence.** | 7 simulated paper accounts + 2 theoretical benchmarks, 60/250 trading days of NAV, positions, orders, trades, ledger, attribution, risk. |
| **DEMO** | Isolated synthetic dataset (in-memory; never reads production DBs). | Fully populated synthetic accounts, forward observations, factors, research, experiments, papers, datasets and operations, all labelled DEMO / 合成测试数据. |

`—` means unavailable, missing or not yet generated — it is never a stand-in for
zero. A recorded zero return is displayed as `0.00%`. The legend in the footer and
in Settings repeats this rule.

Other toolbar controls: freshness indicator (data ready / waiting / degraded),
latest trading day, data update time, refresh (invalidates all queries), global
search (`⌘K` / `Ctrl+K`), language (中/EN), theme cycle (light → dark → system).

## 3. Navigation

* **Overview** — KPI strip, multi-strategy NAV chart (toggle single/multi and
  NAV/return; hover for tooltip; click legend to hide/show a series; drag/scroll or
  use the slider to zoom; range 1M/3M/6M/1Y/YTD/ALL), strategy ranking with
  sparklines (click → account detail), daily PnL / drawdown / capital utilisation
  charts, strategy comparison table (click a row → account detail), and clickable
  task / research / data issue / risk alert cards.
* **Paper Trading** — tabs: Accounts, Positions, Orders, Trades, Ledger,
  Attribution, Risk.
  * Accounts: filter All/Tradable/Benchmark, status, search; click a row for the
    account detail page (NAV chart, positions/orders/trades previews, attribution,
    risk, reconciliation checks, config).
  * Positions: backend filters (account, search, industry, profit sign, valuation,
    frozen), sortable columns, **Export CSV** (UTF-8 BOM, formula-injection-safe
    cells, fixed 10,000-row export cap with inline exported/truncated/error
    feedback; no 422 on export).
  * Orders: status/side/search filters; click a row to open the detail drawer
    (original signal, requested/filled/remaining, reject reason, fill price, fees,
    event timeline, related trades).
  * Trades: actual simulated fills and fee summary.
  * Ledger: reconciliation cards per account + ledger events.
  * Attribution: account/date selector, additive components, non-additive views
    (cash drag/overnight/intraday shown separately), top contributors/detractors,
    per-symbol and current-industry aggregation, history chart.
  * Risk: per-account metrics (drawdown, concentration, industry exposure,
    liquidity, frozen cash, suspension, stale valuation), N/A fields explicitly
    listed, alerts table.
* **Forward Validation** — reads the forward observation ledger only. KPI strip
  (true predictions, valid realised-return evaluations, independent observation
  days, pending, missed, insufficient data, earliest real observation, latest
  prediction date; waiting/failed/invalid in sublabels). Separation cards explain
  SIGNAL OBSERVATION vs CONTINUOUS PAPER ACCOUNT and V1/V2/V3 proof grades. Charts
  tab: daily new predictions, cumulative valid observations, forward return curve,
  prediction return distribution, rolling Rank IC, IC decay, hit rate, signal
  stability. Observations tab: filter by provenance/strategy/status/search; click a
  row for full detail and the six-step timeline (Data Available → Signal Computed →
  Prediction Persisted → Target Open → Evaluation Matured → Evaluated).
  When samples are pending, cross-section charts show N/A with the exact reason.
  Pending (`PENDING_START`) paper accounts show `—` for risk metrics, daily P&L
  and attribution (never placeholder zeros); `NO_PRIOR_DAY` shows `—` with an
  explanation. In HISTORICAL_REPLAY 60d, ranges larger than the 60-trading-day
  window are disabled with an explicit hint (ALL still means all available data).
* **Research Center** — KPI strip and tabs: Studies, Hypotheses, Gaps, Memory,
  Review, Trial Ledger. Refuted hypotheses are shown prominently at the top of the
  Hypotheses tab (click to inspect relations, acceptance criteria, critic reviews,
  events). Study drawers show acceptance/quality gate/experiment results and
  cross-links.
* **Alpha Library** — Factors tab lists the 64 registered factors with family chips
  (Liquidity, Momentum, Reversal, Volatility, Size, Volume, Price-Volume, Technical,
  Share Structure, Price, Risk Filter), search, lifecycle/quality filters, sortable
  columns. Tick 2–5 checkboxes and press **Compare selected** for the metric table,
  correlation heatmap, pairwise signal similarity, yearly IC overlay and explicit
  N/A panels for return correlation / Top-N overlap. Click a factor ID for the
  16-section detail page. Phase 6 Alpha Candidates tab shows `PENDING_CONFIRMATION`
  where no explicit primary signal is recorded.
* **Experiments** — layer cards split Historical exploratory (84) / Historical
  validation (4) with links to Real forward and Simulated accounts; search/filter
  by layer/strategy/data version; select 2–6 runs and compare (comparability
  warnings, parameter/metric/window/definition diffs, artifact matrix, NAV overlay).
  Click a run for full metrics, config, data quality, summary and artifacts.
* **Papers** — registry list with search/topic/status filters. Detail shows the core
  question, economic rationale, math formulas (KaTeX for LaTeX; exact text for
  prose formulas), original method, local expression, data gaps, original paper
  results (original market) and QuantLab A-share results (cross-market exploratory)
  side-by-side but clearly separated, difference analysis, evidence pages,
  limitations, linked studies and knowledge-graph links. The **Open controlled PDF**
  button only works for a controlled document ID with an existing local PDF.
* **Data Center** — KPIs (stocks, history rows, date range, indices, datasets,
  data version, storage, last update); tabs: Datasets, Coverage, Update history,
  Gaps, Quality & versions, Failures & latency, Suspension/missing, Market query.
  Market query: search a stock code/name, choose date range, adjustment
  (none/qfq/hfq) and order, inspect the K-line + MA5/10/20/60 + volume chart and the
  paginated table (backend filtered; never loads 12M rows).
* **Operations** — tabs: Overview, Daily Pipeline, Scheduler, Logs, Health,
  Backups, Execution Parity.
  * Pipeline: select a run on the left; header shows current step, times, duration,
    retries, input data version, error/blocked reason; toggle Timeline / DAG; click
    any of the 17 steps for inputs/outputs JSON detail.
  * Scheduler: configured times/timezone vs **actually installed** state (shows
    “未安装 launchd 定时器” when not installed — configuration never implies
    installation), last run, next plan, heartbeat, auto-update switch (read-only),
    lock, consecutive failures, doctor checks, log tail.
  * Logs: level/component/search filters; click a row for the full record and trace
    timeline.
  * Health: per-area status and metrics (data, stock/index bars, corporate actions,
    calendar, forward, paper, reconciliation, scheduler, backup).
  * Backups: per-backup size/version/integrity (hash-only manifest verification,
    backup SQLite files are never opened; file/sidecar mtimes untouched, backup
    SQLite not opened); click for database table counts and restore-drill record.
  * Execution Parity: scope warning (PARTIAL, not all passed), independent reference
    vs legacy engine, regression scope table, L1–L10 matrix, before/after fix table,
    pre-fix divergence tables, root causes and disclosures.
* **Settings** — theme (light/dark/system), language (中文/English), return-colour
  convention (red-up default / green-up), read-only statement, default mode,
  shortcuts, about.
* **System Health** — full health page (same content as Operations → Health).

## 4. Global search

Press `⌘K` (macOS) / `Ctrl+K` or click the search button. Type at least one
character; results are grouped by Accounts, Factors, Alpha Candidates, Studies,
Hypotheses, Gaps, Experiments, Papers, Datasets, Stocks, Daily Tasks. Use ↑/↓ to
move, Enter to open, Esc to close. Search is scoped to the active data mode.

## 5. Deep links, refresh and filters

* Page tabs, filters, selected IDs, ranges and drawers are stored in the URL query
  string; refreshing the page restores them.
* `?mode=FORWARD_PAPER|HISTORICAL_REPLAY|DEMO` and `?replay_window=60d|250d` select
  the data mode; the selected mode is also kept for the browser tab session so
  navigating between pages keeps it.
* Example deep links:
  * `/?mode=HISTORICAL_REPLAY&range=6M`
  * `/forward?tab=observations&provenance=TRUE_PROSPECTIVE&obs=...`
  * `/paper/accounts/P001?tab=positions&range=1Y`
  * `/operations?tab=logs&level=ERROR&component=daily_pipeline`
  * `/paper?tab=orders&mode=HISTORICAL_REPLAY&status=REJECTED`
  * `/paper/accounts/P001?mode=HISTORICAL_REPLAY`
  * `/alpha-library/factors/reversal_20`
  * `/research?tab=hypotheses&id=phase6_h_a_reversal_tail`
  * `/operations?tab=parity`

## 6. Read-only safety

The workspace is read-only by construction: there are no create/edit/delete
controls, no SQL box, no file path inputs. Nothing you do in the UI can modify
production databases, artifacts, predictions, orders or accounts. Changing tabs,
filters, theme or mode only affects the browser view.

## 7. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| “frontend not built” placeholder at `/` | Run `cd web && npm ci && npm run build`, then restart `quantlab web`. |
| `uv run quantlab web doctor` reports errors | Check `--data-dir` / `--artifacts-dir` point at the real production directories; missing `paper.sqlite`/`meta.sqlite` are reported as errors. |
| Request fails with `network_error` in browser | Backend not running on `127.0.0.1:8787`, or a local proxy is intercepting localhost — add `127.0.0.1,localhost` to `NO_PROXY`. |
| Operations overview takes ~3 s on first open | Cold `collect_health` scan; cached thereafter (~20 s TTL). Warm requests are ~10 ms. |
| Data Center first open ~1–2 s | Cold metadata + storage size walk (cached 300 s); warm ~5 ms. |
| Data appears stale / waiting | 2026-12-30 bars are published by the provider later in the day; the indicator shows “等待数据发布” and readiness `WAITING_FOR_PROVIDER`. This is honest state, not an error. |

## 8. AI assistant & Job Center (Phase 8.3)

* **Open the assistant:** button in the topbar or `⌘J` / `Ctrl+J`; the panel shrinks the
  main content on wide screens, overlays (drawer) on narrow screens, and can collapse to a
  rail. `/assistant` is the fullscreen workspace with history, chat and context/plan rail.
* **Ask / act:** quick prompts are page-aware (Overview, Papers, etc.); page context can
  be attached, updated or removed. Answers use safe Markdown (tables scroll horizontally,
  KaTeX, code blocks, clickable `tc_` citations that jump to the tool card). Failed turns
  show an error with details and a retry action.
* **Research plans:** plans wait for explicit user action (Execute / Modify / Cancel) and
  show validation, cost estimate and limits. Approval is enforced server-side; plan cards
  are reachable from notifications and `?session_id=&plan_id=` deep links. Running jobs
  are isolated and report status/artifacts; cancellation kills the subprocess group.
* **Job Center:** `/jobs` lists jobs with status counts, search/type/status filters and a
  horizontally scrollable table on mobile; `/jobs/:id` shows status, resources, artifacts,
  timeline, logs, tool calls, DAG (real `nodes`/`order` schema) and back-to-chat. States
  `QUEUED/STARTING/RUNNING/WAITING_FOR_USER/WAITING_FOR_DATA/BLOCKED/SUCCEEDED/FAILED/
  CANCELLING/CANCELLED/INTERRUPTED` are localized with glyphs; waiting/blocked jobs show a
  banner and notification.
* **Notifications:** bell shows unread/action counts; all/unread tabs, mark read/all,
  resolved state after a plan decision or terminal job state; click navigates to the
  target session/plan/job. The popover fits mobile viewports.
* **Agent selection:** Claude Code / Codex CLI are real local CLIs; Mock is available only
  in DEMO or explicit test mode (never a silent fallback). No broker, real money or
  timers are involved. Historical research results remain EXPLORATORY.
* **Mode isolation:** switching data mode warns and starts a fresh session; contexts from
  another mode are not reused. DEMO is synthetic only.
