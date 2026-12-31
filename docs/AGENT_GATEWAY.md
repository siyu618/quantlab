# Agent Gateway & Session Manager (Phase 8.3)

Code: `src/quantlab/assistant/service.py`, `store.py`, `runtime.py`; router
`src/quantlab/web/routers/assistant.py`.

## Distinct objects

| Object | Identity | Persistence | Description |
|---|---|---|---|
| Chat Session | `session_id` (`ses_*`) | `assistant.sqlite:sessions` | User-facing conversation: title, runtime, data mode, context, messages, token totals |
| Agent Session | `runtime_session_id` | `sessions.runtime_session_id` | Runtime-side conversation id (Claude session UUID / Codex thread id) used for resume |
| Agent Process | per turn `run_id` | in-memory `ProcessRegistry` | One CLI subprocess per model round, isolated process group |
| Research Job | `job_id` (`job_*`) | `assistant.sqlite:jobs` | Background research/backtest/report job; decoupled from HTTP/browser |
| Tool Invocation | `tool_call_id` (`tc_*`) | `tool_invocations` | Audited local tool execution bound to session/turn/job |

## States

* Session: `CREATED → INITIALIZING → READY → RUNNING → WAITING_FOR_TOOL →
  WAITING_FOR_USER | COMPLETED/FAILED/CANCELLING/CANCELLED/EXPIRED`.
  In practice a settled turn sets `READY`; a plan waiting for approval sets
  `WAITING_FOR_USER`; errors `FAILED`; stop `CANCELLED`; closed sessions `EXPIRED`.
* Job: `QUEUED → STARTING → RUNNING → WAITING_FOR_USER|WAITING_FOR_DATA|BLOCKED|
  SUCCEEDED|FAILED|CANCELLING|CANCELLED|INTERRUPTED`.

## Turn execution

1. `POST /assistant/sessions/{id}/messages` validates session/runtime, rejects empty/too-long
   messages and concurrent turns on the same session, acquires one of
   `MAX_CONCURRENT_AGENTS = 2` slots (409-style 429 error if busy), stores user message +
   streaming assistant placeholder, emits `agent_message_started`, and runs the turn in a
   background daemon thread.
2. Context is rebuilt server-side from trusted read-only sources under the session `mode`
   (never trusting frontend numbers). Mode mismatch is rebuilt with a warning.
3. Each runtime round streams events; visible text deltas are buffered and emitted as one
   coalesced `agent_delta` per ~400 chars / ~80 ms (and at round end), never one event per
   token; tool requests emit `tool_started` → local execution → `tool_completed`/
   `tool_failed`. Tool results are serialized with nested dicts preserved (depth ≤12) and
   smart-compacted to ≤12,000 chars keeping totals/fees/reconciliation/audit/market
   reference/citations intact.
4. Final answer sets the message `FINAL`, emits `agent_message_final` and `turn_completed`.
   Errors emit `agent_error`; stop emits `agent_cancelled`; plan creation emits
   `waiting_for_user` and ends `WAITING_FOR_USER`.
5. `stop` sets a cancel event, marks `CANCELLING`, kills the active CLI process group,
   flushes buffered deltas, and persists the partial assistant text + “_已停止（用户取消）。_”
   in the assistant message (`status=CANCELLED`).

## Metrics recorded per turn

`first_event_ms`, `first_visible_token_ms`, `first_tool_ms`, `end_to_end_ms`, `tool_count`,
`resume_count`, `rounds`, token usage (input/output/cost when provided by runtime), stored
in `sessions.meta_json.last_turn` and emitted in `turn_completed`. Values are real measured
timestamps; unknown token usage is 0/unknown, never fabricated.

## Context resume, crash recovery, cleanup

* Conversation continuity uses runtime session id + resume; chat messages/context/plans
  are persisted in SQLite and restored on page reload/server restart.
* On startup `recover_interrupted_sessions()` marks any leftover active turn
  (`active_turn_id` non-null / `RUNNING`/`INITIALIZING`/`WAITING_FOR_TOOL`) as `FAILED`
  (or `CANCELLED` if `CANCELLING`), flips `STREAMING` messages to `ERROR` with an
  interruption note, emits `INTERRUPTED_ON_RESTART`, and never marks them success.
* Closing/expiring a session calls `stop_turn` for an active turn but never cancels
  independent background jobs (`jobs` are a separate subsystem).
* Timeouts: CLI round timeout 180 s (mock 30 s); job max runtime default 3600 s.
* Idle sessions are listed by `updated_at`; expired session deletion is a soft
  `EXPIRED` status (history retained for audit).

## API surface

`GET /api/v1/auth/bootstrap` (local session cookie + CSRF), `GET /assistant/agents`,
`GET /assistant/tools`, `GET/POST /assistant/quick-query`, `GET /assistant/metrics`,
`POST /assistant/context`, `GET/POST/PATCH/DELETE /assistant/sessions[...]`,
`POST .../messages|stop|regenerate`, `GET .../events` (SSE), `GET .../tool-calls`,
`GET/POST /assistant/research/plans[...]`, `GET/POST /jobs[...]`, `/notifications[...]`.
Execution APIs are hidden from the read-only OpenAPI document (`include_in_schema=False`);
the existing GET workspace API remains strictly read-only.

## SSE

`GET /assistant/sessions/{id}/events` supports `Last-Event-ID` header or `last_event_id`
query, replays stored events with strict increasing `sequence`, sends `: connected` and
`: heartbeat` comments, ends on terminal session state when `close_on_terminal=true`
or after `max_seconds` (≤300). Browser `EventSource` reconnects automatically; the frontend
also polls session state every 2 s while a turn is active as a recovery fallback.
