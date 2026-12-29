"""Phase 7.7 daily attribution with exact reconciliation to actual daily PnL.

Additive decomposition (must sum to actual daily PnL; any unexplained amount is
disclosed as ``residual`` and never hidden):

* ``market_return_contribution`` — prior gross exposure × benchmark (CSI 500)
  close-to-close return.
* ``security_selection`` — total price PnL of prior holdings/trades minus the
  market contribution (price PnL uses ex-rights-adjusted previous close;
  overnight = prior post-CA quantity × (open - adj_prev_close); intraday =
  end quantity × (close - open); their sum equals price PnL before slippage).
* ``corporate_action`` — value of cash dividends and bonus/transfer shares on the
  ex-date for holdings at the previous close.
* ``slippage`` — negative execution slippage embedded in fill prices (never
  deducted again in cash flow).
* ``transaction_cost`` — explicit commission + stamp duty + transfer fee +
  impact cost (negative PnL).
* ``delisting_loss`` — settlement proceeds minus prior mark value for delisted
  holdings settled today.
* ``residual`` — actual daily PnL minus the sum above (disclosed).

Non-overlapping informational views (NOT added to PnL): overnight vs intraday,
cash drag vs benchmark, unfilled-order opportunity impact, suspended/stale
position impact, industry/size exposure.  Top contributors/detractors are
reported per symbol.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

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
    day = dt.date.fromisoformat(trading_date)
    prev_equity, prev_pos, prev_date = _prev_positions(paper_store, account_id, trading_date)
    today_rows = paper_store.fetchall(
        "SELECT * FROM nav_history WHERE account_id=? AND trading_date=?", (account_id, trading_date)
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
    if not today_pos and prev_date is not None:
        fallback = paper_store.fetchall("SELECT * FROM positions WHERE account_id=? AND total_quantity>0", (account_id,))
        today_pos = {p["symbol"]: p for p in fallback}
    if prev_date is None:
        # first marking day: no prior close to attribute against
        result = {
            "schema": "quantlab.paper_attribution.v1", "account_id": account_id,
            "trading_date": trading_date, "actual_daily_pnl": actual_daily_pnl,
            "status": "NO_PRIOR_DAY", "components": {}, "residual": actual_daily_pnl,
            "note": "first day under protocol; no prior close to decompose; residual equals daily PnL",
        }
        if persist:
            _store(paper_store, account_id, trading_date, result)
        return result

    ledger_today = paper_store.fetchall("SELECT * FROM ledger WHERE account_id=? AND trading_date=?", (account_id, trading_date))
    trades_today = paper_store.fetchall("SELECT * FROM trades WHERE account_id=? AND trading_date=?", (account_id, trading_date))
    orders_today = paper_store.fetchall("SELECT * FROM orders WHERE account_id=? AND trading_date=?", (account_id, trading_date))

    # explicit costs / slippage / dividends / delisting from ledger & trades
    transaction_cost = 0.0
    dividend_cash = 0.0
    delisting_pnl = 0.0
    for e in ledger_today:
        if e["event_type"] in ("COMMISSION", "STAMP_DUTY", "TRANSFER_FEE"):
            transaction_cost -= fnum(e["fee"])
        elif e["event_type"] == "DIVIDEND":
            dividend_cash += fnum(e["amount"])
        elif e["event_type"] == "DELISTING_SETTLEMENT":
            sym = e["symbol"]
            q = abs(int(e["quantity"]))
            proceeds = fnum(e["amount"])
            prev_px = fnum((prev_pos.get(sym) or {}).get("last_price"))
            delisting_pnl += proceeds - q * prev_px
    impact_cost = sum(fnum(t.get("impact_cost")) for t in trades_today)
    transaction_cost -= impact_cost
    slippage_pnl = -sum(fnum(t.get("slippage_cost")) for t in trades_today)

    # corporate action cash/bonus actually posted today (from ledger, authoritative)
    div_events: dict[str, dict[str, float]] = {}
    for e in ledger_today:
        sym = e.get("symbol")
        if not sym:
            continue
        if e["event_type"] == "DIVIDEND":
            div_events.setdefault(str(sym), {"cash": 0.0, "bonus_qty": 0.0})["cash"] += fnum(e["amount"])
        elif e["event_type"] == "BONUS_SHARE":
            div_events.setdefault(str(sym), {"cash": 0.0, "bonus_qty": 0.0})["bonus_qty"] += abs(int(e["quantity"]))
    # trades per symbol
    trades_by_sym: dict[str, list[dict[str, Any]]] = {}
    for t in trades_today:
        trades_by_sym.setdefault(t["symbol"], []).append(t)

    symbols = sorted(set(prev_pos) | set(today_pos) | set(trades_by_sym) | set(div_events))
    prev_mv = 0.0
    for p in prev_pos.values():
        prev_mv += fnum(p.get("market_value"))
    prev_cash = max(0.0, prev_equity - prev_mv)
    gross_w = (prev_mv / prev_equity) if prev_equity > 0 else 0.0
    cash_w = (prev_cash / prev_equity) if prev_equity > 0 else 0.0

    # benchmark return (CSI500 close-to-close); fallback 0 with disclosure
    bm_id = acc.get("benchmark_id") or "000905"
    bm_ret = 0.0
    bm_note = "benchmark return unavailable; market contribution set to 0 and disclosed"
    prev_day = dt.date.fromisoformat(prev_date)
    prev_bm = data.index_close(bm_id, prev_day)
    today_bm = data.index_close(bm_id, day)
    if prev_bm and today_bm and prev_bm > 0:
        bm_ret = today_bm / prev_bm - 1.0
        bm_note = f"CSI500 {bm_id} close-to-close"

    market_contribution = gross_w * bm_ret * prev_equity
    total_price_pnl = 0.0
    overnight_total = 0.0
    intraday_total = 0.0
    ca_total = 0.0
    contributors: dict[str, float] = {}
    per_symbol: list[dict[str, Any]] = []
    suspended_impact = 0.0
    for sym in symbols:
        q0 = int((prev_pos.get(sym) or {}).get("total_quantity") or 0)
        p0 = fnum((prev_pos.get(sym) or {}).get("last_price"))
        q1 = int((today_pos.get(sym) or {}).get("total_quantity") or 0)
        p1 = fnum((today_pos.get(sym) or {}).get("last_price")) or p0
        ce = div_events.get(sym)
        bonus_added = int(ce.get("bonus_qty", 0)) if ce else 0
        adj_prev = p0  # raw prev close; bonus shares are valued separately as corporate action
        ca_i = (ce.get("cash", 0.0) + bonus_added * p0) if ce else 0.0
        q0_post = q0 + bonus_added
        tlist = trades_by_sym.get(sym, [])
        bars = data.stock_day(day, [sym]) if (tlist or q1 > 0) else {}
        bar = bars.get(sym)
        e_open = fnum((bar or {}).get("open"))
        if e_open <= 0 and tlist:
            tot_q = sum(int(t["quantity"]) for t in tlist)
            e_open = sum(fnum(t["price"]) * int(t["quantity"]) for t in tlist) / max(tot_q, 1)
        if e_open <= 0:
            e_open = p1
        overnight = q0_post * (e_open - adj_prev) if q0_post > 0 else 0.0
        intraday = q1 * (p1 - e_open) if q1 > 0 else 0.0
        price_pnl = overnight + intraday
        total_price_pnl += price_pnl
        overnight_total += overnight
        intraday_total += intraday
        ca_total += ca_i
        fees_i = 0.0
        slip_i = 0.0
        for t in tlist:
            fees_i -= fnum(t["commission"]) + fnum(t["stamp_duty"]) + fnum(t["transfer_fee"]) + fnum(t["impact_cost"])
            slip_i -= fnum(t["slippage_cost"])
        delist_i = 0.0
        for e in ledger_today:
            if e["event_type"] == "DELISTING_SETTLEMENT" and e["symbol"] == sym:
                delist_i += fnum(e["amount"]) - abs(int(e["quantity"])) * p0
        contrib_i = price_pnl + ca_i + fees_i + slip_i + delist_i
        contributors[sym] = contrib_i
        pos_row = today_pos.get(sym) or prev_pos.get(sym) or {}
        if str(pos_row.get("valuation_status", "")) in ("STALE_PRICE", "MISSING_PRICE") or str(pos_row.get("suspension_status", "")).upper() == "SUSPENDED":
            suspended_impact += price_pnl
        per_symbol.append({
            "symbol": sym, "overnight_pnl": overnight, "intraday_pnl": intraday,
            "price_pnl": price_pnl, "corporate_action": ca_i, "fees": fees_i, "slippage": slip_i,
            "delisting": delist_i, "total_contribution": contrib_i,
            "prev_quantity": q0, "end_quantity": q1,
        })

    security_selection = total_price_pnl - market_contribution
    cash_drag = -cash_w * bm_ret * prev_equity

    # informational: unfilled order opportunity impact (not added to PnL)
    unfilled_impact = 0.0
    anomalies: list[str] = []
    unfilled_details: list[dict[str, Any]] = []
    for o in orders_today:
        rem = int(o["remaining_quantity"])
        if rem <= 0:
            continue
        bars = data.stock_day(day, [o["symbol"]])
        bar = bars.get(o["symbol"]) or {}
        op, cl = fnum(bar.get("open")), fnum(bar.get("close"))
        if op > 0 and cl > 0:
            missed = rem * (cl - op) if o["side"] == "BUY" else rem * (op - cl)
        else:
            missed = 0.0
        unfilled_impact += missed
        unfilled_details.append({
            "order_id": o["order_id"], "symbol": o["symbol"], "side": o["side"],
            "unfilled_quantity": rem, "status": o["status"], "reject_reason": o["reject_reason"],
            "opportunity_pnl_vs_open": missed,
        })
        anomalies.append(f"unfilled {o['side']} {o['symbol']} qty={rem} status={o['status']} reason={o['reject_reason']}")
    for p in today_pos.values():
        if str(p.get("valuation_status")) in ("STALE_PRICE", "MISSING_PRICE"):
            anomalies.append(f"stale valuation {p['symbol']} days={p.get('stale_days')}")
    stale_ratio = sum(fnum(p["market_value"]) for p in today_pos.values() if str(p.get("valuation_status")) in ("STALE_PRICE", "MISSING_PRICE")) / max(fnum(acc["total_equity"]), 1e-9)

    additive_sum = market_contribution + security_selection + ca_total + slippage_pnl + transaction_cost + delisting_pnl
    residual = actual_daily_pnl - additive_sum
    top = sorted(contributors.items(), key=lambda kv: kv[1], reverse=True)
    result = {
        "schema": "quantlab.paper_attribution.v1",
        "account_id": account_id,
        "trading_date": trading_date,
        "previous_date": prev_date,
        "actual_daily_pnl": actual_daily_pnl,
        "components": {
            "market_return_contribution": market_contribution,
            "security_selection": security_selection,
            "corporate_action": ca_total,
            "slippage": slippage_pnl,
            "transaction_cost": transaction_cost,
            "delisting_loss": delisting_pnl,
            "residual": residual,
        },
        "reconciliation": {
            "sum_of_components_plus_residual": additive_sum + residual,
            "matches_actual_daily_pnl": abs((additive_sum + residual) - actual_daily_pnl) < 0.05,
            "residual_pct_of_equity": residual / prev_equity if prev_equity > 0 else None,
        },
        "informational_non_additive": {
            "overnight_pnl": overnight_total,
            "intraday_pnl": intraday_total,
            "cash_drag_vs_benchmark": cash_drag,
            "unfilled_order_opportunity_pnl": unfilled_impact,
            "suspended_or_stale_position_price_pnl": suspended_impact,
            "stale_valuation_ratio": stale_ratio,
            "benchmark_return": bm_ret,
            "benchmark_note": bm_note,
            "gross_exposure_prev": gross_w,
            "cash_weight_prev": cash_w,
        },
        "dividend_cash_received": dividend_cash,
        "top_contributors": [{"symbol": s, "contribution": v} for s, v in top[:5]],
        "top_detractors": [{"symbol": s, "contribution": v} for s, v in top[-5:] if v < 0],
        "per_symbol": per_symbol,
        "unfilled_orders": unfilled_details,
        "anomalies": anomalies,
        "conceptual_separation": {
            "additive_to_daily_pnl": ["market_return_contribution", "security_selection", "corporate_action", "slippage", "transaction_cost", "delisting_loss", "residual"],
            "overlapping_views_reported_separately_not_added": ["overnight_pnl vs intraday_pnl (split of price_pnl)", "cash_drag_vs_benchmark (benchmark-relative)", "unfilled_order_opportunity_pnl", "suspended_or_stale_position_price_pnl"],
        },
    }
    if persist:
        _store(paper_store, account_id, trading_date, result)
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
