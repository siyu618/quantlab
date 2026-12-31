# Phase 8.3.1 — Versioned Execution Model & 210-Trade Audit

## 1. Versioned model

### THEORETICAL_OPEN_V1 (legacy, ORIGINAL rows)

- `execution_price = effective_price = rounded(open × (1 ± slippage_bps))`; slippage is embedded in the fill price and only reported informationally; `total_cost = commission + stamp + transfer + impact` (slippage excluded). No V2 columns in the ORIGINAL production DB.

### THEORETICAL_OPEN_V2 (new default for new DBs/runs)

| Field | Meaning | Cash / accounting treatment |
|---|---|---|
| `reference_price` | legal raw opening price (`stock_bars.open`) | market reference only |
| `execution_price` | theoretical open market fill = raw open (no slippage/impact) | `execution_notional = qty × execution_price` |
| `effective_price` | economic price including adverse slippage/impact | `effective_notional = qty × effective_price` (stored as backward-compatible `notional`); cash flow basis |
| `slippage_cost` | adverse slippage from raw open to no-impact price | embedded once in `effective_notional`, not separately deducted from cash |
| `impact_cost` | stress impact remainder (0 in THEORETICAL_OPEN) | embedded once in `effective_notional` |
| `commission` / `stamp_duty` / `transfer_fee` | explicit statutory fees on `effective_notional` | deducted/credited separately in cash; rounded to cents; commission min CNY 5 |
| `total_cost` | legacy-compatible: commission + stamp + transfer + impact | reporting only |
| `total_execution_cost` | commission + stamp + transfer + slippage + impact | all-in economic friction |
| `execution_model_version` | `THEORETICAL_OPEN_V1` / `_V2` | provenance label |

Cash identities (no double count):
- BUY: `cash_out = effective_notional + commission + transfer_fee = execution_notional + total_execution_cost`
- SELL: `cash_in = effective_notional − commission − stamp_duty − transfer_fee = execution_notional − total_execution_cost`

V1 and V2 have **identical quantities and economics** when quantities/config are unchanged; V2 only separates the market reference from friction. The difference `effective_notional − execution_notional` equals slippage + impact.

### Multi-day replay (final hardening)

`replay_v1_v2_multi_day(paper_store, data, start, end, account_id=None)` and single-day `replay_v1_v2` share an engine that reconstructs state strictly before the replay start from the latest `nav_history` snapshot (cash buckets, positions quantity/average cost/last price, previous NAV/equity), pending orders (`requested − trades before start`), prior trades/ledger and prior execution-model provenance; current positions/accounts are never used. It supports first-day build, hold, rebalance/sell, T+1 availability, cash constraints, suspension/deferral carry-over, corporate actions (cash dividend and bonus/transfer shares), cross-year calendars and non-trading dates. Per-day outputs: cash/buckets, market value, equity, daily PnL/return, NAV, commission, transfer fee, stamp duty, slippage, impact, turnover, fills, pending orders, corporate actions, execution anomalies, reconciliation. V1/V2 use identical inputs; `differences_v2_minus_v1`, `daily_differences_v2_minus_v1` and `order_outcome_differences` expose representation vs propagation differences. Missing prior state returns `UNSUPPORTED_PRIOR_STATE`; full-strategy replay returns `UNSUPPORTED_FULL_STRATEGY_REPLAY`; no-trading range returns `NO_TRADING_DAYS`. Real 2026-12-30 replay matches original ledger exactly; see `PHASE8_3_1_FINAL_REVIEW.md`.

## 2. 210-trade audit result (2026-12-30, ORIGINAL read-only)

- Orders **210**, trades **210** (buy 210, sell 0); audit status **PASS**; invariant issue rows **0**.
- Fills above day high: effective price **23**, execution price **23** (legacy V1 has execution_price=effective; V2 replay has 0); below low **0**; open=high **22**.
- Cost totals: commission **2,052.62**, transfer fee **68.35**, stamp duty **0.00**, slippage **3,428.36**, impact **0.00**; legacy total_cost **2,120.97**; total_execution_cost **5,549.33**; effective notional **6,841,860.56** (V1 stored/effective basis); V2 raw-open execution notional **6,838,432.20** (isolated replay, difference = slippage 3,428.36).
- Checks: notional = effective_price × qty, execution_notional = execution_price × qty, per-trade fee identity, buy stamp duty = 0, commission ≥ CNY 5, no duplicate trade IDs/idempotency keys, direction adverse (buy effective ≥ reference, sell effective ≤ reference).

### Why 23 fills exceeded the day high

Theoretical open fill + adverse 5 bps slippage. For **22 of 23** the opening price equals the day high, so adding 5 bps necessarily exceeds the high by ≤0.5 bp; the remaining case `301322` has open 31.29, high 31.30, effective 31.3056 (5 bps above open). No fill is below the low. High/low were **never read for execution**; they are used only in this post-trade audit. V2 reports `execution_price = raw open` (within [low, high]) and keeps the adverse 5 bps as `effective_price` / `slippage_cost`; **no high/low clipping is applied** (forbidden).

### V1 vs V2 isolated replay comparison

Replay mode: `ISOLATED_REPLAY_NO_DB_WRITE`; same frozen order instructions from ORIGINAL paper DB, no production writes/network, first-day initial cash.

| Metric | V1 | V2 | V2 − V1 | Explanation |
|---|---:|---:|---:|---|
| Trades | 210 | 210 | 0.0 | unchanged |
| Quantity | 2054155 | 2054155 | 0.0 | unchanged |
| Execution notional | 6,841,860.56 | 6,838,432.20 | -3,428.36 | V2 execution notional at raw open; difference = slippage 3,428.36 |
| Effective notional | 6,841,860.56 | 6,841,860.56 | 0.00 | cash basis unchanged |
| Commission | 2,052.62 | 2,052.62 | 0.00 | unchanged |
| Transfer fee | 68.35 | 68.35 | 0.00 | unchanged |
| Slippage | 3,428.36 | 3,428.36 | 0.00 | recorded separately in V2; embedded once |
| Total execution cost | 5,549.33 | 5,549.33 | 0.00 | unchanged |
| Cash total | 156,018.47 | 156,018.47 | 0.00 | unchanged |
| Equity total | 6,961,765.79 | 6,961,765.79 | 0.00 | unchanged |
| NAV / PnL total | -38,234.21 | -38,234.21 | 0.00 | unchanged |
| Effective price above high | 23 | 23 | 0.0 | same adverse 5 bps economics |
| Execution price above high | 23 | 0 | -23.0 | V2 execution price is raw open (within range) |

- Original baseline truth: V1 replay matches the ORIGINAL production totals exactly (trades 210, effective notional 6,841,860.56, commission 2,052.62, transfer 68.35, slippage 3,428.36, cash 156,018.47, equity 6,961,765.79, PnL −38,234.21). V2 replay is economically identical; differences are exactly zero for cash/equity/PnL/fees/slippage and only execution_notional (−3,428.36) and execution-price-above-high (−23) change representation.

## 3. Supported rules / explicit gaps

- Supported and covered by existing + new tests: adverse buy/sell direction, commission min CNY 5, cash insufficiency, board lots (main/ChiNext 100, STAR 200+1, BSE 100+1), theoretical limit-up/down rejection, suspension/missing-bar deferral, T+1 sell lock, partial fill/capacity models, duplicate execution/idempotency, cent rounding, dividends/bonus, position cost basis, realized/unrealized P&L, cross-day settlement.
- **Unavailable / not claimed**: opening-auction volume/depth, exact exchange partial-fill probabilities/queue, calibrated market impact (stress impact is an assumption), historical limit prices for 2026-12-30 (limit_status stale; theoretical limits used), live broker routing/real fillability, short/leverage/T+0 cash for equity. Multi-day V1/V2 replay from initial cash returns `UNSUPPORTED_MULTI_DAY_REPLAY` (requires prior-state snapshot; not fabricated).

## 4. Schema / migration protection

- ORIGINAL production DB missing V2 columns: `['reference_price', 'execution_price', 'execution_notional', 'effective_price', 'total_execution_cost', 'execution_model_version']`; `paper execution-migrate` dry-run status **DRY_RUN**, source SHA-256 `f98c2f7c136ba545…`, rollback: restore untouched copy (source DB untouched).
- `--apply` requires an explicit isolated `--target-db` and refuses to modify the source/production DB in place; the applied migration is additive columns and tags legacy rows V1 without changing price/notional/cost fields.
