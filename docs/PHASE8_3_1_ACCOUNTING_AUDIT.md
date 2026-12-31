# Phase 8.3.1 — Accounting Audit & Independent Reconciliation

## 1. Independent module (`paper/reconciliation.py`)

Recomputes every invariant from raw SQLite tables (`accounts`, `positions`, `orders`, `trades`, `ledger`, `nav_history`, `attribution`) and local bars; does **not** call `AccountService.reconcile` or reuse ledger-writing logic. Production DBs are opened read-only and never written.

Checks:
1. `cash + market_value = total_equity` (accounts row and nav snapshot).
2. `previous_equity + daily_pnl = current_equity` (first day previous = initial capital); NAV/daily/cumulative return identities.
3. Cash rebuilt from raw trade flows (`effective_notional ± explicit fees`) plus ledger dividends/delisting; compared to accounts and nav cash.
4. Position quantities rebuilt from BUY/SELL/BONUS_SHARE/DELISTING_SETTLEMENT vs nav snapshot positions.
5. Per-trade fee identity (`total_execution_cost = commission + stamp_duty + transfer_fee + slippage_cost + impact_cost`), notional = effective price × qty, buy stamp duty = 0, commission minimum, ledger fee events per trade/duplicate fees.
6. NAV vs equity, daily/cumulative return, accounts vs latest nav, market value vs positions.
7. Account/nav/trade ledger consistency plus attribution component sum identity.
8. Duplicate order fill/trade IDs/idempotency keys/ledger keys.
9. PIT/no future function: future-dated order/trade/ledger rows flagged; prediction signal_date must be strictly before target execution date.
10. Benchmark matched interval/status/placeholder check per account/date.

Errors include account/date/code/field/expected/actual and make `valid=false` (CLI non-zero exit). Warnings are preserved ORIGINAL placeholder rows (7 paper + 2 benchmark) surfaced by the derived v2 view.

## 2. Real 2026-12-30 result (all 9 accounts, read-only)

- **Result: PASS** — results 9, pass 9, fail 0, paper accounts 7, benchmark accounts 2, errors 0, warnings 9.
- Per-account totals: all 7 PAPER accounts reconcile (cash + market value = equity; cash/positions/NAV rebuild match; daily PnL sum −38,234.21 matches nav_history −38,234.21; no duplicate/order/fee issues; no future rows). Warnings are only `BENCHMARK_STORED_PLACEHOLDER` (7 paper) and `BENCHMARK_NAV_VS_DERIVED` (2 benchmark) because ORIGINAL placeholder rows are preserved; derived v2 benchmark values are READY.
- Each account/date result includes explicit totals (initial capital, cash, market value, total equity, daily PnL, NAV, rebuilt cash, trade count, total execution cost) and check list.

### P005 ledger reconciliation (fixing the 1,005,581.18 vs 1,005,581.59 discrepancy)

- initial_capital - Σ buy effective_notional - commission - transfer_fee - stamp_duty + Σ market_value = total_equity
- initial 1,000,000.00 − buy effective notional 980,878.45 − commission 294.28 − transfer fee 9.78 − stamp duty 0.00 = derived cash **18,817.49** (recorded 18,817.49); + market value 986,764.10 = equity **1,005,581.59** (recorded 1,005,581.59), matches=True.
- The original acceptance report's 1,005,581.18 is 0.41 CNY below the ledger; the ledger-derived value is **1,005,581.59** and is used everywhere in v2 outputs. Historical ORIGINAL rows were not rewritten; the acceptance document carries a correction note and links to the program-generated analysis.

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

- Unit tests (`test_phase8_3_1_integrity.py`): synthetic pipeline passes all PAPER accounts; injected equity corruption produces `EQUITY_IDENTITY`/`ACCOUNTS_VS_NAV_EQUITY` with expected/actual; future-dated ledger row produces `FUTURE_LEDGER`; combined audit schema.
- Real data (`scripts/phase83_1_data_acceptance.py`): 9/9 PASS, 0 errors, 9 expected preserved-placeholder warnings; repeat-run deterministic; production DB hashes unchanged before/after.
