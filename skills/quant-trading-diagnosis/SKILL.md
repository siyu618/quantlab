---
name: quant-trading-diagnosis
description: Phase 7 trading diagnostics and recovery. Use when orders are rejected/deferred, reconciliation fails, data is stale/waiting, values are stale/suspended/delisted, or scheduler/pipeline runs need recovery.
---
# quant-trading-diagnosis

```bash
uv run quantlab orders rejected --json
uv run quantlab orders show --order-id ID --json
uv run quantlab trades list --account P001 --json
uv run quantlab daily audit --run-id ID --json
uv run quantlab daily status --run-id ID --json
uv run quantlab daily resume --run-id ID --json
uv run quantlab account reconcile P001 --json
uv run quantlab scheduler doctor --json
uv run quantlab scheduler status --json
uv run quantlab scheduler log --lines 100
```
Order reject reasons: insufficient_cash, insufficient_position, t_plus_one, suspended, limit_up, limit_down, missing_bar, delisted, lot_size, liquidity, reconciliation_blocked, expired. Missing bar vs suspension/delisting distinguished; stale prices flagged STALE_PRICE with age, positions never silently dropped. Reconciliation blocks further settlement with diagnostics. Waiting states (WAITING_FOR_DATA/ENTRY/EXIT, PARTIALLY_EVALUATED) resume by re-running same date/run id. Never edit production forward records to "fix" states.

### Phase 7.1 additions
- Triage with `quantlab health all|data|forward|paper|scheduler|account --json`, `quantlab logs errors`, `quantlab trace show --trace-id ID`, `quantlab daily doctor`, `quantlab daily status`.
- Failure taxonomy: retryable vs non-retryable update errors, WAITING_FOR_DATA vs WAITING_FOR_MARKET_CLOSE, lock contention/duplicate skip, reconciliation-blocked accounts.
