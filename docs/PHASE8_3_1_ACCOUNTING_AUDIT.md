# Phase 8.3.1 — Accounting Audit & Independent Reconciliation

## 1. Independent module (`paper/reconciliation.py`)

Recomputes every invariant from raw SQLite tables (`accounts`, `positions`, `orders`, `trades`, `ledger`, `nav_history`, `attribution`) and local bars; does **not** call `AccountService.reconcile` or reuse ledger-writing logic. Production DBs are opened read-only and never written.

Checks:
1. `cash + market_value = total_equity` (accounts row and nav snapshot).
2. `previous_equity + daily_pnl = current_equity` (first day previous = initial capital); NAV/daily/cumulative return identities (also applied to benchmark accounts; only the preserved ORIGINAL first-day placeholder `nav=1.000000` is a warning, any other mismatch is an error).
3. Cash rebuilt from raw trade flows (`effective_notional ± explicit fees`) plus ledger dividends/delisting; compared to accounts and nav cash; final ledger `cash_after` compared to nav cash.
4. Position quantities rebuilt from BUY/SELL/BONUS_SHARE/DELISTING_SETTLEMENT vs nav snapshot positions; on the latest date the live `positions` table is also independently compared (`POSITIONS_TABLE_REBUILD`).
5. Per-trade fee identity (`total_execution_cost = commission + stamp_duty + transfer_fee + slippage_cost + impact_cost`), notional = effective price × qty, buy stamp duty = 0; ledger fee event amounts and per-type counts (exactly one commission/transfer, one stamp on sells, none on buys), missing/orphan fee events. The separate `paper execution-audit` additionally reports commission-minimum violations (BUY and SELL) as invariant issues; the independent reconciliation does not re-derive statutory fees from the schedule.
6. NAV vs equity, daily/cumulative return, accounts vs latest nav, market value vs positions.
7. Attribution payload: non-empty numeric components, component sum + residual within 0.05 CNY of `actual_daily_pnl`, and `actual_daily_pnl` within 0.05 CNY of `nav_history.daily_pnl`. `residual` is an explicit plug in v2, so the component sum check is complemented by the cross-check to nav PnL.
8. Duplicate order fill scoped to `(order_id, trading_date)` (legitimate multi-day partial fills allowed); duplicate trade IDs/idempotency keys/ledger keys.
9. As-of PIT semantics: every rebuild query is bounded to the requested date; later-dated order/trade/ledger rows in a multi-day DB are excluded and reported as a `LATER_ROWS_EXCLUDED` warning (never a false failure). Stored `orders.filled_quantity` is compared only on the latest date (current-state table). Prediction `signal_date` must be strictly before target execution date (`LOOKAHEAD_PREDICTION`).
10. Benchmark matched interval/status/placeholder check per account/date, mapped from `accounts.benchmark_id`; stored non-placeholder `benchmark_nav` / benchmark-account NAV is compared to the independently compounded derived benchmark NAV; `include_benchmark=False` suppresses benchmark checks.
11. Vacuous checks never pass: unknown account IDs, inverted/empty date ranges, and days without a NAV row produce errors (`UNKNOWN_ACCOUNT`, `INVALID_RANGE`, `NO_DATES`, `NO_NAV_ROW`, `NO_RESULTS`) and a non-zero CLI exit.

Known limits (not claimed): available/frozen/unsettled cash split is not rebuilt separately from the settlement schedule; statutory fee schedules are not re-derived independently (fee identity uses stored trade fields plus ledger cross-checks); board-lot eligibility is not re-checked beyond positive quantity; on historical dates current-state tables (`accounts`, `positions`, `orders.filled_quantity`) are not as-of snapshots, so as-of checks rely on nav snapshots and raw trades/ledger bounded to the date.

Errors include account/date/code/field/expected/actual and make `valid=false` (CLI non-zero exit). Warnings are the preserved ORIGINAL placeholder rows (7 paper + 2 benchmark, all `BENCHMARK_STORED_PLACEHOLDER`) surfaced by the derived v2 view.

## 2. Real 2026-12-30 result (all 9 accounts, read-only)

- **Result: PASS** — results 9, pass 9, fail 0, paper accounts 7, benchmark accounts 2, errors 0, warnings 9.
- Per-account totals: all 7 PAPER accounts reconcile (cash + market value = equity; cash/positions/NAV rebuild match; daily PnL sum −38,234.21 matches nav_history −38,234.21; no duplicate/order/fee issues; no later rows). Warnings are only `BENCHMARK_STORED_PLACEHOLDER` (7 paper `benchmark_nav` + 2 benchmark-account `nav`, all preserved ORIGINAL placeholders); derived v2 benchmark values are READY.
- Each account/date result includes explicit totals (initial capital, cash, market value, total equity, daily PnL, NAV, rebuilt cash, trade count, total execution cost) and check list.
- `paper audit` additionally checks cross-surface consistency: accounts vs nav total equity/daily PnL, trades vs ledger fee totals, dashboard data (`build_dashboard_data`) vs accounts equity, and the Web read service (`list_accounts`) vs DB accounts. Real 2026-12-30: all 5 cross-surface checks pass (accounts/nav equity 6,961,765.79; daily PnL −38,234.21; fees equal; dashboard equity equal; 7 Web accounts match).

### P005 ledger reconciliation (fixing the 1,005,581.18 vs 1,005,581.59 discrepancy)

- initial_capital - Σ buy effective_notional - commission - transfer_fee - stamp_duty + Σ market_value = total_equity
- initial 1,000,000.00 − buy effective notional 980,878.45 − commission 294.28 − transfer fee 9.78 − stamp duty 0.00 = derived cash **18,817.49** (recorded 18,817.49); + market value 986,764.10 = equity **1,005,581.59** (recorded 1,005,581.59), matches=True.
- The original acceptance report's 1,005,581.18 is 0.41 CNY below the ledger; the ledger-derived value is **1,005,581.59** and is used everywhere in v2 outputs. Historical ORIGINAL rows were not rewritten; the acceptance document carries a correction note and links to the program-generated analysis.

### Final hardening (2026-12-31)

- Daily pipeline Step 11 now runs **existing reconciliation → independent reconciliation → integrity gate**; output includes `integrity.level` (`PASS`/`WARNING`/`ERROR`/`UNAVAILABLE`), per-account levels, `blocked_accounts`, benchmark errors vs accounting errors, `excess_publishable`, diagnostics and deduped Notification Center alerts. Benchmark data unavailable suppresses unverified excess while keeping independently verified absolute accounting publishable; independent exception/timeout/empty-result blocks all affected accounts; crash before validation is retry-safe with no duplicate trades.
- Safe recovery: `recover_blocked_account()` / `quantlab paper recover --account ID --date D [--apply]` re-runs both reconciliations, dry-run by default, refuses while inconsistent; `--apply` uses the audited unblock path (correction ledger event; trades/history never deleted).
- Additional checks: missing NAV history (deleted record with trades / gaps), authoritative benchmark prior/current NAV mismatch, `MISSING_NAV_HISTORY`; all rebuild/ledger queries remain bounded to the requested date.
- CLI exit codes: `paper reconcile|audit` non-zero on errors/unavailable; `paper recover` non-zero when refused; `paper execution-replay` non-zero unless ok. See `PHASE8_3_1_FINAL_REVIEW.md` for the fault-injection matrix.

## 3. CLI commands

```bash
uv run quantlab [--data-dir DIR --artifacts-dir DIR] paper reconcile --date 2026-12-30
uv run quantlab ... paper reconcile --start 2026-12-30 --end 2026-12-30 --account P001,P002 --json
uv run quantlab ... paper audit --date 2026-12-30 --json --output artifacts/phase8_3_1/audit.json
uv run quantlab ... paper execution-audit --date 2026-12-30 --replay --json
uv run quantlab ... paper benchmark-check --date 2026-12-30 --json --write-artifact artifacts/phase8_3_1
uv run quantlab ... paper execution-migrate --dry-run
uv run quantlab ... paper execution-migrate --apply --target-db /tmp/isolated_copy.sqlite
```
- Default output Markdown; `--json` JSON; `--output PATH` writes file; `--account` single or comma-separated; `--date` or `--start/--end` date range; errors exit non-zero (reconcile/audit 1, execution-audit 2 for invariant issues/duplicates, benchmark-check 2 if any benchmark not READY).
- **No production migration was applied**: `execution-migrate` dry-run reports the ORIGINAL DB missing V2 columns and source SHA-256; apply requires an isolated copy and records rollback plan; the source DB never changes. The pipeline `_step11_reconcile` continues to block accounts on failure (`RECONCILIATION_BLOCKED`); the new independent module is additionally exposed to Web/tools/CLI and is read-only.

## 4. Validation

- Unit tests (`test_phase8_3_1_integrity.py`): synthetic pipeline passes all PAPER accounts; injected equity corruption produces `EQUITY_IDENTITY`/`ACCOUNTS_VS_NAV_EQUITY` with expected/actual; a later-dated ledger row is excluded with `LATER_ROWS_EXCLUDED` warning and the as-of check still passes; unknown accounts/missing NAV/inverted ranges fail non-vacuously; a corrupted non-placeholder benchmark NAV fails; `--account` filter flows into the execution audit; `include_benchmark=False` suppresses benchmark checks; combined audit schema.
- Real data (`scripts/phase83_1_data_acceptance.py`): 9/9 PASS, 0 errors, 9 expected preserved-placeholder warnings; repeat-run deterministic; production DB hashes unchanged before/after.
