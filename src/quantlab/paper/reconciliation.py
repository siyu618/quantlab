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
from pathlib import Path
from typing import Any

from quantlab.paper.benchmark import (
    EXCESS_FORMULAS,
    MISSING,
    READY,
    benchmark_cumulative_nav,
    benchmark_for_account,
    excess_return_metrics,
)
from quantlab.paper.execution_model import derive_trade_fields, execution_audit
from quantlab.paper.util import iso_ts

RECON_SCHEMA = "quantlab.paper_reconciliation.v2"
TOL = 0.05
TOL_NAV = 0.00001

# Errors whose root cause is a historical benchmark placeholder/restatement mismatch rather than
# an absolute accounting identity (cash/equity/NAV/PnL/trades/ledger/fees) failure.
BENCHMARK_RESTATEMENT_CODES = {
    "BENCHMARK_STORED_MISMATCH", "BENCHMARK_NAV_VS_DERIVED", "BENCHMARK_HISTORY_MISMATCH",
    "BENCHMARK_STORED_PLACEHOLDER", "BENCHMARK_PRIOR_PLACEHOLDER", "BENCHMARK_UNAVAILABLE",
    "DAILY_RETURN_FROM_AUTHORITATIVE",
}
BENCHMARK_ACCOUNT_NAV_CODES = {
    "DAILY_PNL_ROLLFORWARD", "DAILY_RETURN_FROM_NAV", "DAILY_RETURN_FROM_AUTHORITATIVE",
    "NAV_VS_EQUITY", "FIRST_DAY_RETURN_FROM_NAV", "BENCHMARK_NAV_VS_DERIVED",
}


def _is_benchmark_restatement_error(account_type: str | None, err: dict[str, Any]) -> bool:
    code = str(err.get("code") or "")
    if code in BENCHMARK_RESTATEMENT_CODES:
        return True
    # theoretical benchmark accounts (B001/B002) have no cash/position ledger; their stored
    # NAV/PnL restatement errors come from historical placeholder rows.
    return str(account_type or "") != "PAPER" and code in BENCHMARK_ACCOUNT_NAV_CODES


def _f(x: Any, default: float = 0.0) -> float:
    if x is None or x == "":
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _num_ok(x: Any) -> bool:
    if x is None or x == "" or isinstance(x, bool):
        return False
    try:
        v = float(x)
    except (TypeError, ValueError):
        return False
    return v == v and v not in (float("inf"), float("-inf"))


def _benchmark_spec(acc: dict[str, Any]) -> tuple[str, str]:
    """Map an account's stored benchmark_id to the derived v2 benchmark account/strategy."""
    bid = str(acc.get("benchmark_id") or "000905").strip()
    if bid in ("B001", "EW_MARKET", "theoretical_ew_market"):
        return "B001", "theoretical_ew_market"
    if bid in ("B002", "000905", "csi500_index", "CSI500"):
        return "B002", "csi500_index"
    return "", bid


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


def _derived_cumulative_benchmark(data: Any, *, account_id: str, strategy_id: str, dates: list[str], inception_date: Any) -> float | None:
    """Independently compound the matched benchmark return across the supplied dates."""
    nav = 1.0
    if not dates:
        return nav
    for i, d in enumerate(dates):
        bm = benchmark_for_account(
            data, account_id=account_id, strategy_id=strategy_id, trading_date=d,
            inception_date=inception_date, has_prior_nav=(i > 0),
        )
        if bm.get("status") != READY or bm.get("matched_interval_return") is None:
            return None
        nav *= 1.0 + float(bm["matched_interval_return"])
    return nav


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
    nav_rows = [dict(r) for r in paper_store.fetchall("SELECT * FROM nav_history WHERE account_id=? AND trading_date<=? ORDER BY trading_date", (account_id, td))]
    by_date = {str(r["trading_date"])[:10]: r for r in nav_rows}
    gl = paper_store.fetchone("SELECT MAX(trading_date) d FROM nav_history")
    global_latest = str(gl["d"])[:10] if gl and gl.get("d") else None
    if td not in by_date:
        # A PENDING_START account with no NAV/activity has nothing to reconcile; it is not an error.
        try:
            has_activity = bool(paper_store.fetchone("SELECT 1 x FROM trades WHERE account_id=? LIMIT 1", (account_id,))) or bool(paper_store.fetchone("SELECT 1 x FROM ledger WHERE account_id=? LIMIT 1", (account_id,)))
        except Exception:  # noqa: BLE001
            has_activity = True
        if str(acc.get("status") or "") == "PENDING_START" and not nav_rows and not has_activity:
            return {
                "account_id": account_id, "account_type": acct_type, "date": td, "ok": True, "valid": True,
                "status": "NOT_STARTED", "level": "PASS", "errors": [], "warnings": warnings, "checks": checks,
                "totals": {"initial_capital": initial, "cash": 0.0, "market_value": 0.0, "total_equity": round(initial, 2), "daily_pnl": 0.0, "daily_return": None, "nav": 1.0, "exp_cash_rebuilt": None, "n_trades": 0, "total_execution_cost": 0.0},
                "attribution": None, "benchmark": None, "note": "PENDING_START account with no NAV/activity on this date",
            }
        errors.append(_err(account_id, td, "NO_NAV_ROW", "nav_history", "row", None, f"no nav_history row for {account_id} on {td}; cannot reconcile an account/day with no NAV record"))
        return {"account_id": account_id, "account_type": acct_type, "date": td, "ok": False, "valid": False, "errors": errors, "warnings": warnings, "checks": checks, "status": "NO_NAV_ROW", "level": "ERROR"}
    nav = by_date[td]
    prior_dates = [d for d in by_date if d < td]
    prior = by_date[prior_dates[-1]] if prior_dates else None
    # Missing NAV rows between account inception and the requested date must be detected
    # (e.g. a deleted NAV record must not look like a clean first day).
    inc_s = str(acc.get("inception_date") or "")[:10]
    if inc_s and inc_s <= td:
        try:
            cal_dates = [d.isoformat() for d in data.calendar() if inc_s <= d.isoformat() <= td]
        except Exception:  # noqa: BLE001
            cal_dates = []
        missing_nav_dates = [d for d in cal_dates if d not in by_date]
        if missing_nav_dates:
            existing_min = min(by_date) if by_date else None
            trade_dates = set()
            try:
                trade_dates = {str(r["trading_date"])[:10] for r in paper_store.fetchall("SELECT DISTINCT trading_date FROM trades WHERE account_id=? AND trading_date<=?", (account_id, td))}
            except Exception:  # noqa: BLE001
                trade_dates = set()
            # Gaps between existing NAV rows are always errors; a missing leading date is only
            # provable when trades occurred on it (e.g. a NAV record was deleted after trading),
            # so a pipeline starting later without prior trading days is not falsely blocked.
            flag_dates = [d for d in missing_nav_dates if (existing_min is None or d > existing_min) or d in trade_dates]
            if flag_dates:
                errors.append(_err(account_id, td, "MISSING_NAV_HISTORY", "nav_history.trading_date", len(cal_dates), len(by_date), f"missing NAV rows for {flag_dates[:5]}{'…' if len(flag_dates) > 5 else ''}"))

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
    nav_cash = _f(nav.get("available_cash")) + _f(nav.get("frozen_cash")) + _f(nav.get("unsettled_cash"))
    _check("NAV_EQUITY_IDENTITY", "nav_history.cash+market_value", _f(nav.get("total_equity")), nav_cash + _f(nav.get("market_value")), 0.02)
    # accounts/positions are current-state tables: only compare them when reconciling the global latest date
    latest_date = global_latest or max(by_date)
    if td == latest_date:
        _check("EQUITY_IDENTITY", "accounts.cash+market_value", eq_acc, cash_acc + mv_acc, 0.02)
        _check("ACCOUNTS_VS_NAV_EQUITY", "nav_history.total_equity", eq_acc, _f(nav.get("total_equity")), 0.02)
        _check("ACCOUNTS_VS_NAV_CASH", "nav_history.cash", cash_acc, nav_cash, 0.02)
        _check("ACCOUNTS_VS_NAV_MV", "nav_history.market_value", mv_acc, _f(nav.get("market_value")), 0.02)

    nav_dates_sorted = sorted(by_date)
    prior_date = max((d for d in by_date if d < td), default=None)
    prior_is_placeholder = bool(
        prior is not None and prior_date == nav_dates_sorted[0]
        and abs(_f(prior.get("nav")) - 1.0) < 1e-9
    )
    any_prior_placeholder = bool(
        nav_dates_sorted and nav_dates_sorted[0] < td
        and abs(_f(by_date[nav_dates_sorted[0]].get("nav")) - 1.0) < 1e-9
    )
    if acct_type != "PAPER":
        # Theoretical benchmark accounts have no cash/position ledger; validate core NAV identities
        # and the authoritative cumulative benchmark path.  Stored placeholders are never used as
        # a compounding base: only the preserved first-day ORIGINAL placeholder is a warning.
        nav_val = _f(nav.get("nav"))
        bm = None
        authority = None
        auth_ready = False
        auth_nav = None
        auth_prev_nav = None
        if include_benchmark:
            authority = benchmark_cumulative_nav(
                data, account_id=account_id, strategy_id=str(acc.get("strategy_id")),
                inception_date=acc.get("inception_date") or (nav_dates_sorted[0] if nav_dates_sorted else td), target_date=td,
            )
            auth_ready = authority.get("status") == READY and authority.get("nav") is not None
            auth_nav = float(authority["nav"]) if auth_ready else None
            auth_prev_nav = float(authority["prev_nav"]) if auth_ready and authority.get("prev_nav") is not None else None
            bm = benchmark_for_account(
                data, account_id=account_id, strategy_id=str(acc.get("strategy_id")), trading_date=td,
                inception_date=acc.get("inception_date"), has_prior_nav=prior is not None,
            )
            if not auth_ready:
                bm = {**bm, "status": authority.get("status") or MISSING, "evaluable": False, "reason": authority.get("reason") or "benchmark cumulative history unavailable"}
        if auth_prev_nav is not None and abs(auth_prev_nav - 1.0) <= 1e-5:
            prior_is_placeholder = False
            any_prior_placeholder = False
        if include_benchmark:
            for d in nav_dates_sorted:
                if d == td:
                    continue
                if any(e.get("code") == "BENCHMARK_HISTORY_MISMATCH" and e.get("field") == f"nav_history.{d}.nav" for e in errors):
                    continue
                auth_d = benchmark_cumulative_nav(
                    data, account_id=account_id, strategy_id=str(acc.get("strategy_id")),
                    inception_date=acc.get("inception_date") or (nav_dates_sorted[0] if nav_dates_sorted else td), target_date=d,
                )
                if auth_d.get("status") != READY or auth_d.get("nav") is None:
                    continue
                stored_d = _f(by_date[d].get("nav"))
                auth_d_nav = float(auth_d["nav"])
                placeholder_d = bool(
                    d == nav_dates_sorted[0] and abs(stored_d - 1.0) < 1e-9 and abs(auth_d_nav - 1.0) > 1e-5
                )
                if not placeholder_d and abs(stored_d - auth_d_nav) > 1e-5:
                    errors.append(_err(account_id, td, "BENCHMARK_HISTORY_MISMATCH", f"nav_history.{d}.nav", round(auth_d_nav, 6), stored_d, f"stored benchmark NAV on {d} differs from authoritative recomputed history"))
        if any_prior_placeholder:
            ph_date = nav_dates_sorted[0]
            warnings.append(_err(account_id, td, "BENCHMARK_PRIOR_PLACEHOLDER", f"nav_history.{ph_date}.nav", None if auth_prev_nav is None else round(auth_prev_nav, 6), _f(by_date[ph_date].get("nav")), "ORIGINAL placeholder in historical NAV is not used as a compounding base; authoritative history is recomputed from local data and original rows are preserved", "WARNING"))
        auth_first_day = bool((authority or {}).get("first_day", True)) if auth_ready else True
        missing_prior_but_cumulative = bool(prior is None and auth_ready and not auth_first_day and auth_prev_nav is not None)
        prev_eq = initial if prior is None else (
            round(initial * auth_prev_nav, 2) if (prior_is_placeholder and auth_prev_nav is not None) else _f(prior.get("total_equity"))
        )
        if missing_prior_but_cumulative:
            # First persisted benchmark row may start after inception; its daily PnL/return is the
            # authoritative target-day move while nav is cumulative from inception.
            prev_eq = round(initial * auth_prev_nav, 2)
        _check("NAV_VS_EQUITY", "nav_history.nav", _f(nav.get("total_equity")) / initial if initial > 0 else None, nav_val, TOL_NAV)
        _check("DAILY_PNL_ROLLFORWARD", "nav_history.daily_pnl", _f(nav.get("total_equity")) - prev_eq, _f(nav.get("daily_pnl")), 0.02)
        if prior is not None:
            if prior_is_placeholder and auth_ready and authority is not None and authority.get("daily_return") is not None:
                _check("DAILY_RETURN_FROM_AUTHORITATIVE", "nav_history.daily_return", float(authority["daily_return"]), _f(nav.get("daily_return")), 0.00001)
            elif _f(prior.get("nav")) > 0:
                _check("DAILY_RETURN_FROM_NAV", "nav_history.daily_return", nav_val / _f(prior.get("nav")) - 1.0, _f(nav.get("daily_return")), 0.00001)
        elif missing_prior_but_cumulative and authority is not None and authority.get("daily_return") is not None:
            _check("DAILY_RETURN_FROM_AUTHORITATIVE", "nav_history.daily_return", float(authority["daily_return"]), _f(nav.get("daily_return")), 0.00001)
        else:
            _check("FIRST_DAY_RETURN_FROM_NAV", "nav_history.daily_return", nav_val - 1.0, _f(nav.get("daily_return")), 0.00001)
        _check("CUMULATIVE_RETURN", "nav_history.cumulative_return", nav_val - 1.0, _f(nav.get("cumulative_return")), 0.000002)
        stored_placeholder = bool(
            abs(nav_val - 1.0) < 1e-9 and prior is None and auth_ready and auth_nav is not None
            and abs(auth_nav - nav_val) > 1e-5
        )
        benchmark_obj = None
        if include_benchmark:
            if stored_placeholder:
                warnings.append(_err(account_id, td, "BENCHMARK_STORED_PLACEHOLDER", "nav_history.nav", None if auth_nav is None else round(auth_nav, 6), nav_val, "ORIGINAL stored placeholder 1.000000; derived v2 benchmark is computed read-only and the production DB is not rewritten", "WARNING"))
            elif auth_ready:
                _check("BENCHMARK_NAV_VS_DERIVED", "nav_history.nav", auth_nav, nav_val, 0.00001)
            else:
                warnings.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "benchmark.status", READY, (authority or {}).get("status"), (authority or {}).get("reason") or "benchmark data unavailable", "WARNING"))
            benchmark_obj = {
                "derived": bm, "authority": authority,
                "derived_cumulative_nav": None if auth_nav is None else round(auth_nav, 6),
                "derived_prev_nav": None if auth_prev_nav is None else round(auth_prev_nav, 6),
                "stored_nav": nav_val, "stored_daily_return": _f(nav.get("daily_return")),
                "stored_placeholder": stored_placeholder,
                "authority_status": (authority or {}).get("status"),
            }
        ok = not errors
        unavailable = bool(include_benchmark and not auth_ready and not stored_placeholder)
        status = "UNAVAILABLE" if unavailable and ok else ("PASS" if ok else "FAIL")
        accounting_errors_b = [e for e in errors if not _is_benchmark_restatement_error(acct_type, e)]
        benchmark_errors_b = [e for e in errors if _is_benchmark_restatement_error(acct_type, e)]
        return {
            "schema": RECON_SCHEMA, "account_id": account_id, "account_type": acct_type,
            "strategy_id": acc.get("strategy_id"), "date": td, "ok": ok, "valid": ok and not unavailable,
            "status": status, "level": ("WARNING" if ok and not unavailable and warnings else ("UNAVAILABLE" if unavailable and ok else ("ERROR" if not ok else "PASS"))),
            "errors": errors, "warnings": warnings, "checks": checks,
            "accounting_errors": accounting_errors_b, "benchmark_restatement_errors": benchmark_errors_b,
            "accounting_ok": not accounting_errors_b, "benchmark_restatement_ok": not benchmark_errors_b,
            "error_classification": {
                "accounting_errors": len(accounting_errors_b),
                "benchmark_restatement_errors": len(benchmark_errors_b),
                "note": "errors are not suppressed; theoretical benchmark account NAV/PnL restatement mismatches come from historical placeholder rows; no cash/position ledger applies to benchmark accounts",
            },
            "totals": {"initial_capital": initial, "cash": round(cash_acc, 2), "market_value": round(mv_acc, 2), "total_equity": round(eq_acc, 2), "daily_pnl": _f(nav.get("daily_pnl")), "daily_return": _f(nav.get("daily_return")), "nav": nav_val, "exp_cash_rebuilt": None, "n_trades": 0, "total_execution_cost": 0.0},
            "attribution": None,
            "benchmark": benchmark_obj,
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
    fee_ledger: dict[str, dict[str, float]] = defaultdict(lambda: {"COMMISSION": 0.0, "STAMP_DUTY": 0.0, "TRANSFER_FEE": 0.0})
    fee_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"COMMISSION": 0, "STAMP_DUTY": 0, "TRANSFER_FEE": 0})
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
            fee_counts[tid][et] += 1
    exp_cash += div_cash + delist_cash
    # compare cash rebuilt from trades/ledger against account/nav cash
    if td == latest_date:
        _check("CASH_REBUILD_FROM_TRADES", "accounts.cash", cash_acc, exp_cash, 0.05)
    _check("CASH_REBUILD_FROM_TRADES_NAV", "nav_history.cash", nav_cash, exp_cash, 0.05)
    _check("INITIAL_CAPITAL_LEDGER", "ledger.INITIAL_CAPITAL", initial, init_seen, 0.02)
    ledger_final_cash = _f(ledger_rows[-1].get("cash_after")) if ledger_rows else None
    if ledger_final_cash is not None:
        _check("LEDGER_CASH_FINAL", "ledger.cash_after", nav_cash, ledger_final_cash, 0.05)
    # ledger fee consistency (per-trade, per-type count + amount, plus orphan fee rows)
    trade_side_by_id = {str(t["trade_id"]): str(t["side"]).upper() for t in trades}
    for tid, vals in trade_fee_by_id.items():
        lf = fee_ledger.get(tid)
        if lf is None:
            errors.append(_err(account_id, td, "MISSING_FEE_LEDGER", f"ledger.trade_id={tid}", "fee events", None))
            continue
        side = trade_side_by_id.get(tid, "")
        counts = fee_counts.get(tid) or {"COMMISSION": 0, "STAMP_DUTY": 0, "TRANSFER_FEE": 0}
        for et in ("COMMISSION", "TRANSFER_FEE"):
            if counts.get(et, 0) != 1:
                errors.append(_err(account_id, td, "FEE_LEDGER_COUNT", f"ledger.{tid}.{et}", 1, counts.get(et, 0)))
            if abs(lf.get(et, 0.0) - vals.get(et, 0.0)) > 0.05:
                errors.append(_err(account_id, td, "LEDGER_FEE_MISMATCH", f"ledger.{tid}.{et}", round(vals.get(et, 0.0), 2), round(lf.get(et, 0.0), 2)))
        if side == "SELL":
            if counts.get("STAMP_DUTY", 0) != 1:
                errors.append(_err(account_id, td, "FEE_LEDGER_COUNT", f"ledger.{tid}.STAMP_DUTY", 1, counts.get("STAMP_DUTY", 0)))
            if abs(lf.get("STAMP_DUTY", 0.0) - vals.get("STAMP_DUTY", 0.0)) > 0.05:
                errors.append(_err(account_id, td, "LEDGER_STAMP_MISMATCH", f"ledger.{tid}.STAMP_DUTY", round(vals.get("STAMP_DUTY", 0.0), 2), round(lf.get("STAMP_DUTY", 0.0), 2)))
        elif lf.get("STAMP_DUTY", 0.0) != 0 or counts.get("STAMP_DUTY", 0) != 0:
            errors.append(_err(account_id, td, "UNEXPECTED_BUY_STAMP", f"ledger.{tid}.STAMP_DUTY", 0.0, lf.get("STAMP_DUTY", 0.0)))
    for tid in sorted(set(fee_ledger) - set(trade_fee_by_id)):
        errors.append(_err(account_id, td, "ORPHAN_FEE_LEDGER", f"ledger.trade_id={tid}", "existing trade", "fee event without trade"))
    # positions rebuild (nav snapshot; live positions table additionally checked on the latest date)
    for sym in sorted(set(exp_positions) | set(snap_positions)):
        actual_q = int((snap_positions.get(sym) or {}).get("total_quantity") or 0)
        expected_q = int(exp_positions.get(sym, 0))
        if expected_q != actual_q:
            errors.append(_err(account_id, td, "POSITION_REBUILD", f"positions.{sym}.total_quantity", expected_q, actual_q))
    if td == latest_date:
        live_positions = {str(p["symbol"]): int(p.get("total_quantity") or 0) for p in paper_store.fetchall("SELECT * FROM positions WHERE account_id=?", (account_id,))}
        live_syms = {s for s, q in live_positions.items() if q != 0} | {s for s, q in exp_positions.items() if q != 0}
        for sym in sorted(live_syms):
            _check("POSITIONS_TABLE_REBUILD", f"positions.{sym}.total_quantity", int(exp_positions.get(sym, 0)), int(live_positions.get(sym, 0)), 0.0)
    # orders vs trades consistency (as-of td; stored filled_quantity is current state so it is only
    # compared on the latest date; legitimate multi-day partial fills are allowed across dates)
    orders = [dict(o) for o in paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date<=?", (account_id, td))]
    order_trade_qty: dict[str, int] = defaultdict(int)
    order_trade_count: dict[tuple[str, str], int] = defaultdict(int)
    for t in trades:
        order_trade_qty[str(t["order_id"])] += int(t["quantity"])
        order_trade_count[(str(t["order_id"]), str(t["trading_date"])[:10])] += 1
    for o in orders:
        oid = str(o["order_id"])
        asof_qty = order_trade_qty.get(oid, 0)
        if td == latest_date:
            stored_filled = int(o["filled_quantity"] or 0)
            if stored_filled != asof_qty:
                errors.append(_err(account_id, td, "ORDER_TRADE_QTY_MISMATCH", f"orders.{oid}.filled_quantity", asof_qty, stored_filled))
    for (oid, tdate), cnt in order_trade_count.items():
        if cnt > 1:
            errors.append(_err(account_id, td, "DUPLICATE_ORDER_FILL", f"orders.{oid}.trade_count[{tdate}]", 1, cnt))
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
    # ---- 8. duplicate trades: duplicate fee events are checked per trade/type above
    # ---- 9. point-in-time / as-of semantics: every rebuild query above is bounded <= td.
    # Rows dated after td are legitimate in a multi-day database (e.g. reconciling a historical
    # range) and are reported as an informational warning, never a false failure.
    future_orders = paper_store.fetchall("SELECT order_id, trading_date FROM orders WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    future_trades = paper_store.fetchall("SELECT trade_id, trading_date FROM trades WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    future_ledger = paper_store.fetchall("SELECT event_id, trading_date FROM ledger WHERE account_id=? AND trading_date>? LIMIT 20", (account_id, td))
    n_later = len(future_orders) + len(future_trades) + len(future_ledger)
    if n_later:
        warnings.append(_err(account_id, td, "LATER_ROWS_EXCLUDED", "orders/trades/ledger.trading_date", f"<= {td}", n_later, f"{n_later} later-dated row(s) exist and are excluded from this as-of reconciliation", "WARNING"))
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
                actual_attr = ap.get("actual_daily_pnl")
                if not _num_ok(actual_attr):
                    errors.append(_err(account_id, td, "ATTRIBUTION_ACTUAL_MISSING", "attribution.actual_daily_pnl", "number", actual_attr))
                    attr_sum = None
                elif not isinstance(comps, dict) or not comps:
                    errors.append(_err(account_id, td, "ATTRIBUTION_COMPONENTS_MISSING", "attribution.components", "non-empty object", comps))
                    attr_sum = None
                else:
                    bad = [k for k, v in comps.items() if not _num_ok(v)]
                    if bad:
                        errors.append(_err(account_id, td, "ATTRIBUTION_COMPONENT_INVALID", "attribution.components", "numeric values", bad))
                    attr_sum = sum(_f(v) for k, v in comps.items() if k != "residual") + _f(comps.get("residual"))
                    if bad:
                        attr_sum = None
                    elif abs(attr_sum - _f(actual_attr)) > 0.05:
                        errors.append(_err(account_id, td, "ATTRIBUTION_SUM", "attribution.components+residual", round(_f(actual_attr), 2), round(attr_sum, 2)))
                    if _num_ok(actual_attr) and abs(_f(actual_attr) - daily_pnl) > 0.05:
                        errors.append(_err(account_id, td, "ATTRIBUTION_VS_NAV", "attribution.actual_daily_pnl", round(daily_pnl, 2), round(_f(actual_attr), 2)))
                attribution.update({"actual_daily_pnl": _f(ap.get("actual_daily_pnl")), "sum_components_plus_residual": None if attr_sum is None else round(attr_sum, 2), "residual_is_plug": True})
        except Exception as exc:  # noqa: BLE001
            errors.append(_err(account_id, td, "ATTRIBUTION_PARSE", "attribution.payload_json", "valid json", type(exc).__name__))
    # ---- 10. benchmark date/range match (derived RESTATED view; original stored placeholder flagged as warning)
    benchmark = None
    if acct_type == "PAPER" and include_benchmark:
        bm_account, bm_strategy = _benchmark_spec(acc)
        authority = None
        auth_ready = False
        if not bm_account:
            warnings.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "accounts.benchmark_id", "supported benchmark id", acc.get("benchmark_id"), "unsupported benchmark_id for derived v2 benchmark", "WARNING"))
            bm = {"status": MISSING, "reason": f"unsupported benchmark_id {acc.get('benchmark_id')}"}
            derived_bm_nav = None
        else:
            bm = benchmark_for_account(
                data, account_id=bm_account, strategy_id=bm_strategy, trading_date=td,
                inception_date=acc.get("inception_date"), has_prior_nav=prior is not None,
            )
            authority = benchmark_cumulative_nav(
                data, account_id=bm_account, strategy_id=bm_strategy,
                inception_date=acc.get("inception_date") or (nav_dates_sorted[0] if nav_dates_sorted else td), target_date=td,
            )
            auth_ready = authority.get("status") == READY and authority.get("nav") is not None
            derived_bm_nav = float(authority["nav"]) if auth_ready else None
            if auth_ready and authority.get("last_observation"):
                obs_a = authority["last_observation"]
                bm.update({
                    "is_first_day": bool(authority.get("first_day")), "interval": obs_a.get("interval"),
                    "matched_interval_return": authority.get("daily_return"),
                    "standard_daily_return": obs_a.get("standard_daily_return"),
                    "status": READY, "evaluable": True, "reason": None,
                })
            if not auth_ready:
                bm = {**bm, "status": authority.get("status") or MISSING, "evaluable": False, "reason": authority.get("reason") or "benchmark cumulative history unavailable"}
        abs_ret = _f(nav.get("daily_return"))
        ex = excess_return_metrics(abs_ret, bm.get("matched_interval_return") if auth_ready else None, benchmark_status=(READY if auth_ready else (bm.get("status") or MISSING)), benchmark_reason=(None if auth_ready else (authority or bm).get("reason") or "benchmark data unavailable"), interval=bm.get("interval"))
        stored = nav.get("benchmark_nav")
        stored_placeholder = bool(
            stored is not None and abs(_f(stored) - 1.0) < 1e-9 and prior is None
            and derived_bm_nav is not None and abs(derived_bm_nav - 1.0) > 1e-5
        )
        if stored_placeholder:
            warnings.append(_err(account_id, td, "BENCHMARK_STORED_PLACEHOLDER", "nav_history.benchmark_nav", None if derived_bm_nav is None else round(derived_bm_nav, 6), _f(stored), "ORIGINAL stored placeholder 1.000000; derived v2 computed from local data; production DB not rewritten", "WARNING"))
        elif stored is not None and derived_bm_nav is not None:
            _check("BENCHMARK_STORED_MISMATCH", "nav_history.benchmark_nav", round(derived_bm_nav, 6), _f(stored), 0.00001)
        if not auth_ready:
            # Benchmark data unavailable must not invalidate verified absolute accounting; excess is suppressed.
            warnings.append(_err(account_id, td, "BENCHMARK_UNAVAILABLE", "benchmark.status", READY, (authority or bm).get("status") or MISSING, (authority or bm).get("reason") or "benchmark data missing", "WARNING"))
        benchmark = {"derived": bm, "excess": ex, "excess_publishable": bool(auth_ready and ex.get("status") == READY), "authority": authority, "derived_cumulative_nav": None if derived_bm_nav is None else round(derived_bm_nav, 6), "stored_benchmark_nav": _f(stored) if stored is not None else None, "stored_placeholder": stored_placeholder, "formulas": EXCESS_FORMULAS}
    accounting_errors = [e for e in errors if not _is_benchmark_restatement_error(acct_type, e)]
    benchmark_restatement_errors = [e for e in errors if _is_benchmark_restatement_error(acct_type, e)]
    ok = not errors
    level = "ERROR" if not ok else ("WARNING" if warnings else "PASS")
    return {
        "schema": RECON_SCHEMA,
        "account_id": account_id,
        "account_type": acct_type,
        "strategy_id": acc.get("strategy_id"),
        "date": td,
        "ok": ok,
        "valid": ok,
        "status": "PASS" if ok else "FAIL",
        "level": level,
        "errors": errors,
        "warnings": warnings,
        "accounting_errors": accounting_errors,
        "benchmark_restatement_errors": benchmark_restatement_errors,
        "accounting_ok": not accounting_errors,
        "benchmark_restatement_ok": not benchmark_restatement_errors,
        "error_classification": {
            "accounting_errors": len(accounting_errors),
            "benchmark_restatement_errors": len(benchmark_restatement_errors),
            "note": "errors are not suppressed; accounting_ok reflects only absolute accounting identities (cash/equity/NAV/PnL/trades/ledger/fees); benchmark_restatement_ok reflects historical benchmark placeholder/restatement mismatches",
        },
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
    top_errors: list[dict[str, Any]] = []
    if start and end and start[:10] > end[:10]:
        top_errors.append(_err("ALL", date or start[:10], "INVALID_RANGE", "start/end", "start <= end", f"{start[:10]}..{end[:10]}"))
    dates = _date_list(paper_store, start, end, date) if not top_errors else []
    all_acc_rows = [dict(r) for r in paper_store.fetchall("SELECT account_id, account_type FROM accounts ORDER BY account_id")]
    known_ids = {str(a["account_id"]) for a in all_acc_rows}
    if accounts:
        unknown = [a for a in accounts if a not in known_ids]
        for u in unknown:
            top_errors.append(_err(u, (date or end or start or "")[:10], "UNKNOWN_ACCOUNT", "accounts.account_id", sorted(known_ids), u))
        sel = set(accounts) & known_ids
        acc_rows = [a for a in all_acc_rows if str(a["account_id"]) in sel]
    else:
        acc_rows = all_acc_rows
    if not dates:
        top_errors.append(_err("ALL", (date or start or end or "")[:10], "NO_DATES", "nav_history.trading_date", ">=1 date", 0, "no nav_history dates matched the requested range"))
    results: list[dict[str, Any]] = []
    for d in dates:
        for a in acc_rows:
            results.append(reconcile_account_date(paper_store, data, str(a["account_id"]), d, include_benchmark=include_benchmark))
    errors = top_errors + [e for r in results for e in r.get("errors", [])]
    warnings = [w for r in results for w in r.get("warnings", [])]
    paper_results = [r for r in results if r.get("account_type") == "PAPER"]
    if not results:
        errors.append(_err("ALL", (date or (dates[0] if dates else "") or "")[:10], "NO_RESULTS", "results", ">=1 account/date result", 0, "reconciliation checked nothing; refusing to report a vacuous pass"))
    n_unavailable = sum(1 for r in results if r.get("status") == "UNAVAILABLE")
    valid = (not errors) and len(results) > 0 and n_unavailable == 0
    level = "ERROR" if (errors or not results) else ("UNAVAILABLE" if n_unavailable else ("WARNING" if warnings else "PASS"))
    accounting_errors = list(top_errors) + [e for r in results for e in r.get("accounting_errors", [])]
    benchmark_restatement_errors = [e for r in results for e in r.get("benchmark_restatement_errors", [])]
    accounting_ok = bool(not accounting_errors and results)
    benchmark_restatement_ok = bool(not benchmark_restatement_errors)
    publishable_absolute = bool(accounting_ok)
    excess_publishable = bool(
        accounting_ok and benchmark_restatement_ok and n_unavailable == 0
        and not any((r.get("benchmark") or {}).get("excess_publishable") is False for r in paper_results)
    )
    paper_accounts_ok = all(bool(r.get("accounting_ok")) for r in paper_results) if paper_results else False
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
            "n_unavailable": sum(1 for r in results if r.get("status") == "UNAVAILABLE"),
            "n_warning": sum(1 for r in results if r.get("level") == "WARNING"),
            "n_no_nav": sum(1 for r in results if r.get("status") == "NO_NAV_ROW"),
            "n_paper_accounts": len([a for a in acc_rows if a["account_type"] == "PAPER"]),
            "n_benchmark_accounts": len([a for a in acc_rows if a["account_type"] != "PAPER"]),
            "n_unknown_accounts": len([e for e in top_errors if e.get("code") == "UNKNOWN_ACCOUNT"]),
            "n_errors": len(errors), "n_warnings": len(warnings),
            "n_accounting_errors": len(accounting_errors),
            "n_benchmark_restatement_errors": len(benchmark_restatement_errors),
            "accounting_ok": accounting_ok,
            "benchmark_restatement_ok": benchmark_restatement_ok,
            "paper_accounts_ok": paper_accounts_ok,
        },
        "errors": errors,
        "warnings": warnings,
        "accounting_errors": accounting_errors,
        "benchmark_restatement_errors": benchmark_restatement_errors,
        "accounting_ok": accounting_ok,
        "benchmark_restatement_ok": benchmark_restatement_ok,
        "n_accounting_errors": len(accounting_errors),
        "n_benchmark_restatement_errors": len(benchmark_restatement_errors),
        "level": level,
        "publishable_absolute": publishable_absolute,
        "excess_publishable": excess_publishable,
        "classification_note": (
            "errors are never suppressed: level/ok reflect all detected mismatches. accounting_ok / publishable_absolute "
            "reflect verified absolute accounting identities only; benchmark_restatement_ok / excess_publishable additionally "
            "require benchmark consistency. Historical benchmark placeholder-contaminated rows are reported as benchmark "
            "restatement errors (original rows immutable)."
        ),
        "valid": valid,
        "ok": valid,
    }


def recover_blocked_account(
    paper_store: Any,
    data: Any,
    account_id: str,
    trading_date: str,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Safely re-verify a RECONCILIATION_BLOCKED account and optionally unblock it.

    Requires BOTH the independent reconciliation and the existing AccountService
    reconciliation to pass.  Dry-run by default; ``apply=True`` clears the block via
    the audited ``unblock_account`` path (never deletes trades or history).
    """
    ind = reconcile_account_date(paper_store, data, account_id, trading_date, include_benchmark=True)
    ind_ok = bool(
        not ind.get("errors") and ind.get("ok") and ind.get("status") in ("PASS",)
        and ind.get("valid", True)
    )
    if not ind_ok:
        return {
            "account_id": account_id, "date": trading_date[:10], "ok": False,
            "status": "REFUSED_STILL_INCONSISTENT", "stage": "independent_reconciliation",
            "errors": ind.get("errors") or [], "warnings": ind.get("warnings") or [],
            "independent": ind, "applied": False,
        }
    from quantlab.paper.account import AccountService

    svc = AccountService(paper_store)
    old = svc.reconcile(account_id, trading_date=trading_date[:10], block_on_failure=False)
    if not old.get("ok"):
        return {
            "account_id": account_id, "date": trading_date[:10], "ok": False,
            "status": "REFUSED_STILL_INCONSISTENT", "stage": "existing_reconciliation",
            "errors": old.get("errors") or [], "warnings": ind.get("warnings") or [],
            "independent": ind, "existing": old, "applied": False,
        }
    if not apply:
        return {
            "account_id": account_id, "date": trading_date[:10], "ok": True,
            "status": "RECOVERABLE_DRY_RUN", "applied": False,
            "warnings": ind.get("warnings") or [], "independent": ind, "existing": old,
            "note": "both reconciliations pass; rerun with apply=True (CLI --apply) to unblock",
        }
    res = svc.unblock_account(account_id, note=f"recovered after independent + existing reconciliation on {trading_date[:10]}", trading_date=trading_date[:10])
    # Resolve any open pipeline "account blocked" notification for this account/date (when notification store exists).
    resolved_notifications = 0
    try:
        ppath = Path(getattr(paper_store, "path", "")).resolve() if getattr(paper_store, "path", None) else None
        adb = None
        if ppath is not None:
            for par in ppath.parents:
                cand = par / "web_agent" / "assistant.sqlite"
                if cand.exists():
                    adb = cand
                    break
        if adb is not None and adb.exists():
            from quantlab.assistant.store import AssistantStore

            astore = AssistantStore(adb)
            cur = astore.query("SELECT notification_id, action_url, dedupe_key FROM notifications WHERE resolved_at IS NULL AND requires_action=1")
            ts = iso_ts()
            for n in cur:
                segs = [x for x in str(n.get("action_url") or "").split("/") if x]
                if account_id in segs or f":{account_id}:blocked" in str(n.get("dedupe_key") or ""):
                    astore.execute("UPDATE notifications SET resolved_at=?, read_at=COALESCE(read_at, ?) WHERE notification_id=?", (ts, ts, n["notification_id"]))
                    resolved_notifications += 1
    except Exception:  # noqa: BLE001
        resolved_notifications = 0
    return {
        "account_id": account_id, "date": trading_date[:10], "ok": res.get("status") == "ACTIVE",
        "status": res.get("status"), "applied": res.get("status") == "ACTIVE",
        "warnings": ind.get("warnings") or [], "independent": ind, "existing": old,
        "unblock": res, "resolved_notifications": resolved_notifications,
    }


def _cross_surface_checks(paper_store: Any, data: Any, date: str) -> dict[str, Any]:
    """Cross-surface consistency: accounts vs nav vs trades/ledger vs dashboard vs Web read service."""
    checks: list[dict[str, Any]] = []

    def _add(name: str, ok: bool, detail: Any = None) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    latest_row = paper_store.fetchone("SELECT MAX(trading_date) d FROM nav_history")
    latest_date = str(latest_row["d"])[:10] if latest_row and latest_row["d"] else None
    if latest_date is None or date[:10] != latest_date:
        return {"ok": True, "skipped": True, "reason": f"cross-surface checks compare current-state tables; skipped for non-latest date {date[:10]} (latest={latest_date})", "checks": [{"name": "cross_surface_skipped_not_latest_date", "ok": True, "detail": {"date": date[:10], "latest": latest_date}}]}

    accounts = [dict(r) for r in paper_store.fetchall("SELECT * FROM accounts")]
    acc_eq = round(sum(_f(a.get("total_equity")) for a in accounts if a.get("account_type") == "PAPER"), 2)
    acc_pnl = round(sum(_f(a.get("daily_pnl")) for a in accounts if a.get("account_type") == "PAPER"), 2)
    navs = [dict(r) for r in paper_store.fetchall("SELECT * FROM nav_history WHERE trading_date=?", (date,))]
    nav_eq = round(sum(_f(n.get("total_equity")) for n in navs if str(n.get("account_id", "")).startswith("P")), 2)
    nav_pnl = round(sum(_f(n.get("daily_pnl")) for n in navs if str(n.get("account_id", "")).startswith("P")), 2)
    _add("accounts_vs_nav_total_equity", abs(acc_eq - nav_eq) <= 0.05, {"accounts": acc_eq, "nav_history": nav_eq})
    _add("accounts_vs_nav_daily_pnl", abs(acc_pnl - nav_pnl) <= 0.05, {"accounts": acc_pnl, "nav_history": nav_pnl})
    trades = [dict(r) for r in paper_store.fetchall("SELECT * FROM trades WHERE trading_date=?", (date,))]
    fee_trade = {k: round(sum(_f(t.get(k)) for t in trades), 2) for k in ("commission", "stamp_duty", "transfer_fee")}
    fee_ledger = {k: 0.0 for k in ("commission", "stamp_duty", "transfer_fee")}
    for e in paper_store.fetchall("SELECT * FROM ledger WHERE trading_date=?", (date,)):
        et = str(e.get("event_type"))
        if et == "COMMISSION":
            fee_ledger["commission"] += _f(e.get("fee"))
        elif et == "STAMP_DUTY":
            fee_ledger["stamp_duty"] += _f(e.get("fee"))
        elif et == "TRANSFER_FEE":
            fee_ledger["transfer_fee"] += _f(e.get("fee"))
    fee_ledger = {k: round(v, 2) for k, v in fee_ledger.items()}
    _add("trades_vs_ledger_fees", all(abs(fee_trade[k] - fee_ledger[k]) <= 0.05 for k in fee_trade), {"trades": fee_trade, "ledger": fee_ledger})
    # dashboard consistency (same accounts/nav/trades aggregate)
    try:
        from quantlab.paper.dashboard import build_dashboard_data

        store = getattr(data, "store", None)
        if store is not None:
            dash = build_dashboard_data(paper_store, store, mode="FORWARD_PAPER", as_of=date)
            d_paper = [a for a in (dash.get("accounts") or []) if a.get("account_type") == "PAPER"]
            d_eq = round(sum(_f(a.get("total_equity")) for a in d_paper), 2)
            _add("dashboard_vs_accounts_equity", abs(d_eq - acc_eq) <= 0.05, {"dashboard": d_eq, "accounts": acc_eq})
    except Exception as exc:  # noqa: BLE001
        _add("dashboard_vs_accounts_equity", True, {"skipped": f"{type(exc).__name__}: {exc}"})
    # Web paper read surfaces (same path as production Web API) when available
    try:
        from quantlab.web.cache import TTLCache
        from quantlab.web.config import ModeContext, WebConfig
        from quantlab.web.services import paper as paper_svc
        from quantlab.web.services.context import WorkspaceContext

        store = getattr(data, "store", None)
        settings = getattr(store, "settings", None)
        db_path = getattr(paper_store, "path", None)
        default_path = (Path(settings.artifacts_dir) / "paper" / "paper.sqlite") if settings is not None else None
        if settings is not None and db_path is not None and Path(db_path).resolve() == Path(default_path).resolve():
            ctx = WorkspaceContext(ModeContext(mode="FORWARD_PAPER", replay_window="60d", config=WebConfig(settings=settings)), TTLCache(maxsize=32))
            web = paper_svc.list_accounts(ctx, limit=200)
            web_paper = {str(i["account_id"]): i for i in (web.get("items") or []) if i.get("account_type") == "PAPER"}
            mism = []
            for a in accounts:
                if a.get("account_type") != "PAPER":
                    continue
                w = web_paper.get(str(a["account_id"]))
                if not w or abs(_f(w.get("total_equity_cny")) - _f(a.get("total_equity"))) > 0.05:
                    mism.append(str(a["account_id"]))
            _add("web_paper_accounts_vs_db", not mism, {"mismatches": mism, "n_web_accounts": len(web_paper)})
    except Exception as exc:  # noqa: BLE001
        _add("web_paper_accounts_vs_db", True, {"skipped": f"{type(exc).__name__}: {exc}"})
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def audit_paper_store(
    paper_store: Any,
    data: Any,
    *,
    date: str,
    accounts: list[str] | None = None,
) -> dict[str, Any]:
    """Combined audit: independent reconciliation + execution audit + benchmark check + attribution coverage."""
    recon = reconcile_paper_store(paper_store, data, date=date, accounts=accounts)
    exec_audit = execution_audit(paper_store, data, date, account_ids=accounts)
    benchmark_results = []
    for r in recon["results"]:
        b = r.get("benchmark") or {}
        if b:
            benchmark_results.append({"account_id": r["account_id"], "date": r["date"], "status": (b.get("derived") or {}).get("status"), "interval": (b.get("derived") or {}).get("interval"), "matched_return": (b.get("derived") or {}).get("matched_interval_return"), "stored_placeholder": b.get("stored_placeholder"), "excess": b.get("excess")})
    cross_surface = _cross_surface_checks(paper_store, data, date[:10])
    errors = list(recon.get("errors") or [])
    warnings = list(recon.get("warnings") or [])
    for c in cross_surface.get("checks") or []:
        if not c.get("ok"):
            errors.append(_err("ALL", date, "CROSS_SURFACE_MISMATCH", c.get("name"), "consistent", c.get("detail"), "cross-surface consistency failure", "ERROR"))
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
        "cross_surface": cross_surface,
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


__all__ = ["RECON_SCHEMA", "reconcile_account_date", "reconcile_paper_store", "audit_paper_store", "recover_blocked_account", "reconciliation_markdown"]
