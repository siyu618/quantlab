# Agent Runtime Adapters (Phase 8.3)

Code: `src/quantlab/assistant/runtime.py`.

## Unified interface

Every adapter (`BaseAdapter`) exposes:

`discover()`, `health()`, `capabilities()`, `create_session()`, `send_message()`,
`stream_events()`, `resume_session()`, `cancel()`, `cancel_session()`, `get_status()`,
`close_session()`.

Implementation model: **one process per turn** in an isolated sandbox directory
(`<runtime_dir>/sandbox/<runtime>_<session>/`). A chat session is resumed across turns by
passing the runtime's session/thread id (`--resume` for Claude, `codex exec resume` for
Codex). `close_session()` is a no-op for persistent CLI state; cancellation kills the
process group.

`TurnRequest`: prompt, system_prompt, runtime_session_id, model, timeout_s, cwd,
cancel_event, run_id.
`TurnResult`: runtime_id, runtime_session_id, text, error, error_code, cancelled,
timed_out, exit_code, usage, duration_ms, first_event_ms, first_token_ms, resumed,
stderr_tail (sanitized).
`RuntimeEvent`: `session_started`, `text_delta`, `text_final`, `error`, `done`.

## Adapters

| runtime_id | Label | Mode | Tools | Resume | Model selection | Notes |
|---|---|---|---|---|---|---|
| `claude_code` | Claude Code | restricted tool-free stream-json | `--tools ""` verified `tools: []` | `--resume <uuid>` verified | `default`, `haiku` | primary real runtime |
| `codex_cli` | Codex CLI | `exec --json --sandbox read-only` | CLI has no full disable flag; empty cwd + read-only sandbox | `exec resume <id> -c sandbox_mode=read-only` verified | `default` only | item-level streaming |
| `mock` | Mock (DEMO/tests only) | deterministic scripted | no real LLM | synthetic session id | `mock` | explicitly excludes real use; never silent fallback |
| `opencode` | OpenCode (reserved) | — | — | — | — | reports UNAVAILABLE with reason |

Discovery/health refresh runs `--version` with a 30 s cache; failures return explicit
`UNAVAILABLE` + reason. In `FORWARD_PAPER`/`HISTORICAL_REPLAY`, `default_runtime()` picks
`claude_code` then `codex_cli`; if none available, the session fails with
`RUNTIME_UNAVAILABLE` and a user-visible message — **no fallback to mock**. In `DEMO`
the default runtime is `mock` and the UI labels it as synthetic.

## Process safety

* `start_new_session=True` → each CLI runs in its own process group.
* `ProcessRegistry` tracks active child processes; `cancel(run_id)` / `cancel_session(sid)`
  send SIGTERM to the group, wait up to 3 s, then SIGKILL; jobs use the same helper.
* Cancellation/timeouts are checked every ~0.1 s in the reader loop; streams are read via
  a queue thread so blocked stdout never prevents cancellation.
* `stderr` is captured only as a short sanitized tail; secrets/absolute paths are scrubbed.
* `--dangerously-skip-permissions` / sandbox-bypass flags are never constructed (unit-tested).
* Model allowlists reject unverified models before spawn.

## Streaming / usage mapping

* Claude: `system/init` → session id (+ `tools` evidence); `stream_event.content_block_delta.text_delta`
  → `text_delta` (`thinking_delta` ignored — chain-of-thought never surfaced or stored);
  `result` → final text, session id, input/output/cache tokens, `total_cost_usd`.
* Codex: `thread.started` → session/thread id; `item.completed` (`agent_message`) →
  `text_delta`; `turn.completed` → usage; `error`/`turn.failed` → error.
* Text deltas are coalesced by the service before event-store writes: visible text is buffered and flushed as one `agent_delta` per ~400 chars / ~80 ms (and at round end), not per token; earlier acceptance-run event rows predate this batching and remain in the historical DB.

## Structured tool-request protocol

The service system prompt ships a compact tool catalog. The model requests tools via
`{"quantlab_tool_request": {"tool": "...", "arguments": {...}}}`. The service extracts the
request (JSON with a strict XML/DSML fallback that only ever maps to the same whitelisted
tool name/arguments), validates it against `ToolRegistry`, executes locally, and resumes
the runtime with a bounded, sanitized `TOOL_RESULT`. Maximum 20 rounds; exceeding yields
`MAX_TOOL_ROUNDS` (never a fabricated answer). Research-write tools (`submit_*`) are
intercepted into a pending plan and the turn ends `WAITING_FOR_USER` until explicit approval.

## Verification

* Direct CLI probes: `claude --version` 2.1.358, `codex --version` 0.180.0 (see
  `docs/AGENT_RUNTIME_AUDIT.md`).
* Unit tests: discovery, capability flags, no bypass flags, model allowlist, XML parser
  fallback, unavailable runtime error, process-group kill.
* Real acceptance: Claude Code executed multi-turn first-day PnL analysis (20 tool calls,
  3 turns, resume across server restart), research plan creation, and real engine job.
