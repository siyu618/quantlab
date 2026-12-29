# Phase 7 Architecture Audit

Date: 2026-12-29. Scope: existing `forward/`, `backtest/`, `accounting/`, `execution/`, `portfolio/`, `risk/`, `engine/`, `phase6/`, `data/`, `storage/` plus production artifacts (`/Users/zhiyutian/quantlab/data`, `/Users/zhiyutian/quantlab/artifacts`).

## 1. Production forward ledger (read-only observation)
- SQLite `artifacts/forward/forward.sqlite` (tables `strategies` 9, `observations` 18, `evaluations` 9, `events` 27) plus immutable JSON payloads under `predictions/` (9 v2 true-prospective + 9 legacy backfilled), `evaluations/` (9 legacy `INSUFFICIENT_DATA` files), `strategies/` (9 frozen definitions), `reports/`, `manifest.json`.
- Real TRUE_PROSPECTIVE count: 9 (signal 2026-12-29, target 2026-12-30 09:30 CST, committed 2026-12-29T09:46Z). Hashes recorded in backup audit `artifacts/forward/backups/pre_phase7_20261229T105923Z/audit_report.json`.
- **P0 findings**
  1. `evaluate_forward` skipped any observation with an existing `evaluations` row; `INSUFFICIENT_DATA` from an early call became permanently terminal (observed 9 legacy `INSUFFICIENT_DATA` evaluations for target 2026-12-29).
  2. `committed_at` was sampled *before* the SQLite commit/file write, so a crash could leave a "committed" timestamp without durable persistence. Crossing the open could only be judged from a pre-commit timestamp.
  3. Legacy v1 evaluation renormalised returns to symbols with both entry/exit prices, silently dropping suspended/delisted/missing symbols (return bias).
- **Fixes**: lifecycle separated from immutable provenance (`WAITING_FOR_ENTRY/EXIT/DATA/PARTIALLY_EVALUATED/BLOCKED/FAILED/EVALUATED`, append-only `evaluation_attempts` + `evaluation_events`, auto-retry, validated EVALUATED only terminal); protocol v3 writes immutable payload → commits DB row (provisional `INCONCLUSIVE`) → re-reads from fresh connection + verifies file hash + fsync → samples `persistence_confirmed_at` from real clock → appends immutable publication confirmation; crash/unconfirmed never backfilled; v2 evaluation records initial weights, actual fill weights, unfilled cash weight, frozen positions, missing valuations, valuation policy and uncertainty range.

## 2. Backtest core rules (reused, not duplicated)
- `execution/costs.py` `CostModel`: commission 3bp min 5 CNY, historical sell stamp duty (0.10% until 2023-08-27, 0.05% from 2023-08-28), historical transfer fee (0.006% → 0.002% → 0.001% from 2022-04-29), adverse slippage bps, optional market impact; all fees rounded to cents. Paper broker constructs the same `CostModel`; no second fee schedule exists.
- `execution/rules.py`: board detection (main/ChiNext 100-lot, STAR 200+1, BSE 100+1), theoretical limit prices (+/-10% main, +/-5% ST main, +/-20% STAR/ChiNext since 2020-08-24, +/-30% BSE), ex-rights reference price, IPO <10 days exemption. Paper broker calls these directly.
- `accounting/account.py`: weighted-average cost basis (buy fees capitalised, sell fees reduce proceeds, bonus shares keep basis), dividend tax helper, delisting haircut valuation, account identity `total_assets = cash + positions + receivables`; referenced in tests; paper ledger implements the same identities with Decimal precision and an append-only event stream.
- Portfolio engine (`portfolio/engine.py`): vectorised next-open execution, T+1 sellable, limit/suspension checks, delisting settlement (`settle_last_close` default), corporate action reconciliation against adj-factor ratios (`portfolio/corporate_actions.py`). Paper broker mirrors these rules; replay comparison documents the remaining implementation differences explicitly.

## 3. Accounting / execution / risk gaps found
- No persistent per-account simulated cash/position ledger with auditable event history existed; `accounting.Account` is an in-memory reference used for tests.
- No order state machine (CREATED/VALIDATED/SUBMITTED/PARTIALLY_FILLED/FILLED/REJECTED/CANCELLED/EXPIRED/DEFERRED) or idempotency keys existed for paper trading.
- No position manager with separate valuation/tradability status (`LIVE_PRICE/STALE_PRICE/MISSING_PRICE`, suspension/delisting flags, stale age).
- No paper broker capacity model distinguishing full-open theoretical fill, conservative open assumption, ADV participation and stress; opening-auction volume is not public data.
- `risk/` contains factor risk/exposure modules but no account-level daily risk monitor with alert rules/INSUFFICIENT_HISTORY handling.
- No daily PnL attribution reconciling to actual account equity change; no daily pipeline, scheduler helpers, paper dashboard, or 14-question digest.

## 4. Data completeness audit (2026-12-29 ~19:47 CST)
- Warehouse `data version` after phase7 index update: `dv_78cf1f31192d` (previous `dv_70baf4ef4ea4` preserved in versions).
- `stock_bars` latest 2026-12-29 (5,575 symbols; 12,059,594 rows); `index_bars` incrementally updated 2026-12-24..2026-12-29 for 6 indices; `000300/000905/000852/932000` all latest 2026-12-29.
- `trade_calendar` max 2026-12-31; `stock_dividends` ex_date max 2026-12-30 (announced ex-date; applied only on ex-date, PIT); `adj_factors`/`suspensions`/`st_status`/`delistings`/`stock_list` present. Details: `artifacts/paper/data_completeness.json`.
- Known gaps remain documented in `gaps.py`/`docs/DATA_COVERAGE.md`: free-float history for delisted names (estimated overlay only), opening-auction volume/orderbook, calibrated market impact, historical SH/BJ ST coverage, historical limit prices (theoretical model).

## 5. SQLite/state & scheduling audit
- Forward ledger uses short-lived SQLite connections; evaluations were append-only files but DB writes were not transactional across multiple observations. Paper store uses WAL + `BEGIN IMMEDIATE` transactions + deterministic idempotency keys; forward v3 uses explicit two-phase commit/confirmation.
- No scheduler existed; `docs/PHASE6_RESULTS.md` documents launchd/cron examples only. Phase 7 adds dry-run launchd plist generation, single-instance flock, heartbeat, log rotation, retry-times config and doctor; **no system timer/cron/login item was installed**.
- Time semantics: existing forward timestamps use UTC with CST market-open boundaries (09:30 CST) and data availability 15:00 CST; close time is not local publication time (observed 2026-12-29 bars published ~17:01 CST). Phase 7 pipeline records trading_date vs real processing_time and separates HISTORICAL_REPLAY/FORWARD_PAPER modes.

## 6. Phase 6 residuals found (see PHASE6_CORRECTIONS.md)
- `alpha_library._metrics_from_report` used `next(iter(rank_ic_table.values()))` (default first metric).
- Registered illiquidity-regime plan hash `30be93ce7625a88b` ≠ executed plan `8af036df8986da9e` with identical spec_hash/data_version; registered plan payload JSON not archived.
- Hypothesis validation lacked direction/orientation/primary-path/criteria-type consistency checks (e.g., `phase6_h_a_payload.json` expects POSITIVE but acceptance criterion requires `rank_ic.hac_t <= -2`).
- Budget `used_configs` counter was bookkeeping-inconsistent historically; real DB now has `used_configs=30` but the counter had no reconciliation helper.
- Delisting haircut scenario subtracted haircut linearly from final NAV producing negative adjusted NAV; must be separated from full cash-constrained rerun (unlevered account NAV ≥ 0).
