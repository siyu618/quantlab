# Phase 8.3.1 — AI Research Assistant Performance Profiling & Optimization

All timings are real measurements; no waits/loading animations are counted as model answers. Profiling tools: `scripts/benchmark_phase83_1.py` (local cold/warm tools + in-process HTTP) and `scripts/phase83_1_ai_acceptance.py` (real Claude Code CLI + local tools, 8 questions, n=8). Raw: `artifacts/phase8_3_1/performance_forward_paper.json`, `docs/acceptance/phase8_3_1_ai_acceptance.json`.

## 1. Method and profiling breakdown

- **Local**: `AssistantService` created once; cold = cleared in-memory tool result cache + workspace cache before each sample (OS page cache/imports remain warm); warm = repeated same-data-version call hitting tool cache; n=3 samples per case; HTTP measured in-process with FastAPI TestClient after startup; **small sample** (n=3) so p95 is an order-of-magnitude indicator, not a stable percentile.
- **Real AI**: real Claude Code CLI `2.1.358` in restricted tool-free structured mode, real local QuantLab tools reading production data READ-ONLY, isolated temporary assistant runtime, one new session per question, n=8 questions (all status READY, failure rate 0/8). External model is a shared local backend; exact latency varies with model/backend state.
- **Timing fields** (`timings.breakdown`): `http_request_ingest_ms`/`server_submit_ms` (start_turn), `queue_wait_ms`, `runtime_startup_ms_by_round` (first CLI event/process init), `model_first_event_ms`, `model_first_text_ms`, `tool_planning_ms` (explicitly null — not separable from external runtime), `tool_execution_ms_total` (tool batch wall time in current code; older recorded run stores per-tool sum, see note), `tool_execution_ms_by_tool`, `model_runtime_ms_total_recorded_only` / `model_reasoning_ms_recorded_only` (external CLI call duration recorded only; includes startup and tool-result round-trip, **not** internal chain-of-thought), `response_finalize_ms`, `total_duration_ms`, `rounds_detail` (per round duration/first event/first token/parallel batch/tool count), `tool_cache_hits`, `parallel_batches`.
- **Client rendering**: not measured server-side; browser capture during streaming shows first UI elapsed/status within ~0.5 s of send (screenshot 06) and the frontend timer updates every 500 ms. UI feedback is not counted as a model answer.
- **Correction note on recorded run**: the saved 8-question acceptance run was produced just before the final tool-wall-time patch; its `tool_execution_ms_total` is the sum of per-tool durations (3 parallel tools overlap), so `model + sum(tool)` can slightly exceed `total`. Wall tool time is strictly smaller; model share is therefore at least the computed ratio below. New runs use wall time and also record per-tool durations separately.

## 2. Before optimization (recorded at d5f59f0)

From the previous real acceptance (n=1 complex turn, 10 tools, 11 rounds): first tool ~2.6 s, first visible answer ~63.9 s, end-to-end ~86.1 s. Only the four coarse timings existed; every tool round started a new CLI process; 47-tool full catalog re-sent each round; one tool per round; no tool cache; no progress/timing breakdown.

## 3. Optimizations implemented

- compact tool catalog (first sentence ≤110 chars) sent instead of full descriptions; prompt includes current local data context (`latest_complete_trading_day`, `data_version`) and warns that 2026-12-31 may be pending;
- tool result cache keyed by mode + data_version + context fingerprint + tool + canonical args for READ/ANALYZE side-effect-none tools (TTL 30 s, max 256, deep copy); cache hits are still audited and marked;
- bounded parallel batch: `extract_tool_requests` accepts `quantlab_tool_requests` array (up to 4; prompt ≤3 independent READ/ANALYZE tools); safe batches use `ThreadPoolExecutor(max_workers=3)`; non-safe/write tools sequential; results returned together; persistence serialized;
- immediate `agent_message_started` before CLI spawn; `agent_progress` (`runtime_calling`, `tool_executing`, `tools_completed` with per-step duration/cache); UI elapsed timer/current step/completed steps/cache badge/provenance strip; unchanged cancel/stop process-group kill and partial-text persistence;
- no security relaxation: same restricted tool-free CLI flags, whitelist/argument validation, CSRF/auth, read-only tools, no permission bypass; 47 tools unchanged.

## 4. New real-AI measurements (8 questions, n=8)

| Question | Status | Elapsed (s) | Tools | Rounds | Parallel batches | First event (ms) | First visible (ms) | First tool (ms) | E2E (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| q1_first_day_loss | READY | 24.04 | 4 | 3 | 1 | 138 | 16633 | 2558 | 23739 |
| q2_beat_csi500 | READY | 40.86 | 7 | 5 | 2 | 191 | 24923 | 4485 | 40628 |
| q3_excluding_costs | READY | 11.69 | 2 | 2 | 1 | 188 | 2295 | 3507 | 11555 |
| q4_top_loss_stocks | READY | 43.81 | 11 | 6 | 3 | 222 | 2564 | 3139 | 43645 |
| q5_23_above_high | READY | 18.82 | 3 | 2 | 1 | 161 | 12257 | 4735 | 18691 |
| q6_accounting_anomaly | READY | 22.53 | 5 | 3 | 2 | 155 | 6444 | 3405 | 22063 |
| q7_price_vs_costs | READY | 63.33 | 9 | 5 | 4 | 130 | 56469 | 10999 | 62937 |
| q8_low_vol_proof | READY | 27.66 | 10 | 5 | 3 | 166 | 1938 | 2696 | 27346 |

- First runtime/progress event: n=8, p50 **166 ms**, p95 **222 ms**, min 130 ms, max 222 ms (UI `agent_message_started` emitted synchronously in ~2 ms server submit before CLI spawn).
- First tool call: n=8, p50 **3507 ms**, p95 **10999 ms** (CLI startup + model first tool request + first tool execution).
- First visible model text: n=8, p50 **12257 ms**, p95 **56469 ms**, min 1938 ms, max 56469 ms — highly variable because the external model may emit no text until after tool rounds (e.g., Q7 56.5 s).
- End-to-end: n=8, p50 **27346 ms** (27.3 s), p95 **62937 ms** (62.9 s), min 11555 ms (11.6 s), max 62937 ms (62.9 s); failure rate **0/8**; total tool calls 51, rounds 31, parallel batches 17.
- Timing split (recorded-only sum across 8): external model/CLI runtime **224.9 s**; per-tool duration sum **51.1 s** (overlaps in parallel batches; wall tool time lower); runtime startup per round p50 ~129 ms / p95 ~167 ms; response finalize p50 ~5.5 ms. External model service is the dominant bottleneck (≥~90% of total wall).
- Cache hits in this real run: 0 (8 distinct questions/sessions; no repeated identical tool+args). Warm-cache behavior is validated by the local benchmark below (3/3 hits).

### Goals vs observed

| Goal | Result |
|---|---|
| UI request feedback <500 ms | **Achieved**: `server_submit_ms` ~2.4 ms; UI renders user message/streaming/elapsed on send; browser capture shows elapsed/status in <0.5 s. |
| First valid progress event <2 s | **Achieved**: runtime first event p50 166 ms / p95 222 ms (first tool execution p50 3.5 s). |
| Simple account query <10 s | **Mixed**: local tool cold p50 ~2.3 s (<10 s); full real assistant simple prompts Q3 11.7 s, Q6 22.5 s, Q8 27.7 s exceed 10 s due external model latency. |
| Complex analysis first useful result <15 s | **Mixed**: median first visible text 12.3 s (<15 s), p95 56.5 s; 5/8 questions first visible ≤15 s. |
| Complex analysis complete <45 s | **Mixed**: median 27.3 s (<45 s), 6/8 ≤45 s, p95 62.9 s (Q7 62.9 s, Q4 43.8 s, Q2 40.6 s). |

## 5. Local cold/warm benchmark (n=3, production read-only)

| Case | Cold p50 (ms) | Cold p95 (ms) | Warm p50 (ms) | Warm p95 (ms) | Warm cache hits |
|---|---:|---:|---:|---:|---:|
| tool get_account_summary | 2312.4 | 2364.69 | 3.99 | 4.21 | 3/3 |
| tool compare_accounts | 2265.93 | 2285.85 | 2.52 | 2.83 | 3/3 |
| tool get_account_attribution | 603.2 | 609.01 | 2.71 | 4.57 | 3/3 |
| tool get_forward_summary | 30.42 | 89.05 | 1.39 | 1.82 | 3/3 |
| tool list_factors | 87.01 | 97.75 | 1.72 | 2.12 | 3/3 |
| HTTP /api/v1/overview?range=ALL | — | p50 1.84 / p95 6417.69 | — | — | status 200 |
| HTTP /api/v1/accounts | — | p50 2.78 / p95 4.38 | — | — | status 200 |
| HTTP /api/v1/accounts/P005 | — | p50 2.42 / p95 3.1 | — | — | status 200 |
| HTTP /api/v1/attribution?account_id=P005&date=2026-12-30 | — | p50 3.15 / p95 613.14 | — | — | status 200 |
| HTTP /api/v1/benchmark-check?date=2026-12-30 | — | p50 1.5 / p95 2.16 | — | — | status 200 |
| HTTP /api/v1/execution-audit?date=2026-12-30 | — | p50 2.04 / p95 50.54 | — | — | status 200 |

- Quick Query (local deterministic): p50 0.47–1.96 ms, p95 ≤28.3 ms across 3 queries (<500 ms target). HTTP GET warm p50 1.5–3.2 ms; cold first request `/api/v1/overview?range=ALL` p95 ~6.4 s (loads/parses raw bars for derived benchmark + independent reconciliation, cached 10–60 s; `/api/v1/accounts` and `/api/v1/benchmark-check` are ms after cache).
- Tool result cache reduces repeated `get_account_summary` from cold p50 ~2.31 s to warm p50 ~4.0 ms; `compare_accounts` ~2.27 s → ~2.5 ms; `get_account_attribution` ~603 ms → ~2.7 ms. Cold includes loading standardized bars for B001/B002 benchmark and reconciliation on the first call; subsequent calls use cache.
- The overview cold ~5–6 s is the main local cold cost (benchmark B001 + independent reconciliation over raw parquet). It is cached; a persisted precomputed benchmark/reconciliation view would reduce first-request latency (not implemented to avoid writing production artifacts without approval).

## 6. Limitations / remaining

- External model latency dominates and is outside QuantLab control; p95 targets for first visible answer and complete complex analysis are **not met** (62.9 s vs <45 s p95; Q7 63.3 s with 9 tools/5 rounds). The 8-question run has n=8 and one model/backend state; p95 is unstable.
- The real run recorded before the final wall-time formula patch; model + per-tool sum can slightly exceed total due parallel per-tool overlap. New runs report batch wall time plus per-tool durations.
- One real turn (Q8 in the second acceptance run) emitted the malformed tool name `quantlab_tool_requests` (plural); the gateway safely rejected it as `UNKNOWN_TOOL` (audited) and the model recovered and produced a correct insufficient-evidence conclusion. This is an external-model formatting quirk, not a permission/security bypass; prompt and parser remain defensive.
- Browser rendering time is not in server timings; frontend progression is verified visually/Playwright (0.5 s timer update, streaming row, no raw progress codes).
