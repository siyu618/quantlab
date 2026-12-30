---
name: quant-account-analysis
description: Phase 7 portfolio account analysis. Use for account equity/NAV/positions/ledger/transactions/performance, attribution (daily/account/position), reconciliation, and digest-driven PnL attribution.
---
# quant-account-analysis

```bash
uv run quantlab account show P001 --json
uv run quantlab account positions P001 --json
uv run quantlab account ledger P001 [--date] [--event-type] --json
uv run quantlab account transactions P001 --json
uv run quantlab account performance P001 --json
uv run quantlab account reconcile P001 --json
uv run quantlab attribution daily --account P001 [--date] --json
uv run quantlab attribution account --account P001 --json
uv run quantlab attribution position --account P001 --symbol 000001 --json
```
Additive attribution (must reconcile to actual daily PnL; residual disclosed): market_return_contribution, security_selection, corporate_action, slippage, transaction_cost, delisting_loss, residual. Informational non-additive views: overnight/intraday split, cash drag vs benchmark, unfilled-order opportunity PnL, suspended/stale price PnL. Conservation: cash buckets + market value = equity; ledger rebuild + per-trade fees verify; blocked accounts stop settlement.

### Phase 7.1 additions
- Read-only domain queries: `quantlab.operations.webapi.ReadOnlyQueryAPI` (accounts/positions/performance/orders/trades/risk/audit schemas); never writes.
- Backup/recovery drill: `uv run quantlab backup create|verify|restore --dry-run|status`; compare accounts/cash/positions/orders/trades/NAV/ledger/daily runs on isolated restore.
