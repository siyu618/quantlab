# Agent Runtime Audit (Phase 8.3)

Audit date: 2026-12-31 (Asia/Shanghai). Scope: locally installed agent CLIs and how
QuantLab's Web AI Assistant can use them safely. All commands below were executed
locally; no API keys, tokens, credential files or full environment dumps were read
or printed.

## 1. Installed runtimes (observed)

| Runtime | Binary | Version (observed) | Status |
|---|---|---|---|
| Claude Code CLI | `/Users/zhiyutian/.local/bin/claude` | `2.1.358 (Claude Code)` | AVAILABLE |
| Codex CLI | `/Users/zhiyutian/.local/bin/codex` | `codex-cli 0.180.0` | AVAILABLE |
| OpenCode | — | — | UNAVAILABLE (not installed; adapter reserved) |
| Mock | in-process | `mock-1.0` | AVAILABLE for DEMO/tests only (never a silent fallback) |

Discovery implementation: `quantlab.assistant.runtime.RuntimeManager.discover()` tries
`QUANTLAB_CLAUDE_BIN` / `QUANTLAB_CODEX_BIN`, `PATH`, then `~/.local/bin`, `/opt/homebrew/bin`,
`/usr/local/bin`, and runs `<binary> --version` with an 8 s timeout. Missing binary or
non-zero version exit yields explicit `available=false` + `reason`.

## 2. Claude Code CLI evidence

`claude --help` (v2.1.358) verified options used by the adapter:

* `-p, --print` — non-interactive output;
* `--output-format json|stream-json` (stream-json requires `--verbose`);
* `--include-partial-messages` — partial text deltas (`stream_event` / `content_block_delta` / `text_delta`);
* `--restricted` — removes built-in command/code tools, ignores user/project/local settings;
* `--tools <tools...>` — allowed tool list; passing `--tools ""` disables all built-in tools;
* `--strict-mcp-config` — ignore all MCP configs except `--mcp-config` (none passed);
* `--no-chrome` — disable browser integration;
* `--settings <json>` — used only to set `{"permissions":{"defaultMode":"manual"}}`;
* `--session-id <uuid>` — explicit session id;
* `-r, --resume <session-id>` — resume a saved conversation;
* `--model <alias|name>` — model override;
* `--system-prompt <prompt>` — system instructions at session creation.

Never used: `--dangerously-skip-permissions`, `--allow-dangerously-skip-permissions`,
`--permission-mode bypassPermissions`, `--mcp-config` with arbitrary servers, `--add-dir`.

Observed behavior (real commands):

1. Restricted print mode:
   `claude -p --output-format json --restricted --tools "" --model haiku --no-session-persistence --settings '{"permissions":{"defaultMode":"manual"}}' 'Reply with exactly: PONG'`
   → exit 0, JSON result `result="PONG"`, `session_id`, `usage` (input/output tokens), `total_cost_usd`,
   `is_error=false`, `num_turns=1`. CLI printed a benign `[claude-code:unrecognized_model]`
   stderr warning mapping the alias to the locally configured model (`deepseek-reasoner`).
2. Streaming JSON (`--verbose --output-format stream-json --include-partial-messages --restricted --tools ""`):
   `system.init` reported `"tools": []`, `"mcp_servers": []`, `cwd` = sandbox dir,
   `permissionMode: "default"`; `stream_event` emitted `thinking_delta` (ignored, never exposed)
   and `text_delta` (streamed); final `result` carried text/session/usage/cost.
3. Session + resume: created session `33893411-bad8-4f5e-9bab-8232980e9985` asking to remember
   the number 41, then `--resume <id>` answered `41` (exit 0). In production acceptance the
   same multi-turn resume worked across a QuantLab server restart.
4. Auth: the CLI used its existing local login; the app never reads or copies Claude credentials.

## 3. Codex CLI evidence

`codex --help` and `codex exec --help` (v0.180.0) verified:

* `codex exec --json` — JSONL events (`thread.started`, `turn.started`, `item.completed`
  with `agent_message`, `turn.completed` with `usage`, `error`/`turn.failed`);
* `--sandbox read-only` — OS sandbox for model-generated shell commands;
* `--skip-git-repo-check`, `-C <dir>` — isolated empty working directory;
* `--config approval_policy="never"` — non-interactive approval handling (no prompts);
* `--model` exists but only the default account model was verified;
* `codex exec resume <SESSION_ID> --json -c sandbox_mode="read-only" -c approval_policy="never" -`
  — resume verified with a remembered number (77).

Observed behavior:

* Default model: `codex exec --json --sandbox read-only --skip-git-repo-check -C /tmp/ql_probe_claude --config approval_policy="never" 'Reply with exactly: PONG'`
  → exit 0; `thread.started` (`thread_id`), `item.completed` `agent_message` text `PONG`,
  `turn.completed` usage (`input_tokens`, `cached_input_tokens`, `output_tokens`).
* `-m gpt-5-mini` was rejected by the logged-in ChatGPT account (`model is not supported`) →
  adapter exposes only the verified `default` model.
* `--sandbox`/`-C` are NOT accepted by `codex exec resume`; resume enforces sandbox via
  `-c sandbox_mode="read-only"`. The adapter was corrected accordingly.
* Codex has no flag equivalent to Claude's `--tools ""` to fully disable built-in shell.
  Isolation relies on: empty isolated sandbox cwd, OS read-only sandbox, no approval bypass,
  and the structured tool-request protocol. This limitation is documented honestly.

Never used: `--dangerously-bypass-approvals-and-sandbox`, `--approve-for-me`,
`danger-full-access`, `workspace-write`.

## 4. Usable integration pattern (chosen)

Both real CLIs are driven in **structured tool-request mode**:

1. The model has no QuantLab data access and is instructed to output only
   `{"quantlab_tool_request": {"tool": "<whitelisted_tool>", "arguments": {...}}}`.
2. The QuantLab server validates the tool name/arguments against its registry, executes
   the tool locally on read-only data, audits the invocation, and resumes the CLI session
   with a bounded sanitized `TOOL_RESULT`.
3. The final answer is plain Markdown; numbers must come from tool results.
4. Some model backends occasionally emit XML/DSML-style tool tags instead of JSON; the
   server parser tolerates a strict XML fallback and converts it to the same whitelisted
   request (never arbitrary execution).

This avoids exposing shell/filesystem/SQL/Python tools to the model and never sends raw
holdings/orders/ticker lists externally: only the user message, compact page context
sanitized summary (type/id/as_of/data_version/summary) and bounded tool results are sent
to the model.

## 5. What is usable now vs gaps

| Capability | Claude Code | Codex CLI |
|---|---|---|
| Non-interactive JSON / JSONL | verified | verified |
| Streaming visible text | token deltas (`text_delta`) | item completion (`agent_message`) |
| Session id + resume | verified | verified (`resume <id> -c sandbox_mode=read-only`) |
| Tool-free model | verified (`init.tools == []`) | not fully disableable; empty cwd + read-only sandbox |
| Model selection | `default` (`deepseek-reasoner` observed) and `haiku` verified; others rejected by allowlist | `default` only verified |
| Cancellation | process group SIGTERM→SIGKILL | process group SIGTERM→SIGKILL |
| Token usage | input/output/cache/cost from `result` | input/cached/output from `turn.completed` |

Honest gaps: Codex built-in shell cannot be fully disabled via CLI flag; Codex streams at
message granularity, not token granularity; model output formatting can occasionally
deviate from the JSON protocol (handled by strict XML fallback + tool validation + bounded
rounds); OpenCode is unavailable and reported explicitly.
