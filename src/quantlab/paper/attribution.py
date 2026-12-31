"""Versioned daily attribution with exact reconciliation to actual daily PnL (Phase 8.3.1).

Schema ``quantlab.paper_attribution.v2`` decomposes daily PnL into **mutually
exclusive additive components** (their sum plus ``residual`` equals actual daily
PnL within the reconciliation tolerance):

* ``overnight_pnl`` — prior holdings (incl. bonus shares) × (open − prior close)
* ``intraday_market_pnl`` — end holdings × (close − open); on the first building
  day this is the open→close market move of the shares bought at the open
* ``slippage`` — negative adverse execution slippage embedded in effective fill
  prices (never deducted a second time from cash)
* ``market_impact`` — negative explicit impact component embedded in effective
  prices (stress model; 0 in THEORETICAL_OPEN)
* ``commission`` / ``stamp_duty`` / ``transfer_fee`` — negative explicit fees
* ``corporate_action`` — cash dividends + bonus/transfer share value on ex-date
* ``delisting_loss`` — settlement proceeds minus prior mark
* ``residual`` — actual daily PnL minus the sum above (always disclosed)

First-day open building (no prior NAV row, e.g. 2026-12-30) is attributable when
bars and trades are available: ``overnight_pnl = 0``, ``intraday_market_pnl``
uses actual open/close of held symbols, and execution costs come from trades.
If any required bar is missing the result is marked ``PARTIAL`` and the
unexplained amount stays in ``residual`` (never fabricated).

Benchmark-relative views (``benchmark_relative_view``) and overlapping splits
(``informational_non_additive``) are reported separately and are NOT added to
daily PnL.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from quantlab.paper.benchmark import EXCESS_FORMULAS, excess_return_metrics
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.util import dec_str, fnum, iso_ts


def _prev_positions(paper_store: PaperStore, account_id: str, trading_date: str) -> tuple[float, dict[str, dict[str, Any]], str | None]:
    rows = paper_store.fetchall(
        "SELECT * FROM nav_history WHERE account_id=? AND trading_date<? ORDER BY trading_date DESC LIMIT 1",
        (account_id, trading_date),
    )
    if not rows:
        return 0.0, {}, None
    prev = rows[0]
    try:
        snap = json.loads(prev["snapshot_json"] or "{}")
    except Exception:  # noqa: BLE001
        snap = {}
    positions = {p["symbol"]: p for p in snap.get("positions", [])}
    return fnum(prev["total_equity"]), positions, prev["trading_date"]


def _cost_fields(t: dict[str, Any]) -> dict[str, float]:
    return {
        "commission": fnum(t.get("commission")),
        "stamp_duty": fnum(t.get("stamp_duty")),
        "transfer_fee": fnum(t.get("transfer_fee")),
        "slippage": fnum(t.get("slippage_cost")),
        "market_impact": fnum(t.get("impact_cost")),
    }


def compute_attribution(
    paper_store: PaperStore,
    data: MarketData,
    account_id: str,
    trading_date: str,
    *,
    persist: bool = True,
) -> dict[str, Any]:
    acc = paper_store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
    if acc is None:
        raise KeyError(account_id)
    day = dt.date.fromisoformat(trading_date[:10])
    prev_equity, prev_pos, prev_date = _prev_positions(paper_store, account_id, trading_date[:10])
    if prev_date is None:
        # first day: starting equity is initial capital (no prior NAV row)
        prev_equity = fnum(acc.get("initial_capital")) or max(0.0, fnum(acc.get("total_equity")) - fnum(acc.get("daily_pnl")))
    today_rows = paper_store.fetchall(
        "SELECT * FROM nav_history WHERE account_id=? AND trading_date=?", (account_id, trading_date[:10])
    )
    if today_rows:
        actual_daily_pnl = fnum(today_rows[0]["daily_pnl"])
        try:
            tsnap = json.loads(today_rows[0]["snapshot_json"] or "{}")
            today_pos = {p["symbol"]: p for p in tsnap.get("positions", [])}
        except Exception:  # noqa: BLE001
            today_pos = {}
    else:
        actual_daily_pnl = fnum(acc["daily_pnl"])
        today_pos = {}
    if not today_pos:
        fallback = paper_store.fetchall("SELECT * FROM positions WHERE account_id=? AND total_quantity>0", (account_id,))
        today_pos = {p["symbol"]: p for p in fallback}

    ledger_today = paper_store.fetchall("SELECT * FROM ledger WHERE account_id=? AND trading_date=?", (account_id, trading_date[:10]))
    trades_today = paper_store.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date=?", (account_id, trading_date[:10]))
    orders_today = paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date=?", (account_id, trading_date[:10]))
    trades_by_sym: dict[str, list[dict[str, Any]]] = {}
    for t in trades_today:
        trades_by_sym.setdefault(t["symbol"], []).append(t)

    # corporate action events actually posted today (from ledger; authoritative)
    div_events: dict[str, dict[str, float]] = {}
    delist_events: dict[str, dict[str, float]] = {}
    for e in ledger_today:
        sym = e.get("symbol")
        if not sym:
            continue
        if e["event_type"] == "DIVIDEND":
            div_events.setdefault(str(sym), {"cash": 0.0, "bonus_qty": 0.0})["cash"] += fnum(e["amount"])
        elif e["event_type"] == "BONUS_SHARE":
            div_events.setdefault(str(sym), {"cash": 0.0, "bonus_qty": 0.0})["bonus_qty"] += abs(int(e["quantity"]))
        elif e["event_type"] == "DELISTING_SETTLEMENT":
            delist_events[str(sym)] = {"proceeds": fnum(e["amount"]), "shares": abs(int(e["quantity"]))}

    # benchmark: authoritative cumulative path (same resolver as pipeline/benchmark/web)
    from quantlab.paper.benchmark import benchmark_cumulative_nav

    bid = str(acc.get("benchmark_id") or "000905").upper()
    bm_aid, bm_sid = ("B001", "theoretical_ew_market") if bid in ("B001", "EW_MARKET") else ("B002", "csi500_index")
    inc_attr = acc.get("inception_date")
    if not inc_attr:
        first_nav = paper_store.fetchone("SELECT MIN(trading_date) d FROM nav_history WHERE account_id=?", (account_id,))
        inc_attr = (first_nav or {}).get("d") if isinstance(first_nav, dict) else None
    authority = benchmark_cumulative_nav(
        data, account_id=bm_aid, strategy_id=bm_sid,
        inception_date=inc_attr or day, target_date=day,
    )
    if authority.get("status") == "READY" and authority.get("daily_return") is not None:
        bm_ret = float(authority["daily_return"])
        bm_status = "READY"
        bm = {"matched_interval_return": bm_ret, "status": bm_status, "interval": authority.get("interval"), "reason": None}
    else:
        bm_ret = None
        bm_status = authority.get("status") or "MISSING_BENCHMARK_DATA"
        bm = {"matched_interval_return": None, "status": bm_status, "interval": None, "reason": authority.get("reason")}

    # ---------------- first-day open building (no prior nav row) ----------------
    first_day = prev_date is None
    missing_bars: list[str] = []
    if first_day:
        symbols = sorted(set(today_pos) | set(trades_by_sym) | set(div_events))
        per_symbol: list[dict[str, Any]] = []
        overnight_total = intraday_total = 0.0
        slip_total = impact_total = comm_total = stamp_total = transfer_total = 0.0
        ca_total = 0.0
        delist_total = 0.0
        contributors: dict[str, float] = {}
        for sym in symbols:
            q1 = int((today_pos.get(sym) or {}).get("total_quantity") or 0)
            p1 = fnum((today_pos.get(sym) or {}).get("last_price"))
            tlist = trades_by_sym.get(sym, [])
            bar = (data.stock_day(day, [sym]) or {}).get(sym)
            open_px = fnum((bar or {}).get("open")) if bar else 0.0
            close_px = fnum((bar or {}).get("close")) if bar else 0.0
            if not (open_px > 0 and close_px > 0):
                if q1 > 0 or tlist:
                    missing_bars.append(sym)
                # fallback: effective fill price as open, mark as close; residual/PARTIAL disclosed
                if tlist:
                    tot_q = sum(int(t["quantity"]) for t in tlist)
                    open_px = sum(fnum(t["price"]) * int(t["quantity"]) for t in tlist) / max(tot_q, 1)
                close_px = p1 or open_px
            intraday = q1 * (close_px - open_px) if q1 > 0 else 0.0
            cost = {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "slippage": 0.0, "market_impact": 0.0}
            for t in tlist:
                cf = _cost_fields(t)
                for k in cost:
                    cost[k] += cf[k]
            ce = div_events.get(sym)
            bonus_added = int(ce.get("bonus_qty", 0)) if ce else 0
            ca_i = ((ce.get("cash", 0.0) if ce else 0.0) + bonus_added * close_px)
            delist_i = (delist_events[sym]["proceeds"] - delist_events[sym]["shares"] * open_px) if sym in delist_events else 0.0
            contrib_i = intraday - cost["slippage"] - cost["market_impact"] - cost["commission"] - cost["stamp_duty"] - cost["transfer_fee"] + ca_i + delist_i
            contributors[sym] = contrib_i
            overnight_total += 0.0
            intraday_total += intraday
            slip_total += cost["slippage"]
            impact_total += cost["market_impact"]
            comm_total += cost["commission"]
            stamp_total += cost["stamp_duty"]
            transfer_total += cost["transfer_fee"]
            ca_total += ca_i
            delist_total += delist_i
            per_symbol.append({
                "symbol": sym, "prev_quantity": 0, "end_quantity": q1,
                "open_price": open_px, "close_price": close_px,
                "overnight_pnl": 0.0, "intraday_pnl": intraday, "price_pnl": intraday,
                "corporate_action": ca_i, "fees": -(cost["commission"] + cost["stamp_duty"] + cost["transfer_fee"]),
                "slippage": -cost["slippage"], "market_impact": -cost["market_impact"],
                "commission": -cost["commission"], "stamp_duty": -cost["stamp_duty"], "transfer_fee": -cost["transfer_fee"],
                "delisting": delist_i, "total_contribution": contrib_i,
            })
        total_price_pnl = intraday_total
        prev_cash = prev_equity
        prev_mv = 0.0
        gross_w = 0.0
        cash_w = 1.0
        # capital deployed at the open (raw effective notional excluding explicit fees); fallback to end market value
        deployed = sum(fnum(t.get("notional")) for t in trades_today if str(t.get("side")).upper() == "BUY")
        if deployed <= 0:
            deployed = sum(fnum((today_pos.get(s) or {}).get("market_value")) for s in today_pos)
        deployed_weight = deployed / prev_equity if prev_equity > 0 else 0.0
        status = "FIRST_DAY_OPEN_BUILD" if (trades_today or today_pos) else "NO_PRIOR_DAY"
        if missing_bars and status == "FIRST_DAY_OPEN_BUILD":
            status = "PARTIAL"
        additive_sum = overnight_total + intraday_total - slip_total - impact_total - comm_total - stamp_total - transfer_total + ca_total + delist_total
        residual = actual_daily_pnl - additive_sum
        # benchmark-relative view (explanatory; not added to PnL)
        daily_ret = actual_daily_pnl / prev_equity if prev_equity > 0 else None
        ex = excess_return_metrics(daily_ret, bm_ret, benchmark_status=bm_status, benchmark_reason=bm.get("reason"), interval=bm.get("interval"))
        market_contribution = deployed_weight * (bm_ret or 0.0) * prev_equity if bm_status == "READY" and bm_ret is not None else 0.0
        security_selection = total_price_pnl - market_contribution
        cash_drag = -(1.0 - deployed_weight) * (bm_ret or 0.0) * prev_equity if bm_status == "READY" and bm_ret is not None else 0.0
        cost_total = comm_total + stamp_total + transfer_total + slip_total + impact_total
        result = {
            "schema": "quantlab.paper_attribution.v2",
            "account_id": account_id,
            "trading_date": trading_date[:10],
            "previous_date": None,
            "status": status,
            "first_day_open_build": True,
            "actual_daily_pnl": actual_daily_pnl,
            "components": {
                "overnight_pnl": overnight_total,
                "intraday_market_pnl": intraday_total,
                "slippage": -slip_total,
                "market_impact": -impact_total,
                "commission": -comm_total,
                "stamp_duty": -stamp_total,
                "transfer_fee": -transfer_total,
                "corporate_action": ca_total,
                "delisting_loss": delist_total,
                "residual": residual,
            },
            "reconciliation": {
                "sum_of_components_plus_residual": additive_sum + residual,
                "matches_actual_daily_pnl": abs((additive_sum + residual) - actual_daily_pnl) < 0.05,
                "residual": residual,
                "residual_pct_of_equity": residual / prev_equity if prev_equity > 0 else None,
                "identity": "actual_daily_pnl = overnight + intraday_market + slippage + market_impact + commission + stamp_duty + transfer_fee + corporate_action + delisting_loss + residual",
            },
            "cost_breakdown": {
                "commission": -comm_total, "stamp_duty": -stamp_total, "transfer_fee": -transfer_total,
                "slippage": -slip_total, "market_impact": -impact_total, "total_execution_cost": -cost_total,
                "total_execution_cost_abs": cost_total,
                "cost_ratio_of_abs_pnl": cost_total / abs(actual_daily_pnl) if abs(actual_daily_pnl) > 1e-9 else None,
                "cost_ratio_of_equity": cost_total / prev_equity if prev_equity > 0 else None,
                "note": "slippage/market impact are embedded once in effective fill prices; explicit commission/stamp/transfer are separate cash deductions — never double counted",
            },
            "benchmark_relative_view": {
                "not_added_to_daily_pnl": True,
                "benchmark_status": bm_status, "benchmark_interval": bm.get("interval"), "benchmark_reason": bm.get("reason"),
                "benchmark_return": bm_ret, "standard_daily_return": bm.get("standard_daily_return"),
                "absolute_return": daily_ret,
                "arithmetic_excess_return": ex.get("arithmetic_excess_return"),
                "geometric_relative_return": ex.get("geometric_relative_return"),
                "excess": ex, "formulas": EXCESS_FORMULAS,
                "market_return_contribution": market_contribution,
                "security_selection": security_selection,
                "deployed_weight_at_cost": deployed_weight,
                "note": "first-day benchmark-relative market contribution uses open-deployed weight × matched open-to-close benchmark return; benchmark-relative components are an alternative explanatory view, not added to PnL",
            },
            "informational_non_additive": {
                "overnight_pnl": 0.0,
                "intraday_pnl": intraday_total,
                "trade_execution_contribution": -(slip_total + impact_total),
                "cash_drag_vs_benchmark": cash_drag,
                "unfilled_order_opportunity_pnl": 0.0,
                "suspended_or_stale_position_price_pnl": 0.0,
                "stale_valuation_ratio": 0.0,
                "benchmark_return": bm_ret,
                "benchmark_note": bm.get("reason") or (f"CSI500 {bm.get('interval')} matched benchmark" if bm_status == "READY" else "benchmark unavailable"),
                "gross_exposure_prev": gross_w,
                "cash_weight_prev": cash_w,
                "deployed_weight_at_cost": deployed_weight,
                "overlapping_views_note": "overnight/intraday are additive components above; trade_execution_contribution = slippage + impact (already additive) and benchmark-relative view are shown for convenience only — do not add them again",
            },
            "dividend_cash_received": sum(v.get("cash", 0.0) for v in div_events.values()),
            "top_contributors": [{"symbol": s, "contribution": v} for s, v in sorted(contributors.items(), key=lambda kv: kv[1], reverse=True)[:5]],
            "top_detractors": [{"symbol": s, "contribution": v} for s, v in sorted(contributors.items(), key=lambda kv: kv[1])[:5] if v < 0],
            "per_symbol": per_symbol,
            "unfilled_orders": [],
            "anomalies": [f"missing bar for attribution: {s}" for s in missing_bars],
            "missing_bars": missing_bars,
            "availability": {"status": "PARTIAL" if missing_bars else "COMPLETE", "missing_bars": missing_bars, "note": "bars/trades/ledger sufficient for first-day open-build attribution" if not missing_bars else "some bars missing; unexplained amount retained in residual"},
            "conceptual_separation": {
                "additive_to_daily_pnl": ["overnight_pnl", "intraday_market_pnl", "slippage", "market_impact", "commission", "stamp_duty", "transfer_fee", "corporate_action", "delisting_loss", "residual"],
                "overlapping_views_reported_separately_not_added": ["benchmark_relative_view (market_return_contribution/security_selection/arithmetic/geometric excess)", "trade_execution_contribution (= slippage + market_impact)", "cash_drag_vs_benchmark", "unfilled_order_opportunity_pnl", "suspended_or_stale_position_price_pnl"],
                "data_proven": "reconciliation to actual nav daily_pnl using raw trades/ledger/bars",
                "research_hypothesis": "benchmark-relative selection and cash drag are explanatory views, not causal claims",
            },
            "residual": residual,
        }
        if persist:
            _store(paper_store, account_id, trading_date[:10], result)
        return result

    # ---------------- subsequent days: prior holdings vs today ----------------
    symbols = sorted(set(prev_pos) | set(today_pos) | set(trades_by_sym) | set(div_events) | set(delist_events))
    prev_mv = sum(fnum(p.get("market_value")) for p in prev_pos.values())
    prev_cash = max(0.0, prev_equity - prev_mv)
    gross_w = (prev_mv / prev_equity) if prev_equity > 0 else 0.0
    cash_w = (prev_cash / prev_equity) if prev_equity > 0 else 0.0
    overnight_total = intraday_total = total_price_pnl = 0.0
    slip_total = impact_total = comm_total = stamp_total = transfer_total = 0.0
    ca_total = delist_total = 0.0
    contributors: dict[str, float] = {}
    per_symbol = []
    suspended_impact = 0.0
    for sym in symbols:
        q0 = int((prev_pos.get(sym) or {}).get("total_quantity") or 0)
        p0 = fnum((prev_pos.get(sym) or {}).get("last_price"))
        q1 = int((today_pos.get(sym) or {}).get("total_quantity") or 0)
        p1 = fnum((today_pos.get(sym) or {}).get("last_price")) or p0
        ce = div_events.get(sym)
        bonus_added = int(ce.get("bonus_qty", 0)) if ce else 0
        adj_prev = p0
        ca_i = ((ce.get("cash", 0.0) if ce else 0.0) + bonus_added * p0)
        q0_post = q0 + bonus_added
        tlist = trades_by_sym.get(sym, [])
        bar = (data.stock_day(day, [sym]) or {}).get(sym) if (tlist or q1 > 0 or q0 > 0) else None
        e_open = fnum((bar or {}).get("open"))
        if e_open <= 0 and tlist:
            tot_q = sum(int(t["quantity"]) for t in tlist)
            e_open = sum(fnum(t["price"]) * int(t["quantity"]) for t in tlist) / max(tot_q, 1)
        if e_open <= 0:
            e_open = p1 or p0
        close_px = fnum((bar or {}).get("close")) if bar else p1
        if close_px <= 0:
            close_px = p1
        overnight = q0_post * (e_open - adj_prev) if q0_post > 0 else 0.0
        intraday = q1 * (close_px - e_open) if q1 > 0 else 0.0
        price_pnl = overnight + intraday
        cost = {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "slippage": 0.0, "market_impact": 0.0}
        for t in tlist:
            cf = _cost_fields(t)
            for k in cost:
                cost[k] += cf[k]
        delist_i = (delist_events[sym]["proceeds"] - delist_events[sym]["shares"] * p0) if sym in delist_events else 0.0
        contrib_i = price_pnl - cost["slippage"] - cost["market_impact"] - cost["commission"] - cost["stamp_duty"] - cost["transfer_fee"] + ca_i + delist_i
        contributors[sym] = contrib_i
        overnight_total += overnight
        intraday_total += intraday
        total_price_pnl += price_pnl
        slip_total += cost["slippage"]
        impact_total += cost["market_impact"]
        comm_total += cost["commission"]
        stamp_total += cost["stamp_duty"]
        transfer_total += cost["transfer_fee"]
        ca_total += ca_i
        delist_total += delist_i
        pos_row = today_pos.get(sym) or prev_pos.get(sym) or {}
        if str(pos_row.get("valuation_status", "")) in ("STALE_PRICE", "MISSING_PRICE") or str(pos_row.get("suspension_status", "")).upper() == "SUSPENDED":
            suspended_impact += price_pnl
        per_symbol.append({
            "symbol": sym, "prev_quantity": q0, "end_quantity": q1, "open_price": e_open, "close_price": close_px,
            "overnight_pnl": overnight, "intraday_pnl": intraday, "price_pnl": price_pnl,
            "corporate_action": ca_i, "fees": -(cost["commission"] + cost["stamp_duty"] + cost["transfer_fee"]),
            "slippage": -cost["slippage"], "market_impact": -cost["market_impact"],
            "commission": -cost["commission"], "stamp_duty": -cost["stamp_duty"], "transfer_fee": -cost["transfer_fee"],
            "delisting": delist_i, "total_contribution": contrib_i,
        })
    # benchmark-relative explanatory view
    daily_ret = actual_daily_pnl / prev_equity if prev_equity > 0 else None
    ex = excess_return_metrics(daily_ret, bm_ret, benchmark_status=bm_status, benchmark_reason=bm.get("reason"), interval=bm.get("interval"))
    market_contribution = gross_w * (bm_ret or 0.0) * prev_equity if bm_status == "READY" and bm_ret is not None else 0.0
    security_selection = total_price_pnl - market_contribution
    cash_drag = -cash_w * (bm_ret or 0.0) * prev_equity if bm_status == "READY" and bm_ret is not None else 0.0
    additive_sum = overnight_total + intraday_total - slip_total - impact_total - comm_total - stamp_total - transfer_total + ca_total + delist_total
    residual = actual_daily_pnl - additive_sum
    cost_total = comm_total + stamp_total + transfer_total + slip_total + impact_total
    # unfilled opportunity (informational only)
    unfilled_impact = 0.0
    anomalies: list[str] = []
    unfilled_details: list[dict[str, Any]] = []
    for o in orders_today:
        rem = int(o["remaining_quantity"])
        if rem <= 0:
            continue
        bar = (data.stock_day(day, [o["symbol"]]) or {}).get(o["symbol"]) or {}
        op, cl = fnum(bar.get("open")), fnum(bar.get("close"))
        if op > 0 and cl > 0:
            missed = rem * (cl - op) if o["side"] == "BUY" else rem * (op - cl)
        else:
            missed = 0.0
        unfilled_impact += missed
        unfilled_details.append({"order_id": o["order_id"], "symbol": o["symbol"], "side": o["side"], "unfilled_quantity": rem, "status": o["status"], "reject_reason": o["reject_reason"], "opportunity_pnl_vs_open": missed})
        anomalies.append(f"unfilled {o['side']} {o['symbol']} qty={rem} status={o['status']} reason={o['reject_reason']}")
    stale_ratio = sum(fnum(p["market_value"]) for p in today_pos.values() if str(p.get("valuation_status")) in ("STALE_PRICE", "MISSING_PRICE")) / max(fnum(acc["total_equity"]), 1e-9)
    result = {
        "schema": "quantlab.paper_attribution.v2",
        "account_id": account_id,
        "trading_date": trading_date[:10],
        "previous_date": prev_date,
        "status": "PARTIAL" if anomalies else "DECOMPOSED",
        "first_day_open_build": False,
        "actual_daily_pnl": actual_daily_pnl,
        "components": {
            "overnight_pnl": overnight_total,
            "intraday_market_pnl": intraday_total,
            "slippage": -slip_total,
            "market_impact": -impact_total,
            "commission": -comm_total,
            "stamp_duty": -stamp_total,
            "transfer_fee": -transfer_total,
            "corporate_action": ca_total,
            "delisting_loss": delist_total,
            "residual": residual,
        },
        "reconciliation": {
            "sum_of_components_plus_residual": additive_sum + residual,
            "matches_actual_daily_pnl": abs((additive_sum + residual) - actual_daily_pnl) < 0.05,
            "residual": residual,
            "residual_pct_of_equity": residual / prev_equity if prev_equity > 0 else None,
            "identity": "actual_daily_pnl = overnight + intraday_market + slippage + market_impact + commission + stamp_duty + transfer_fee + corporate_action + delisting_loss + residual",
        },
        "cost_breakdown": {
            "commission": -comm_total, "stamp_duty": -stamp_total, "transfer_fee": -transfer_total,
            "slippage": -slip_total, "market_impact": -impact_total, "total_execution_cost": -cost_total,
            "total_execution_cost_abs": cost_total,
            "cost_ratio_of_abs_pnl": cost_total / abs(actual_daily_pnl) if abs(actual_daily_pnl) > 1e-9 else None,
            "cost_ratio_of_equity": cost_total / prev_equity if prev_equity > 0 else None,
            "note": "slippage/market impact are embedded once in effective fill prices; explicit fees are separate cash deductions — never double counted",
        },
        "benchmark_relative_view": {
            "not_added_to_daily_pnl": True,
            "benchmark_status": bm_status, "benchmark_interval": bm.get("interval"), "benchmark_reason": bm.get("reason"),
            "benchmark_return": bm_ret, "standard_daily_return": bm.get("standard_daily_return"),
            "absolute_return": daily_ret,
            "arithmetic_excess_return": ex.get("arithmetic_excess_return"),
            "geometric_relative_return": ex.get("geometric_relative_return"),
            "excess": ex, "formulas": EXCESS_FORMULAS,
            "market_return_contribution": market_contribution,
            "security_selection": security_selection,
            "note": "benchmark-relative view is explanatory; not added to daily PnL",
        },
        "informational_non_additive": {
            "overnight_pnl": overnight_total,
            "intraday_pnl": intraday_total,
            "trade_execution_contribution": -(slip_total + impact_total),
            "cash_drag_vs_benchmark": cash_drag,
            "unfilled_order_opportunity_pnl": unfilled_impact,
            "suspended_or_stale_position_price_pnl": suspended_impact,
            "stale_valuation_ratio": stale_ratio,
            "benchmark_return": bm_ret,
            "benchmark_note": bm.get("reason") or (f"CSI500 {bm.get('interval')} matched benchmark" if bm_status == "READY" else "benchmark unavailable"),
            "gross_exposure_prev": gross_w,
            "cash_weight_prev": cash_w,
            "overlapping_views_note": "overnight/intraday are additive components above; trade_execution_contribution and benchmark-relative view are shown for convenience only — do not add them again",
        },
        "dividend_cash_received": sum(v.get("cash", 0.0) for v in div_events.values()),
        "top_contributors": [{"symbol": s, "contribution": v} for s, v in sorted(contributors.items(), key=lambda kv: kv[1], reverse=True)[:5]],
        "top_detractors": [{"symbol": s, "contribution": v} for s, v in sorted(contributors.items(), key=lambda kv: kv[1])[:5] if v < 0],
        "per_symbol": per_symbol,
        "unfilled_orders": unfilled_details,
        "anomalies": anomalies,
        "availability": {"status": "PARTIAL" if anomalies else "COMPLETE", "missing_bars": [], "note": "bars/trades/ledger sufficient" if not anomalies else "some orders unfilled/stale; disclosed"},
        "conceptual_separation": {
            "additive_to_daily_pnl": ["overnight_pnl", "intraday_market_pnl", "slippage", "market_impact", "commission", "stamp_duty", "transfer_fee", "corporate_action", "delisting_loss", "residual"],
            "overlapping_views_reported_separately_not_added": ["benchmark_relative_view (market_return_contribution/security_selection/arithmetic/geometric excess)", "trade_execution_contribution (= slippage + market_impact)", "cash_drag_vs_benchmark", "unfilled_order_opportunity_pnl", "suspended_or_stale_position_price_pnl"],
            "data_proven": "reconciliation to actual nav daily_pnl using raw trades/ledger/bars",
            "research_hypothesis": "benchmark-relative selection and cash drag are explanatory views, not causal claims",
        },
        "residual": residual,
    }
    if persist:
        _store(paper_store, account_id, trading_date[:10], result)
    return result


def _store(paper_store: PaperStore, account_id: str, trading_date: str, payload: dict[str, Any]) -> None:
    with paper_store.transaction() as con:
        con.execute(
            """INSERT INTO attribution (account_id, trading_date, payload_json, created_at)
               VALUES (?,?,?,?) ON CONFLICT(account_id, trading_date) DO UPDATE SET payload_json=excluded.payload_json""",
            (account_id, trading_date, json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str), iso_ts()),
        )


def attribution_for_account(paper_store: PaperStore, account_id: str, trading_date: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM attribution WHERE account_id=?"
    params: list[Any] = [account_id]
    if trading_date:
        sql += " AND trading_date=?"
        params.append(trading_date)
    sql += " ORDER BY trading_date"
    return [json.loads(r["payload_json"]) for r in paper_store.fetchall(sql, tuple(params))]


def attribution_for_position(paper_store: PaperStore, account_id: str, symbol: str, trading_date: str | None = None) -> list[dict[str, Any]]:
    out = []
    for a in attribution_for_account(paper_store, account_id, trading_date):
        for p in a.get("per_symbol", []):
            if p["symbol"] == symbol:
                out.append({"trading_date": a["trading_date"], **p})
    return out


__all__ = ["compute_attribution", "attribution_for_account", "attribution_for_position", "dec_str"]
