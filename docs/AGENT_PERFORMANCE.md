# Agent & Job Performance (Phase 8.3)

All numbers below are **real measured values** from this machine/worktree on 2026-12-31
(Asia/Shanghai), not estimates unless explicitly labelled heuristic. Timings vary by model
provider/network/CPU. Benchmark script: `scripts/benchmark_phase83.py`.

## 1. Deterministic paths (local, no LLM)

Measured with `uv run python scripts/benchmark_phase83.py --mode DEMO --json` and
`--mode FORWARD_PAPER --data-dir $HOME/quantlab/data --artifacts-dir $HOME/quantlab/artifacts --json`
(production data read-only, temporary runtime dir; each Quick Query repeated 10× after warm-up).

| Path | DEMO | Real read-only (production) | Target |
|---|---:|---:|---:|
| Service init (SQLite runtime + registry) | 3.81 ms | 3.77 ms | — |
| Quick Query median | 0.09 ms | 0.42 ms | <500 ms |
| Quick Query max | 0.17 ms | 1.87 ms | <500 ms |
| Context build median | 1.11 ms | 13.86 ms | — |
| Context build max (cold overview) | 165.24 ms | 86.01 ms | — |
| Tool `get_account_summary` | 2.07 ms | 166.83 ms | — |
| Tool `get_forward_summary` | 6.37 ms | 72.85 ms | — |
| Tool `list_factors` | 2.17 ms | 54.76 ms | — |
| Tool `get_data_quality` | 2.32 ms | 863.40 ms | — |
| Tool `get_system_health` | 3.50 ms | 3,894.97 ms | — |
| Tool `compare_accounts` | 1.81 ms | 25.34 ms | — |
| Benchmark process peak RSS | 76.4 MB | 4,028.5 MB (includes loading large warehouse panels/artifacts) | — |

Quick Query latency is measured inside `AssistantService.quick_query` (the returned
`latency_ms` is per-call; benchmark wraps repeated calls); no LLM is invoked.

## 2. Real Agent runtime (Claude Code 2.1.358, configured model `deepseek-reasoner`)

Measured from `sessions.meta_json.last_turn.timings` / `usage` of real acceptance sessions
on 2026-12-31 against production read-only data. "Cold" = first turn of a new Claude
session; "warm/resume" = subsequent CLI invocations inside the same session (one process
per model round, resumed by `--resume`).

| Session / turn | Rounds | Real tool calls | first_event_ms | first_tool_ms | first_visible_token_ms | end_to_end_ms | Tokens (in/out) | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| First-day PnL turn 1 (exact acceptance question) | 11 | 10 | 127 | 2,634 | 63,859 | 86,108 | 21,915 / 8,545 | 1.3057 |
| First-day PnL follow-up turn 2 (CSI500/uncertainties) | 7 | 6 | — | — | — | 92,000 (poll wall) | — | — |
| First-day PnL follow-up turn 3 (market_reference re-check) | 4 | 4 | — | — | — | 33,600 (poll wall) | — | — |
| Real research plan creation (submit_backtest_job) | 2 | 1 | — | — | — | 4.6 s (poll wall) | — | — |
| Simple DEMO Claude CLI probe (`Reply HELLO`) | 1 | 0 | 100 | — | 1,564 | 2,130 | 354 / 18 | 0.00222 |

Notes:
* `first_visible_token_ms` for turn 1 is late because the model streams a long
  `thinking` block (never shown/stored) before visible answer text; tool requests happen
  early (`first_tool_ms` ~2.6 s).
* Turn 1 used 11 resume rounds because the model issued one tool per round and sometimes
  repeated searches; the service caps tool rounds at 20. Simpler prompts (research plan)
  complete in one tool round (~4.6 s wall, 1 real tool call + 1 final answer).
* Cold start includes CLI spawn + model inference; warm resume avoids re-sending system
  prompt by the CLI. Numbers are measured wall-clock via `/messages` polling (1.5 s
  granularity for turns 2/3), not fabricated.

## 3. Background jobs (real isolated subprocess)

| Job | Mode | Result | Wall time | Notes |
|---|---|---|---:|---|
| Research plan approval → real BACKTEST `job_20261231014521_131516a4` | FORWARD_PAPER | SUCCEEDED | 9.22 s recorded job wall (submit→complete 9.26 s; engine `elapsed_seconds` 8.55 s) | Real Phase 4.1 engine, 2 experiments (vol_20, max_lottery_21), 2024-01-01..2024-03-31; artifacts: plan.json 102 KB, report.html 117 KB, report.md 36 KB, report.json 89 KB, spec.yaml 3.4 KB, run_summary.json, experiments.json; `plan_hash=c4470f49aabb70ca` |
| Real cancel test `job_20261231014537_c2be4071` | FORWARD_PAPER | CANCELLED | <1 s after cancel | RUNNING → CANCELLING → CANCELLED; process group killed; 0 lingering `job_exec` processes |
| Demo BACKTEST via plan | DEMO | SUCCEEDED | ~0.3 s | synthetic labelled job, spec validated; no real engine |
| Demo REPORT_GENERATION | DEMO | SUCCEEDED | 0.17–0.2 s (reported) | deterministic report artifact |
| Demo WAITING_FOR_USER job | DEMO | WAITING_FOR_USER | 0.4 progress | paused awaiting user decision, notification `USER_INPUT_REQUIRED` |

Concurrency/limits: max concurrent agent turns = 2 (`MAX_CONCURRENT_AGENTS`), heavy job
concurrency = 1 (single embedded worker), tool rounds ≤20, CLI round timeout 180 s, job max
runtime default 3600 s (budget plan 60 min), max memory budget 20 GB (advisory; engine
peak reported ~4.5 GB in a standalone run), request body limit 256 KiB.

## 4. Process / memory observations

* Active agent processes/registry size is exposed by `GET /assistant/metrics` and
  `GET /assistant/agents`; active job subprocesses tracked by `JobManager`.
* During the real cancel test no `quantlab.assistant.job_exec` process remained after
  cancellation.
* Server process memory grows with warehouse panels loaded for research jobs; the
  benchmark process peak RSS above includes the production read-only data load.
