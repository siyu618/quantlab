"""Overview dashboard service: KPIs, multi-strategy NAV series, ranking, tasks, alerts.

Aggregation rules (never merged silently):
* simulated total assets = sum of the listed tradable PAPER accounts ONLY
  (7 accounts × ¥1,000,000 initial capital = ¥7,000,000 in FORWARD_PAPER);
* theoretical benchmark accounts (B001 equal-weight market, B002 CSI 500) are
  excluded from total assets and reported separately as benchmarks;
* "today PnL", "cumulative return" etc. are null when no NAV history exists yet
  (PENDING_START) — zero return is only shown when a real return was recorded.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import envelope, sanitize_text
from quantlab.web.services import paper as paper_svc

SOURCE = "paper.sqlite + forward.sqlite + warehouse meta + research artifacts (read-only)"

RANGE_DAYS = {"1M": 31, "3M": 93, "6M": 186, "1Y": 366, "YTD": None, "ALL": None}


def _filter_dates(dates: list[str], range_: str) -> list[str]:
    if not dates:
        return []
    key = (range_ or "3M").upper()
    if key not in RANGE_DAYS:
        key = "3M"
    if key == "ALL":
        return dates
    last = dt.date.fromisoformat(dates[-1])
    if key == "YTD":
        cutoff = f"{dates[-1][:4]}-01-01"
        return [d for d in dates if d >= cutoff]
    cutoff = (last - dt.timedelta(days=int(RANGE_DAYS[key]))).isoformat()
    return [d for d in dates if d >= cutoff]


def _build(ctx: Any, range_: str = "3M", account_ids: list[str] | None = None) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.overview(ctx, range_=range_)
    accounts_res = paper_svc.list_accounts(ctx, limit=200, sort="account_id")
    if not accounts_res.get("available"):
        return envelope(ctx, {
            "available": False, "reason": "paper database not found",
            "kpis": None, "series": {"dates": [], "available": False}, "ranking": [], "comparison": [],
            "recent_tasks": [], "research_findings": [], "data_issues": [], "risk_alerts": [],
        }, source=SOURCE)
    accounts = accounts_res["items"]
    tradable = [a for a in accounts if a["account_type"] == "PAPER"]
    benchmarks = [a for a in accounts if a["account_type"] != "PAPER"]
    if account_ids:
        sel = set(account_ids)
        tradable = [a for a in tradable if a["account_id"] in sel]
    tradable_ids = [a["account_id"] for a in tradable]
    initial_total = sum((a["initial_capital_cny"] or 0.0) for a in tradable)

    # --- NAV history from one consistent read
    from quantlab.web.sqlite_ro import ro_connection

    nav_by_acc: dict[str, list[dict[str, Any]]] = {}
    all_dates: set[str] = set()
    try:
        with ro_connection(ctx.mode_ctx.paper_db, snapshot=True) as con:
            rows = [dict(r) for r in con.execute(
                "SELECT account_id, trading_date, nav, total_equity, available_cash, market_value, daily_return, daily_pnl, drawdown FROM nav_history ORDER BY trading_date, account_id"
            ).fetchall()]
    except Exception:  # noqa: BLE001
        rows = []
    for r in rows:
        d = str(r["trading_date"])[:10]
        nav_by_acc.setdefault(str(r["account_id"]), []).append({
            "date": d,
            "nav": clean_number(r.get("nav")),
            "total_equity": clean_number(r.get("total_equity")),
            "available_cash": clean_number(r.get("available_cash")),
            "market_value": clean_number(r.get("market_value")),
            "daily_return": clean_number(r.get("daily_return")),
            "daily_pnl": clean_number(r.get("daily_pnl")),
            "drawdown": clean_number(r.get("drawdown")),
        })
        all_dates.add(d)
    dates_all = sorted(all_dates)
    dates = _filter_dates(dates_all, range_)
    has_history = bool(dates)
    # keep full date index for date lookup
    acc_map: dict[str, dict[str, dict[str, Any]]] = {}
    for aid, pts in nav_by_acc.items():
        acc_map[aid] = {p["date"]: p for p in pts}

    strategies = []
    for a in tradable:
        aid = a["account_id"]
        m = acc_map.get(aid, {})
        navs = [m[d]["nav"] if d in m else None for d in dates]
        strategies.append({
            "account_id": aid,
            "strategy_id": a["strategy_id"],
            "name": a.get("name"),
            "status": a["status"],
            "nav": navs,
            "daily_return": [m[d]["daily_return"] if d in m else None for d in dates],
            "cumulative_return": [round(m[d]["nav"] - 1.0, 8) if (d in m and m[d]["nav"] is not None) else None for d in dates],
            "total_equity_cny": [m[d]["total_equity"] if d in m else None for d in dates],
        })
    benchmark_series = []
    for b in benchmarks:
        bid = b["account_id"]
        m = acc_map.get(bid, {})
        benchmark_series.append({
            "key": "csi500" if b["strategy_id"] == "csi500_index" else "ew_market",
            "account_id": bid,
            "strategy_id": b["strategy_id"],
            "name": b.get("name"),
            "nav": [m[d]["nav"] if d in m else None for d in dates],
        })
    # aggregate series (tradable accounts only)
    aggregate = {"nav": [], "total_equity_cny": [], "daily_pnl_cny": [], "daily_return": [], "drawdown": [], "cash_ratio": [], "capital_utilization": []}
    peak = None
    prev_total = None
    for d in dates:
        eq = [acc_map[aid][d]["total_equity"] for aid in tradable_ids if d in acc_map.get(aid, {}) and acc_map[aid][d]["total_equity"] is not None]
        total_eq = sum(eq) if eq else None
        nav_agg = (total_eq / initial_total) if (total_eq is not None and initial_total) else None
        pnl = [acc_map[aid][d]["daily_pnl"] for aid in tradable_ids if d in acc_map.get(aid, {}) and acc_map[aid][d]["daily_pnl"] is not None]
        daily_pnl = sum(pnl) if pnl else None
        if nav_agg is not None:
            peak = nav_agg if peak is None else max(peak, nav_agg)
            dd = (nav_agg / peak - 1.0) if peak else None
        else:
            dd = None
        cash = [acc_map[aid][d]["available_cash"] for aid in tradable_ids if d in acc_map.get(aid, {}) and acc_map[aid][d]["available_cash"] is not None]
        cash_ratio = (sum(cash) / total_eq) if (cash and total_eq) else None
        util = (1.0 - cash_ratio) if cash_ratio is not None else None
        aggregate["nav"].append(round(nav_agg, 8) if nav_agg is not None else None)
        aggregate["total_equity_cny"].append(total_eq)
        aggregate["daily_pnl_cny"].append(daily_pnl)
        aggregate["daily_return"].append(round(total_eq / prev_total - 1.0, 8) if (prev_total and total_eq is not None) else (clean_number(acc_map[tradable_ids[0]][d]["daily_return"]) if len(tradable_ids) == 1 and d in acc_map.get(tradable_ids[0], {}) else None))
        aggregate["drawdown"].append(round(dd, 8) if dd is not None else None)
        aggregate["cash_ratio"].append(round(cash_ratio, 6) if cash_ratio is not None else None)
        aggregate["capital_utilization"].append(round(util, 6) if util is not None else None)
        if total_eq is not None:
            prev_total = total_eq
    # latest values
    latest_dates = [d for d in dates if any(d in acc_map.get(aid, {}) for aid in tradable_ids)]
    latest_date = latest_dates[-1] if latest_dates else None
    acct_by_id = {a["account_id"]: a for a in tradable}
    total_assets = 0.0
    for aid in tradable_ids:
        if latest_date and latest_date in acc_map.get(aid, {}) and acc_map[aid][latest_date]["total_equity"] is not None:
            total_assets += acc_map[aid][latest_date]["total_equity"] or 0.0
        else:
            # accounts with no NAV history yet contribute their current recorded equity (initial capital)
            total_assets += acct_by_id[aid]["total_equity_cny"] or 0.0
    today_pnl_vals = [acc_map[aid][latest_date]["daily_pnl"] for aid in tradable_ids if latest_date and latest_date in acc_map.get(aid, {}) and acc_map[aid][latest_date]["daily_pnl"] is not None]
    today_pnl = sum(today_pnl_vals) if today_pnl_vals else None
    cum_returns = [a["cumulative_return"] for a in tradable if a.get("cumulative_return") is not None]
    cum_ret_agg = round(total_assets / initial_total - 1.0, 8) if (has_history and initial_total) else None
    strategy_mean = (sum(cum_returns) / len(cum_returns)) if cum_returns else None
    daily_ret = aggregate["daily_return"][-1] if has_history else None
    # benchmarks cumulative return over same range
    csi_ret = None
    ew_ret = None
    for b in benchmark_series:
        m = acc_map.get(b["account_id"], {})
        first = next((m[d]["nav"] for d in dates if d in m and m[d]["nav"] is not None), None)
        last = next((m[d]["nav"] for d in reversed(dates) if d in m and m[d]["nav"] is not None), None)
        val = (last / first - 1.0) if (first and last is not None) else None
        if b["key"] == "csi500":
            csi_ret = val
        elif b["key"] == "ew_market":
            ew_ret = val
    relative_csi = (cum_ret_agg - csi_ret) if (cum_ret_agg is not None and csi_ret is not None) else None
    relative_ew = (cum_ret_agg - ew_ret) if (cum_ret_agg is not None and ew_ret is not None) else None
    dds = [x for x in aggregate["drawdown"] if x is not None]
    max_dd = min(dds) if dds else None
    worst_account_dd = None
    acc_dds = [a.get("max_drawdown") for a in tradable if a.get("max_drawdown") is not None]
    if acc_dds:
        worst_account_dd = min(acc_dds)
    active_count = sum(1 for a in tradable if a["status"] == "ACTIVE")
    status_counts: dict[str, int] = {}
    for a in tradable:
        status_counts[a["status"]] = status_counts.get(a["status"], 0) + 1
    kpis = {
        "total_assets_cny": total_assets,
        "initial_capital_cny": initial_total,
        "tradable_account_count": len(tradable),
        "benchmark_account_count": len(benchmarks),
        "aggregation_method": f"sum of {len(tradable)} tradable PAPER accounts; {len(benchmarks)} theoretical benchmark accounts (equal-weight market / CSI500) excluded",
        "today_pnl_cny": today_pnl,
        "daily_return": daily_ret,
        "cumulative_return": cum_ret_agg,
        "strategy_mean_cumulative_return": strategy_mean,
        "relative_csi500_return": relative_csi,
        "relative_equal_weight_return": relative_ew,
        "csi500_cumulative_return": csi_ret,
        "equal_weight_cumulative_return": ew_ret,
        "current_max_drawdown": max_dd,
        "worst_account_max_drawdown": worst_account_dd,
        "active_strategy_count": active_count,
        "registered_strategy_count": len(tradable),
        "strategy_status_counts": status_counts,
        "latest_nav_date": latest_date,
        "history_generated": has_history,
        "return_semantics": "null = not yet generated (e.g. PENDING_START with no NAV history); 0.0 = a real zero return was recorded",
    }
    # ranking and comparison table
    ranking = []
    for a in tradable:
        aid = a["account_id"]
        m = acc_map.get(aid, {})
        own_dates = [d for d in dates if d in m and m[d]["nav"] is not None]
        sp = [round(m[d]["nav"], 6) for d in own_dates[-30:]] if own_dates else []
        first = m[own_dates[0]]["nav"] if own_dates else None
        last = m[own_dates[-1]]["nav"] if own_dates else None
        own_cum = (last / first - 1.0) if (first and last is not None) else a.get("cumulative_return")
        # excess vs CSI over the account's own range (aligned dates in selected range)
        excess = None
        excess_basis = None
        if own_cum is not None:
            bm = next((b for b in benchmark_series if b["key"] == "csi500"), None)
            if bm:
                bm_m = acc_map.get(bm["account_id"], {})
                bm_first = next((bm_m[d]["nav"] for d in own_dates if d in bm_m and bm_m[d]["nav"] is not None), None)
                bm_last = next((bm_m[d]["nav"] for d in reversed(own_dates) if d in bm_m and bm_m[d]["nav"] is not None), None)
                if bm_first and bm_last is not None:
                    excess = own_cum - (bm_last / bm_first - 1.0)
                    excess_basis = "aligned to account NAV dates in selected range vs CSI500 (B002)"
            if excess is None:
                excess = (a.get("cumulative_return") - csi_ret) if (a.get("cumulative_return") is not None and csi_ret is not None) else None
        ranking.append({
            "account_id": aid,
            "strategy_id": a["strategy_id"],
            "name": a.get("name"),
            "status": a["status"],
            "nav": a.get("nav"),
            "daily_return": a.get("daily_return"),
            "cumulative_return": own_cum if (own_cum is not None) else a.get("cumulative_return"),
            "excess_return": excess,
            "excess_basis": excess_basis,
            "max_drawdown": a.get("max_drawdown"),
            "holdings_count": a.get("holdings_count"),
            "cash_ratio": a.get("cash_ratio"),
            "turnover": a.get("turnover"),
            "risk_state": a.get("risk_state"),
            "sparkline": sp,
            "has_history": bool(own_dates),
        })
    ranking.sort(key=lambda r: (r["cumulative_return"] is None, -(r["cumulative_return"] or 0.0), r["account_id"]))
    # recent tasks (daily runs)
    recent_tasks = []
    try:
        with ro_connection(ctx.mode_ctx.paper_db, snapshot=True) as con:
            from quantlab.web.sqlite_ro import table_exists

            if table_exists(con, "daily_runs"):
                for r in con.execute("SELECT run_id, run_date, mode, status, started_at, finished_at, data_version, error FROM daily_runs ORDER BY run_date DESC, started_at DESC LIMIT 5").fetchall():
                    recent_tasks.append({
                        "id": r["run_id"], "kind": "DAILY_PIPELINE", "trading_date": str(r["run_date"])[:10], "status": r["status"],
                        "started_at": r["started_at"], "finished_at": r["finished_at"], "data_version": r["data_version"],
                        "error": sanitize_text(r["error"], max_len=300),
                        "title": f"Daily pipeline {str(r['run_date'])[:10]}",
                        "link": f"/operations?tab=pipeline&run_id={r['run_id']}",
                    })
    except Exception:  # noqa: BLE001
        pass
    # research findings
    try:
        from quantlab.web.services import research as research_svc

        research_findings = research_svc.recent_findings(ctx, limit=4)
    except Exception:  # noqa: BLE001
        research_findings = []
    # data quality issues
    data_issues = []
    try:
        readiness = _readiness(ctx)
        for name, ds in (readiness.get("datasets") or {}).items():
            if ds.get("readiness_status") not in ("READY", None):
                data_issues.append({"kind": "READINESS", "dataset": name, "status": ds.get("readiness_status"), "message": ds.get("reason") or f"{name} {ds.get('readiness_status')}", "link": f"/data-center?dataset={name}"})
        from quantlab.web.services.data_center import gaps as dc_gaps

        gaps_res = dc_gaps(ctx, limit=4)
        for g in gaps_res.get("items", [])[:3]:
            data_issues.append({"kind": "DATA_GAP", "dataset": g["dataset"], "status": "KNOWN_GAP", "message": f"{g['code']}: {g['message']}", "link": f"/data-center?dataset={g['dataset']}&tab=gaps"})
    except Exception:  # noqa: BLE001
        pass
    # risk alerts
    risk_alerts = []
    try:
        rk = paper_svc.risk(ctx, latest_only=True, limit=50)
        for al in (rk.get("alerts") or [])[:8]:
            risk_alerts.append({**al, "link": f"/paper?tab=risk&account={al.get('account_id')}"})
    except Exception:  # noqa: BLE001
        pass
    return envelope(ctx, {
        "available": True,
        "range": (range_ or "3M").upper(),
        "dates": dates,
        "dates_available": {"start": dates_all[0] if dates_all else None, "end": dates_all[-1] if dates_all else None, "n_total": len(dates_all)},
        "kpis": kpis,
        "series": {
            "available": has_history,
            "dates": dates,
            "strategies": strategies,
            "benchmarks": benchmark_series,
            "aggregate": aggregate,
            "empty_reason": None if has_history else "No NAV history yet: all paper accounts are PENDING_START (no orders/trades/returns generated).",
        },
        "ranking": ranking,
        "comparison": ranking,
        "recent_tasks": recent_tasks,
        "research_findings": research_findings,
        "data_issues": data_issues[:8],
        "risk_alerts": risk_alerts,
        "account_types": {
            "tradable_account_ids": tradable_ids,
            "benchmark_account_ids": [b["account_id"] for b in benchmarks],
            "excluded_from_total_assets": [b["account_id"] for b in benchmarks],
        },
        "notes": [
            "Total assets aggregate ONLY tradable PAPER accounts; 2 theoretical benchmark accounts (equal-weight market, CSI500) are excluded.",
            "No broker/live orders; all returns are local paper simulation only.",
            "Frontend chart toggle: single vs multi strategy, NAV vs return; legend click hides a series; zoom and time range selection are client-side.",
        ],
    }, source=SOURCE, as_of=latest_date)


def _readiness(ctx: Any) -> dict[str, Any]:
    from quantlab.web.services import data_center

    return data_center.readiness_cached(ctx)


def overview(ctx: Any, *, range_: str = "3M", account_ids: list[str] | None = None) -> dict[str, Any]:
    key = {"range": (range_ or "3M").upper(), "account_ids": sorted(account_ids or [])}
    return ctx.cached("overview", key, lambda: _build(ctx, range_, account_ids), ttl=10.0)


__all__ = ["overview", "SOURCE"]
