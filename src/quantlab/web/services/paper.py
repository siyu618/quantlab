"""Paper trading read-only service (FORWARD_PAPER / HISTORICAL_REPLAY / DEMO).

All reads go through read-only SQLite connections (``ro_connection``); no write
path exists.  Numeric fields are returned as JSON floats or ``null`` — never a
fabricated 0.  A zero return that was genuinely recorded is returned as 0.0;
metrics that were not yet generated (for example a PENDING_START account with
no NAV history) are ``null``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from quantlab.web.config import clean_number, parse_json_obj
from quantlab.web.serializers.common import (
    envelope,
    page_meta,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import connect_ro, table_exists

SOURCE = "paper.sqlite (read-only)"


def _layer(ctx: Any) -> str:
    return ctx.mode


def _maps_for_demo(aid: str) -> dict[str, Any]:
    """Build an account summary row for a DEMO synthetic account via the same mapper."""
    from quantlab.web.services import demo as demo_svc

    a = demo_svc._account_obj(aid)
    pts = demo_svc._ACCOUNT_CURVES[aid]
    latest = pts[-1]
    risk = demo_svc._demo_risk_payload(aid)
    alerts = [x for x in demo_svc._demo_alerts() if x["account_id"] == aid]
    n_pos = len([p for p in demo_svc._POSITIONS if p["account_id"] == aid])
    row = _map_account(
        a,
        latest_nav={"trading_date": latest["trading_date"], "daily_pnl": f"{latest['daily_pnl']:.2f}", "daily_return": f"{latest['daily_return']}"},
        risk=risk, n_positions=n_pos, n_alerts=len(alerts), layer="DEMO",
    )
    row["max_drawdown"] = min(p["drawdown"] for p in pts)
    row["nav_points"] = len(pts)
    return row


def _demo(ctx: Any) -> bool:
    return ctx.mode == "DEMO"


def _conn(ctx: Any):
    path = ctx.mode_ctx.paper_db
    if not path.exists():
        return None
    con = connect_ro(path)
    import contextlib

    with contextlib.suppress(Exception):
        con.execute("BEGIN")
    return con


def _account_ids(con: Any) -> list[str]:
    return [str(r[0]) for r in con.execute("SELECT account_id FROM accounts ORDER BY account_id").fetchall()]


def _latest_nav_map(con: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not table_exists(con, "nav_history"):
        return out
    for r in con.execute(
        "SELECT n.* FROM nav_history n JOIN (SELECT account_id, MAX(trading_date) d FROM nav_history GROUP BY account_id) m "
        "ON n.account_id=m.account_id AND n.trading_date=m.d"
    ).fetchall():
        out[str(r["account_id"])] = dict(r)
    return out


def _nav_stats(con: Any, account_id: str) -> dict[str, Any]:
    rows = [dict(r) for r in con.execute(
        "SELECT trading_date, nav, daily_return, drawdown FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,)
    ).fetchall()]
    if not rows:
        return {"n_points": 0, "max_drawdown": None, "start_date": None, "end_date": None, "volatility_20d": None}
    dd = [clean_number(r.get("drawdown")) for r in rows]
    dd = [x for x in dd if x is not None]
    max_dd = min(dd) if dd else None
    if max_dd is None:
        # compute peak-to-trough from nav series
        peak = None
        mdd = 0.0
        for r in rows:
            nav = clean_number(r.get("nav"))
            if nav is None:
                continue
            peak = nav if peak is None else max(peak, nav)
            if peak and peak > 0:
                mdd = min(mdd, nav / peak - 1.0)
        max_dd = mdd
    rets = [clean_number(r.get("daily_return")) for r in rows]
    rets = [x for x in rets if x is not None]
    vol = None
    if len(rets) >= 20:
        window = rets[-20:]
        mean = sum(window) / len(window)
        var = sum((x - mean) ** 2 for x in window) / (len(window) - 1)
        vol = (var ** 0.5) * (252 ** 0.5)
    return {
        "n_points": len(rows),
        "max_drawdown": max_dd,
        "start_date": str(rows[0]["trading_date"])[:10],
        "end_date": str(rows[-1]["trading_date"])[:10],
        "volatility_20d": vol,
    }


_RISK_IDENTITY_KEYS = ("account_id", "benchmark_id", "trading_date", "note", "rules_version")


def _account_not_started(con: Any, account_id: str) -> bool:
    """True when an account is PENDING_START or has no NAV history (metrics not generated)."""
    row = con.execute("SELECT status FROM accounts WHERE account_id=?", (account_id,)).fetchone()
    if row is None:
        return False
    if str(row["status"]) == "PENDING_START":
        return True
    nav = con.execute("SELECT 1 FROM nav_history WHERE account_id=? LIMIT 1", (account_id,)).fetchone()
    return nav is None


def _pending_risk_payload(metrics: dict[str, Any], account_id: str) -> dict[str, Any]:
    """Map risk metrics to null for not-yet-generated accounts (never show placeholder 0 as real data)."""
    cleaned: dict[str, Any] = {}
    for k, v in (metrics or {}).items():
        cleaned[k] = v if k in _RISK_IDENTITY_KEYS else None
    cleaned["account_id"] = cleaned.get("account_id") or account_id
    cleaned["pending_start"] = True
    cleaned["metrics_status"] = "PENDING_START_NOT_GENERATED"
    cleaned["note"] = "DEMO/挂起账户尚未开始交易：风险指标尚未生成（—），不是 0。"
    if "industry_exposure" in cleaned:
        cleaned["industry_exposure"] = {}
    return cleaned


def _risk_latest(con: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not table_exists(con, "risk_snapshots"):
        return out
    for r in [dict(x) for x in con.execute(
        "SELECT s.* FROM risk_snapshots s JOIN (SELECT account_id, MAX(trading_date) d FROM risk_snapshots GROUP BY account_id) m "
        "ON s.account_id=m.account_id AND s.trading_date=m.d"
    ).fetchall()]:
        payload = parse_json_obj(r.get("payload_json"))
        aid = str(r["account_id"])
        metrics = payload.get("metrics") or {}
        if _account_not_started(con, aid):
            metrics = _pending_risk_payload(metrics, aid)
        out[aid] = {"trading_date": str(r["trading_date"])[:10], "metrics": metrics, "alerts": payload.get("alerts") or [], "pending_start": bool(metrics.get("pending_start"))}
    return out


def _alerts_by_account(con: Any) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    if not table_exists(con, "risk_alerts"):
        return out
    for r in con.execute("SELECT * FROM risk_alerts ORDER BY trading_date DESC, created_at DESC").fetchall():
        out.setdefault(str(r["account_id"]), []).append(_map_alert(dict(r)))
    return out


def _map_alert(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "alert_id": a.get("alert_id"),
        "account_id": a.get("account_id"),
        "trading_date": str(a.get("trading_date"))[:10] if a.get("trading_date") else None,
        "rule_id": a.get("rule_id"),
        "severity": a.get("severity"),
        "metric": a.get("metric"),
        "value": clean_number(a.get("value")),
        "threshold": clean_number(a.get("threshold")),
        "message": sanitize_text(a.get("message"), max_len=500),
        "action_taken": a.get("action_taken"),
        "created_at": a.get("created_at"),
    }


def _attach_benchmark_and_reconciliation(ctx: Any, items: list[dict[str, Any]]) -> None:
    """Attach derived v2 benchmark/excess and independent reconciliation summaries (read-only)."""
    try:
        from quantlab.web.services.benchmark import get_benchmark_view
        from quantlab.web.services.reconciliation import get_reconciliation_view

        bv = get_benchmark_view(ctx)
        rv = get_reconciliation_view(ctx)
    except Exception:  # noqa: BLE001
        return
    for it in items:
        aid = str(it.get("account_id"))
        if aid in (bv.get("accounts") or {}):
            b = bv["accounts"][aid]
            it["benchmark_status"] = b.get("benchmark_status")
            it["benchmark_interval"] = b.get("benchmark_interval")
            it["benchmark_reason"] = b.get("benchmark_reason")
            it["benchmark_return"] = b.get("benchmark_return")
            it["benchmark_standard_daily_return"] = b.get("standard_daily_return")
            it["absolute_return_latest"] = b.get("absolute_return")
            it["excess_return_arithmetic"] = b.get("arithmetic_excess_return")
            it["excess_return_geometric"] = b.get("geometric_relative_return")
            it["excess_status"] = b.get("excess_status")
            it["benchmark_view"] = b
        elif aid in (bv.get("benchmarks") or {}):
            b = bv["benchmarks"][aid]
            it["benchmark_status"] = b.get("status")
            it["benchmark_interval"] = b.get("interval")
            it["benchmark_reason"] = b.get("reason")
            it["benchmark_return"] = b.get("matched_interval_return")
            it["benchmark_standard_daily_return"] = b.get("standard_daily_return")
            it["benchmark_view"] = b
        it["benchmark_view_status"] = bv.get("status")
        it["benchmark_view_label"] = bv.get("view_label")
        rec = (rv.get("accounts") or {}).get(aid)
        if rec:
            it["accounting_reconciliation"] = {
                "status": rec.get("status"), "ok": rec.get("ok"), "valid": rec.get("valid"),
                "n_errors": rec.get("n_errors"), "n_warnings": rec.get("n_warnings"),
                "errors": rec.get("errors"), "warnings": rec.get("warnings"),
                "totals": rec.get("totals"), "date": rec.get("date"),
            }
        it["accounting_reconciliation_view"] = {"status": rv.get("status"), "date": rv.get("date"), "source": rv.get("source")}


def _map_account(a: dict[str, Any], *, latest_nav: dict[str, Any] | None, risk: dict[str, Any] | None, n_positions: int, n_alerts: int, layer: str) -> dict[str, Any]:
    initial = clean_number(a.get("initial_capital"))
    total_equity = clean_number(a.get("total_equity"))
    nav = clean_number(a.get("nav"))
    available_cash = clean_number(a.get("available_cash"))
    frozen_cash = clean_number(a.get("frozen_cash"))
    unsettled_cash = clean_number(a.get("unsettled_cash"))
    market_value = clean_number(a.get("market_value"))
    has_history = latest_nav is not None
    status = str(a.get("status") or "UNKNOWN")
    not_started = status == "PENDING_START" or not has_history
    risk_metrics = (risk or {}).get("metrics") or {}
    cash_ratio = None
    # Pending / not-started accounts have no generated performance or risk metrics;
    # expose cash_ratio as null (consistent with Risk tab `—`), never a misleading 100%.
    if not not_started and total_equity is not None and total_equity > 0 and available_cash is not None:
        cash_ratio = available_cash / total_equity
    if status == "RECONCILIATION_BLOCKED":
        risk_state = "BLOCKED"
    elif status == "PENDING_START":
        risk_state = "PENDING_START"
    elif n_alerts > 0:
        risk_state = "ALERT"
    elif risk is not None:
        risk_state = "NORMAL"
    else:
        risk_state = "UNKNOWN"
    return {
        "account_id": a.get("account_id"),
        "strategy_id": a.get("strategy_id"),
        "strategy_version": a.get("strategy_version"),
        "strategy_content_hash": a.get("strategy_content_hash"),
        "account_type": a.get("account_type"),
        "name": sanitize_text(a.get("name"), max_len=200),
        "benchmark_id": a.get("benchmark_id"),
        "status": status,
        "currency": a.get("currency") or "CNY",
        "initial_capital_cny": initial,
        "total_equity_cny": total_equity,
        "nav": nav,
        "available_cash_cny": available_cash,
        "frozen_cash_cny": frozen_cash,
        "unsettled_cash_cny": unsettled_cash,
        "market_value_cny": market_value,
        "realized_pnl_cny": clean_number(a.get("realized_pnl")),
        "unrealized_pnl_cny": clean_number(a.get("unrealized_pnl")),
        "daily_pnl_cny": (clean_number(latest_nav.get("daily_pnl")) if latest_nav is not None else None),
        "cumulative_pnl_cny": (clean_number(a.get("cumulative_pnl")) if has_history else None),
        "total_cost_cny": clean_number(a.get("total_cost")),
        "accumulated_dividend_cny": clean_number(a.get("accumulated_dividend")),
        "daily_return": (clean_number(latest_nav.get("daily_return")) if latest_nav is not None else None),
        "cumulative_return": (round(nav - 1.0, 8) if has_history and nav is not None else None),
        "cash_ratio": cash_ratio,
        "metrics_pending": not_started,
        "holdings_count": int(n_positions),
        "turnover": clean_number(risk_metrics.get("turnover")) if (risk is not None and status != "PENDING_START") else None,
        "max_drawdown": None,
        "risk_state": risk_state,
        "n_alerts": int(n_alerts),
        "inception_date": str(a.get("inception_date"))[:10] if a.get("inception_date") else None,
        "current_trading_date": str(a.get("current_trading_date"))[:10] if a.get("current_trading_date") else None,
        "last_nav_date": str(latest_nav.get("trading_date"))[:10] if latest_nav is not None else None,
        "protocol_version": a.get("protocol_version"),
        "rebalance_frequency": a.get("rebalance_frequency"),
        "rebalance_every_n": a.get("rebalance_every_n"),
        "last_rebalance_signal_date": str(a.get("last_rebalance_signal_date"))[:10] if a.get("last_rebalance_signal_date") else None,
        "last_target_hash": a.get("last_target_hash"),
        "config": sanitize_deep(parse_json_obj(a.get("config_json"))),
        "created_at": a.get("created_at"),
        "updated_at": a.get("updated_at"),
        "layer": layer,
        "mode": layer,
    }


def list_accounts(
    ctx: Any,
    *,
    account_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    portfolio: str | None = None,
    sort: str = "account_id",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.list_accounts(ctx, account_type=account_type, status=status, q=q, portfolio=portfolio, sort=sort, limit=limit, offset=offset)
    # Heavy cold endpoint (~8s on real data): cache + single-flight coalesce identical requests.
    return ctx.cached(
        "accounts_list",
        {"account_type": account_type, "status": status, "q": q, "portfolio": portfolio, "sort": sort, "limit": limit, "offset": offset},
        lambda: _list_accounts_build(ctx, account_type=account_type, status=status, q=q, portfolio=portfolio, sort=sort, limit=limit, offset=offset),
        ttl=10.0,
    )


def _list_accounts_build(
    ctx: Any,
    *,
    account_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    portfolio: str | None = None,
    sort: str = "account_id",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "reason": "paper database not found", "filters": {}}, source=SOURCE)
    try:
        with con:
            accs = [dict(r) for r in con.execute("SELECT * FROM accounts ORDER BY account_id").fetchall()]
            latest_nav = _latest_nav_map(con)
            risks = _risk_latest(con)
            alerts = _alerts_by_account(con)
            pos_counts = {str(r[0]): int(r[1]) for r in con.execute("SELECT account_id, COUNT(*) FROM positions WHERE total_quantity > 0 GROUP BY account_id").fetchall()}
        items = []
        stats_cache: dict[str, dict[str, Any]] = {}
        for a in accs:
            aid = str(a["account_id"])
            item = _map_account(a, latest_nav=latest_nav.get(aid), risk=risks.get(aid), n_positions=pos_counts.get(aid, 0), n_alerts=len(alerts.get(aid, [])), layer=_layer(ctx))
            st = stats_cache.get(aid)
            if st is None:
                st = _nav_stats(con, aid)
                stats_cache[aid] = st
            item["max_drawdown"] = None if item.get("metrics_pending") else st["max_drawdown"]
            item["nav_points"] = st["n_points"]
            if account_type and item["account_type"] != account_type:
                continue
            if status and item["status"] != status:
                continue
            if portfolio == "tradable" and item["account_type"] != "PAPER":
                continue
            if portfolio == "benchmark" and item["account_type"] == "PAPER":
                continue
            if q and not any(str(item.get(k) or "").lower().find(q.lower()) >= 0 for k in ("account_id", "strategy_id", "name")):
                continue
            items.append(item)
    finally:
        con.close()
    _attach_benchmark_and_reconciliation(ctx, items)
    try:
        items = sort_items(items, sort, {"account_id": "account_id", "strategy_id": "strategy_id", "nav": "nav", "total_equity_cny": "total_equity_cny", "cumulative_return": "cumulative_return", "daily_return": "daily_return", "status": "status", "max_drawdown": "max_drawdown"}, "account_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"account_type": account_type, "status": status, "q": q, "portfolio": portfolio},
        "sort": sort,
        "summary": {
            "n_accounts": len(items),
            "n_tradable": sum(1 for i in items if i["account_type"] == "PAPER"),
            "n_benchmark": sum(1 for i in items if i["account_type"] != "PAPER"),
            "status_counts": _count_by(items, "status"),
        },
    }, source=SOURCE)


def _count_by(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        v = str(it.get(key) or "UNKNOWN")
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def get_account(ctx: Any, account_id: str) -> dict[str, Any] | None:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.get_account(ctx, account_id)
    con = _conn(ctx)
    if con is None:
        return None
    try:
        with con:
            r = con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
            if r is None:
                return None
            a = dict(r)
            latest_nav = _latest_nav_map(con)
            risks = _risk_latest(con)
            alerts = _alerts_by_account(con)
            n_pos = int(con.execute("SELECT COUNT(*) FROM positions WHERE account_id=? AND total_quantity > 0", (account_id,)).fetchone()[0])
            stats = _nav_stats(con, account_id)
            n_orders = int(con.execute("SELECT COUNT(*) FROM orders WHERE account_id=?", (account_id,)).fetchone()[0])
            n_trades = int(con.execute("SELECT COUNT(*) FROM trades WHERE account_id=?", (account_id,)).fetchone()[0])
            n_ledger = int(con.execute("SELECT COUNT(*) FROM ledger WHERE account_id=?", (account_id,)).fetchone()[0])
            recon = _reconcile_account(con, a)
            track_a = int(con.execute("SELECT COUNT(*) FROM track_a_eval").fetchone()[0]) if table_exists(con, "track_a_eval") else 0
        item = _map_account(a, latest_nav=latest_nav.get(account_id), risk=risks.get(account_id), n_positions=n_pos, n_alerts=len(alerts.get(account_id, [])), layer=_layer(ctx))
        item["max_drawdown"] = None if item.get("metrics_pending") else stats["max_drawdown"]
        item["nav_points"] = stats["n_points"]
        item["performance_start"] = stats["start_date"]
        item["performance_end"] = stats["end_date"]
        item["realized_pnl_cny"] = clean_number(a.get("realized_pnl"))
        item["counts"] = {"positions": n_pos, "orders": n_orders, "trades": n_trades, "ledger_events": n_ledger, "risk_alerts": len(alerts.get(account_id, [])), "track_a_eval": track_a}
        item["reconciliation"] = recon
        item["latest_risk"] = risks.get(account_id)
        item["latest_alerts"] = (alerts.get(account_id) or [])[:10]
        item["benchmark_account_type"] = "BENCHMARK_THEORETICAL" if a.get("account_type") != "PAPER" else None
        _attach_benchmark_and_reconciliation(ctx, [item])
        return envelope(ctx, {"available": True, "account": item}, source=SOURCE, as_of=item.get("last_nav_date") or ctx.latest_stock_date())
    finally:
        con.close()


def _reconcile_account(con: Any, a: dict[str, Any]) -> dict[str, Any]:
    aid = str(a["account_id"])
    checks: list[dict[str, Any]] = []
    available = clean_number(a.get("available_cash")) or 0.0
    frozen = clean_number(a.get("frozen_cash")) or 0.0
    unsettled = clean_number(a.get("unsettled_cash")) or 0.0
    mv = clean_number(a.get("market_value")) or 0.0
    equity = clean_number(a.get("total_equity")) or 0.0
    has_ledger = int(con.execute("SELECT COUNT(*) FROM ledger WHERE account_id=?", (aid,)).fetchone()[0]) > 0
    if has_ledger:
        last = con.execute("SELECT cash_after FROM ledger WHERE account_id=? ORDER BY rowid DESC LIMIT 1", (aid,)).fetchone()
        ledger_cash = clean_number(last[0]) if last else None
        diff = (ledger_cash - available) if ledger_cash is not None else None
        checks.append({"name": "ledger_cash_vs_available_cash", "ok": diff is not None and abs(diff) < 0.005, "expected": available, "actual": ledger_cash, "diff": diff})
        # cash chain continuity per non-market rows (cash_before must equal previous cash_after)
        rows = con.execute("SELECT rowid, cash_before, cash_after, event_type FROM ledger WHERE account_id=? ORDER BY rowid", (aid,)).fetchall()
        broken = 0
        prev_after = None
        for r in rows:
            before = clean_number(r["cash_before"])
            after = clean_number(r["cash_after"])
            if prev_after is not None and before is not None and abs(before - prev_after) > 0.005:
                broken += 1
            if after is not None:
                prev_after = after
        checks.append({"name": "ledger_cash_chain", "ok": broken == 0, "broken_transitions": broken})
        dup = int(con.execute("SELECT COUNT(*) FROM (SELECT idempotency_key FROM ledger WHERE account_id=? AND idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING COUNT(*)>1)", (aid,)).fetchone()[0])
        checks.append({"name": "ledger_duplicate_idempotency_keys", "ok": dup == 0, "count": dup})
    else:
        checks.append({"name": "ledger_initial_capital_only", "ok": available == (clean_number(a.get("initial_capital")) or available), "expected": clean_number(a.get("initial_capital")), "actual": available})
    eq_diff = equity - (available + frozen + unsettled + mv)
    checks.append({"name": "equity_identity", "ok": abs(eq_diff) < 0.02, "expected": equity, "actual": round(available + frozen + unsettled + mv, 2), "diff": round(eq_diff, 6)})
    nav_rows = int(con.execute("SELECT COUNT(*) FROM nav_history WHERE account_id=?", (aid,)).fetchone()[0])
    if nav_rows:
        latest = con.execute("SELECT nav, total_equity FROM nav_history WHERE account_id=? ORDER BY trading_date DESC LIMIT 1", (aid,)).fetchone()
        nav_diff = (clean_number(latest["nav"]) or 0.0) - (clean_number(a.get("nav")) or 0.0)
        eq2 = (clean_number(latest["total_equity"]) or 0.0) - equity
        checks.append({"name": "nav_vs_account", "ok": abs(nav_diff) < 1e-6, "diff": nav_diff})
        checks.append({"name": "latest_equity_vs_account", "ok": abs(eq2) < 0.02, "diff": round(eq2, 4)})
    else:
        checks.append({"name": "nav_history_generated", "ok": True, "generated": False, "note": "no NAV history yet (account not started); not a mismatch"})
    return {"account_id": aid, "ok": all(c["ok"] for c in checks), "checks": checks, "status": str(a.get("status"))}


def list_positions(
    ctx: Any,
    *,
    account_id: str | None = None,
    q: str | None = None,
    industry: str | None = None,
    profit: str | None = None,
    valuation_status: str | None = None,
    frozen: bool | None = None,
    include_zero: bool = False,
    sort: str = "account_id",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.list_positions(ctx, account_id=account_id, q=q, industry=industry, profit=profit, valuation_status=valuation_status, frozen=frozen, include_zero=include_zero, sort=sort, limit=limit, offset=offset)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=SOURCE)
    try:
        with con:
            rows = [dict(r) for r in con.execute("SELECT * FROM positions ORDER BY account_id, symbol").fetchall()]
    finally:
        con.close()
    items = []
    account_ids: set[str] = set()
    industries: set[str] = set()
    for p in rows:
        if account_id and p["account_id"] != account_id:
            continue
        if not include_zero and int(p["total_quantity"]) == 0:
            continue
        meta = ctx.enrich_symbol(str(p["symbol"]))
        mv = clean_number(p.get("market_value"))
        pnl = clean_number(p.get("unrealized_pnl"))
        avg = clean_number(p.get("average_cost"))
        last = clean_number(p.get("last_price"))
        pnl_pct = (pnl / (avg * int(p["total_quantity"]))) if (pnl is not None and avg and int(p["total_quantity"])) else None
        item = {
            "account_id": p["account_id"],
            "symbol": p["symbol"],
            "name": meta.get("name"),
            "industry": meta.get("industry"),
            "exchange": meta.get("exchange"),
            "board": meta.get("board"),
            "total_quantity": int(p["total_quantity"]),
            "available_quantity": int(p["available_quantity"]),
            "frozen_quantity": int(p.get("frozen_quantity") or 0),
            "today_buy_quantity": int(p.get("today_buy_quantity") or 0),
            "average_cost_cny": avg,
            "cost_basis_cny": clean_number(p.get("cost_basis")),
            "last_price_cny": last,
            "last_valid_price_cny": clean_number(p.get("last_valid_price")),
            "market_value_cny": mv,
            "target_weight": clean_number(p.get("target_weight")),
            "actual_weight": clean_number(p.get("actual_weight")),
            "unrealized_pnl_cny": pnl,
            "unrealized_pnl_pct": pnl_pct,
            "realized_pnl_cny": clean_number(p.get("realized_pnl")),
            "holding_days": int(p.get("holding_days") or 0),
            "entry_date": str(p.get("entry_date"))[:10] if p.get("entry_date") else None,
            "last_trade_date": str(p.get("last_trade_date"))[:10] if p.get("last_trade_date") else None,
            "valuation_status": p.get("valuation_status"),
            "suspension_status": p.get("suspension_status"),
            "delisting_status": p.get("delisting_status"),
            "stale_days": int(p.get("stale_days") or 0),
            "price_as_of": p.get("price_as_of"),
            "updated_at": p.get("updated_at"),
            "is_frozen": int(p.get("frozen_quantity") or 0) > 0 or int(p.get("today_buy_quantity") or 0) > 0,
            "layer": _layer(ctx),
        }
        if q:
            ql = q.lower()
            hay = f"{item['symbol']} {item['name'] or ''} {item['account_id']}".lower()
            if ql not in hay:
                continue
        if industry and item["industry"] != industry:
            continue
        if valuation_status and item["valuation_status"] != valuation_status:
            continue
        if profit in ("positive", "negative") and pnl is not None:
            if profit == "positive" and pnl <= 0:
                continue
            if profit == "negative" and pnl >= 0:
                continue
        elif profit and pnl is None:
            continue
        if frozen is not None and bool(item["is_frozen"]) != frozen:
            continue
        account_ids.add(str(item["account_id"]))
        if item["industry"]:
            industries.add(str(item["industry"]))
        items.append(item)
    try:
        items = sort_items(items, sort, {
            "account_id": "account_id", "symbol": "symbol", "market_value_cny": "market_value_cny",
            "unrealized_pnl_cny": "unrealized_pnl_cny", "unrealized_pnl_pct": "unrealized_pnl_pct",
            "weight": "actual_weight", "holding_days": "holding_days", "total_quantity": "total_quantity",
        }, "account_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"account_id": account_id, "q": q, "industry": industry, "profit": profit, "valuation_status": valuation_status, "frozen": frozen, "include_zero": include_zero},
        "sort": sort,
        "facets": {"accounts": sorted(account_ids), "industries": sorted(industries)},
        "summary": {
            "total_market_value_cny": sum((i["market_value_cny"] or 0.0) for i in items),
            "total_unrealized_pnl_cny": sum((i["unrealized_pnl_cny"] or 0.0) for i in items),
            "n_positive": sum(1 for i in items if (i["unrealized_pnl_cny"] or 0) > 0),
            "n_negative": sum(1 for i in items if (i["unrealized_pnl_cny"] or 0) < 0),
            "n_frozen": sum(1 for i in items if i["is_frozen"]),
            "n_stale": sum(1 for i in items if i["valuation_status"] in ("STALE_PRICE", "MISSING_PRICE")),
        },
        "note": "symbol-level holdings are returned only to the local read-only workspace; never exported in runtime previews",
    }, source=SOURCE)


_ORDER_SORTS = {"trading_date": "trading_date", "order_id": "order_id", "account_id": "account_id", "status": "status", "requested_quantity": "requested_quantity", "filled_quantity": "filled_quantity", "symbol": "symbol", "target_weight": "target_weight"}
_TRADE_SORTS = {"trading_date": "trading_date", "trade_id": "trade_id", "account_id": "account_id", "notional_cny": "notional", "total_cost_cny": "total_cost", "quantity": "quantity", "symbol": "symbol"}
_LEDGER_SORTS = {"trading_date": "trading_date", "recorded_at": "recorded_at", "account_id": "account_id", "event_type": "event_type", "amount": "amount"}


def _where_clauses(filters: list[tuple[str, str, Any]]) -> tuple[str, list[Any]]:
    parts = []
    params: list[Any] = []
    for column, op, value in filters:
        if value is None:
            continue
        parts.append(f"{column} {op} ?")
        params.append(value)
    return (" WHERE " + " AND ".join(parts)) if parts else "", params


def _sql_list(con: Any, table: str, *, where: str, params: list[Any], sort: str, allowed: dict[str, str], default_sort: str, limit: int, offset: int, mapper: Any) -> tuple[list[dict[str, Any]], int]:
    key = sort or default_sort
    desc = key.startswith("-")
    field = key[1:] if desc else key
    if field not in allowed:
        raise ValueError(f"invalid sort field {key!r}; allowed: {sorted(allowed)}")
    order = f"{allowed[field]} {'DESC' if desc else 'ASC'}, rowid {'DESC' if desc else 'ASC'}"
    total = int(con.execute(f"SELECT COUNT(*) FROM {table}{where}", params).fetchone()[0])
    rows = [dict(r) for r in con.execute(f"SELECT * FROM {table}{where} ORDER BY {order} LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()]
    return [mapper(r) for r in rows], total


def _map_order(r: dict[str, Any], layer: str) -> dict[str, Any]:
    req = int(r.get("requested_quantity") or 0)
    filled = int(r.get("filled_quantity") or 0)
    remaining = int(r.get("remaining_quantity") if r.get("remaining_quantity") is not None else max(req - filled, 0))
    return {
        "order_id": r.get("order_id"),
        "account_id": r.get("account_id"),
        "prediction_id": r.get("prediction_id"),
        "symbol": r.get("symbol"),
        "side": r.get("side"),
        "requested_quantity": req,
        "filled_quantity": filled,
        "remaining_quantity": remaining,
        "fill_ratio": (filled / req) if req else None,
        "reference_price_cny": clean_number(r.get("reference_price")),
        "average_fill_price_cny": clean_number(r.get("average_fill_price")),
        "fill_price_cny": clean_number(r.get("average_fill_price")),
        "order_type": r.get("order_type"),
        "submitted_at": r.get("submitted_at"),
        "target_execution_time": r.get("target_execution_time"),
        "status": r.get("status"),
        "reject_reason": sanitize_text(r.get("reject_reason"), max_len=500),
        "cost_cny": clean_number(r.get("cost")),
        "source_signal": sanitize_text(r.get("source_signal"), max_len=300),
        "trading_date": str(r.get("trading_date"))[:10] if r.get("trading_date") else None,
        "broker_model": r.get("broker_model"),
        "target_weight": clean_number(r.get("target_weight")),
        "meta": sanitize_deep(parse_json_obj(r.get("meta_json"))),
        "created_at": r.get("created_at"),
        "updated_at": r.get("updated_at"),
        "layer": layer,
    }


def _map_trade(r: dict[str, Any], layer: str) -> dict[str, Any]:
    from quantlab.paper.execution_model import derive_trade_fields

    ef = derive_trade_fields(r)
    is_v1 = str(ef.get("execution_model_version") or "").endswith("_V1")
    return {
        "trade_id": r.get("trade_id"),
        "order_id": r.get("order_id"),
        "account_id": r.get("account_id"),
        "symbol": r.get("symbol"),
        "side": r.get("side"),
        "quantity": int(r.get("quantity") or 0),
        "price_cny": clean_number(r.get("price")),
        "notional_cny": clean_number(r.get("notional")),
        "commission_cny": clean_number(r.get("commission")),
        "stamp_duty_cny": clean_number(r.get("stamp_duty")),
        "transfer_fee_cny": clean_number(r.get("transfer_fee")),
        "slippage_cost_cny": clean_number(r.get("slippage_cost")),
        "impact_cost_cny": clean_number(r.get("impact_cost")),
        "total_cost_cny": clean_number(r.get("total_cost")),
        "reference_price_cny": clean_number(ef.get("reference_price")),
        "execution_price_cny": None if is_v1 else clean_number(ef.get("execution_price")),
        "execution_notional_cny": None if is_v1 else clean_number(ef.get("execution_notional")),
        "effective_price_cny": clean_number(ef.get("effective_price")),
        "effective_notional_cny": clean_number(ef.get("effective_notional")),
        "total_execution_cost_cny": clean_number(ef.get("total_execution_cost")),
        "execution_model_version": ef.get("execution_model_version"),
        "fee_basis": ef.get("fee_basis"),
        "trading_date": str(r.get("trading_date"))[:10] if r.get("trading_date") else None,
        "executed_at": r.get("executed_at"),
        "broker_model": r.get("broker_model"),
        "layer": layer,
        "note": "local simulation fill; no broker/live orders; V1 legacy rows derive v2 fields from stored price/cost (original row preserved)",
    }


def _map_ledger(r: dict[str, Any], layer: str) -> dict[str, Any]:
    return {
        "event_id": r.get("event_id"),
        "account_id": r.get("account_id"),
        "trading_date": str(r.get("trading_date"))[:10] if r.get("trading_date") else None,
        "effective_timestamp": r.get("effective_timestamp"),
        "recorded_at": r.get("recorded_at"),
        "event_type": r.get("event_type"),
        "symbol": r.get("symbol"),
        "quantity": int(r.get("quantity") or 0),
        "price_cny": clean_number(r.get("price")),
        "amount_cny": clean_number(r.get("amount")),
        "fee_cny": clean_number(r.get("fee")),
        "cash_before_cny": clean_number(r.get("cash_before")),
        "cash_after_cny": clean_number(r.get("cash_after")),
        "position_before": int(r.get("position_before") or 0),
        "position_after": int(r.get("position_after") or 0),
        "order_id": r.get("order_id"),
        "trade_id": r.get("trade_id"),
        "source_event": r.get("source_event"),
        "data_version": r.get("data_version"),
        "detail": sanitize_deep(parse_json_obj(r.get("detail_json"))),
        "layer": layer,
    }


def list_orders(
    ctx: Any,
    *,
    account_id: str | None = None,
    status: str | None = None,
    side: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
    sort: str = "-trading_date",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.list_orders(ctx, account_id=account_id, status=status, side=side, symbol=symbol, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=SOURCE)
    try:
        with con:
            clauses: list[tuple[str, str, Any]] = [("account_id", "=", account_id), ("status", "=", status), ("side", "=", side), ("symbol", "=", symbol), ("trading_date", ">=", start), ("trading_date", "<=", end)]
            if q:
                # search across order_id / symbol / account_id
                where_s, params = _where_clauses(clauses)
                like = f"%{q}%"
                qsql = " AND (order_id LIKE ? OR symbol LIKE ? OR account_id LIKE ? OR prediction_id LIKE ?)" if where_s else " WHERE (order_id LIKE ? OR symbol LIKE ? OR account_id LIKE ? OR prediction_id LIKE ?)"
                where_s += qsql
                params = [*params, like, like, like, like]
                items, total = _sql_list(con, "orders", where=where_s, params=params, sort=sort, allowed=_ORDER_SORTS, default_sort="-trading_date", limit=limit, offset=offset, mapper=lambda r: _map_order(r, _layer(ctx)))
            else:
                where_s, params = _where_clauses(clauses)
                items, total = _sql_list(con, "orders", where=where_s, params=params, sort=sort, allowed=_ORDER_SORTS, default_sort="-trading_date", limit=limit, offset=offset, mapper=lambda r: _map_order(r, _layer(ctx)))
            status_counts = {str(r[0]): int(r[1]) for r in con.execute("SELECT status, COUNT(*) FROM orders GROUP BY status").fetchall()}
    finally:
        con.close()
    return envelope(ctx, {
        "available": True,
        "items": items,
        "n_items": len(items),
        "total": total,
        "page": page_meta(total, limit, offset),
        "filters": {"account_id": account_id, "status": status, "side": side, "symbol": symbol, "start": start, "end": end, "q": q},
        "sort": sort,
        "status_counts": status_counts,
        "note": "local simulation orders only; no broker/live orders",
    }, source=SOURCE)


def get_order(ctx: Any, order_id: str) -> dict[str, Any] | None:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.get_order(ctx, order_id)
    con = _conn(ctx)
    if con is None:
        return None
    try:
        with con:
            r = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if r is None:
                return None
            order = _map_order(dict(r), _layer(ctx))
            events = []
            if table_exists(con, "order_events"):
                for ev in con.execute("SELECT * FROM order_events WHERE order_id=? ORDER BY ts, event_id", (order_id,)).fetchall():
                    events.append({"event_id": ev["event_id"], "ts": ev["ts"], "event_type": ev["event_type"], "detail": sanitize_deep(parse_json_obj(ev["detail_json"]))})
            trades = [_map_trade(dict(t), _layer(ctx)) for t in con.execute("SELECT * FROM trades WHERE order_id=? ORDER BY rowid", (order_id,)).fetchall()]
            signal = None
            if order.get("prediction_id"):
                p = con.execute("SELECT * FROM paper_predictions WHERE prediction_id=?", (order["prediction_id"],)).fetchone()
                if p is not None:
                    payload = parse_json_obj(p["payload_json"])
                    tw = payload.get("target_weights") or {}
                    signal = {
                        "prediction_id": p["prediction_id"],
                        "strategy_id": p["strategy_id"],
                        "strategy_version": p["strategy_version"],
                        "signal_date": str(p["signal_date"])[:10],
                        "target_execution_date": str(p["target_execution_date"])[:10],
                        "target_execution_time": p["target_execution_time"],
                        "data_version": p["data_version"],
                        "mode": p["mode"],
                        "source": p["source"],
                        "content_hash": p["content_hash"],
                        "frozen_at": p["frozen_at"],
                        "target_weight_for_symbol": clean_number(tw.get(order["symbol"])) if isinstance(tw, dict) else None,
                        "provenance": payload.get("provenance"),
                        "lifecycle_status": payload.get("lifecycle_status"),
                    }
        meta = ctx.enrich_symbol(str(order["symbol"]))
        order.update({"symbol_name": meta.get("name"), "industry": meta.get("industry")})
        timeline = _order_timeline(order, events)
        return envelope(ctx, {"available": True, "order": order, "events": events, "trades": trades, "signal": signal, "timeline": timeline}, source=SOURCE, as_of=order.get("trading_date"))
    finally:
        con.close()


def _order_timeline(order: dict[str, Any], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tl = []
    for ev in events:
        tl.append({"ts": ev.get("ts"), "event": ev.get("event_type"), "detail": ev.get("detail"), "source": "order_events"})
    if not tl:
        if order.get("submitted_at"):
            tl.append({"ts": order["submitted_at"], "event": "SUBMITTED", "detail": {"status": "submitted"}, "source": "order"})
        if order.get("updated_at") and order.get("updated_at") != order.get("submitted_at"):
            tl.append({"ts": order.get("updated_at"), "event": order.get("status"), "detail": {"filled_quantity": order.get("filled_quantity"), "reject_reason": order.get("reject_reason")}, "source": "order"})
    return tl


def list_trades(
    ctx: Any,
    *,
    account_id: str | None = None,
    side: str | None = None,
    symbol: str | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
    sort: str = "-trading_date",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.list_trades(ctx, account_id=account_id, side=side, symbol=symbol, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=SOURCE)
    try:
        with con:
            clauses: list[tuple[str, str, Any]] = [("account_id", "=", account_id), ("side", "=", side), ("symbol", "=", symbol), ("trading_date", ">=", start), ("trading_date", "<=", end)]
            where_s, params = _where_clauses(clauses)
            if q:
                like = f"%{q}%"
                where_s += (" AND" if where_s else " WHERE") + " (trade_id LIKE ? OR order_id LIKE ? OR symbol LIKE ? OR account_id LIKE ?)"
                params = [*params, like, like, like, like]
            items, total = _sql_list(con, "trades", where=where_s, params=params, sort=sort, allowed=_TRADE_SORTS, default_sort="-trading_date", limit=limit, offset=offset, mapper=lambda r: _map_trade(r, _layer(ctx)))
            totals = con.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(CAST(quantity AS REAL)),0) qty, COALESCE(SUM(CAST(notional AS REAL)),0) notional, "
                "COALESCE(SUM(CAST(commission AS REAL)),0) comm, COALESCE(SUM(CAST(stamp_duty AS REAL)),0) stamp, "
                "COALESCE(SUM(CAST(transfer_fee AS REAL)),0) transfer, COALESCE(SUM(CAST(total_cost AS REAL)),0) cost, "
                "COALESCE(SUM(CAST(slippage_cost AS REAL)),0) slippage FROM trades"
                + where_s,
                params,
            ).fetchone()
    finally:
        con.close()
    return envelope(ctx, {
        "available": True,
        "items": items,
        "n_items": len(items),
        "total": total,
        "page": page_meta(total, limit, offset),
        "filters": {"account_id": account_id, "side": side, "symbol": symbol, "start": start, "end": end, "q": q},
        "sort": sort,
        "summary": {
            "n_trades": int(totals["n"] or 0),
            "total_quantity": clean_number(totals["qty"]),
            "total_notional_cny": clean_number(totals["notional"]),
            "total_commission_cny": clean_number(totals["comm"]),
            "total_stamp_duty_cny": clean_number(totals["stamp"]),
            "total_transfer_fee_cny": clean_number(totals["transfer"]),
            "total_cost_cny": clean_number(totals["cost"]),
            "total_slippage_cost_cny": clean_number(totals["slippage"]),
        },
        "note": "actual simulated fills in the local paper broker model; never real broker fills",
    }, source=SOURCE)


def list_ledger(
    ctx: Any,
    *,
    account_id: str | None = None,
    event_type: str | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
    sort: str = "-trading_date",
    limit: int = 50,
    offset: int = 0,
    include_reconciliation: bool = True,
) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.list_ledger(ctx, account_id=account_id, event_type=event_type, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=SOURCE)
    try:
        with con:
            clauses: list[tuple[str, str, Any]] = [("account_id", "=", account_id), ("event_type", "=", event_type), ("trading_date", ">=", start), ("trading_date", "<=", end)]
            where_s, params = _where_clauses(clauses)
            if q:
                like = f"%{q}%"
                where_s += (" AND" if where_s else " WHERE") + " (event_id LIKE ? OR symbol LIKE ? OR order_id LIKE ? OR source_event LIKE ?)"
                params = [*params, like, like, like, like]
            items, total = _sql_list(con, "ledger", where=where_s, params=params, sort=sort, allowed=_LEDGER_SORTS, default_sort="-trading_date", limit=limit, offset=offset, mapper=lambda r: _map_ledger(r, _layer(ctx)))
            event_types = {str(r[0]): int(r[1]) for r in con.execute("SELECT event_type, COUNT(*) FROM ledger GROUP BY event_type ORDER BY event_type").fetchall()}
            recon = []
            if include_reconciliation:
                for a in con.execute("SELECT * FROM accounts ORDER BY account_id").fetchall():
                    ad = dict(a)
                    if account_id and ad["account_id"] != account_id:
                        continue
                    recon.append(_reconcile_account(con, ad))
    finally:
        con.close()
    return envelope(ctx, {
        "available": True,
        "items": items,
        "n_items": len(items),
        "total": total,
        "page": page_meta(total, limit, offset),
        "filters": {"account_id": account_id, "event_type": event_type, "start": start, "end": end, "q": q},
        "sort": sort,
        "event_types": event_types,
        "reconciliation": recon,
    }, source=SOURCE)


def risk(ctx: Any, *, account_id: str | None = None, start: str | None = None, end: str | None = None, limit: int = 100, offset: int = 0, latest_only: bool = False) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.risk(ctx, account_id=account_id, start=start, end=end, limit=limit, offset=offset, latest_only=latest_only)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "alerts": []}, source=SOURCE)
    try:
        with con:
            alerts_by: dict[str, list[dict[str, Any]]] = {}
            all_alerts: list[dict[str, Any]] = []
            for r in con.execute("SELECT * FROM risk_alerts ORDER BY trading_date DESC, created_at DESC").fetchall():
                al = _map_alert(dict(r))
                if account_id and al["account_id"] != account_id:
                    continue
                if start and (al["trading_date"] or "") < start:
                    continue
                if end and (al["trading_date"] or "") > end:
                    continue
                alerts_by.setdefault(str(al["account_id"]), []).append(al)
                all_alerts.append(al)
            rows = []
            for r in con.execute("SELECT * FROM risk_snapshots ORDER BY trading_date DESC, account_id").fetchall():
                d = str(r["trading_date"])[:10]
                if account_id and r["account_id"] != account_id:
                    continue
                if start and d < start:
                    continue
                if end and d > end:
                    continue
                rows.append(dict(r))
            if latest_only:
                seen: set[str] = set()
                rows = [r for r in rows if not (str(r["account_id"]) in seen or seen.add(str(r["account_id"])))]
        items = []
        # determine not-started accounts once (consistent read snapshot)
        not_started: dict[str, bool] = {}
        for r in rows:
            aid = str(r["account_id"])
            if aid not in not_started:
                not_started[aid] = _account_not_started(con, aid)
            payload = parse_json_obj(r.get("payload_json"))
            metrics = payload.get("metrics") or {}
            pending_flag = not_started[aid]
            if pending_flag:
                metrics = _pending_risk_payload(metrics, aid)
            al = [] if pending_flag else [a for a in alerts_by.get(aid, []) if a["trading_date"] == str(r["trading_date"])[:10]]
            items.append({
                "account_id": r["account_id"],
                "trading_date": str(r["trading_date"])[:10],
                "metrics": sanitize_deep(metrics),
                "alerts": al,
                "n_alerts": len(al),
                "rules_version": payload.get("rules_version"),
                "layer": _layer(ctx),
                "pending_start": pending_flag,
                "metrics_status": "PENDING_START_NOT_GENERATED" if pending_flag else "GENERATED",
                "unavailable_fields": [k for k, v in metrics.items() if v is None and k not in _RISK_IDENTITY_KEYS],
            })
        total = len(items)
        page_items, page = paginate(items, limit, offset)
        accs = [dict(a) for a in con.execute("SELECT account_id, strategy_id, account_type, status FROM accounts ORDER BY account_id").fetchall()]
        # alerts filtered to started accounts only
        started_ids = {a["account_id"] for a in accs if not _account_not_started(con, str(a["account_id"]))}
        all_alerts = [a for a in all_alerts if a.get("account_id") in started_ids]
    finally:
        con.close()
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": total,
        "page": page,
        "alerts": all_alerts[:500],
        "n_alerts": len(all_alerts),
        "accounts": accs,
        "filters": {"account_id": account_id, "start": start, "end": end, "latest_only": latest_only},
        "methodology": {
            "annualization": "annualized volatility/Sharpe reported N/A when <20 daily observations; never annualized from short samples",
            "industry_exposure": "industry exposure from latest risk snapshot; may be unavailable (N/A)",
            "limit": "max single-name weight, concentration, liquidity, frozen cash, suspension, stale valuation",
        },
    }, source=SOURCE)


def _attr_component_map(p: dict[str, Any], pnl_known: bool) -> dict[str, Any]:
    """Map attribution v1/v2 payloads to the web component fields (all null when unknown)."""
    comps = p.get("components") or {}
    v2 = p.get("schema") == "quantlab.paper_attribution.v2" or "intraday_market_pnl" in comps or "commission" in comps
    brv = p.get("benchmark_relative_view") or {}
    if not pnl_known:
        return {
            "stock_selection_cny": None, "market_return_cny": None, "fees_cny": None,
            "slippage_cny": None, "market_impact_cny": None, "commission_cny": None,
            "stamp_duty_cny": None, "transfer_fee_cny": None, "overnight_pnl_cny": None,
            "intraday_market_pnl_cny": None, "corporate_action_cny": None,
            "delisting_cny": None, "residual_cny": None,
        }
    if v2:
        explicit = sum(float(comps.get(k) or 0.0) for k in ("commission", "stamp_duty", "transfer_fee"))
        return {
            "stock_selection_cny": clean_number(brv.get("security_selection")),
            "market_return_cny": clean_number(brv.get("market_return_contribution")),
            "fees_cny": clean_number(explicit),
            "slippage_cny": clean_number(comps.get("slippage")),
            "market_impact_cny": clean_number(comps.get("market_impact")),
            "commission_cny": clean_number(comps.get("commission")),
            "stamp_duty_cny": clean_number(comps.get("stamp_duty")),
            "transfer_fee_cny": clean_number(comps.get("transfer_fee")),
            "overnight_pnl_cny": clean_number(comps.get("overnight_pnl")),
            "intraday_market_pnl_cny": clean_number(comps.get("intraday_market_pnl")),
            "corporate_action_cny": clean_number(comps.get("corporate_action")),
            "delisting_cny": clean_number(comps.get("delisting_loss")),
            "residual_cny": clean_number(comps.get("residual")),
        }
    return {
        "stock_selection_cny": clean_number(comps.get("security_selection")),
        "market_return_cny": clean_number(comps.get("market_return_contribution")),
        "fees_cny": clean_number(comps.get("transaction_cost")),
        "slippage_cny": clean_number(comps.get("slippage")),
        "market_impact_cny": None,
        "commission_cny": None, "stamp_duty_cny": None, "transfer_fee_cny": None,
        "overnight_pnl_cny": clean_number((p.get("informational_non_additive") or {}).get("overnight_pnl")),
        "intraday_market_pnl_cny": clean_number((p.get("informational_non_additive") or {}).get("intraday_pnl")),
        "corporate_action_cny": clean_number(comps.get("corporate_action")),
        "delisting_cny": clean_number(comps.get("delisting_loss")),
        "residual_cny": clean_number(comps.get("residual")),
    }


def attribution(ctx: Any, *, account_id: str | None = None, date: str | None = None, limit: int = 30, offset: int = 0) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.attribution(ctx, account_id=account_id, date=date, limit=limit, offset=offset)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "accounts": [], "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset)}, source=SOURCE)
    try:
        with con:
            accs = [dict(a) for a in con.execute("SELECT account_id, strategy_id, account_type, status FROM accounts ORDER BY account_id").fetchall()]
            tradable_first = next((a["account_id"] for a in accs if a.get("account_type") == "PAPER"), None)
            target_account = account_id or tradable_first or (accs[0]["account_id"] if accs else None)
            if target_account is None:
                return envelope(ctx, {"available": True, "accounts": [], "latest": None, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset)}, source=SOURCE)
            rows = [dict(r) for r in con.execute(
                "SELECT * FROM attribution WHERE account_id=? ORDER BY trading_date DESC", (target_account,)
            ).fetchall()]
            available_dates = [str(r["trading_date"])[:10] for r in rows]
            chosen = None
            if date:
                chosen = next((r for r in rows if str(r["trading_date"])[:10] == date), None)
            if chosen is None and rows:
                chosen = rows[0]
            acct_not_started = _account_not_started(con, str(target_account))
            history = []
            for r in rows[:120]:
                p = parse_json_obj(r.get("payload_json"))
                info = p.get("informational_non_additive") or {}
                no_prior = str(p.get("status")) == "NO_PRIOR_DAY"
                pnl_known = not (acct_not_started or no_prior)
                cmap = _attr_component_map(p, pnl_known)
                brv_h = p.get("benchmark_relative_view") or {}
                history.append({
                    "trading_date": str(r["trading_date"])[:10],
                    "actual_daily_pnl": clean_number(p.get("actual_daily_pnl")) if pnl_known else None,
                    "market_return_contribution": cmap["market_return_cny"],
                    "security_selection": cmap["stock_selection_cny"],
                    "corporate_action": cmap["corporate_action_cny"],
                    "transaction_cost": cmap["fees_cny"],
                    "slippage": cmap["slippage_cny"],
                    "market_impact": cmap["market_impact_cny"],
                    "commission": cmap["commission_cny"],
                    "stamp_duty": cmap["stamp_duty_cny"],
                    "transfer_fee": cmap["transfer_fee_cny"],
                    "overnight_pnl": cmap["overnight_pnl_cny"],
                    "intraday_market_pnl": cmap["intraday_market_pnl_cny"],
                    "delisting_loss": cmap["delisting_cny"],
                    "residual": cmap["residual_cny"],
                    "benchmark_return": clean_number(brv_h.get("benchmark_return")),
                    "arithmetic_excess_return": clean_number(brv_h.get("arithmetic_excess_return")),
                    "geometric_relative_return": clean_number(brv_h.get("geometric_relative_return")),
                    "status": p.get("status"),
                    "cash_drag_vs_benchmark": clean_number(info.get("cash_drag_vs_benchmark")),
                })
            history.reverse()
        latest = None
        if chosen is not None:
            payload = sanitize_deep(parse_json_obj(chosen.get("payload_json")))
            payload_date = str(chosen["trading_date"])[:10]
            derived_v2 = None
            if str(payload.get("status")) == "NO_PRIOR_DAY" and not acct_not_started:
                try:
                    from quantlab.web.services.attribution import compute_derived_attribution

                    derived_v2 = compute_derived_attribution(ctx, str(target_account), payload_date)
                except Exception:  # noqa: BLE001
                    derived_v2 = None
            if derived_v2 is not None and str(derived_v2.get("status")) not in ("NO_PRIOR_DAY", ""):
                # use derived v2 for display; preserve the original stored payload for audit
                original_status = payload.get("status")
                payload = sanitize_deep(derived_v2)
                payload["stored_original_status"] = original_status
                payload["derived_read_only"] = True
            info = payload.get("informational_non_additive") or {}
            no_prior = str(payload.get("status")) == "NO_PRIOR_DAY"
            pnl_known = not (acct_not_started or no_prior)
            per_symbol = []
            industry_totals: dict[str, float] = {}
            for s in payload.get("per_symbol") or []:
                sym = str(s.get("symbol") or "")
                meta = ctx.enrich_symbol(sym)
                contrib = clean_number(s.get("total_contribution"))
                row = {
                    "symbol": sym,
                    "name": meta.get("name"),
                    "industry": meta.get("industry"),
                    "prev_quantity": s.get("prev_quantity"),
                    "end_quantity": s.get("end_quantity"),
                    "price_pnl": clean_number(s.get("price_pnl")),
                    "overnight_pnl": clean_number(s.get("overnight_pnl")),
                    "intraday_pnl": clean_number(s.get("intraday_pnl")),
                    "fees": clean_number(s.get("fees")),
                    "slippage": clean_number(s.get("slippage")),
                    "market_impact": clean_number(s.get("market_impact")),
                    "commission": clean_number(s.get("commission")),
                    "stamp_duty": clean_number(s.get("stamp_duty")),
                    "transfer_fee": clean_number(s.get("transfer_fee")),
                    "corporate_action": clean_number(s.get("corporate_action")),
                    "delisting": clean_number(s.get("delisting")),
                    "total_contribution": contrib,
                }
                per_symbol.append(row)
                if contrib is not None:
                    key = str(meta.get("industry") or "UNKNOWN")
                    industry_totals[key] = industry_totals.get(key, 0.0) + contrib
            top_contributors = []
            for c in payload.get("top_contributors") or []:
                sym = str(c.get("symbol") or "")
                meta = ctx.enrich_symbol(sym)
                top_contributors.append({"symbol": sym, "name": meta.get("name"), "industry": meta.get("industry"), "contribution_cny": clean_number(c.get("contribution"))})
            top_detractors = []
            for c in payload.get("top_detractors") or []:
                sym = str(c.get("symbol") or "")
                meta = ctx.enrich_symbol(sym)
                top_detractors.append({"symbol": sym, "name": meta.get("name"), "industry": meta.get("industry"), "contribution_cny": clean_number(c.get("contribution"))})
            cmap = _attr_component_map(payload, pnl_known)
            brv = payload.get("benchmark_relative_view") or {}
            cost_bd = payload.get("cost_breakdown") or {}
            latest = {
                "account_id": target_account,
                "trading_date": str(chosen["trading_date"])[:10],
                "status": payload.get("status"),
                "schema": payload.get("schema"),
                "decomposition_available": pnl_known,
                "pending_start": acct_not_started,
                "actual_daily_pnl_cny": clean_number(payload.get("actual_daily_pnl")) if pnl_known else None,
                "residual_cny": clean_number(payload.get("residual")) if pnl_known else None,
                "components": cmap,
                "cost_breakdown": {
                    "commission_cny": clean_number(cost_bd.get("commission")),
                    "stamp_duty_cny": clean_number(cost_bd.get("stamp_duty")),
                    "transfer_fee_cny": clean_number(cost_bd.get("transfer_fee")),
                    "slippage_cny": clean_number(cost_bd.get("slippage")),
                    "market_impact_cny": clean_number(cost_bd.get("market_impact")),
                    "total_execution_cost_cny": clean_number(cost_bd.get("total_execution_cost")),
                    "cost_ratio_of_abs_pnl": clean_number(cost_bd.get("cost_ratio_of_abs_pnl")),
                    "cost_ratio_of_equity": clean_number(cost_bd.get("cost_ratio_of_equity")),
                    "note": sanitize_text(cost_bd.get("note"), max_len=300),
                } if cost_bd else None,
                "benchmark_relative_view": {
                    "benchmark_status": brv.get("benchmark_status"),
                    "benchmark_interval": brv.get("benchmark_interval"),
                    "benchmark_reason": brv.get("benchmark_reason"),
                    "benchmark_return": clean_number(brv.get("benchmark_return")),
                    "standard_daily_return": clean_number(brv.get("standard_daily_return")),
                    "absolute_return": clean_number(brv.get("absolute_return")),
                    "arithmetic_excess_return": clean_number(brv.get("arithmetic_excess_return")),
                    "geometric_relative_return": clean_number(brv.get("geometric_relative_return")),
                    "market_return_contribution": clean_number(brv.get("market_return_contribution")),
                    "security_selection": clean_number(brv.get("security_selection")),
                    "not_added_to_daily_pnl": True,
                    "note": sanitize_text(brv.get("note"), max_len=300),
                } if brv else None,
                "availability": payload.get("availability"),
                "missing_bars": payload.get("missing_bars") or [],
                "derived_read_only": bool(payload.get("derived_read_only")),
                "origin": "DERIVED_V2_READ_ONLY" if payload.get("derived_read_only") else "ORIGINAL_STORED",
                "stored_original_status": payload.get("stored_original_status"),
                "first_day_open_build": payload.get("first_day_open_build"),
                "non_additive": {
                    "cash_drag_cny": clean_number(info.get("cash_drag_vs_benchmark")),
                    "overnight_pnl_cny": clean_number(info.get("overnight_pnl")),
                    "intraday_pnl_cny": clean_number(info.get("intraday_pnl")),
                    "benchmark_return": clean_number(brv.get("benchmark_return")) if brv else clean_number(info.get("benchmark_return")),
                    "arithmetic_excess_return": clean_number(brv.get("arithmetic_excess_return")) if brv else None,
                    "geometric_relative_return": clean_number(brv.get("geometric_relative_return")) if brv else None,
                    "gross_exposure_prev": clean_number(info.get("gross_exposure_prev")),
                    "cash_weight_prev": clean_number(info.get("cash_weight_prev")),
                    "unfilled_order_opportunity_pnl_cny": clean_number(info.get("unfilled_order_opportunity_pnl")),
                    "stale_or_suspended_position_pnl_cny": clean_number(info.get("suspended_or_stale_position_price_pnl")),
                },
                "per_symbol": per_symbol,
                "industry_contribution": [
                    {"industry": k, "contribution_cny": v, "basis": "current industry classification aggregated from per-symbol contribution; not PIT"}
                    for k, v in sorted(industry_totals.items(), key=lambda kv: -kv[1])
                ],
                "top_contributors": top_contributors,
                "top_detractors": top_detractors,
                "reconciliation": payload.get("reconciliation") if pnl_known else None,
                "unfilled_orders": payload.get("unfilled_orders") or [],
                "anomalies": payload.get("anomalies") or [],
                "note": sanitize_text(payload.get("note"), max_len=500),
                "conceptual_separation": payload.get("conceptual_separation"),
            }
    finally:
        con.close()
    page_items, page = paginate(history, limit, offset)
    return envelope(ctx, {
        "available": True,
        "accounts": accs,
        "account_id": target_account,
        "date": date,
        "available_dates": available_dates[:120],
        "latest": latest,
        "items": page_items,
        "history": history,
        "n_items": len(page_items),
        "total": len(history),
        "page": page,
        "filters": {"account_id": target_account, "date": date},
        "caveats": [
            "industry aggregation uses current industry classification (not PIT)",
            "cash drag and overnight/intraday splits are overlapping views and are reported separately from additive components",
        ],
    }, source=SOURCE)


def performance(ctx: Any, account_id: str, *, start: str | None = None, end: str | None = None, range_: str | None = None, benchmark: bool = True) -> dict[str, Any]:
    if _demo(ctx):
        from quantlab.web.services import demo

        return demo.performance(ctx, account_id, start=start, end=end, range_=range_, benchmark=benchmark)
    con = _conn(ctx)
    if con is None:
        return envelope(ctx, {"available": False, "account_id": account_id, "points": [], "n_points": 0}, source=SOURCE)
    try:
        with con:
            a = con.execute("SELECT account_id, strategy_id, account_type, status FROM accounts WHERE account_id=?", (account_id,)).fetchone()
            if a is None:
                return None
            rows = [dict(r) for r in con.execute("SELECT * FROM nav_history WHERE account_id=? ORDER BY trading_date", (account_id,)).fetchall()]
            bench_rows = [dict(r) for r in con.execute("SELECT * FROM nav_history WHERE account_id='B002' ORDER BY trading_date").fetchall()]
            benchmark_id = con.execute("SELECT benchmark_id FROM accounts WHERE account_id=?", (account_id,)).fetchone()
    finally:
        con.close()
    if range_ and rows and range_.upper() != "ALL":
        days_map = {"1M": 31, "3M": 93, "6M": 186, "1Y": 366, "YTD": None}
        key = range_.upper()
        if key in days_map and days_map[key] is not None:
            last = dt.date.fromisoformat(str(rows[-1]["trading_date"])[:10])
            cutoff = (last - dt.timedelta(days=days_map[key])).isoformat()
            rows = [r for r in rows if str(r["trading_date"])[:10] >= cutoff]
        elif key == "YTD":
            last = str(rows[-1]["trading_date"])[:10]
            rows = [r for r in rows if str(r["trading_date"])[:10] >= f"{last[:4]}-01-01"]
    if start:
        rows = [r for r in rows if str(r["trading_date"])[:10] >= start]
    if end:
        rows = [r for r in rows if str(r["trading_date"])[:10] <= end]
    bench_map = {str(r["trading_date"])[:10]: clean_number(r["nav"]) for r in bench_rows}
    from quantlab.web.services.benchmark import get_benchmark_view

    bv = get_benchmark_view(ctx, date=(str(rows[-1]["trading_date"])[:10] if rows else None)) if benchmark else {}
    acct_bm = (bv.get("accounts") or {}).get(account_id) or (bv.get("benchmarks") or {}).get(account_id) or {}
    bm_date = bv.get("trading_date")
    is_benchmark_acct = a["account_type"] != "PAPER"
    bm_series_src = acct_bm if is_benchmark_acct else ((bv.get("benchmarks") or {}).get("B002") or {})
    auth_map: dict[str, float] = {}
    for x in bm_series_src.get("authoritative_series") or []:
        if x.get("status") == "READY" and x.get("nav") is not None:
            auth_map[str(x.get("trading_date"))[:10]] = float(x["nav"])
    points = []
    for _idx_r, r in enumerate(rows):
        d = str(r["trading_date"])[:10]
        stored_bm = clean_number(r.get("benchmark_nav"))
        if is_benchmark_acct and stored_bm is None:
            stored_bm = clean_number(acct_bm.get("stored_nav"))
        # a.get from sqlite Row only includes selected columns; detect first row by position
        first_point = (d == str(rows[0]["trading_date"])[:10]) if rows else False
        derived = acct_bm if d == bm_date else {}
        derived_nav = None
        if derived.get("benchmark_status") == "READY" and derived.get("benchmark_return") is not None:
            prev_nav = clean_number(rows[_idx_r - 1]["nav"]) if _idx_r > 0 else 1.0
            derived_nav = round((prev_nav or 1.0) * (1.0 + float(derived["benchmark_return"])), 6)
        auth_nav = auth_map.get(d)
        stored_is_placeholder = bool(first_point and stored_bm is not None and abs(stored_bm - 1.0) < 1e-9)
        use_derived = bool(derived) and (stored_bm is None or stored_is_placeholder)
        if auth_nav is not None:
            shown_bm_nav = auth_nav
            bm_nav_source = "authoritative_recomputed"
        elif use_derived and derived_nav is not None and not stored_is_placeholder:
            shown_bm_nav = derived_nav
            bm_nav_source = "derived_matched_interval"
        elif use_derived and derived_nav is not None and auth_map:
            shown_bm_nav = None
            bm_nav_source = "unavailable"
        elif stored_is_placeholder:
            shown_bm_nav = None
            bm_nav_source = "unavailable_placeholder_not_used"
        else:
            shown_bm_nav = stored_bm if stored_bm is not None else bench_map.get(d)
            bm_nav_source = "stored" if shown_bm_nav is not None else "unavailable"
        pts = {
            "trading_date": d,
            "nav": clean_number(r.get("nav")),
            "total_equity_cny": clean_number(r.get("total_equity")),
            "available_cash_cny": clean_number(r.get("available_cash")),
            "market_value_cny": clean_number(r.get("market_value")),
            "daily_return": clean_number(r.get("daily_return")),
            "daily_pnl_cny": clean_number(r.get("daily_pnl")),
            "cumulative_return": clean_number(r.get("cumulative_return")),
            "drawdown": clean_number(r.get("drawdown")),
            "benchmark_nav": shown_bm_nav,
            "benchmark_nav_source": bm_nav_source,
        }
        if derived:
            pts.update({
                "benchmark_status": derived.get("benchmark_status"),
                "benchmark_interval": derived.get("benchmark_interval") or derived.get("interval"),
                "benchmark_reason": derived.get("benchmark_reason") or derived.get("reason"),
                "benchmark_return": derived.get("benchmark_return") if "benchmark_return" in derived else derived.get("matched_interval_return"),
                "standard_csi500_daily_return": derived.get("standard_daily_return"),
                "arithmetic_excess_return": derived.get("arithmetic_excess_return"),
                "geometric_relative_return": derived.get("geometric_relative_return"),
                "stored_benchmark_nav": stored_bm,
                "stored_benchmark_nav_is_placeholder": bool(derived.get("stored_benchmark_nav_is_placeholder") or stored_is_placeholder),
                "authoritative_status": derived.get("authoritative_status") or derived.get("benchmark_status"),
            })
        points.append(pts)
    return envelope(ctx, {
        "available": True,
        "account_id": account_id,
        "strategy_id": a["strategy_id"],
        "account_type": a["account_type"],
        "status": a["status"],
        "benchmark_id": benchmark_id["benchmark_id"] if benchmark_id else None,
        "points": points,
        "n_points": len(points),
        "start_date": points[0]["trading_date"] if points else None,
        "end_date": points[-1]["trading_date"] if points else None,
        "filters": {"start": start, "end": end, "range": range_},
        "layer": _layer(ctx),
        "benchmark_view": {k: bv.get(k) for k in ("schema", "view_label", "status", "reason", "trading_date", "previous_trading_day", "aggregate", "restatement")} if bv else None,
        "benchmark_account_summary": acct_bm if bv else None,
        "note": "benchmark_nav: v2 matched interval (first day open-to-close, later close-to-close) derived from local standardized data when stored row is placeholder; ORIGINAL stored placeholder preserved and flagged" if benchmark else None,
    }, source=SOURCE, as_of=points[-1]["trading_date"] if points else None)


__all__ = [
    "SOURCE", "list_accounts", "get_account", "list_positions", "list_orders", "get_order",
    "list_trades", "list_ledger", "risk", "attribution", "performance",
]
