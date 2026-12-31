# AI Assistant User Guide (Phase 8.3)

## Start the workspace

```bash
# Real local data (read-only workspace + authenticated local execution layer)
uv run quantlab --data-dir "$HOME/quantlab/data" --artifacts-dir "$HOME/quantlab/artifacts" \
  web --mode FORWARD_PAPER --port 8787

# Isolated synthetic DEMO (synthetic data, Mock runtime, synthetic jobs)
uv run quantlab web --demo --port 8790

# Checks
uv run quantlab web doctor --json
uv run quantlab agent doctor --json
uv run quantlab jobs list --json
uv run quantlab jobs status [job_id] --json
```

Open `http://127.0.0.1:8787` (or your `--port`). The server binds loopback only. The
assistant service initializes on startup and manages its embedded Job worker
automatically — no separate worker process is needed.

## Open the AI Assistant

* Click **AI 助手 / AI Assistant** in the topbar, or press **⌘J** (macOS) / **Ctrl+J**.
* The panel opens on the right (420–480 px default; drag its left edge to resize). On wide
  screens the main content shrinks (no translucent fullscreen overlay); on narrow screens
  it becomes an overlay drawer. Close with the × button or ⌘J again.
* **Fullscreen workspace**: click the expand icon or open `/assistant`. History sidebar,
  chat, agent runtimes and session metrics are shown there.
* Panels and sessions persist across page switching and refresh (localStorage + SQLite);
  use **新对话** for a new session, **历史会话** to switch/rename.
* **Agent picker**: `Claude Code` / `Codex CLI` (real local CLIs) or `Mock` (DEMO/tests
  only). Unavailable runtimes are shown disabled with reason. DEMO defaults to Mock; real
  modes default to Claude Code if available. There is **no silent fallback** to Mock.

## Page context

* The panel shows **当前上下文** (type, entity, mode, as-of, data version). Click
  **添加或关联当前页面** to attach the current page (e.g., account D001, factor
  `volatility_20`, forward, paper, dataset, pipeline). You can also add one manually
  (type + entity id) or remove it.
* When you navigate to a different page, a banner offers **更新上下文 / 保持当前**. The
  backend always re-fetches context from trusted read-only sources; frontend numbers are
  never trusted.
* Switching data mode while a session exists shows a mode-isolation banner; sending a
  message then starts a fresh session in the new mode.

## Asking questions

* Type a question and press **Enter** (Shift+Enter for newline). While the agent runs:
  **停止** cancels the process group; **重新生成** repeats the last question; answers can
  be copied or exported as Markdown.
* Answers use safe Markdown (tables, code blocks, KaTeX math, internal links) and cite
  tool calls (`tc_...`), `data_mode`, `data_version`, `as_of` and entity ids.
* **Tool calls** are shown as collapsible cards (tool name, status, duration, summary;
  expand for arguments and result). No hidden chain-of-thought is shown; progress comes
  only from real events.
* Quick prompt chips adapt to the page (Overview: first-day PnL, forward status, health,
  data quality; Paper/Account; Factor; Research; Papers; Experiments; Pipeline).

### Quick Query

Simple deterministic questions (account count, latest trading day, total assets, pending
forward predictions) are answered instantly by the Quick Query path (<500 ms target;
measured <2 ms on local production metadata) without calling an LLM. Ambiguous questions
are routed to the selected agent. A small `latency_ms` value is returned.

### Research plans & jobs

* Asking to create a backtest/research plan produces a **Research Plan card**: hypothesis,
  data range, universe, factors, controls, number of experiments, cost model, runtime/
  memory estimate, limitations (EXPLORATORY, isolated dir, theoretical execution, budget)
  and the validated/compiled Spec YAML.
* Choose **执行 / 修改 / 取消**. Execute submits a persistent Job; over-budget plans
  require explicit acknowledgement, and hard caps (30 configs / 20480 MB / 3600 s runtime)
  are always enforced server-side (plans cannot be executed by direct `/jobs` POST). Mock
  runtime is only selectable in DEMO or with the explicit test-only env flag. Jobs never
  modify paper accounts, frozen predictions or production reports.
* Open **任务中心 / Job Center** (`/jobs`) from the sidebar or the message’s 查看任务
  button: running/waiting/failed counts, **等待你的操作** banner, detail with progress,
  artifacts/report link, timeline, logs, tool calls, DAG/plan, config, cancel and retry.
  Jobs keep running if you close the browser; after a server restart recoverable jobs are
  requeued and others are marked `INTERRUPTED` (never success).
* **Notifications** (bell in topbar): in-app only; unread/action counts, all/unread,
  mark read/all, click to navigate; ordinary success is not noisy. Action-needed items
  (e.g., plan confirmation, job failure/waiting) are highlighted; they become resolved
  after a plan decision or terminal job state. The popover fits mobile widths.
* **Navigation & layout**: the assistant panel can collapse to a 48 px rail and restore;
  `/assistant?session_id=...&plan_id=...` deep links open the target session and focus the
  plan; Job Detail “返回对话” returns to the session. At ≥1360 px the fullscreen
  workspace shows a history rail beside chat (right status rail at ≥1536 px); below
  1360 px chat comes first with the composer reachable. On narrow screens the topbar keeps
  the language toggle visible (icon-only) and the data-mode select readable, and the
  notification popover fits. Legacy DSML/XML pseudo-tool output—including unpaired closing
  tags—is stripped with a hidden-output notice; strategy names are shown as localized
  business names with canonical IDs secondary; tables scroll horizontally; `tc_` citations
  jump to their tool card.

## Data honesty & limits

* Every financial number comes from local tools or deterministic calculations; missing
  values show as `—` (never 0). DEMO is explicitly labelled synthetic.
* Historical 2016–2025 (and loaded 2026) research is **EXPLORATORY**; results are not true
  out-of-sample and simulations do not imply real-market fillability or capacity.
* Some capabilities are genuinely unavailable and are reported as gaps rather than faked:
  e.g., attribution is `NO_PRIOR_DAY` on the first day; benchmark accounts B001/B002 were
  not marked-to-market on 2026-12-30; historical limit prices/auction volume/calibrated
  impact are missing; `corporate_actions` is `PARTIAL` (4 missing adj factors); OpenCode is
  not installed; Codex cannot fully disable built-in shell (read-only sandbox + empty cwd
  used).
* No real broker, no real orders, no credentials copied, no automatic promotion of
  research models.

## Troubleshooting

* `agent doctor` lists runtime versions and reasons. If a runtime is `UNAVAILABLE`, the
  assistant shows an explicit error and does not fall back to Mock.
* If the local session expires, reload the page (bootstrap issues a new session cookie).
* If a job is stuck at `WAITING_FOR_USER`, open its detail page and return to the chat to
  confirm/modify/cancel the plan.
* For isolated experiments use a separate `--port` (e.g., 8790) and temporary data/
  artifacts dirs as in the E2E setup.
