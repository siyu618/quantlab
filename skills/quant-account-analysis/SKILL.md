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

## Phase 8.3.1 accounting & execution additions
- `uv run quantlab paper reconcile --date 2026-12-30` / `paper audit --date ...` / `paper execution-audit --date ... [--replay]` / `paper benchmark-check --date ...` / `paper execution-migrate --dry-run`.
- Independent checks in `paper/reconciliation.py` (raw tables + bars, no ledger-writer reuse); execution V2 fields/cash identity in `paper/execution_model.py`; benchmark v2 matched interval (first-day open→close, later close→close; standard close-to-close separate) in `paper/benchmark.py`; attribution v2 `FIRST_DAY_OPEN_BUILD`/granular mutually exclusive components + non-additive benchmark-relative view in `paper/attribution.py`.
- ORIGINAL production DBs are not rewritten; derived views are read-only (`RESTATED_DERIVED_BENCHMARK_VIEW`, `DERIVED_V2_READ_ONLY`); execution migrate apply requires isolated copy. Never deduct slippage twice: embedded once in effective price; explicit fees separate.

