---
name: quant-paper-trading
description: Phase 7 paper trading overview. Use to initialize frozen protocol/accounts, inspect accounts/orders/trades, run local simulated broker, and keep production forward records read-only. No broker/live orders/real money/timers.
---
# quant-paper-trading

```bash
uv run quantlab account init --json            # precheck + freeze protocol + P001..P007/B001/B002 + read-only import real signals
uv run quantlab account list|show|positions|ledger|transactions|performance|reconcile
uv run quantlab orders list|show|rejected
uv run quantlab trades list|export
uv run quantlab dashboard paper
```
Accounts: P001..P007 map to frozen forward strategies, 1,000,000 CNY each; B001 theoretical EW, B002 CSI500 theoretical NAV. Ledger event types include INITIAL_CAPITAL/BUY/SELL/COMMISSION/STAMP_DUTY/TRANSFER_FEE/SLIPPAGE/DIVIDEND/BONUS_SHARE/DELISTING_SETTLEMENT/CASH_FREEZE/CASH_RELEASE/MARK_TO_MARKET/CORRECTION. Slippage embedded in fill price is informational (never double-deducted). T+1 sellable; no leverage; reconciliation blocks settlement on conservation errors. Historical fills = Track B replay only; real frozen signals = Track A/A+C; never backfill fake forward performance.
