# Phase 8.3.1 — Paper Trading Integrity & AI Performance (Design)

Date: 2026-12-31. Branch: `phase8-3-1-trading-integrity` (based on `main` `2135e35`). This
phase is a **correctness, accounting and performance** phase: it does not add new trading
capability, live brokers, real money, timers, or production-data migration without approval.

## 1. Root-cause audit (verified from code + real data, not from docs)

### P0-1 Benchmark
* `paper/pipeline.py::_update_benchmark_nav` (at d5f59f0/2135e35) set `nav=1.0`,
  `daily_return=0.0` whenever `day == inception_date or not hist` — i.e. every account's
  first day was a **placeholder**, ignoring the open→close move of the first building day.
* Later days used `ew_market_return` (close-to-close, all stock bars) and `index_close`
  with a **silent fallback to 0.0** on missing data; B001/B002 were inserted before paper
  accounts but B002's NAV was passed as `benchmark_nav` to paper accounts (also placeholder
  on first day). `nav_history.benchmark_nav` stored `1.000000` on 2026-12-30 for all 7
  paper accounts; B001/B002 accounts had `nav=1.000000, daily_pnl=0`.
* Web `overview.py` computed `relative_csi500_return = cum - csi_ret` using the placeholder
  (0), so it was equal to absolute return; `performance()` labelled `benchmark_nav` as
  close-to-close and B002 had no matching interval. AI tools had `market_reference` from
  raw index bars but no first-day matched-interval benchmark/excess or benchmark status.
* On 2026-12-30 local `index_bars` 000905: open 6284.892 / close 6311.386 / prev close
  6316.007 → open→close **+0.42155%**, close-to-close **−0.07316%**. First-day accounts
  bought at the open, so the matched interval is open→close; close-to-close is the standard
  index daily return and is kept separately.

### P0-2 Execution accounting
* Existing `broker._fees` computed `exec_price = open × (1 ± slippage_bps/10,000)` and used
  that as `trades.price` / `notional`; `slippage_cost` was informational only, cash flow
  used the inflated/deflated price, and `total_cost = commission + stamp + transfer + impact`
  excluded slippage. The 23 fills above day high on 2026-12-30 are exactly this theoretical
  open + 5 bps adverse slippage: for 22/23 the open equals the day high (0.0001–0.0120 CNY
  above high), plus `301322` open 31.29 / high 31.30 / effective 31.3056. High/low were
  never read for execution; there is no data-fabrication bug, but the **representation**
  mixed market price and execution friction.
* No explicit `execution_model_version`, `reference_price`, `execution_price`,
  `execution_notional`, `effective_price`, `total_execution_cost` columns existed; legacy
  rows cannot prove which price was the market reference. Existing formal DBs would need a
  migration to store V2 fields, so the phase adds additive schema only for new isolated DBs
  and an explicit copy-only migration tool; production DB columns are not altered.

### P0-3 Reconciliation
* `account.py::reconcile` is useful but shares assumptions with the ledger writer and
  checks only account-level cash/position/ledger. Missing: independent rebuild from raw
  trades/ledger + nav, daily equity roll-forward, duplicate order/fee checks, future-dated
  row checks, benchmark interval/status check, and a unified CLI with Markdown/JSON and
  non-zero exit codes.

### P1 Attribution
* `paper/attribution.py` returned `NO_PRIOR_DAY` with residual = daily PnL on every first
  day, so 2026-12-30 had no decomposition. The existing subsequent-day decomposition mixed
  impact into `transaction_cost` and did not expose commission/stamp/transfer separately.
  P005's acceptance table had 1,005,581.18 vs ledger 1,005,581.59 (0.41 CNY transcription
  discrepancy); the ledger identity is `1,000,000 − 980,878.45 − 294.28 − 9.78 + 986,764.10
  = 1,005,581.59`.

### P1 AI performance
* Every tool round spawned a new CLI process with `--resume` (project per-turn process);
  full 47-tool catalog (~140 chars/description) was sent each round; one tool per round;
  no tool-result cache by data version; no embedded timing breakdown; only `first_event_ms`,
  `first_visible_token_ms`, `first_tool_ms`, `end_to_end_ms` were recorded. 2026-12-30
  acceptance baseline (n=1 real turn): first visible token 63.9 s, end-to-end 86.1 s.
* SSE already streams events via EventSource with Last-Event-ID; frontend streaming updates
  were coalesced server-side ~400 chars/80 ms, but no elapsed timer/current step/completed
  step count; data source/cutoff/quality warning strip was missing; tool cards lacked
  cache-hit indication; profile breakdown was unavailable.

## 2. Implemented design

### 2.1 Versioned benchmark (`paper/benchmark.py`, `web/services/benchmark.py`)
* **B002 CSI 500** (`000905`): local standardized `index_bars`.
  * First building day (no prior NAV): **matched interval open→close** (account buys at open).
  * Later days: **matched interval close→close** using previous trading day's close.
  * Standard daily return (close→close) is always reported separately; interval explicitly labelled.
* **B001 equal-weight market**: PIT-eligible A-share cross-section from local `stock_bars`
  + `stock_list` (listing date ≤ relevant close; delisted before day excluded). First day
  open→close equal-weight; later days close→close. Missing/suspended bars are **excluded
  and counted** (coverage disclosed; never imputed as 0). No costs, no lots, raw price
  gross return (no dividend reinvestment) — a theoretical benchmark, not tradable.
* Statuses: `READY`, `PARTIAL` (coverage <90% or missing prev close for standard daily
  only), `MISSING_BENCHMARK_DATA`, `WAITING_FOR_DATA`, `NOT_TRADING_DAY`; `matched_interval_return`
  is `null` when unavailable, never 0. `excess_return_metrics` returns `UNAVAILABLE` with
  null excess when benchmark is not `READY`.
* Formulas (decimal ratio, 0.01 = 1%):
  * `absolute_return = end_equity / start_equity − 1` (daily: `daily_return`)
  * `benchmark_return = matched interval return` (B002 first day open→close; later close→close; B001 same convention)
  * `arithmetic_excess_return = absolute_return − benchmark_return`
  * `geometric_relative_return = (1 + absolute_return) / (1 + benchmark_return) − 1`
* Pipeline `_update_benchmark_nav` now computes these values for B001/B002 (no placeholder);
  first day is `not hist or day == inception`; missing data returns `WAITING_FOR_DATA`
  (not 0) and step 10 records benchmark anomalies; paper accounts receive B002's matched
  benchmark NAV.
* **No production rewrite**: the ORIGINAL production DB keeps its placeholder rows. Web/
  tools/CLI compute a read-only **derived v2 view** (`view_label:
  RESTATED_DERIVED_BENCHMARK_VIEW`) cached per request; stored placeholders are flagged
  (`stored_benchmark_nav_is_placeholder`). Overview, Paper, Account Detail, performance,
  attribution, AI tools and CLI all use the derived view.

### 2.2 Versioned execution model (`paper/execution_model.py`, `broker.py`, `models.py`, `db.py`, `account.py`)
* `THEORETICAL_OPEN_V1` (legacy, historical rows): `execution_price = effective_price =
  slippage-adjusted fill`; slippage embedded in price and informational only; `total_cost`
  excludes slippage. Original rows are never modified.
* `THEORETICAL_OPEN_V2` (new default for new DBs/runs):
  * `reference_price` = legal raw opening price (`stock_bars.open`);
  * `execution_price` = theoretical open market fill = raw open;
  * `execution_notional` = qty × execution_price;
  * `effective_price` = economic price incl. adverse slippage/impact (same rounded value
    as legacy fill price, so economics are identical);
  * `effective_notional` (stored in backward-compatible `notional`) = qty × effective_price;
  * `commission`, `stamp_duty`, `transfer_fee` explicit statutory fees based on
    `effective_notional`; `slippage_cost` and `impact_cost` separate economic components
    embedded **once** in effective notional; `total_execution_cost` = all five;
    `total_cost` remains backward-compatible (excludes embedded slippage);
  * cash identity: BUY `execution_notional + total_execution_cost = effective_notional +
    commission + transfer_fee`; SELL `execution_notional − total_execution_cost =
    effective_notional − commission − stamp_duty − transfer_fee`; neither slippage nor
    impact is deducted twice.
* High/low are **post-trade audit only** — never used to clip/choose fills. V2
  `execution_price` is inside the observed day range; effective price may exceed high when
  open=high and adverse 5 bps is applied (23 cases).
* Schema: new DBs get V2 columns; existing DBs are untouched; `paper execution-migrate`
  default dry-run reports missing columns/source hash/rollback plan; `--apply` requires an
  explicit isolated `--target-db` and refuses in-place source migration.
* `execution_audit` checks fields/directions/fees/notional/duplicates/limits/cash and
  explains abnormal fills; `replay_v1_v2` replays the frozen order instructions in memory
  from initial cash on first-day data, proving identical cash/equity/NAV/PnL/fees and
  showing the presentation difference in execution notional and execution-price range.
* Unavailable capabilities are explicit (opening-auction volume/depth, exact exchange
  fills, calibrated impact, historical limit prices for 2026-12-30, broker routing);
  theoretical limit/suspension/T+1/lot rules remain in the broker. V1/V2 replay does not
  support multi-day prior-state replay from initial cash (returns `UNSUPPORTED_MULTI_DAY_REPLAY`
  rather than guessing prior positions).

### 2.3 Independent reconciliation (`paper/reconciliation.py`)
* No reuse of `AccountService.reconcile`/ledger writer: reads raw tables + local bars.
* Checks per account/date: cash+market_value=equity (accounts, nav snapshot); previous
  equity + daily_pnl = current equity (initial capital on first day); NAV/daily/cumulative
  return identities; cash rebuilt from raw trade flows + ledger corporate actions;
  positions rebuilt from trades/bonus/delisting; trade notional/effective vs execution
  notional; per-trade fee identity and ledger fee events; duplicate trade/order/fee/
  ledger idempotency; order filled quantity vs trade quantity; future-dated order/trade/
  ledger rows; PIT prediction signal_date < target date; attribution sum identity;
  benchmark matched status/interval + stored placeholder warning.
* Errors carry account/date/code/field/expected/actual and make `valid=false`; warnings are
  disclosed (legacy stored benchmark placeholders). Not stored/written to the production DB.
* CLI: `paper reconcile`, `paper audit`, `paper execution-audit`, `paper benchmark-check`,
  `paper execution-migrate` — Markdown default, `--json`, `--output`, `--account(s)`,
  `--date`/`--start`/`--end`, non-zero exit on errors/unavailable benchmark.

### 2.4 Attribution v2 (`paper/attribution.py`, `web/services/attribution.py`)
* First-day `FIRST_DAY_OPEN_BUILD` when no prior NAV row and trades/positions exist:
  `overnight_pnl=0`; `intraday_market_pnl = Σ end_qty × (close − open)`;
  slippage/impact/commission/stamp/transfer from trades; corporate action/delisting from
  ledger; `residual = actual − sum`. Missing bars → `PARTIAL`, residual retained.
* Subsequent days: overnight prior holdings × (open − prev close), intraday end holdings ×
  (close − open), plus mutually exclusive slippage, impact, commission, stamp duty,
  transfer fee, corporate action, delisting, residual. Identity is enforced by tests and
  reconciliation.
* Non-additive explanatory views (never added to PnL): benchmark relative view
  (`absolute_return`, matched `benchmark_return`, arithmetic/geometric excess, and a
  benchmark-relative market/selection split), cash drag, unfilled opportunity, stale/
  suspended impact; per-symbol contributions, top contributors/detractors, aggregate
  attribution across all PAPER accounts, cost share ratios; `availability.status` =
  `COMPLETE|PARTIAL`.
* ORIGINAL stored `NO_PRIOR_DAY` rows are preserved; Web computes a **read-only derived
  v2** attribution (`DERIVED_V2_READ_ONLY`) for display; new pipeline runs persist v2.
* `docs/PHASE8_3_1_FIRST_DAY_ANALYSIS.md` is generated programmatically by
  `scripts/phase83_1_data_acceptance.py`; P005 ledger identity is computed directly from
  trades/positions/accounts.

### 2.5 AI performance (`assistant/tools.py`, `assistant/service.py`, frontend)
* **Profiling first** (measured via `scripts/benchmark_phase83_1.py` + real turns timings):
  new `timings.breakdown`: request ingest, queue wait, per-round runtime startup
  (`first_event_ms`), model first event, model first text, tool execution total/by tool,
  model runtime/reasoning duration recorded only (external CLI duration, includes startup +
  tool-result round-trip; not chain-of-thought), `tool_planning_ms` explicitly null
  (not separable), response finalize, total, rounds detail, cache hits, parallel batches.
* **Optimizations (no security relaxation):**
  * compact tool catalog (first sentence ≤110 chars) instead of full 47-tool descriptions;
  * tool result cache keyed by `mode|data_version|context fingerprint|tool|canonical args`
    (READ/ANALYZE + side-effect none only, TTL 30 s, max 256, deep copy) — identical
    same-version calls hit cache and are still audited; cache_hit badge in UI;
  * **bounded parallel tool batch**: `extract_tool_requests` accepts
    `{"quantlab_tool_requests": [...]}` (up to 4; prompt says up to 3 independent
    READ/ANALYZE tools); all-safe batches execute in `ThreadPoolExecutor(max_workers=3)`,
    persistence serialized with a lock; single/non-safe batches stay sequential;
    RESERVE/WRITE tools never parallelized; tool results feed the next model round together;
  * immediate `agent_message_started` before CLI spawn; `agent_progress` events
    (`runtime_calling`, `tool_executing`, `tools_completed` with per-step duration/cache);
    precise UI elapsed timer, current step, completed step count, cache-hit badge;
  * cancellation path unchanged (cancel event + process-group kill; partial text saved);
  * frontend strips raw progress codes and shows compact data provenance strip (data source,
    data cutoff/as_of, data_version, quality warnings/context warnings, DEMO badge).
* Targets are goals, not fabricated acceptance: local UI request feedback <500 ms,
  first valid progress event <2 s, simple account query <10 s, complex analysis first
  useful result <15 s, complete <45 s. Real measurements and external-model limits are in
  `PHASE8_3_1_PERFORMANCE.md`.

### 2.6 Web workspace additions (no new nav menu, existing design system)
* **Overview**: compact benchmark & accounting strip (status, interval, absolute, benchmark,
  arithmetic/geometric excess, standard daily, accounting status/warnings, derived label);
  ranking row shows benchmark return beside excess; comparison table adds benchmark column.
* **Paper Trading / Accounts**: benchmark strip via `/api/v1/benchmark-check`; account
  columns for benchmark return / arithmetic excess; accounting status derived per account.
* **Trades**: `/api/v1/execution-audit` strip (status, model version, trades, above-high
  effective vs execution, below-low, expandable abnormal-fill table + explanation);
  V2 columns (reference/execution/effective price, execution notional, total execution
  cost); click row to expand full execution detail (fee basis, all components).
* **Account Detail**: benchmark/accounting strip; inline attribution uses granular v2
  components + benchmark-relative returns; independent reconciliation section with
  expandable errors/warnings and rebuilt totals; trades table shows V2 fields.
* **Attribution tab**: granular mutually exclusive components, cost breakdown, benchmark
  relative view, completeness/origin badges, per-symbol slippage/impact/commission/transfer
  columns; history chart uses v2 additive keys when present.
* **AI Assistant**: elapsed timer, current step/working text, completed step count, cache
  badge, data provenance/cutoff/quality-warning strip, existing cancel/stop/regenerate/
  Markdown/KaTeX/tables/citations preserved.
* DEMO stays clearly synthetic (`SYNTHETIC_DEMO` benchmark status, strip hidden/neutral).

### 2.7 Data protection and provenance labels
* Production `paper.sqlite`, `forward.sqlite`, `daily_observation` and frozen predictions
  are read-only; NO migration is applied to production; `paper execution-migrate` only
  writes an explicit isolated copy and records source/target hashes. Derived v2 views are
  read-time; ORIGINAL rows untouched.
* Labels: **ORIGINAL** (stored historical rows), **RESTATED** / derived v2 read-time view
  (`RESTATED_DERIVED_BENCHMARK_VIEW`, `DERIVED_V2_READ_ONLY`), **REPLAY** (isolated V1/V2
  replay; synthetic replays), **TRUE_PROSPECTIVE** (forward ledger; daily observations are
  separate and never rewritten).
* No real broker/orders/timers; no Git history rewrite; no data/artifacts/secrets committed.
