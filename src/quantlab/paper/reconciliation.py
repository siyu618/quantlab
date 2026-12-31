"""Independent paper-accounting reconciliation (Phase 8.3.1).

Deliberately does NOT call ``AccountService.reconcile`` or reuse ledger-writing
code: every invariant is recomputed from raw SQLite tables (accounts, positions,
orders, trades, ledger, nav_history, attribution) plus local market bars for
value/benchmark checks.  Errors carry account/date/field/expected/actual and
make the result invalid (CLI exits non-zero); warnings are disclosed separately.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from quantlab.paper.benchmark import (
    EXCESS_FORMULAS,
    READY,
    benchmark_for_account,
    excess_return_metrics,
)
from quantlab.paper.execution_model import derive_trade_fields, execution_audit

RECON_SCHEMA = "quantlab.paper_reconciliation.v2"
TOL = 0.05
TOL_NAV = 0.00001


def _f(x: Any, default: float = 0.0) -> float:
    if x is None or x == "":
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _err(account: str, date: str, code: str, field: str, expected: Any, actual: Any, message: str = "", severity: str = "ERROR") -> dict[str, Any]:
    return {"account_id": account, "date": date, "code": code, "field": field, "expected": expected, "actual": actual, "message": message or f"{field}: expected {expected}, actual {actual}", "severity": severity}


def _date_list(paper_store: Any, start: str | None, end: str | None, date: str | None) -> list[str]:
    if date:
        return [date[:10]]
    rows = paper_store.fetchall("SELECT DISTINCT trading_date d FROM nav_history ORDER BY trading_date")
    dates = [str(r["d"])[:10] for r in rows]
    if start:
        dates = [d for d in dates if d >= start[:10]]
    if end:
        dates = [d for d in dates if d <= end[:10]]
    return dates


def reconcile_account_date(
    paper_store: Any,
    data: Any,
    account_id: str,
    trading_date: str,
    *,
    include_benchmark: bool = True,
) -> dict[str, Any]:
    td = trading_date[:10]
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    acc_row = paper_store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc_row is None:
        return {"account_id": account_id, "date": td, "ok": False, "errors": [_err(account_id, td, "ACCOUNT_MISSING", "account_id", account_id, None)], "warnings": [], "checks": []}
    acc = dict(acc_row)
    acct_type = str(acc.get("account_type") or "PAPER")
    initial = _f(acc.get("initial_capital"))
    nav_rows = [dict(r) for r in paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,))]
    by_date = {str(r["trading_date"])[:10]: r for r in nav_rows}
    if td not in by_date:
        warnings.append(_err(account_id, td, "NO_NAV_ROW", "nav_history", "row", None, f"no nav_history row for {account_id} on {td}", "WARNING"))
        return {"account_id": account_id, "account_type": acct_type, "date": td, "ok": True, "valid": True, "errors": errors, "warnings": warnings, "checks": checks, "status": "NO_NAV_ROW"}
    nav = by_date[td]
    prior_dates = [d for d in by_date if d < td]
    prior = by_date[prior_dates[-1]] if prior_dates else None

    def _check(code: str, field: str, expected: Any, actual: Any, tol: float = TOL, severity: str = "ERROR") -> None:
        ok = expected is not None and actual is not None and abs(float(expected) - float(actual)) <= tol
        checks.append({"code": code, "field": field, "expected": expected, "actual": actual, "ok": ok})
        if not ok:
            target = errors if severity == "ERROR" else warnings
            target.append(_err(account_id, td, code, field, expected, actual, severity=severity))

    # ---- 1. cash + market value = total equity (accounts + nav snapshot)
    av, fz, un = _f(acc.get("available_cash")), _f(acc.get("frozen_cash")), _f(acc.get("unsettled_cash"))
    cash_acc = av + fz + un
    mv_acc = _f(acc.get("market_value"))
    eq_acc = _f(acc.get("total_equity"))
    _check("EQUITY_IDENTITY", "accounts.cash+market_value", eq_acc, cash_acc + mv_acc, 0.02)
    nav_cash = _f(nav.get("available_cash")) + _f(nav.get("frozen_cash")) + _f(nav.get("unsettled_cash"))
    _check("NAV_EQUITY_IDENTITY", "nav_history.cash+market_value", _f(nav.get("total_equity")), nav_cash + _f(nav.get("market_value")), 0.02)
    # accounts vs latest nav row
    latest_date = max(by_date)
    if td == latest_date:
        _check("ACCOUNTS_VS_NAV_EQUITY", "nav_history.total_equity", eq_acc, _f(nav.get("total_equity")), 0.02)
        _check("ACCOUNTS_VS_NAV_CASH", "nav_history.cash", cash_acc, nav_cash, 0.02)
        _check("ACCOUNTS_VS_NAV_MV", "nav_history.market_value", mv_acc, _f(nav.get("market_value")), 0.02)

    if acct_type != "PAPER":
        # Theoretical benchmark accounts have no cash/position ledger; validate NAV identity + benchmark v2.
        bm = benchmark_for_account(
            data, account_id=account_id, strategy_id=str(acc.get("strategy_id")), trading_date=td,
            inception_date=acc.get("inception_date"), has_prior_nav=prior is not None,
        )
        _check("BENCHMARK_NAV_VS_DERIVED", "nav_history.nav", 1.0 + _f(bm.get("matched_interval_return")), _f(nav.get("nav")), 0.00001, "WARNING")
        if bm.get("status") != READY:
            errors.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "benchmark.status", READY, bm.get("status"), bm.get("reason") or "benchmark data missing"))
        ok = not errors
        return {
            "schema": RECON_SCHEMA, "account_id": account_id, "account_type": acct_type,
            "strategy_id": acc.get("strategy_id"), "date": td, "ok": ok, "valid": ok,
            "status": "PASS" if ok else "FAIL", "errors": errors, "warnings": warnings, "checks": checks,
            "totals": {"initial_capital": initial, "cash": round(cash_acc, 2), "market_value": round(mv_acc, 2), "total_equity": round(eq_acc, 2), "daily_pnl": _f(nav.get("daily_pnl")), "daily_return": _f(nav.get("daily_return")), "nav": _f(nav.get("nav")), "exp_cash_rebuilt": None, "n_trades": 0, "total_execution_cost": 0.0},
            "attribution": None,
            "benchmark": {"derived": bm, "stored_nav": _f(nav.get("nav")), "stored_daily_return": _f(nav.get("daily_return")), "stored_placeholder": bool(abs(_f(nav.get("nav")) - 1.0) < 1e-9 and prior is None)},
        }

    # ---- positions snapshot (nav snapshot if available else current table only on latest date)
    snap_positions: dict[str, dict[str, Any]] = {}
    try:
        snap = json.loads(nav.get("snapshot_json") or "{}")
        snap_positions = {str(p["symbol"]): p for p in snap.get("positions", [])}
    except Exception:  # noqa: BLE001
        snap_positions = {}
    if not snap_positions and td == latest_date:
        snap_positions = {str(p["symbol"]): dict(p) for p in paper_store.fetchall("SELECT * FROM positions WHERE account_id=? AND total_quantity>0", (account_id,))}
    mv_snap = sum(int(p.get("total_quantity") or 0) * _f(p.get("last_price")) for p in snap_positions.values())
    _check("NAV_MV_VS_POSITIONS", "nav_history.market_value", _f(nav.get("market_value")), mv_snap, 0.05)

    # ---- 2. previous equity + daily pnl = current equity (no external flows except initial capital)
    prev_eq = initial if prior is None else _f(prior.get("total_equity"))
    daily_pnl = _f(nav.get("daily_pnl"))
    _check("DAILY_PNL_ROLLFORWARD", "nav_history.daily_pnl", _f(nav.get("total_equity")) - prev_eq, daily_pnl, 0.02)
    if prior is not None:
        prev_nav = _f(prior.get("nav"))
        cur_nav = _f(nav.get("nav"))
        exp_ret = (cur_nav / prev_nav - 1.0) if prev_nav > 0 else None
        _check("DAILY_RETURN_FROM_NAV", "nav_history.daily_return", exp_ret, _f(nav.get("daily_return")), 0.000002)
    else:
        _check("FIRST_DAY_RETURN_FROM_NAV", "nav_history.daily_return", (_f(nav.get("nav")) - 1.0), _f(nav.get("daily_return")), 0.000002)

    # ---- 3/4/5. independent rebuild from raw trades + ledger corporate actions
    trades = [dict(t) for t in paper_store.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date<=? ORDER BY trading_date, trade_id", (account_id, td))]
    ledger_rows = [dict(e) for e in paper_store.fetchall("SELECT * FROM ledger WHERE account_id=? AND trading_date<=? ORDER BY recorded_at, rowid", (account_id, td))]
    exp_cash = initial
    exp_positions: dict[str, int] = defaultdict(int)
    fee_mismatch = 0
    total_exec_cost = 0.0
    trade_fee_by_id: dict[str, dict[str, float]] = {}
    duplicate_trade_ids = 0
    seen_trades: set[str] = set()
    for t in trades:
        tid = str(t["trade_id"])
        if tid in seen_trades:
            duplicate_trade_ids += 1
        seen_trades.add(tid)
        qty = int(t["quantity"])
        side = str(t["side"]).upper()
        fields = derive_trade_fields(t)
        eff_notional = fields["effective_notional"]
        comm, stamp, transfer = fields["commission"], fields["stamp_duty"], fields["transfer_fee"]
        if side == "BUY":
            exp_cash += -(eff_notional + comm + transfer + (stamp or 0.0))
            exp_positions[str(t["symbol"])] += qty
        else:
            exp_cash += eff_notional - comm - stamp - transfer
            exp_positions[str(t["symbol"])] -= qty
        trade_fee_by_id[tid] = {"COMMISSION": comm, "STAMP_DUTY": stamp, "TRANSFER_FEE": transfer}
        # fee identity
        calc = comm + stamp + transfer + fields["slippage_cost"] + fields["impact_cost"]
        if abs(calc - fields["total_execution_cost"]) > 0.05:
            fee_mismatch += 1
            errors.append(_err(account_id, td, "TRADE_FEE_TOTAL", f"trades.{tid}.total_execution_cost", round(calc, 2), round(fields["total_execution_cost"], 2)))
        if side == "BUY" and stamp > 0:
            fee_mismatch += 1
            errors.append(_err(account_id, td, "BUY_STAMP_DUTY", f"trades.{tid}.stamp_duty", 0.0, stamp))
        if abs(eff_notional - fields["effective_price"] * qty) > 0.05:
            errors.append(_err(account_id, td, "TRADE_NOTIONAL", f"trades.{tid}.notional", round(fields["effective_price"] * qty, 2), eff_notional))
        total_exec_cost += fields["total_execution_cost"]
    # corporate actions / delisting / initial capital from ledger
    div_cash = 0.0
    bonus_by_sym: dict[str, int] = defaultdict(int)
    delist_cash = 0.0
    delist_qty: dict[str, int] = defaultdict(int)
    init_seen = 0.0
    fee_ledger: dict[str, dict[str, float]] = defaultdict(lambda: {"COMMISSION": 0.0, "STAMP_DUTY": 0.0, "TRANSFER_FEE": 0.0, "count": 0.0})
    for e in ledger_rows:
        et = str(e["event_type"])
        if et == "INITIAL_CAPITAL":
            init_seen += _f(e["amount"])
        elif et == "DIVIDEND":
            div_cash += _f(e["amount"])
        elif et == "BONUS_SHARE":
            bonus_by_sym[str(e["symbol"])] += int(e["quantity"])
            exp_positions[str(e["symbol"])] += int(e["quantity"])
        elif et == "DELISTING_SETTLEMENT":
            delist_cash += _f(e["amount"])
            delist_qty[str(e["symbol"])] += int(e["quantity"])
            exp_positions[str(e["symbol"])] += int(e["quantity"])
        elif et in ("COMMISSION", "STAMP_DUTY", "TRANSFER_FEE") and e.get("trade_id"):
            tid = str(e["trade_id"])
            fee_ledger[tid][et] += _f(e["fee"])
            fee_ledger[tid]["count"] += 1
    exp_cash += div_cash + delist_cash
    # compare cash rebuilt from trades/ledger against account/nav cash
    if td == latest_date:
        _check("CASH_REBUILD_FROM_TRADES", "accounts.cash", cash_acc, exp_cash, 0.05)
    _check("CASH_REBUILD_FROM_TRADES_NAV", "nav_history.cash", nav_cash, exp_cash, 0.05)
    _check("INITIAL_CAPITAL_LEDGER", "ledger.INITIAL_CAPITAL", initial, init_seen, 0.02)
    # ledger fee consistency
    for tid, vals in trade_fee_by_id.items():
        lf = fee_ledger.get(tid)
        if lf is None:
            errors.append(_err(account_id, td, "MISSING_FEE_LEDGER", f"ledger.trade_id={tid}", "fee events", None))
            continue
        for et in ("COMMISSION", "TRANSFER_FEE"):
            if abs(lf.get(et, 0.0) - vals.get(et, 0.0)) > 0.05:
                errors.append(_err(account_id, td, "LEDGER_FEE_MISMATCH", f"ledger.{tid}.{et}", round(vals.get(et, 0.0), 2), round(lf.get(et, 0.0), 2)))
        if str(next((t["side"] for t in trades if str(t["trade_id"]) == tid), "")).upper() == "SELL":
            if abs(lf.get("STAMP_DUTY", 0.0) - vals.get("STAMP_DUTY", 0.0)) > 0.05:
                errors.append(_err(account_id, td, "LEDGER_STAMP_MISMATCH", f"ledger.{tid}.STAMP_DUTY", round(vals.get("STAMP_DUTY", 0.0), 2), round(lf.get("STAMP_DUTY", 0.0), 2)))
        elif lf.get("STAMP_DUTY", 0.0) != 0:
            errors.append(_err(account_id, td, "UNEXPECTED_BUY_STAMP", f"ledger.{tid}.STAMP_DUTY", 0.0, lf.get("STAMP_DUTY", 0.0)))
    # positions rebuild
    for sym in sorted(set(exp_positions) | set(snap_positions)):
        actual_q = int((snap_positions.get(sym) or {}).get("total_quantity") or 0)
        expected_q = int(exp_positions.get(sym, 0))
        if expected_q != actual_q:
            errors.append(_err(account_id, td, "POSITION_REBUILD", f"positions.{sym}.total_quantity", expected_q, actual_q))
    # orders vs trades consistency
    orders = [dict(o) for o in paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date<=?", (account_id, td))]
    order_filled: dict[str, int] = defaultdict(int)
    order_trade_qty: dict[str, int] = defaultdict(int)
    order_trade_count: dict[str, int] = defaultdict(int)
    for t in trades:
        order_trade_qty[str(t["order_id"])] += int(t["quantity"])
        order_trade_count[str(t["order_id"])] += 1
    for o in orders:
        oid = str(o["order_id"])
        order_filled[oid] = int(o["filled_quantity"] or 0)
        if order_filled[oid] != order_trade_qty.get(oid, 0):
            errors.append(_err(account_id, td, "ORDER_TRADE_QTY_MISMATCH", f"orders.{oid}.filled_quantity", order_filled[oid], order_trade_qty.get(oid, 0)))
        if order_trade_count.get(oid, 0) > 1:
            errors.append(_err(account_id, td, "DUPLICATE_ORDER_FILL", f"orders.{oid}.trade_count", 1, order_trade_count.get(oid, 0)))
    # duplicate trade ids
    if duplicate_trade_ids:
        errors.append(_err(account_id, td, "DUPLICATE_TRADE_ID", "trades.trade_id", 0, duplicate_trade_ids))
    # ledger idempotency duplicates
    keys = [str(e["idempotency_key"]) for e in ledger_rows if e.get("idempotency_key")]
    if len(keys) != len(set(keys)):
        errors.append(_err(account_id, td, "DUPLICATE_LEDGER_KEY", "ledger.idempotency_key", len(set(keys)), len(keys)))
    # ---- 6. nav vs equity & cash flows
    nav_val = _f(nav.get("nav"))
    exp_nav = _f(nav.get("total_equity")) / initial if initial > 0 else None
    _check("NAV_VS_EQUITY", "nav_history.nav", exp_nav, nav_val, TOL_NAV)
    _check("CUMULATIVE_RETURN", "nav_history.cumulative_return", nav_val - 1.0, _f(nav.get("cumulative_return")), 0.000002)
    # ---- 8. duplicate trades / duplicate fee events (exactly one commission/transfer per trade; one stamp for sells)
    for tid, lf in fee_ledger.items():
        if lf["count"] > (3 if str(next((t["side"] for t in trades if str(t["trade_id"]) == tid), "")) == "SELL" else 2):
            errors.append(_err(account_id, td, "DUPLICATE_FEE_LEDGER", f"ledger.trade_id={tid}", "<=2/3 fee rows", lf["count"]))
    # ---- 9. no future function (PIT checks)
    # future-dated rows are queried explicitly (the rebuild queries above are bounded <= td)
    future_orders = paper_store.fetchall("SELECT order_id, trading_date FROM orders WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    future_trades = paper_store.fetchall("SELECT trade_id, trading_date FROM trades WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    future_ledger = paper_store.fetchall("SELECT event_id, trading_date FROM ledger WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    for o in future_orders:
        errors.append(_err(account_id, td, "FUTURE_ORDER", f"orders.{o['order_id']}.trading_date", f"<= {td}", o.get("trading_date")))
    for t in future_trades:
        errors.append(_err(account_id, td, "FUTURE_TRADE", f"trades.{t['trade_id']}.trading_date", f"<= {td}", t.get("trading_date")))
    for e in future_ledger:
        errors.append(_err(account_id, td, "FUTURE_LEDGER", f"ledger.{e['event_id']}.trading_date", f"<= {td}", e.get("trading_date")))
    preds = [dict(p) for p in paper_store.fetchall("SELECT * FROM paper_predictions WHERE strategy_id=? ORDER BY target_execution_date", (acc.get("strategy_id"),))]
    for t in trades:
        td_i = str(t.get("trading_date"))[:10]
        # any prediction matching target date must have signal_date strictly before execution date
        for pr in preds:
            if str(pr.get("target_execution_date"))[:10] == td_i and str(pr.get("signal_date"))[:10] >= td_i:
                errors.append(_err(account_id, td, "LOOKAHEAD_PREDICTION", f"paper_predictions.{pr.get('prediction_id')}.signal_date", f"< {td_i}", pr.get("signal_date")))
    # attribution / accounting identity
    attr_rows = paper_store.fetchall("SELECT * FROM attribution WHERE account_id=? AND trading_date=?", (account_id, td))
    attribution = None
    if attr_rows:
        try:
            ap = json.loads(attr_rows[0]["payload_json"])
            attribution = {"status": ap.get("status"), "schema": ap.get("schema")}
            comps = ap.get("components") or {}
            if str(ap.get("status")) not in ("NO_PRIOR_DAY",):
                # components may already include residual; compute robustly: sum known non-residual + residual
                if comps:
                    attr_sum = sum(_f(v) for k, v in comps.items() if k != "residual") + _f(comps.get("residual"))
                else:
                    attr_sum = _f(ap.get("actual_daily_pnl"))
                if abs(attr_sum - _f(ap.get("actual_daily_pnl"))) > 0.5:
                    errors.append(_err(account_id, td, "ATTRIBUTION_SUM", "attribution.components+residual", round(_f(ap.get("actual_daily_pnl")), 2), round(attr_sum, 2)))
                attribution.update({"actual_daily_pnl": _f(ap.get("actual_daily_pnl")), "sum_components_plus_residual": round(attr_sum, 2)})
        except Exception as exc:  # noqa: BLE001
            errors.append(_err(account_id, td, "ATTRIBUTION_PARSE", "attribution.payload_json", "valid json", type(exc).__name__))
    # ---- 10. benchmark date/range match (derived RESTATED view; original stored placeholder flagged as warning)
    benchmark = None
    if acct_type == "PAPER":
        bm = benchmark_for_account(
            data, account_id="B002", strategy_id="csi500_index", trading_date=td,
            inception_date=acc.get("inception_date"), has_prior_nav=prior is not None,
        )
        abs_ret = _f(nav.get("daily_return"))
        ex = excess_return_metrics(abs_ret, bm.get("matched_interval_return"), benchmark_status=bm.get("status"), benchmark_reason=bm.get("reason"), interval=bm.get("interval"))
        stored = nav.get("benchmark_nav")
        stored_placeholder = bool(stored is not None and abs(_f(stored) - 1.0) < 1e-9 and prior is None)
        if stored_placeholder:
            warnings.append(_err(account_id, td, "BENCHMARK_STORED_PLACEHOLDER", "nav_history.benchmark_nav", "matched benchmark nav (derived v2)", _f(stored), "ORIGINAL stored placeholder 1.000000; derived v2 computed from local index_bars; production DB not rewritten", "WARNING"))
        if bm.get("status") != READY:
            errors.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "benchmark.status", READY, bm.get("status"), bm.get("reason") or "benchmark data missing"))
        benchmark = {"derived": bm, "excess": ex, "stored_benchmark_nav": _f(stored) if stored is not None else None, "stored_placeholder": stored_placeholder, "formulas": EXCESS_FORMULAS}
    elif acct_type == "BENCHMARK_THEORETICAL":
        bm = benchmark_for_account(
            data, account_id=account_id, strategy_id=str(acc.get("strategy_id")), trading_date=td,
            inception_date=acc.get("inception_date"), has_prior_nav=prior is not None,
        )
        benchmark = {"derived": bm, "stored_nav": nav_val, "stored_daily_return": _f(nav.get("daily_return"))}
        if bm.get("status") != READY:
            errors.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "benchmark.status", READY, bm.get("status"), bm.get("reason") or "benchmark data missing"))
        _check("BENCHMARK_NAV_VS_DERIVED", "nav_history.nav", 1.0 + _f(bm.get("matched_interval_return")), nav_val, 0.00001, "WARNING")
    ok = not errors
    return {
        "schema": RECON_SCHEMA,
        "account_id": account_id,
        "account_type": acct_type,
        "strategy_id": acc.get("strategy_id"),
        "date": td,
        "ok": ok,
        "valid": ok,
        "status": "PASS" if ok else "FAIL",
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "totals": {
            "initial_capital": initial, "cash": round(cash_acc, 2), "market_value": round(mv_acc, 2),
            "total_equity": round(eq_acc, 2), "daily_pnl": daily_pnl, "daily_return": _f(nav.get("daily_return")),
            "nav": nav_val, "exp_cash_rebuilt": round(exp_cash, 2), "n_trades": len(trades),
            "total_execution_cost": round(total_exec_cost, 2),
        },
        "attribution": attribution,
        "benchmark": benchmark,
    }


def reconcile_paper_store(
    paper_store: Any,
    data: Any,
    *,
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    accounts: list[str] | None = None,
    include_benchmark: bool = True,
) -> dict[str, Any]:
    dates = _date_list(paper_store, start, end, date)
    acc_rows = [dict(r) for r in paper_store.fetchall("SELECT account_id, account_type FROM accounts ORDER BY account_id")]
    if accounts:
        sel = set(accounts)
        acc_rows = [a for a in acc_rows if str(a["account_id"]) in sel]
    results: list[dict[str, Any]] = []
    for d in dates:
        for a in acc_rows:
            results.append(reconcile_account_date(paper_store, data, str(a["account_id"]), d, include_benchmark=include_benchmark))
    errors = [e for r in results for e in r.get("errors", [])]
    warnings = [w for r in results for w in r.get("warnings", [])]
    paper_results = [r for r in results if r.get("account_type") == "PAPER"]
    return {
        "schema": RECON_SCHEMA,
        "dates": dates,
        "start": dates[0] if dates else None,
        "end": dates[-1] if dates else None,
        "accounts": [str(a["account_id"]) for a in acc_rows],
        "results": results,
        "summary": {
            "n_results": len(results), "n_pass": sum(1 for r in results if r.get("status") == "PASS"),
            "n_fail": sum(1 for r in results if r.get("status") == "FAIL"),
            "n_no_nav": sum(1 for r in results if r.get("status") == "NO_NAV_ROW"),
            "n_paper_accounts": len([a for a in acc_rows if a["account_type"] == "PAPER"]),
            "n_benchmark_accounts": len([a for a in acc_rows if a["account_type"] != "PAPER"]),
            "n_errors": len(errors), "n_warnings": len(warnings),
            "paper_accounts_ok": all(r.get("ok") for r in paper_results),
        },
        "errors": errors,
        "warnings": warnings,
        "valid": not errors,
        "ok": not errors,
    }


def audit_paper_store(
    paper_store: Any,
    data: Any,
    *,
    date: str,
    accounts: list[str] | None = None,
) -> dict[str, Any]:
    """Combined audit: independent reconciliation + execution audit + benchmark check + attribution coverage."""
    recon = reconcile_paper_store(paper_store, data, date=date, accounts=accounts)
    exec_audit = execution_audit(paper_store, data, date, account_id=(accounts[0] if accounts and len(accounts) == 1 else None)) if not accounts or len(accounts) == 1 else execution_audit(paper_store, data, date)
    benchmark_results = []
    for r in recon["results"]:
        b = r.get("benchmark") or {}
        if b:
            benchmark_results.append({"account_id": r["account_id"], "date": r["date"], "status": (b.get("derived") or {}).get("status"), "interval": (b.get("derived") or {}).get("interval"), "matched_return": (b.get("derived") or {}).get("matched_interval_return"), "stored_placeholder": b.get("stored_placeholder"), "excess": b.get("excess")})
    errors = list(recon.get("errors") or [])
    warnings = list(recon.get("warnings") or [])
    # execution audit severe findings escalate
    if exec_audit["summary"].get("n_duplicate_trade_ids") or exec_audit["summary"].get("n_duplicate_idempotency_keys"):
        errors.append(_err("ALL", date, "EXECUTION_DUPLICATES", "trades", 0, exec_audit["summary"].get("n_duplicate_trade_ids")))
    if exec_audit["summary"].get("status") != "PASS" and exec_audit["summary"].get("n_issue_rows", 0) > 0:
        warnings.append(_err("ALL", date, "EXECUTION_AUDIT_ISSUES", "execution_audit.issues", 0, exec_audit["summary"].get("n_issue_rows"), "execution audit invariants reported issues", "WARNING"))
    ok = not errors
    return {
        "schema": "quantlab.paper_audit.v2",
        "trading_date": date[:10],
        "accounts": recon["accounts"],
        "reconciliation": recon,
        "execution_audit": exec_audit,
        "benchmark": {"date": date[:10], "formulas": EXCESS_FORMULAS, "accounts": benchmark_results},
        "errors": errors,
        "warnings": warnings,
        "valid": ok,
        "ok": ok,
        "status": "PASS" if ok else "FAIL",
        "blocking": not ok,
    }


def reconciliation_markdown(payload: dict[str, Any]) -> str:
    """Render reconciliation/audit payload as Markdown (deterministic)."""
    lines = [f"# Paper Accounting Reconciliation — {payload.get('trading_date') or payload.get('date') or payload.get('start')}", ""]
    summary = payload.get("summary") or {}
    lines.append(f"- schema: `{payload.get('schema')}`")
    if summary:
        lines.append(f"- results={summary.get('n_results')} pass={summary.get('n_pass')} fail={summary.get('n_fail')} errors={summary.get('n_errors')} warnings={summary.get('n_warnings')}")
    lines.append(f"- valid: **{payload.get('valid')}**")
    lines.append("")
    lines.append("## Errors")
    errs = payload.get("errors") or []
    if not errs:
        lines.append("- none")
    for e in errs:
        lines.append(f"- [{e.get('date')}] {e.get('account_id')} `{e.get('code')}` field={e.get('field')} expected={e.get('expected')} actual={e.get('actual')}")
    lines.append("")
    lines.append("## Warnings")
    warns = payload.get("warnings") or []
    if not warns:
        lines.append("- none")
    for w in warns:
        lines.append(f"- [{w.get('date')}] {w.get('account_id')} `{w.get('code')}` field={w.get('field')} expected={w.get('expected')} actual={w.get('actual')} — {w.get('message')}")
    lines.append("")
    results = payload.get("results") or []
    if results:
        lines.append("## Per-account checks")
        lines.append("| Account | Date | Status | Equity | NAV | Errors | Warnings |")
        lines.append("|---|---|---|---:|---:|---:|---:|")
        for r in results:
            t = r.get("totals") or {}
            lines.append(f"| {r.get('account_id')} | {r.get('date')} | {r.get('status')} | {t.get('total_equity')} | {t.get('nav')} | {len(r.get('errors') or [])} | {len(r.get('warnings') or [])} |")
        lines.append("")
    if "execution_audit" in payload:
        ea = payload["execution_audit"]["summary"]
        lines.append("## Execution audit")
        lines.append(f"- orders={ea.get('n_orders')} trades={ea.get('n_trades')} buys={ea.get('n_buy')} sells={ea.get('n_sell')}")
        lines.append(f"- fills above day high (effective): {ea.get('n_above_day_high_effective')} (execution price): {ea.get('n_above_day_high_execution')}; below low: {ea.get('n_below_day_low_effective')}; open=high: {ea.get('n_high_equals_open')}")
        lines.append(f"- fees: commission={ea.get('fee_totals', {}).get('commission_cny')} transfer={ea.get('fee_totals', {}).get('transfer_fee_cny')} stamp={ea.get('fee_totals', {}).get('stamp_duty_cny')} slippage={ea.get('fee_totals', {}).get('slippage_cost_cny')} total_execution_cost={ea.get('fee_totals', {}).get('total_execution_cost_cny')}")
        lines.append("")
    bm = payload.get("benchmark")
    if bm and bm.get("accounts"):
        lines.append("## Benchmark (derived v2)")
        lines.append("| Account | Date | Interval | Status | Benchmark | Placeholder stored |")
        lines.append("|---|---|---|---|---:|---|")
        for b in bm["accounts"]:
            lines.append(f"| {b.get('account_id')} | {b.get('date')} | {b.get('interval')} | {b.get('status')} | {b.get('matched_return')} | {b.get('stored_placeholder')} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


__all__ = ["RECON_SCHEMA", "reconcile_account_date", "reconcile_paper_store", "audit_paper_store", "reconciliation_markdown"]
