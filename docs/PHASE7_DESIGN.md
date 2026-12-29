# Phase 7 Design — Paper Trading & Continuous Forward Validation

Phase 7 adds a persistent, resumable, local-simulation paper-trading layer on top of the existing forward observation ledger, data warehouse, backtest rules and risk modules. It never places broker/live orders, never uses real money, never installs timers, and never mutates existing true forward prediction records.

## 1. Time semantics
- `trading_date` / `effective_time`: historical or current trading day and the market event time (e.g., target 09:30 CST open).
- `market_event_time`: pre-defined historical open/close; `data_available_at` / `source_data_available_at`: 15:00 CST after signal close (conservative; real publication can be later).
- `processing_time` / `recorded_at`: real UTC wall clock when the process executed. In HISTORICAL_REPLAY the market time is historical while processing time is the real current clock; never simulated back-dated processing timestamps.
- Modes: `FORWARD_PAPER` (production paper DB + frozen signals; new true predictions only via forward pipeline) and `HISTORICAL_REPLAY` (isolated DB, labelled; never writes forward ledger or production paper DB).
- Missing prior frozen prediction on a due rebalance date → `MISSED_SIGNAL`; never backfilled as formal forward return.

## 2. Forward protocol v3 (persistence-time proof)
Publishing flow: compute → assemble immutable payload (`computed_at`, `payload_created_at`, `persistence_started_at`, `source_data_available_at`, `target_execution_time`) → atomic write-once file + fsync → DB transaction inserts observation with provisional `INCONCLUSIVE` and `V3_PERSISTENCE_UNCONFIRMED` → commit → verify via fresh connection + file sha256 + fsync → sample real `persistence_confirmed_at` → write immutable publication confirmation file + DB row and finalise provenance.
Classification: `TRUE_PROSPECTIVE` iff `source_data_available_at <= computed_at <= persistence_confirmed_at < target_execution_time` plus cutoff/signal/target/weight validity; `BACKFILLED` if confirmed at/after open; `INVALID` structural violation; `INCONCLUSIVE` if process crashed/unconfirmed (never backfilled later; orphan payload refused confirmation on rerun). v1/v2 records keep original classes/hashes and are never upgraded. v3 payload hash covers pre-confirmation fields; confirmation is a separate immutable append-only record.

## 3. Evaluation lifecycle (Track A)
Immutable provenance is separated from mutable lifecycle: `PENDING / WAITING_FOR_ENTRY / WAITING_FOR_EXIT / WAITING_FOR_DATA / PARTIALLY_EVALUATED / EVALUATED / BLOCKED / FAILED`. Only validated `EVALUATED` is terminal success and counted; waiting states auto-retry; attempts append-only (`evaluation_attempts`, per-attempt JSON files, `evaluation_events`). Legacy `INSUFFICIENT_DATA` remains on disk/DB and is re-evaluable. Missing quote classification: known suspension/delisting vs data-missing/late. Evaluation v2 never silently drops symbols: missing entry → unfilled cash (0 return weight); missing suspended/delisted exit → frozen position at last valid close + uncertainty range low = total loss, high = frozen mark; missing data → waiting/partial, not final. Legacy v1 simplified convention labelled and preserved.

## 4. Accounts, ledger, positions, OMS, broker
- 7 paper accounts P001..P007 mapped to frozen forward strategies (low_amount_top30, min_float_market_cap_top30, low_volatility_top30, ivol_proxy_top30, max_lottery_low_top30, reversal20_negative_control, random_top30_seed20260101) + B001 theoretical EW / B002 CSI500 theoretical NAV; each 1,000,000 CNY.
- Ledger event types: INITIAL_CAPITAL, BUY, SELL, COMMISSION, STAMP_DUTY, TRANSFER_FEE, SLIPPAGE (informational, embedded in fill price, never double-deducted), DIVIDEND, BONUS_SHARE, DELISTING_SETTLEMENT, CASH_FREEZE, CASH_RELEASE, MARK_TO_MARKET, CORRECTION. Cash buckets available/frozen/unsettled; Decimal arithmetic; persisted canonical decimal strings; per-event cash/position before/after; daily reconciliation rebuilds buckets/positions/fees.
- Position Manager separates valuation status from tradability; T+1 `available = total - frozen - today_buy`; stale/missing price keeps last valid price with age, never drops position.
- OMS: order states CREATED/VALIDATED/SUBMITTED/PARTIALLY_FILLED/FILLED/REJECTED/CANCELLED/EXPIRED/DEFERRED; idempotency key; targets→orders vs holdings; identical adjacent targets → carry (no churn); open-order cancellation on new target; partial/deferred carry; order events.
- Paper broker reuses `execution/costs.py` and `execution/rules.py`; 4 models: THEORETICAL_OPEN, CONSERVATIVE_OPEN (prior-day volume × assumed fraction), ADV_CONSTRAINED (prior 20d ADV × participation), STRESS_EXECUTION (3× slippage + impact + half participation). Uses only target-day open and pre-execution known history; never target-day high/low/close/volume.

## 5. Daily pipeline (17 steps)
1 Calendar Check → 2 Data Availability → 3 Incremental Update → 4 Data Quality Audit → 5 Corporate Actions (+ day rollover & settlement) → 6 Apply Prior Frozen Orders → 7 Simulate Executions → 8 Update Positions → 9 Settle Trades → 10 Mark to Market (incl. delisting settlement & benchmark NAV) → 11 Account Reconciliation → 12 Evaluate Matured Forward Predictions + Track A → 13 Compute New Signals (weekly schedule only) → 14 Freeze Next-Day Predictions → 15 Risk Analysis → 16 Daily Report → 17 Archive State. Deterministic run id per day/mode; completed steps skipped on rerun; waiting/blocked steps retried; every step records idempotency key, inputs/outputs, elapsed, error, reason, retry count, gate.

## 6. Dual-track evaluation, risk, attribution, dashboard, scheduler
- Track A signal observation: next-open→next-next-open, forward 1/5/10/20d close returns, Rank IC (target scores; disclosed selected-cross-section), direction consistency, quantile returns, valid count, missing ratio. Track B continuous accounts: 1M CNY, weekly rebalance only on frozen schedule, realistic local fills/costs.
- Risk monitor: account equity/returns/excess/drawdown/rolling vol (N/A INSUFFICIENT_HISTORY <20 obs)/cash expsoure/position concentration/industry/size/liquidity/suspended/delisting/stale/turnover/execution/cost metrics; YAML alert rules recorded first, no post-hoc behavior changes.
- Attribution: exact additive decomposition (market contribution, security selection, corporate action, slippage, transaction cost, delisting loss, residual) reconciled to actual daily PnL; non-overlapping informational views reported separately.
- Dashboard: self-contained offline HTML (no CDN), formal data or explicit empty state; separate DEMO-tagged replay dashboard.
- Scheduler: launchd plist dry-run, cron example, single-instance flock, heartbeat, retry times 16:30..20:00 CST, doctor, log rotation; install refuses without explicit authorization env.
- Digest: 14-question local Markdown/JSON daily and forward digests.

## 7. Acceptance separation
Implementation complete / synthetic tests pass / historical replay success / real prediction generated / real simulated fill / realized forward return are reported separately; future-dependent items are `PENDING` with earliest legal time (2026-12-30 open fills; 2026-12-31 open evaluation).
