# Portfolio Account & Ledger

Code: `src/quantlab/paper/account.py`, `positions.py`, `db.py`, `models.py`.
Money uses `Decimal`; persisted as canonical decimal strings (no binary float drift). Cash buckets: `available_cash`, `frozen_cash` (pending buys), `unsettled_cash` (optional T+1 sale settlement; default `cash_settlement_days=0` because A-share sale proceeds are usable for same-day buying — withdrawal T+1 is not modelled since there is no withdrawal).

## Account fields
account_id, strategy_id, strategy_version, strategy_content_hash, account_type, initial_capital, currency, available_cash, frozen_cash, unsettled_cash, market_value, total_equity, realized_pnl, unrealized_pnl, daily_pnl, cumulative_pnl, total_cost, accumulated_dividend, nav, inception_date, current_trading_date, status, protocol_version, rebalance_frequency/every_n, last target hash/json.

Identity: `total_equity = available_cash + frozen_cash + unsettled_cash + market_value` (receivables = 0); no leverage/overdraft; `cumulative_pnl = realized_pnl + unrealized_pnl = total_equity - initial_capital`; `nav = total_equity / initial_capital`. Benchmark theoretical accounts are notional NAV only (no cash/position ledger identity; reconciled separately).

## Ledger event types & semantics
`INITIAL_CAPITAL`, `BUY`, `SELL`, `COMMISSION`, `STAMP_DUTY`, `TRANSFER_FEE`, `SLIPPAGE` (informational: embedded in fill price, zero cash delta, never deducted twice), `DIVIDEND`, `BONUS_SHARE`, `DELISTING_SETTLEMENT`, `CASH_FREEZE`, `CASH_RELEASE`, `MARK_TO_MARKET`, `CORRECTION`.
Fields: event_id, account_id, trading_date, effective_timestamp, recorded_at, event_type, symbol, quantity (signed delta), price, amount, fee, cash_before/after (total cash), position_before/after, order_id, trade_id, source_event, data_version, idempotency_key, detail_json (contains bucket deltas `_deltas`).

Cost basis: buy fees capitalised (`basis += notional + commission + transfer_fee`), sell fees reduce proceeds (`realized = notional - commission - stamp - transfer - impact - sold_basis`), bonus/transfer shares keep total basis unchanged, cash dividends do not reduce basis and are included in realized P&L/accumulated_dividend. `cost_basis` is stored in cents to avoid average-cost rounding drift; `average_cost` is display precision.

## Position fields
symbol, account_id, total_quantity, available_quantity, frozen_quantity, today_buy_quantity, average_cost, cost_basis, last_price, market_value, target_weight, actual_weight, unrealized_pnl, realized_pnl, holding_days, entry_date, last_trade_date, valuation_status (`LIVE_PRICE/STALE_PRICE/MISSING_PRICE`), suspension_status, delisting_status, stale_days, price_as_of, last_valid_price.
T+1 sellable: `available = max(0, total - frozen - today_buy)`; day rollover resets `today_buy`; sells cannot exceed available. Suspended/missing valuations keep last valid close flagged STALE_PRICE with age; positions are never dropped/zeroed silently. Delisted holdings are settled via `DELISTING_SETTLEMENT` at last valid close with configurable haircut (default 0).

## Reconciliation
`account reconcile ACCOUNT_ID` checks bucket non-negativity, available invariant, identity, cumulative P&L = realized + unrealized, NAV, ledger bucket/position rebuild from `_deltas`, cash chain continuity, duplicate idempotency keys, duplicate trades, exactly one fee event per trade, buy stamp duty = 0, commission minimum, notional consistency. Any error with `block_on_failure` sets account `RECONCILIATION_BLOCKED` and refuses further trade settlement until fixed. Daily pipeline runs this automatically (step 11).
