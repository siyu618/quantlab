# Account Reconciliation (Phase 7.1)

Checks implemented in `AccountService.reconcile` (also step 11 of daily pipeline):
1. Cash buckets non-negative; total cash ≥ 0.
2. Positions quantities > 0, available/frozen invariants, available = total − frozen − today_buy.
3. `total_equity = available + frozen + unsettled + market_value`; `market_value = Σ qty*last_price`; unrealized = MV − cost_basis.
4. `cumulative_pnl = total_equity − initial = realized + unrealized`; NAV = equity/initial.
5. Ledger rebuild: sum all event bucket deltas (`_deltas`) per bucket equals current state; cash chain continuity across events; position quantity rebuild per symbol including symbol-change CORRECTION transfers.
6. No duplicate ledger idempotency keys; no duplicate trades; per-trade exactly one COMMISSION, one TRANSFER_FEE, exactly one STAMP_DUTY on sells and none on buys; buy stamp duty = 0; commission ≥ 5 CNY; notional = price × quantity.
7. If any error and `block_on_failure=True` (daily pipeline), account status becomes `RECONCILIATION_BLOCKED`; further trade settlement raises/refuses, new orders rejected `reconciliation_blocked`, diagnostics retained in ledger/run step outputs.
8. Benchmark theoretical accounts use separate check (equity = nav × initial_capital, nav history consistency); no cash/position ledger identity is claimed for indexed theoretical NAV.

CLI: `quantlab account reconcile ACCOUNT_ID [--date] [--block] [--json]`; `quantlab daily audit [--run-id]` reruns reconciliation and duplicate/frozen-cash checks.
