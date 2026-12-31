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
        from quantlab.web.services import ops as ops_svc

        res = demo.overview(ctx, range_=range_)
        try:
            ft = ops_svc.forward_tracks(ctx)
            ri = ops_svc.runtime_identity(ctx)
            res = {**res, "forward_tracks": ft.get("tracks"), "runtime_identity": ri.get("runtime")}
        except Exception:  # noqa: BLE001
            pass
        return res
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
        if prev_total and total_eq is not None:
            dr = round(total_eq / prev_total - 1.0, 8)
        elif total_eq is not None and initial_total and d == dates[0] and not any(d2 < d for d2 in dates_all):
            dr = round(total_eq / initial_total - 1.0, 8)
        elif len(tradable_ids) == 1 and d in acc_map.get(tradable_ids[0], {}):
            dr = clean_number(acc_map[tradable_ids[0]][d]["daily_return"])
        else:
            dr = None
        aggregate["daily_return"].append(dr)
        aggregate["drawdown"].append(round(dd, 8) if dd is not None else None)
        aggregate["cash_ratio"].append(round(cash_ratio, 6) if cash_ratio is not None else None)
        aggregate["capital_utilization"].append(round(util, 6) if util is not None else None)
        if total_eq is not None:
            prev_total = total_eq
    # latest values
    latest_dates = [d for d in dates if any(d in acc_map.get(aid, {}) for aid in tradable_ids)]
    latest_date = latest_dates[-1] if latest_dates else None
    from quantlab.web.services.benchmark import get_benchmark_view
    from quantlab.web.services.reconciliation import get_reconciliation_view

    benchmark_view = get_benchmark_view(ctx, date=latest_date) if latest_date else {"status": "WAITING_FOR_DATA", "accounts": {}, "benchmarks": {}, "aggregate": None}
    recon_view = get_reconciliation_view(ctx, date=latest_date) if latest_date else {"status": "WAITING_FOR_DATA", "accounts": {}, "summary": None}
    # Display the derived benchmark v2 NAV series for ALL points (including the latest day);
    # original stored placeholder/legacy rows are never plotted for benchmark accounts.
    for b in benchmark_series:
        bid = b["account_id"]
        bmeta = (benchmark_view.get("benchmarks") or {}).get(bid) or {}
        b["status"] = bmeta.get("status")
        b["interval"] = bmeta.get("interval")
        b["matched_return"] = bmeta.get("matched_interval_return")
        b["standard_daily_return"] = bmeta.get("standard_daily_return")
        b["stored_placeholder"] = bool(bmeta.get("stored_placeholder") or bmeta.get("stored_nav_is_placeholder") or (bmeta.get("is_first_day") and bmeta.get("stored_nav") == 1.0))
        b["placeholder_dates"] = bmeta.get("placeholder_dates") or []
        b["derived_view"] = True
        b["authoritative_status"] = bmeta.get("authoritative_status") or bmeta.get("status")
        b["benchmark_source"] = bmeta.get("benchmark_source") or bmeta.get("authoritative_source") or benchmark_view.get("source")
        b["calculation_version"] = bmeta.get("calculation_version") or "quantlab.paper_benchmark.v2"
        b["restatement_reason"] = bmeta.get("restatement_reason") or benchmark_view.get("restatement_reason")
        b["original_stored_nav_latest"] = bmeta.get("original_stored_nav")
        b["derived_nav_latest"] = bmeta.get("derived_nav")
        auth_series = bmeta.get("authoritative_series") or []
        if auth_series and (bmeta.get("authoritative_status") or bmeta.get("status")) == "READY":
            smap = {str(x.get("trading_date"))[:10]: clean_number(x.get("nav")) for x in auth_series}
            b["nav"] = [smap.get(d) for d in dates]
            b["authoritative_series"] = True
        else:
            b["nav"] = [None for _ in dates]
            b["authoritative_series"] = False
        b["reason"] = bmeta.get("reason") or bmeta.get("benchmark_reason")
        b["benchmark_reason"] = bmeta.get("benchmark_reason") or bmeta.get("reason") or benchmark_view.get("reason")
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
    # benchmark cumulative return over the selected range, computed ONLY from derived v2 NAV series
    agg_bm = benchmark_view.get("aggregate") or {}
    bench_ready = benchmark_view.get("status") == "READY"

    def _derived_range_return(bkey: str) -> float | None:
        if not bench_ready:
            return None
        b = next((x for x in benchmark_series if x["key"] == bkey), None)
        if not b:
            return None
        bmeta = (benchmark_view.get("benchmarks") or {}).get(b["account_id"]) or {}
        auth_status = bmeta.get("authoritative_status") or bmeta.get("status")
        if auth_status != "READY":
            return None
        series = bmeta.get("authoritative_series") or []
        by_date = {str(x.get("trading_date"))[:10]: x for x in series if x.get("nav") is not None}
        if not by_date:
            return None
        all_d = sorted(by_date)
        sel = [d for d in dates if d in by_date]
        if not sel:
            return None
        # Prefer compounding canonical matched daily returns (full precision) over the selected
        # dates; this reproduces the exact derived cumulative return (e.g. +2.5368614% for B002).
        rets: list[float] = []
        for d in sel:
            dr = clean_number(by_date[d].get("daily_return"))
            if dr is None:
                rets = []
                break
            rets.append(float(dr))
        if rets:
            prod = 1.0
            for r in rets:
                prod *= 1.0 + r
            return clean_number(prod - 1.0)
        first_d, last_d = sel[0], sel[-1]
        prior = [d for d in all_d if d < first_d]
        smap = {d: clean_number(x.get("nav")) for d, x in by_date.items()}
        if prior:
            base = smap[prior[-1]]
        elif first_d == all_d[0]:
            # first displayed point is inception: the benchmark base before inception is 1.0
            base = 1.0
        else:
            base = smap[first_d]
        if not base:
            return None
        return clean_number(smap[last_d] / base - 1.0)

    csi_ret = _derived_range_return("csi500")
    ew_ret = _derived_range_return("ew_market")
    unavailable_reason = None if bench_ready else (benchmark_view.get("reason") or (benchmark_view.get("aggregate") or {}).get("benchmark_reason") or "benchmark data unavailable")
    relative_csi = None
    relative_csi_geo = None
    if cum_ret_agg is not None and csi_ret is not None:
        relative_csi = cum_ret_agg - csi_ret
        relative_csi_geo = ((1.0 + cum_ret_agg) / (1.0 + csi_ret) - 1.0) if (1.0 + csi_ret) != 0 else None
    relative_ew = None
    relative_ew_geo = None
    if cum_ret_agg is not None and ew_ret is not None:
        relative_ew = cum_ret_agg - ew_ret
        relative_ew_geo = ((1.0 + cum_ret_agg) / (1.0 + ew_ret) - 1.0) if (1.0 + ew_ret) != 0 else None
    b002_meta = (benchmark_view.get("benchmarks") or {}).get("B002") or {}
    b001_meta = (benchmark_view.get("benchmarks") or {}).get("B001") or {}
    benchmark_restatement_reason = b002_meta.get("restatement_reason")
    equal_weight_restatement_reason = b001_meta.get("restatement_reason")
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
        "relative_csi500_geometric_return": relative_csi_geo,
        "relative_equal_weight_return": relative_ew,
        "relative_equal_weight_geometric_return": relative_ew_geo,
        "csi500_cumulative_return": csi_ret,
        "equal_weight_cumulative_return": ew_ret,
        "csi500_cumulative_return_source": "derived_benchmark_v2" if csi_ret is not None else None,
        "equal_weight_cumulative_return_source": "derived_benchmark_v2" if ew_ret is not None else None,
        "benchmark_restatement_reason": benchmark_restatement_reason,
        "equal_weight_restatement_reason": equal_weight_restatement_reason,
        "benchmark_unavailable_reason": unavailable_reason,
        "csi500_standard_daily_return": clean_number(agg_bm.get("standard_csi500_return")),
        "equal_weight_standard_daily_return": clean_number(agg_bm.get("standard_equal_weight_return")),
        "benchmark_status": benchmark_view.get("status"),
        "benchmark_interval": agg_bm.get("benchmark_interval"),
        "benchmark_reason": benchmark_view.get("reason"),
        "benchmark_view_label": benchmark_view.get("view_label"),
        "benchmark_source": benchmark_view.get("source"),
        "benchmark_aggregate_excess": agg_bm.get("excess"),
        "benchmark_stored_placeholder_count": sum(
            len(set(b.get("placeholder_dates") or []) | ({str(latest_date)[:10]} if b.get("stored_placeholder") and latest_date else set()))
            for b in benchmark_series if b.get("stored_placeholder")
        ),
        "accounting_status": ("PASS" if recon_view.get("accounting_ok") is True else ("FAIL" if recon_view.get("available") else recon_view.get("status"))),
        "accounting_ok": recon_view.get("accounting_ok"),
        "accounting_errors": recon_view.get("n_accounting_errors", len(recon_view.get("errors") or [])),
        "benchmark_restatement_ok": recon_view.get("benchmark_restatement_ok"),
        "benchmark_restatement_errors": recon_view.get("n_benchmark_restatement_errors", 0),
        "reconciliation_status": recon_view.get("status"),
        "reconciliation_ok": recon_view.get("ok"),
        "reconciliation_level": recon_view.get("level"),
        "reconciliation_errors": len(recon_view.get("errors") or []),
        "accounting_warnings": len(recon_view.get("warnings") or []),
        "accounting_date": recon_view.get("date"),
        "accounting_reason": (
            (
                f"Independent reconciliation {recon_view.get('status')}: {len(recon_view.get('errors') or [])} error(s) "
                f"({recon_view.get('n_accounting_errors', 0)} accounting, {recon_view.get('n_benchmark_restatement_errors', 0)} benchmark restatement), "
                f"{len(recon_view.get('warnings') or [])} warning(s)"
                + ("; codes: " + ", ".join(sorted({str(e.get('code')) for e in (recon_view.get('errors') or []) if e.get('code')})) if recon_view.get("errors") else "")
            )
            if (recon_view.get("status") not in (None, "PASS", "DEMO_SYNTHETIC_NOT_APPLICABLE")) or recon_view.get("errors")
            else None
        ),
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
        first_ever = bool(own_dates and acc_map.get(aid) and min(acc_map[aid]) == own_dates[0])
        base = 1.0 if (len(own_dates) == 1 or first_ever) else first
        own_cum = (last / base - 1.0) if (base and last is not None) else a.get("cumulative_return")
        b_acct = (benchmark_view.get("accounts") or {}).get(aid) or {}
        excess = clean_number(b_acct.get("arithmetic_excess_return"))
        excess_geo = clean_number(b_acct.get("geometric_relative_return"))
        bench_ret = clean_number(b_acct.get("benchmark_return"))
        excess_basis = None
        if excess is not None:
            excess_basis = f"matched {b_acct.get('benchmark_interval')} interval vs B002 CSI500 (derived v2)"
        elif own_cum is not None:
            # fallback legacy aligned calculation (e.g. DEMO/older data)
            bm = next((b for b in benchmark_series if b["key"] == "csi500"), None)
            if bm:
                bm_m = acc_map.get(bm["account_id"], {})
                bm_first = next((bm_m[d]["nav"] for bm_d in own_dates for d in [bm_d] if d in bm_m and bm_m[d]["nav"] is not None), None)
                bm_last = next((bm_m[d]["nav"] for d in reversed(own_dates) if d in bm_m and bm_m[d]["nav"] is not None), None)
                if bm_first and bm_last is not None and bm_first != bm_last:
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
            "excess_return_geometric": excess_geo,
            "benchmark_return": bench_ret,
            "benchmark_interval": b_acct.get("benchmark_interval"),
            "benchmark_status": b_acct.get("benchmark_status") or benchmark_view.get("status"),
            "benchmark_reason": b_acct.get("benchmark_reason") or benchmark_view.get("reason"),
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
    forward_tracks = None
    runtime_identity = None
    try:
        from quantlab.web.services import ops as ops_svc

        ft = ops_svc.forward_tracks(ctx)
        forward_tracks = ft.get("tracks") if isinstance(ft, dict) else None
        ri = ops_svc.runtime_identity(ctx)
        runtime_identity = ri.get("runtime") if isinstance(ri, dict) else None
    except Exception:  # noqa: BLE001
        forward_tracks = None
    return envelope(ctx, {
        "available": True,
        "forward_tracks": forward_tracks,
        "runtime_identity": runtime_identity,
        "range": (range_ or "3M").upper(),
        "dates": dates,
        "dates_available": {"start": dates_all[0] if dates_all else None, "end": dates_all[-1] if dates_all else None, "n_total": len(dates_all)},
        "kpis": kpis,
        "benchmark_view": {k: benchmark_view.get(k) for k in ("schema", "view_label", "status", "reason", "trading_date", "previous_trading_day", "aggregate", "restatement", "source", "calculation_version")} if benchmark_view else None,
        "accounting_reconciliation": {
            "status": recon_view.get("status"), "ok": recon_view.get("ok"), "date": recon_view.get("date"),
            "summary": recon_view.get("summary"), "errors": recon_view.get("errors") or [], "warnings": recon_view.get("warnings") or [],
            "source": recon_view.get("source"),
        },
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
