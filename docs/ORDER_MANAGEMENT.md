# Order Management System (Phase 7.3)

Code: `src/quantlab/paper/oms.py`, models in `models.py`.

## States
CREATED → VALIDATED → SUBMITTED → PARTIALLY_FILLED / FILLED / REJECTED / DEFERRED / CANCELLED / EXPIRED. Deferred/partial orders remain open with remaining quantity and frozen cash, retried on subsequent days; expiry default 5 trading days (`EXPIRED`); new rebalance target cancels superseded open orders.

## Fields
order_id, account_id, prediction_id, symbol, side, requested_quantity, filled_quantity, remaining_quantity, reference_price, average_fill_price, order_type (MARKET_OPEN), submitted_at, target_execution_time, status, reject_reason, cost, source_signal, idempotency_key (unique), trading_date, broker_model, target_weight, meta (freeze_total/frozen_outstanding/freeze_released). Order events are append-only (`order_events`): CREATED, SUBMITTED, VALIDATION, EXECUTION_REPORT, FILLED, PARTIALLY_FILLED, REJECTED, DEFERRED, CANCELLED, EXPIRED.

## Order generation
`apply_targets` compares target weights with current holdings valued at signal-date close; sells are generated before buys (execution order too); board-lot alignment; buy budget scaled to equity minus fee buffer; cash frozen pro-rata; idempotent by key. **Identical adjacent target hash → `carry_no_orders`** (no sell/re-buy churn). Liquidate/add/reduce/carry handled by target diff; risk freeze via account status `RECONCILIATION_BLOCKED` (orders rejected `reconciliation_blocked`).

## Rejection reasons
insufficient_cash, insufficient_position, t_plus_one, suspended, limit_up, limit_down, missing_bar, delisted, invalid_price, lot_size, liquidity, stale_price, data_missing, reconciliation_blocked, risk_frozen, expired, unknown.

## CLI
`quantlab orders list|show|rejected`, `quantlab trades list|export`.
