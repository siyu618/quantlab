"""Isolated synthetic DEMO dataset (clearly labelled DEMO / SYNTHETIC TEST).

This module never reads or writes production databases.  Every row returned is
deterministic synthetic test data for UI demonstration only: NOT real market
data, NOT forward evidence, NOT real fills, NOT real research results.
"""

from __future__ import annotations

import datetime as dt
import json
import random
from typing import Any

from quantlab.web.config import clean_number, query_time_payload
from quantlab.web.serializers.common import page_meta, paginate, sort_items

DEMO_LABEL = "SYNTHETIC DEMO DATA — not real market data, not forward evidence, not real fills"
DATES = [
    "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15",
    "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23",
    "2026-12-24", "2026-12-25", "2026-12-28", "2026-12-29",
]
STOCKS = [
    ("000001", "平安银行", "SZ", "main", "liquidity"),
    ("000002", "万科A", "SZ", "main", "real_estate"),
    ("000858", "五粮液", "SZ", "main", "food_beverage"),
    ("300750", "宁德时代", "SZ", "chinext", "battery"),
    ("600519", "贵州茅台", "SH", "main", "food_beverage"),
    ("600036", "招商银行", "SH", "main", "liquidity"),
    ("601318", "中国平安", "SH", "main", "liquidity"),
    ("688981", "中芯国际", "SH", "star", "semiconductor"),
    ("002594", "比亚迪", "SZ", "main", "auto"),
    ("600309", "万华化学", "SH", "main", "chemicals"),
    ("300059", "东方财富", "SZ", "chinext", "liquidity"),
    ("688111", "金山办公", "SH", "star", "software"),
]


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


def _demo_base(ctx: Any) -> dict[str, Any]:
    return {
        "data_mode": "DEMO",
        "data_mode_label": "DEMO",
        "replay_window": None,
        "data_version": "demo_dv_synthetic_v1",
        "latest_trading_day": "2026-12-29",
        "latest_stock_date": "2026-12-29",
        "latest_index_date": "2026-12-29",
        "data_updated_at": "2026-12-30T04:00:00Z",
        "artifact_version": "demo-v1",
        "read_only": True,
        **query_time_payload(),
    }


def _env(ctx: Any, payload: dict[str, Any], *, source: str = "DEMO synthetic dataset (in-memory)", as_of: str | None = None, data_mode: str = "DEMO") -> dict[str, Any]:
    base = _demo_base(ctx)
    out = {"synthetic_demo": True, "demo_label": DEMO_LABEL}
    out.update(payload)
    out.update(base)
    if data_mode != "DEMO":
        out["data_mode"] = data_mode
        out["data_mode_label"] = data_mode
    out["source"] = source
    if as_of is not None:
        out["as_of"] = as_of
    return out


def demo_warehouse_meta() -> dict[str, Any]:
    datasets = {
        "stock_bars": {"dataset": "stock_bars", "files": len(STOCKS), "rows": 12 * len(DATES), "min_date": DATES[0], "max_date": DATES[-1], "updated_at": "2026-12-30T04:00:00Z"},
        "index_bars": {"dataset": "index_bars", "files": 2, "rows": 2 * len(DATES), "min_date": DATES[0], "max_date": DATES[-1], "updated_at": "2026-12-30T04:00:00Z"},
        "trade_calendar": {"dataset": "trade_calendar", "files": 1, "rows": 15, "min_date": DATES[0], "max_date": "2026-12-31", "updated_at": "2026-12-30T04:00:00Z"},
        "stock_list": {"dataset": "stock_list", "files": 1, "rows": len(STOCKS), "min_date": None, "max_date": None, "updated_at": "2026-12-30T04:00:00Z"},
        "stock_dividends": {"dataset": "stock_dividends", "files": 2, "rows": 6, "min_date": "2026-06-12", "max_date": "2026-12-10", "updated_at": "2026-12-30T04:00:00Z"},
        "adj_factors": {"dataset": "adj_factors", "files": 2, "rows": 8, "min_date": "2026-06-12", "max_date": "2026-12-10", "updated_at": "2026-12-30T04:00:00Z"},
        "delistings": {"dataset": "delistings", "files": 1, "rows": 1, "min_date": "2026-11-02", "max_date": "2026-11-02", "updated_at": "2026-12-30T04:00:00Z"},
        "suspensions": {"dataset": "suspensions", "files": 1, "rows": 1, "min_date": DATES[0], "max_date": DATES[-1], "updated_at": "2026-12-30T04:00:00Z"},
        "share_capital": {"dataset": "share_capital", "files": len(STOCKS), "rows": 12, "min_date": "2025-12-31", "max_date": "2026-06-30", "updated_at": "2026-12-30T04:00:00Z"},
        "float_shares_daily": {"dataset": "float_shares_daily", "files": len(STOCKS), "rows": 12 * len(DATES), "min_date": DATES[0], "max_date": DATES[-1], "updated_at": "2026-12-30T04:00:00Z"},
    }
    return {
        "available": True,
        "data_version": "demo_dv_synthetic_v1",
        "data_version_created_at": "2026-12-30T04:00:00Z",
        "data_version_note": "DEMO synthetic dataset",
        "datasets": datasets,
        "latest_stock_date": DATES[-1], "latest_index_date": DATES[-1], "latest_calendar_date": "2026-12-31",
        "data_updated_at": "2026-12-30T04:00:00Z",
        "jobs": {"succeeded": 1}, "runs": {"succeeded": 1}, "gaps_count": 2, "validation": {"passed_with_warnings": 1},
    }


def demo_stock_meta() -> dict[str, dict[str, Any]]:
    return {s[0]: {"symbol": s[0], "name": s[1], "exchange": s[2], "board": s[3], "industry": s[4], "list_date": "2010-01-04"} for s in STOCKS}


# ------------------------------------------------------------ paper demo

def _nav_curve(seed: int, drift: float, vol: float) -> list[dict[str, Any]]:
    rng = _rng(seed)
    nav = 1.0
    peak = 1.0
    pts = []
    prev_eq = 1_000_000.0
    for i, d in enumerate(DATES):
        r = drift if i == 0 else drift + rng.uniform(-vol, vol)
        nav = nav * (1.0 + r)
        peak = max(peak, nav)
        eq = round(1_000_000.0 * nav, 2)
        cash_ratio = 0.06 + 0.01 * ((i % 3) - 1)
        avail = round(eq * cash_ratio, 2)
        pts.append({
            "trading_date": d, "nav": round(nav, 6), "total_equity": eq, "available_cash": avail, "frozen_cash": 0.0,
            "unsettled_cash": 0.0, "market_value": round(eq - avail, 2), "daily_return": round(eq / prev_eq - 1.0, 8),
            "daily_pnl": round(eq - prev_eq, 2), "cumulative_return": round(nav - 1.0, 8),
            "drawdown": round(nav / peak - 1.0, 8), "benchmark_nav": None,
        })
        prev_eq = eq
    return pts


_ACCOUNT_CURVES = {
    "D001": _nav_curve(11, 0.0030, 0.0065),
    "D002": _nav_curve(23, -0.0016, 0.0055),
    "B901": _nav_curve(37, 0.0009, 0.0040),
    "B902": _nav_curve(41, 0.0013, 0.0045),
}
_ACCOUNT_META = {
    "D001": {"account_id": "D001", "strategy_id": "demo_momentum_top10", "account_type": "PAPER", "name": "D001 demo_momentum_top10 (DEMO)", "status": "ACTIVE"},
    "D002": {"account_id": "D002", "strategy_id": "demo_low_vol_top10", "account_type": "PAPER", "name": "D002 demo_low_vol_top10 (DEMO)", "status": "ACTIVE"},
    "B901": {"account_id": "B901", "strategy_id": "theoretical_ew_market", "account_type": "BENCHMARK_THEORETICAL", "name": "B901 theoretical EW market (DEMO benchmark)", "status": "ACTIVE"},
    "B902": {"account_id": "B902", "strategy_id": "csi500_index", "account_type": "BENCHMARK_THEORETICAL", "name": "B902 CSI500 index (DEMO benchmark)", "status": "ACTIVE"},
}


def _account_obj(aid: str) -> dict[str, Any]:
    m = _ACCOUNT_META[aid]
    pts = _ACCOUNT_CURVES[aid]
    last = pts[-1]
    return {
        **m,
        "strategy_version": "demo-1.0.0", "strategy_content_hash": f"demo_hash_{aid}", "benchmark_id": "000905", "currency": "CNY",
        "initial_capital": "1000000.00", "available_cash": f"{last['available_cash']:.2f}", "frozen_cash": "0.00", "unsettled_cash": "0.00",
        "market_value": f"{last['market_value']:.2f}", "total_equity": f"{last['total_equity']:.2f}", "realized_pnl": "1200.00",
        "unrealized_pnl": f"{last['total_equity'] - 1_000_000 - 1200:.2f}", "daily_pnl": f"{last['daily_pnl']:.2f}", "cumulative_pnl": f"{last['total_equity'] - 1_000_000:.2f}",
        "total_cost": "890.25", "accumulated_dividend": "0.00", "nav": f"{last['nav']:.6f}", "inception_date": DATES[0], "current_trading_date": DATES[-1],
        "protocol_version": "demo_protocol_v1", "rebalance_frequency": "weekly", "rebalance_every_n": 5, "last_rebalance_signal_date": DATES[-3],
        "last_target_hash": f"demo_target_{aid}", "config_json": json.dumps({"role": "tradable" if m["account_type"] == "PAPER" else "benchmark_theoretical", "broker_model": "THEORETICAL_OPEN", "demo": True}),
        "created_at": "2026-12-08T01:00:00Z", "updated_at": "2026-12-29T07:00:00Z",
    }


def _positions_rows() -> list[dict[str, Any]]:
    rows = []
    rng = _rng(101)
    for aid, syms in (("D001", STOCKS[:8]), ("D002", STOCKS[2:10])):
        last = _ACCOUNT_CURVES[aid][-1]
        per = last["market_value"] / len(syms)
        for i, (sym, _name, _exch, _board, _ind) in enumerate(syms):
            qty = int(per / (10 + i * 3) / 100) * 100
            price = round(10 + i * 3 + rng.uniform(-0.5, 0.5), 2)
            avg = round(price * (1 + rng.uniform(-0.06, 0.06)), 2)
            mv = round(qty * price, 2)
            pnl = round((price - avg) * qty, 2)
            frozen = 100 if (aid == "D001" and i == 0) else 0
            rows.append({
                "account_id": aid, "symbol": sym, "total_quantity": qty, "available_quantity": qty - frozen, "frozen_quantity": frozen,
                "today_buy_quantity": 100 if frozen else 0, "average_cost": f"{avg:.2f}", "cost_basis": f"{avg * qty:.2f}",
                "last_price": f"{price:.2f}", "market_value": f"{mv:.2f}", "target_weight": f"{1/len(syms):.6f}", "actual_weight": f"{per / last['total_equity']:.6f}",
                "unrealized_pnl": f"{pnl:.2f}", "realized_pnl": "0.00", "holding_days": 5 + i * 3, "entry_date": DATES[1 + i % 5], "last_trade_date": DATES[-2],
                "valuation_status": "STALE_PRICE" if (aid == "D002" and i == 0) else "LIVE_PRICE", "suspension_status": "NORMAL",
                "delisting_status": "NONE", "stale_days": 2 if (aid == "D002" and i == 0) else 0, "price_as_of": DATES[-1] if not (aid == "D002" and i == 0) else DATES[-3],
                "last_valid_price": f"{price:.2f}", "updated_at": "2026-12-29T07:00:00Z",
            })
    return rows


_POSITIONS = _positions_rows()


def _orders_rows() -> list[dict[str, Any]]:
    rng = _rng(202)
    rows = []
    statuses = ["FILLED"] * 7 + ["PARTIALLY_FILLED", "REJECTED", "DEFERRED", "CANCELLED"]
    for i in range(24):
        aid = "D001" if i % 2 == 0 else "D002"
        sym = STOCKS[i % len(STOCKS)][0]
        side = "BUY" if i % 3 != 0 else "SELL"
        req = 1000 + (i % 5) * 300
        status = statuses[i % len(statuses)]
        filled = req if status == "FILLED" else (req // 2 if status == "PARTIALLY_FILLED" else 0)
        price = round(10 + (i % 8) * 3 + rng.uniform(-0.4, 0.4), 4)
        avg_fill = round(price * 1.0005, 4) if filled else None
        date = DATES[-1 - (i % 4)]
        rows.append({
            "order_id": f"demo_ord_{i+1:04d}", "account_id": aid, "prediction_id": f"demo_pred_{aid}_{date}",
            "symbol": sym, "side": side, "requested_quantity": req, "filled_quantity": filled, "remaining_quantity": req - filled,
            "reference_price": f"{price:.4f}", "average_fill_price": f"{avg_fill:.4f}" if avg_fill else None, "order_type": "MARKET_OPEN",
            "submitted_at": f"{date}T01:30:01Z", "target_execution_time": f"{date}T01:30:00Z",
            "status": status, "reject_reason": "INSUFFICIENT_CASH" if status == "REJECTED" else ("NO_QUOTE_AT_OPEN" if status == "DEFERRED" else None),
            "cost": f"{max(5.0, filled * price * 0.0003):.2f}" if filled else "0.00", "source_signal": f"DEMO_SYNTHETIC:{aid}",
            "idempotency_key": f"demo_{i}", "trading_date": date, "broker_model": "THEORETICAL_OPEN",
            "target_weight": f"{0.1:.6f}", "meta_json": json.dumps({"demo": True}),
            "created_at": f"{date}T01:30:01Z", "updated_at": f"{date}T01:30:05Z",
        })
    return rows


_ORDERS = _orders_rows()


def _trades_rows() -> list[dict[str, Any]]:
    rows = []
    for i, o in enumerate([o for o in _ORDERS if o["filled_quantity"] > 0][:16]):
        price = float(o["average_fill_price"] or o["reference_price"])
        qty = o["filled_quantity"]
        notional = round(price * qty, 2)
        comm = round(max(5.0, notional * 0.0003), 2)
        stamp = round(notional * 0.0005, 2) if o["side"] == "SELL" else 0.0
        transfer = round(notional * 0.00001, 2)
        slip = round(notional * 0.0005, 2)
        rows.append({
            "trade_id": f"demo_tr_{i+1:04d}", "order_id": o["order_id"], "account_id": o["account_id"], "symbol": o["symbol"], "side": o["side"],
            "quantity": qty, "price": f"{price:.4f}", "notional": f"{notional:.2f}", "commission": f"{comm:.2f}", "stamp_duty": f"{stamp:.2f}",
            "transfer_fee": f"{transfer:.2f}", "slippage_cost": f"{slip:.2f}", "impact_cost": "0.00", "total_cost": f"{comm + stamp + transfer:.2f}",
            "trading_date": o["trading_date"], "executed_at": f"{o['trading_date']}T09:30:00+08:00", "broker_model": "THEORETICAL_OPEN",
            "idempotency_key": f"demo_trade_{i}", "meta_json": None,
        })
    return rows


_TRADES = _trades_rows()


def _ledger_rows() -> list[dict[str, Any]]:
    rows = []
    for aid in ("D001", "D002"):
        cash = 0.0
        rows.append({"event_id": f"demo_ev_{aid}_0", "account_id": aid, "trading_date": DATES[0], "effective_timestamp": f"{DATES[0]}T01:00:00Z", "recorded_at": f"{DATES[0]}T01:00:00Z", "event_type": "INITIAL_CAPITAL", "symbol": None, "quantity": 0, "price": None, "amount": "1000000.00", "fee": "0.00", "cash_before": "0.00", "cash_after": "1000000.00", "position_before": 0, "position_after": 0, "order_id": None, "trade_id": None, "source_event": "account_open", "data_version": "demo_dv_synthetic_v1", "idempotency_key": f"{aid}|INITIAL_CAPITAL", "detail_json": "{}"})
        cash = 1_000_000.0
        for i, t in enumerate([t for t in _TRADES if t["account_id"] == aid][:6]):
            amt = float(t["notional"])
            fee = float(t["total_cost"])
            if t["side"] == "BUY":
                before = cash
                cash = max(0.0, cash - amt - fee)
                rows.append({"event_id": f"demo_ev_{aid}_b{i}", "account_id": aid, "trading_date": t["trading_date"], "effective_timestamp": t["executed_at"], "recorded_at": t["executed_at"], "event_type": "BUY", "symbol": t["symbol"], "quantity": t["quantity"], "price": t["price"], "amount": f"{-amt:.2f}", "fee": "0.00", "cash_before": f"{before:.2f}", "cash_after": f"{cash:.2f}", "position_before": 0, "position_after": t["quantity"], "order_id": t["order_id"], "trade_id": t["trade_id"], "source_event": "paper_broker", "data_version": "demo_dv_synthetic_v1", "idempotency_key": f"{t['trade_id']}|BUY", "detail_json": "{}"})
                before = cash
                cash = max(0.0, cash - fee)
                rows.append({"event_id": f"demo_ev_{aid}_f{i}", "account_id": aid, "trading_date": t["trading_date"], "effective_timestamp": t["executed_at"], "recorded_at": t["executed_at"], "event_type": "COMMISSION", "symbol": t["symbol"], "quantity": 0, "price": None, "amount": f"{-fee:.2f}", "fee": f"{fee:.2f}", "cash_before": f"{before:.2f}", "cash_after": f"{cash:.2f}", "position_before": 0, "position_after": 0, "order_id": t["order_id"], "trade_id": t["trade_id"], "source_event": None, "data_version": "demo_dv_synthetic_v1", "idempotency_key": f"{t['trade_id']}|FEE", "detail_json": "{}"})
    return rows


_LEDGER = _ledger_rows()


def list_accounts(ctx: Any, *, account_type: str | None = None, status: str | None = None, q: str | None = None, portfolio: str | None = None, sort: str = "account_id", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    from quantlab.web.services.paper import _maps_for_demo

    items = []
    for aid in ("D001", "D002", "B901", "B902"):
        row = _maps_for_demo(aid)
        if account_type and row["account_type"] != account_type:
            continue
        if status and row["status"] != status:
            continue
        if portfolio == "tradable" and row["account_type"] != "PAPER":
            continue
        if portfolio == "benchmark" and row["account_type"] == "PAPER":
            continue
        if q and q.lower() not in f"{row['account_id']} {row['strategy_id']} {row['name']}".lower():
            continue
        b902 = _ACCOUNT_CURVES["B902"]
        bm_ret = b902[-1]["nav"] / b902[0]["nav"] - 1 if b902 else None
        if row.get("account_type") == "PAPER":
            row["benchmark_status"] = "SYNTHETIC_DEMO"
            row["benchmark_interval"] = "synthetic_demo"
            row["benchmark_return"] = round(bm_ret, 6) if bm_ret is not None else None
            row["excess_return_arithmetic"] = round((row.get("cumulative_return") or 0.0) - bm_ret, 6) if (bm_ret is not None and row.get("cumulative_return") is not None) else None
            row["excess_return_geometric"] = round((1 + (row.get("cumulative_return") or 0.0)) / (1 + bm_ret) - 1, 6) if (bm_ret is not None and row.get("cumulative_return") is not None) else None
        row["accounting_reconciliation"] = {"status": "SYNTHETIC_DEMO", "ok": True, "n_errors": 0, "n_warnings": 0, "errors": [], "warnings": [], "date": DATES[-1], "source": "DEMO synthetic", "totals": None}
        items.append(row)
    try:
        items = sort_items(items, sort, {"account_id": "account_id", "strategy_id": "strategy_id", "nav": "nav", "total_equity_cny": "total_equity_cny", "cumulative_return": "cumulative_return", "daily_return": "daily_return", "status": "status", "max_drawdown": "max_drawdown"}, "account_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {
        "available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page,
        "filters": {"account_type": account_type, "status": status, "q": q, "portfolio": portfolio}, "sort": sort,
        "summary": {"n_accounts": len(items), "n_tradable": sum(1 for i in items if i["account_type"] == "PAPER"), "n_benchmark": sum(1 for i in items if i["account_type"] != "PAPER"), "status_counts": {"ACTIVE": sum(1 for i in items if i["status"] == "ACTIVE")}},
    }, source="DEMO synthetic accounts")


def get_account(ctx: Any, account_id: str) -> dict[str, Any] | None:
    from quantlab.web.services.paper import _maps_for_demo

    if account_id not in _ACCOUNT_META:
        return None
    row = _maps_for_demo(account_id)
    pts = _ACCOUNT_CURVES[account_id]
    row["nav_points"] = len(pts)
    row["performance_start"] = pts[0]["trading_date"]
    row["performance_end"] = pts[-1]["trading_date"]
    row["counts"] = {"positions": len([p for p in _POSITIONS if p["account_id"] == account_id]), "orders": len([o for o in _ORDERS if o["account_id"] == account_id]), "trades": len([t for t in _TRADES if t["account_id"] == account_id]), "ledger_events": len([led for led in _LEDGER if led["account_id"] == account_id]), "risk_alerts": 1 if account_id == "D002" else 0, "track_a_eval": 0}
    row["reconciliation"] = {"account_id": account_id, "ok": True, "status": "DEMO_SYNTHETIC", "checks": [{"name": "demo_consistency", "ok": True, "note": "synthetic demo row, not a real reconciliation"}]}
    b902 = _ACCOUNT_CURVES["B902"]
    bm_ret = (b902[-1]["nav"] / b902[0]["nav"] - 1) if b902 else None
    if row.get("account_type") == "PAPER":
        row["benchmark_status"] = "SYNTHETIC_DEMO"
        row["benchmark_interval"] = "synthetic_demo"
        row["benchmark_return"] = round(bm_ret, 6) if bm_ret is not None else None
        row["excess_return_arithmetic"] = round((row.get("cumulative_return") or 0.0) - bm_ret, 6) if (bm_ret is not None and row.get("cumulative_return") is not None) else None
        row["excess_return_geometric"] = round((1 + (row.get("cumulative_return") or 0.0)) / (1 + bm_ret) - 1, 6) if (bm_ret is not None and row.get("cumulative_return") is not None) else None
    row["benchmark_view"] = {"status": "SYNTHETIC_DEMO", "absolute_return": row.get("cumulative_return"), "matched_interval_return": bm_ret}
    row["accounting_reconciliation"] = {"status": "SYNTHETIC_DEMO", "ok": True, "n_errors": 0, "n_warnings": 0, "errors": [], "warnings": [], "date": DATES[-1], "source": "DEMO synthetic", "totals": None}
    row["latest_risk"] = _demo_risk_payload(account_id)
    row["latest_alerts"] = [a for a in _demo_alerts() if a["account_id"] == account_id]
    return _env(ctx, {"available": True, "account": row}, source="DEMO synthetic account", as_of=pts[-1]["trading_date"])


def list_positions(ctx: Any, *, account_id: str | None = None, q: str | None = None, industry: str | None = None, profit: str | None = None, valuation_status: str | None = None, frozen: bool | None = None, include_zero: bool = False, sort: str = "account_id", limit: int = 100, offset: int = 0) -> dict[str, Any]:
    meta = demo_stock_meta()
    items = []
    for p in _POSITIONS:
        if account_id and p["account_id"] != account_id:
            continue
        m = meta.get(p["symbol"], {})
        pnl = clean_number(p["unrealized_pnl"])
        avg = clean_number(p["average_cost"])
        qty = p["total_quantity"]
        item = {
            "account_id": p["account_id"], "symbol": p["symbol"], "name": m.get("name"), "industry": m.get("industry"), "exchange": m.get("exchange"), "board": m.get("board"),
            "total_quantity": qty, "available_quantity": p["available_quantity"], "frozen_quantity": p["frozen_quantity"], "today_buy_quantity": p["today_buy_quantity"],
            "average_cost_cny": avg, "cost_basis_cny": clean_number(p["cost_basis"]), "last_price_cny": clean_number(p["last_price"]), "last_valid_price_cny": clean_number(p["last_valid_price"]),
            "market_value_cny": clean_number(p["market_value"]), "target_weight": clean_number(p["target_weight"]), "actual_weight": clean_number(p["actual_weight"]),
            "unrealized_pnl_cny": pnl, "unrealized_pnl_pct": (pnl / (avg * qty)) if (pnl is not None and avg and qty) else None,
            "realized_pnl_cny": clean_number(p["realized_pnl"]), "holding_days": p["holding_days"], "entry_date": p["entry_date"], "last_trade_date": p["last_trade_date"],
            "valuation_status": p["valuation_status"], "suspension_status": p["suspension_status"], "delisting_status": p["delisting_status"], "stale_days": p["stale_days"],
            "price_as_of": p["price_as_of"], "updated_at": p["updated_at"], "is_frozen": p["frozen_quantity"] > 0 or p["today_buy_quantity"] > 0, "layer": "DEMO",
        }
        if q and q.lower() not in f"{item['symbol']} {item['name']} {item['account_id']}".lower():
            continue
        if industry and item["industry"] != industry:
            continue
        if valuation_status and item["valuation_status"] != valuation_status:
            continue
        if profit == "positive" and (pnl is None or pnl <= 0):
            continue
        if profit == "negative" and (pnl is None or pnl >= 0):
            continue
        if frozen is not None and bool(item["is_frozen"]) != frozen:
            continue
        items.append(item)
    try:
        items = sort_items(items, sort, {"account_id": "account_id", "symbol": "symbol", "market_value_cny": "market_value_cny", "unrealized_pnl_cny": "unrealized_pnl_cny", "unrealized_pnl_pct": "unrealized_pnl_pct", "weight": "actual_weight", "holding_days": "holding_days", "total_quantity": "total_quantity"}, "account_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {
        "available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page,
        "filters": {"account_id": account_id, "q": q, "industry": industry, "profit": profit, "valuation_status": valuation_status, "frozen": frozen, "include_zero": include_zero}, "sort": sort,
        "facets": {"accounts": sorted({i["account_id"] for i in items}), "industries": sorted({str(i["industry"]) for i in items if i["industry"]})},
        "summary": {"total_market_value_cny": sum((i["market_value_cny"] or 0) for i in items), "total_unrealized_pnl_cny": sum((i["unrealized_pnl_cny"] or 0) for i in items), "n_positive": sum(1 for i in items if (i["unrealized_pnl_cny"] or 0) > 0), "n_negative": sum(1 for i in items if (i["unrealized_pnl_cny"] or 0) < 0), "n_frozen": sum(1 for i in items if i["is_frozen"]), "n_stale": sum(1 for i in items if i["valuation_status"] in ("STALE_PRICE", "MISSING_PRICE"))},
    }, source="DEMO synthetic positions")


def list_orders(ctx: Any, *, account_id: str | None = None, status: str | None = None, side: str | None = None, symbol: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-trading_date", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    from quantlab.web.services.paper import _map_order

    items = []
    for o in _ORDERS:
        if account_id and o["account_id"] != account_id:
            continue
        if status and o["status"] != status:
            continue
        if side and o["side"] != side:
            continue
        if symbol and o["symbol"] != symbol:
            continue
        if start and o["trading_date"] < start:
            continue
        if end and o["trading_date"] > end:
            continue
        if q and q.lower() not in f"{o['order_id']} {o['symbol']} {o['account_id']} {o['prediction_id']}".lower():
            continue
        items.append(_map_order(o, "DEMO"))
    try:
        items = sort_items(items, sort, {"trading_date": "trading_date", "order_id": "order_id", "account_id": "account_id", "status": "status", "requested_quantity": "requested_quantity", "filled_quantity": "filled_quantity", "symbol": "symbol", "target_weight": "target_weight"}, "-trading_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    sc: dict[str, int] = {}
    for o in _ORDERS:
        sc[o["status"]] = sc.get(o["status"], 0) + 1
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"account_id": account_id, "status": status, "side": side, "symbol": symbol, "start": start, "end": end, "q": q}, "sort": sort, "status_counts": sc, "note": "DEMO synthetic simulation orders only"}, source="DEMO synthetic orders")


def get_order(ctx: Any, order_id: str) -> dict[str, Any] | None:
    from quantlab.web.services.paper import _map_order, _map_trade

    o = next((x for x in _ORDERS if x["order_id"] == order_id), None)
    if o is None:
        return None
    order = _map_order(o, "DEMO")
    meta = demo_stock_meta().get(order["symbol"], {})
    order.update({"symbol_name": meta.get("name"), "industry": meta.get("industry")})
    events = [
        {"event_id": 1, "ts": o["submitted_at"], "event_type": "CREATED", "detail": {"quantity": o["requested_quantity"], "side": o["side"], "symbol": o["symbol"]}},
        {"event_id": 2, "ts": o["updated_at"], "event_type": o["status"], "detail": {"filled_quantity": o["filled_quantity"], "reject_reason": o["reject_reason"]}},
    ]
    trades = [_map_trade(t, "DEMO") for t in _TRADES if t["order_id"] == order_id]
    signal = {"prediction_id": o["prediction_id"], "strategy_id": _ACCOUNT_META[o["account_id"]]["strategy_id"], "strategy_version": "demo-1.0.0", "signal_date": o["trading_date"], "target_execution_date": o["trading_date"], "target_execution_time": o["target_execution_time"], "data_version": "demo_dv_synthetic_v1", "mode": "DEMO", "source": "DEMO", "content_hash": "demo_hash", "frozen_at": o["submitted_at"], "target_weight_for_symbol": clean_number(o["target_weight"]), "provenance": "SYNTHETIC_DEMO", "lifecycle_status": "EVALUATED"}
    return _env(ctx, {"available": True, "order": order, "events": events, "trades": trades, "signal": signal, "timeline": [{"ts": e["ts"], "event": e["event_type"], "detail": e["detail"], "source": "order_events"} for e in events]}, source="DEMO synthetic order", as_of=o["trading_date"])


def list_trades(ctx: Any, *, account_id: str | None = None, side: str | None = None, symbol: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-trading_date", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    from quantlab.web.services.paper import _map_trade

    items = []
    for t in _TRADES:
        if account_id and t["account_id"] != account_id:
            continue
        if side and t["side"] != side:
            continue
        if symbol and t["symbol"] != symbol:
            continue
        if start and t["trading_date"] < start:
            continue
        if end and t["trading_date"] > end:
            continue
        if q and q.lower() not in f"{t['trade_id']} {t['order_id']} {t['symbol']} {t['account_id']}".lower():
            continue
        m = _map_trade(t, "DEMO")
        if m.get("reference_price_cny") is None:
            side = str(t.get("side") or "BUY").upper()
            eff = float(t.get("price") or 0.0)
            ref = round(eff / 1.0005, 4) if side == "BUY" else round(eff / 0.9995, 4)
            qty = int(t.get("quantity") or 0)
            m["reference_price_cny"] = ref
            m["execution_price_cny"] = ref
            m["execution_notional_cny"] = round(ref * qty, 2)
            m["effective_price_cny"] = eff
            m["effective_notional_cny"] = float(t.get("notional") or 0.0)
            m["total_execution_cost_cny"] = round(float(t.get("total_cost") or 0.0) + float(t.get("slippage_cost") or 0.0), 2)
            m["execution_model_version"] = "THEORETICAL_OPEN_V2 (DEMO synthetic)"
            m["fee_basis"] = "DEMO synthetic"
        items.append(m)
    try:
        items = sort_items(items, sort, {"trading_date": "trading_date", "trade_id": "trade_id", "account_id": "account_id", "notional_cny": "notional_cny", "total_cost_cny": "total_cost_cny", "quantity": "quantity", "symbol": "symbol"}, "-trading_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {
        "available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page,
        "filters": {"account_id": account_id, "side": side, "symbol": symbol, "start": start, "end": end, "q": q}, "sort": sort,
        "summary": {"n_trades": len(_TRADES), "total_quantity": sum(t["quantity"] for t in _TRADES), "total_notional_cny": sum(float(t["notional"]) for t in _TRADES), "total_commission_cny": sum(float(t["commission"]) for t in _TRADES), "total_stamp_duty_cny": sum(float(t["stamp_duty"]) for t in _TRADES), "total_transfer_fee_cny": sum(float(t["transfer_fee"]) for t in _TRADES), "total_cost_cny": sum(float(t["total_cost"]) for t in _TRADES), "total_slippage_cost_cny": sum(float(t["slippage_cost"]) for t in _TRADES)},
        "note": "DEMO synthetic fills; no broker",
    }, source="DEMO synthetic trades")


def list_ledger(ctx: Any, *, account_id: str | None = None, event_type: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-trading_date", limit: int = 50, offset: int = 0, include_reconciliation: bool = True) -> dict[str, Any]:
    from quantlab.web.services.paper import _map_ledger

    items = []
    for led in _LEDGER:
        if account_id and led["account_id"] != account_id:
            continue
        if event_type and led["event_type"] != event_type:
            continue
        if start and led["trading_date"] < start:
            continue
        if end and led["trading_date"] > end:
            continue
        if q and q.lower() not in f"{led['event_id']} {led['event_type']} {led['symbol']} {led['order_id']}".lower():
            continue
        items.append(_map_ledger(led, "DEMO"))
    try:
        items = sort_items(items, sort, {"trading_date": "trading_date", "recorded_at": "recorded_at", "account_id": "account_id", "event_type": "event_type", "amount": "amount_cny"}, "-trading_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    et: dict[str, int] = {}
    for led in _LEDGER:
        et[led["event_type"]] = et.get(led["event_type"], 0) + 1
    recon = [{"account_id": "D001", "ok": True, "status": "DEMO_SYNTHETIC", "checks": [{"name": "demo", "ok": True, "note": "synthetic ledger"}]}, {"account_id": "D002", "ok": True, "status": "DEMO_SYNTHETIC", "checks": [{"name": "demo", "ok": True, "note": "synthetic ledger"}]}]
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"account_id": account_id, "event_type": event_type, "start": start, "end": end, "q": q}, "sort": sort, "event_types": dict(sorted(et.items())), "reconciliation": recon if include_reconciliation else []}, source="DEMO synthetic ledger")


def _demo_risk_payload(aid: str) -> dict[str, Any]:
    pts = _ACCOUNT_CURVES.get(aid)
    if not pts:
        return {"trading_date": DATES[-1], "metrics": {}, "alerts": []}
    last = pts[-1]
    mdd = min(p["drawdown"] for p in pts)
    metrics = {
        "account_id": aid, "trading_date": DATES[-1], "total_equity": last["total_equity"], "daily_return": last["daily_return"],
        "cumulative_return": last["cumulative_return"], "current_drawdown": last["drawdown"], "max_drawdown": mdd,
        "annualized_sharpe": None, "rolling_vol_20d_annualized": None, "rolling_vol_status": "INSUFFICIENT_HISTORY",
        "cash_ratio": round(last["available_cash"] / last["total_equity"], 4), "gross_exposure": round(last["market_value"] / last["total_equity"], 4),
        "max_single_name_weight": 0.18 if aid == "D001" else 0.22, "position_count": 8 if aid == "D001" else 8,
        "industry_exposure": {"liquidity": 0.28, "food_beverage": 0.22, "semiconductor": 0.15, "other": 0.35} if aid == "D001" else {"liquidity": 0.2, "auto": 0.15, "software": 0.18, "other": 0.47},
        "liquidity_exposure": {"UNKNOWN": 0.0, "high": 0.4, "mid": 0.35, "low": 0.25}, "frozen_cash": 0.0, "suspended_exposure": 0.0,
        "stale_valuation_count": 1 if aid == "D002" else 0, "stale_valuation_ratio": 0.0 if aid == "D001" else 0.12,
        "turnover": 0.42 if aid == "D001" else 0.31, "transaction_cost_today": 12.5,
        "note": "DEMO synthetic metrics; annualized metrics N/A (INSUFFICIENT_HISTORY)",
    }
    return {"trading_date": DATES[-1], "metrics": metrics, "alerts": [a for a in _demo_alerts() if a["account_id"] == aid]}


def _demo_alerts() -> list[dict[str, Any]]:
    return [{
        "alert_id": "demo_alert_1", "account_id": "D002", "trading_date": DATES[-1], "rule_id": "max_single_name_weight",
        "severity": "WARNING", "metric": "max_single_name_weight", "value": 0.22, "threshold": 0.2,
        "message": "DEMO: max_single_name_weight=0.22 exceeds 0.20 threshold", "action_taken": "recorded_alert_only_no_behaviour_change",
        "created_at": f"{DATES[-1]}T07:00:00Z",
    }]


def risk(ctx: Any, *, account_id: str | None = None, start: str | None = None, end: str | None = None, limit: int = 100, offset: int = 0, latest_only: bool = False) -> dict[str, Any]:
    items = []
    for aid in ("D001", "D002"):
        if account_id and aid != account_id:
            continue
        pl = _demo_risk_payload(aid)
        item = {"account_id": aid, "trading_date": DATES[-1], "metrics": pl["metrics"], "alerts": pl["alerts"], "n_alerts": len(pl["alerts"]), "rules_version": "demo", "layer": "DEMO", "unavailable_fields": [k for k, v in pl["metrics"].items() if v is None]}
        if start and item["trading_date"] < start:
            continue
        if end and item["trading_date"] > end:
            continue
        items.append(item)
    page_items, page = paginate(items, limit, offset)
    alerts = [a for a in _demo_alerts() if not account_id or a["account_id"] == account_id]
    return _env(ctx, {
        "available": True, "items": page_items, "n_items": len(page_items), "total": len(items), "page": page, "alerts": alerts, "n_alerts": len(alerts),
        "accounts": [{"account_id": aid, "strategy_id": _ACCOUNT_META[aid]["strategy_id"], "account_type": _ACCOUNT_META[aid]["account_type"], "status": "ACTIVE"} for aid in ("D001", "D002", "B901", "B902")],
        "filters": {"account_id": account_id, "start": start, "end": end, "latest_only": latest_only},
        "methodology": {"annualization": "DEMO: annualized metrics N/A", "note": "SYNTHETIC DEMO risk metrics"},
    }, source="DEMO synthetic risk")


def attribution(ctx: Any, *, account_id: str | None = None, date: str | None = None, limit: int = 30, offset: int = 0) -> dict[str, Any]:
    aid = account_id or "D001"
    if aid not in _ACCOUNT_CURVES:
        aid = "D001"
    pts = _ACCOUNT_CURVES[aid]
    history = []
    for p in pts[-6:]:
        pnl = p["daily_pnl"]
        history.append({"trading_date": p["trading_date"], "actual_daily_pnl": pnl, "market_return_contribution": round(pnl * 0.3, 2), "security_selection": round(pnl * 0.55, 2), "corporate_action": 0.0, "transaction_cost": -12.5, "slippage": 0.0, "delisting_loss": 0.0, "residual": round(pnl - pnl * 0.85 + 12.5, 4), "status": "DEMO_SYNTHETIC", "cash_drag_vs_benchmark": -8.2})
    last = history[-1]
    syms = STOCKS[:4]
    per_symbol = []
    for i, (sym, name, _exch, _board, ind) in enumerate(syms):
        c = round(last["actual_daily_pnl"] * [0.4, 0.25, -0.2, 0.15][i], 2)
        per_symbol.append({"symbol": sym, "name": name, "industry": ind, "prev_quantity": 1000 + i * 100, "end_quantity": 1000 + i * 100, "price_pnl": c, "overnight_pnl": round(c * 0.6, 2), "intraday_pnl": round(c * 0.4, 2), "fees": 0.0, "slippage": 0.0, "corporate_action": 0.0, "delisting": 0.0, "total_contribution": c})
    ind_tot: dict[str, float] = {}
    for r in per_symbol:
        ind_tot[r["industry"]] = round(ind_tot.get(r["industry"], 0.0) + (r["total_contribution"] or 0.0), 2)
    demo_pnl = round(float(last["actual_daily_pnl"]), 2)
    demo_commission = -12.5
    demo_overnight = round(demo_pnl * 0.4, 2)
    demo_intraday = round(demo_pnl - demo_commission - demo_overnight, 2)
    demo_residual = round(demo_pnl - (demo_overnight + demo_intraday + demo_commission), 2)
    demo_bm_ret = 0.0012
    demo_abs_ret = round(demo_pnl / 1_000_000, 8)
    latest = {
        "account_id": aid, "trading_date": last["trading_date"], "status": "DEMO_SYNTHETIC", "schema": "demo.attribution.v1",
        "actual_daily_pnl_cny": demo_pnl, "residual_cny": demo_residual,
        "components": {
            "stock_selection_cny": last["security_selection"], "market_return_cny": last["market_return_contribution"], "fees_cny": demo_commission, "slippage_cny": 0.0, "corporate_action_cny": 0.0, "delisting_cny": 0.0, "residual_cny": demo_residual,
            "overnight_pnl_cny": demo_overnight, "intraday_market_pnl_cny": demo_intraday,
            "commission_cny": demo_commission, "stamp_duty_cny": 0.0, "transfer_fee_cny": 0.0, "market_impact_cny": 0.0,
        },
        "benchmark_relative_view": {"benchmark_status": "SYNTHETIC_DEMO", "benchmark_interval": "synthetic_demo", "benchmark_return": demo_bm_ret, "absolute_return": demo_abs_ret, "arithmetic_excess_return": round(demo_abs_ret - demo_bm_ret, 8), "geometric_relative_return": round((1 + demo_abs_ret) / (1 + demo_bm_ret) - 1, 8), "not_added_to_daily_pnl": True, "note": "DEMO synthetic"},
        "availability": {"status": "DEMO_SYNTHETIC", "note": "DEMO synthetic attribution"},
        "derived_read_only": True, "origin": "DEMO_SYNTHETIC", "first_day_open_build": False,
        "non_additive": {"cash_drag_cny": -8.2, "overnight_pnl_cny": demo_overnight, "intraday_pnl_cny": demo_intraday, "benchmark_return": demo_bm_ret, "gross_exposure_prev": 0.94, "cash_weight_prev": 0.06, "unfilled_order_opportunity_pnl_cny": 0.0, "stale_or_suspended_position_pnl_cny": 0.0},
        "per_symbol": per_symbol,
        "industry_contribution": [{"industry": k, "contribution_cny": v, "basis": "DEMO synthetic"} for k, v in sorted(ind_tot.items(), key=lambda kv: -kv[1])],
        "top_contributors": sorted([{"symbol": r["symbol"], "name": r["name"], "industry": r["industry"], "contribution_cny": r["total_contribution"]} for r in per_symbol], key=lambda x: -(x["contribution_cny"] or 0))[:2],
        "top_detractors": sorted([{"symbol": r["symbol"], "name": r["name"], "industry": r["industry"], "contribution_cny": r["total_contribution"]} for r in per_symbol], key=lambda x: (x["contribution_cny"] or 0))[:2],
        "reconciliation": {"matches_actual_daily_pnl": abs(demo_overnight + demo_intraday + demo_commission + demo_residual - demo_pnl) <= 0.01, "note": "DEMO synthetic additive components"}, "unfilled_orders": [], "anomalies": [], "note": "DEMO SYNTHETIC attribution — not real PnL decomposition",
    }
    page_items, page = paginate(history, limit, offset)
    return _env(ctx, {
        "available": True, "accounts": [{"account_id": aid, "strategy_id": _ACCOUNT_META[aid]["strategy_id"], "account_type": _ACCOUNT_META[aid]["account_type"], "status": "ACTIVE"} for aid in ("D001", "D002")],
        "account_id": aid, "date": date, "available_dates": [h["trading_date"] for h in history][::-1], "latest": latest,
        "items": page_items, "history": history, "n_items": len(page_items), "total": len(history), "page": page,
        "filters": {"account_id": aid, "date": date},
        "caveats": ["DEMO synthetic data", "industry aggregation not PIT", "cash drag / overnight-intraday are separate views"],
    }, source="DEMO synthetic attribution")


def performance(ctx: Any, account_id: str, *, start: str | None = None, end: str | None = None, range_: str | None = None, benchmark: bool = True) -> dict[str, Any] | None:
    if account_id not in _ACCOUNT_CURVES:
        return None
    pts = _ACCOUNT_CURVES[account_id]
    if start:
        pts = [p for p in pts if p["trading_date"] >= start]
    if end:
        pts = [p for p in pts if p["trading_date"] <= end]
    bench = {p["trading_date"]: p["nav"] for p in _ACCOUNT_CURVES["B902"]}
    out = []
    for p in pts:
        out.append({
            "trading_date": p["trading_date"], "nav": p["nav"], "total_equity_cny": p["total_equity"], "available_cash_cny": p["available_cash"],
            "market_value_cny": p["market_value"], "daily_return": p["daily_return"], "daily_pnl_cny": p["daily_pnl"],
            "cumulative_return": p["cumulative_return"], "drawdown": p["drawdown"], "benchmark_nav": bench.get(p["trading_date"]),
        })
    return _env(ctx, {
        "available": True, "account_id": account_id, "strategy_id": _ACCOUNT_META[account_id]["strategy_id"],
        "account_type": _ACCOUNT_META[account_id]["account_type"], "status": "ACTIVE", "benchmark_id": "000905",
        "points": out, "n_points": len(out), "start_date": out[0]["trading_date"] if out else None, "end_date": out[-1]["trading_date"] if out else None,
        "filters": {"start": start, "end": end, "range": range_}, "layer": "DEMO",
        "note": "DEMO synthetic NAV series; benchmark_nav = synthetic CSI500 series",
    }, source="DEMO synthetic performance", as_of=out[-1]["trading_date"] if out else None)


# ------------------------------------------------------------ forward demo

_DEMO_OBS = [
    {"observation_id": "demo_obs_0001", "strategy_id": "demo_momentum_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-15", "target_execution_date": "2026-12-16", "target_execution_time": "2026-12-16T01:30:00Z", "data_cutoff": "2026-12-15", "generated_at": "2026-12-15T07:05:00Z", "data_available_at": "2026-12-15T07:00:00Z", "persistence_confirmed_at": "2026-12-15T07:05:02Z", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED", "proof_grade": "PERSISTENCE_CONFIRMED_V3", "content_hash": "demo_hash_0001", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "EVALUATED", "realized_return": 0.0123, "evaluated_at": "2026-12-17T07:10:00Z", "insufficient_reason": None},
    {"observation_id": "demo_obs_0002", "strategy_id": "demo_low_vol_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-15", "target_execution_date": "2026-12-16", "target_execution_time": "2026-12-16T01:30:00Z", "data_cutoff": "2026-12-15", "generated_at": "2026-12-15T07:06:00Z", "data_available_at": "2026-12-15T07:00:00Z", "persistence_confirmed_at": "2026-12-15T07:06:02Z", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "EVALUATED", "proof_grade": "PERSISTENCE_CONFIRMED_V3", "content_hash": "demo_hash_0002", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "EVALUATED", "realized_return": -0.0041, "evaluated_at": "2026-12-17T07:11:00Z", "insufficient_reason": None},
    {"observation_id": "demo_obs_0003", "strategy_id": "demo_momentum_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-28", "target_execution_date": "2026-12-29", "target_execution_time": "2026-12-29T01:30:00Z", "data_cutoff": "2026-12-28", "generated_at": "2026-12-28T07:05:00Z", "data_available_at": "2026-12-28T07:00:00Z", "persistence_confirmed_at": "2026-12-28T07:05:02Z", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "PENDING", "proof_grade": "PERSISTENCE_CONFIRMED_V3", "content_hash": "demo_hash_0003", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "PENDING", "realized_return": None, "evaluated_at": None, "insufficient_reason": None},
    {"observation_id": "demo_obs_0004", "strategy_id": "demo_low_vol_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-29", "target_execution_date": "2026-12-30", "target_execution_time": "2026-12-30T01:30:00Z", "data_cutoff": "2026-12-29", "generated_at": "2026-12-29T07:05:00Z", "data_available_at": "2026-12-29T07:00:00Z", "persistence_confirmed_at": "2026-12-29T07:05:02Z", "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "WAITING_FOR_DATA", "proof_grade": "PERSISTENCE_CONFIRMED_V3", "content_hash": "demo_hash_0004", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "WAITING_FOR_DATA", "realized_return": None, "evaluated_at": None, "insufficient_reason": "DEMO: waiting for target-day data"},
    {"observation_id": "demo_obs_0005", "strategy_id": "demo_momentum_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-22", "target_execution_date": "2026-12-23", "target_execution_time": "2026-12-23T01:30:00Z", "data_cutoff": "2026-12-22", "generated_at": "2026-12-22T07:05:00Z", "data_available_at": "2026-12-22T07:00:00Z", "persistence_confirmed_at": None, "provenance": "TRUE_PROSPECTIVE", "lifecycle_status": "FAILED", "proof_grade": "LEGACY_V2", "content_hash": "demo_hash_0005", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "FAILED", "realized_return": None, "evaluated_at": "2026-12-24T07:10:00Z", "insufficient_reason": "DEMO: simulated evaluation failure"},
    {"observation_id": "demo_obs_0006", "strategy_id": "demo_low_vol_top10", "strategy_version": "demo-1.0.0", "signal_date": "2026-12-08", "target_execution_date": "2026-12-09", "target_execution_time": "2026-12-09T01:30:00Z", "data_cutoff": "2026-12-08", "generated_at": "2026-12-09T07:05:00Z", "data_available_at": "2026-12-08T07:00:00Z", "persistence_confirmed_at": None, "provenance": "BACKFILLED", "lifecycle_status": "INSUFFICIENT_DATA", "proof_grade": "LEGACY_V1", "content_hash": "demo_hash_0006", "source_data_hash": "demo_dv_synthetic_v1", "source_code_hash": "demo_code", "evaluation_status": "INSUFFICIENT_DATA", "realized_return": None, "evaluated_at": "2026-12-10T07:10:00Z", "insufficient_reason": "DEMO: legacy backfilled insufficient data"},
]


def forward_summary(ctx: Any) -> dict[str, Any]:
    true_obs = [o for o in _DEMO_OBS if o["provenance"] == "TRUE_PROSPECTIVE"]
    signal_days = sorted({o["signal_date"] for o in true_obs})
    valid = [o for o in _DEMO_OBS if o["provenance"] == "TRUE_PROSPECTIVE" and o["evaluation_status"] == "EVALUATED" and o["realized_return"] is not None]
    metrics = {
        "true_predictions": len(true_obs), "predictions_total": len(_DEMO_OBS), "true_prospective": len(true_obs), "backfilled": 1, "inconclusive": 0, "invalid": 0,
        "valid_evaluations": len(valid), "valid_realized_returns": len(valid), "evaluation_records": 6, "legacy_insufficient_data_evaluations": 1,
        "independent_observation_days": len(signal_days), "independent_target_days": len({o["target_execution_date"] for o in true_obs}),
        "pending": 1, "waiting_for_data": 1, "missed": 0, "failed": 1, "insufficient_data": 1, "duplicate_conflicts": 0,
        "earliest_real_observation_date": signal_days[0], "latest_prediction_date": "2026-12-29", "latest_signal_date": "2026-12-29",
        "earliest_target_execution_date": min(o["target_execution_date"] for o in true_obs), "latest_target_execution_date": max(o["target_execution_date"] for o in true_obs),
        "latest_evaluation_state_by_strategy": {"demo_momentum_top10": "PENDING", "demo_low_vol_top10": "WAITING_FOR_DATA"},
        "proof_grade_counts": {"PERSISTENCE_CONFIRMED_V3": 4, "LEGACY_V2": 1, "LEGACY_V1": 1},
        "by_provenance": {"TRUE_PROSPECTIVE": 5, "BACKFILLED": 1}, "by_lifecycle": {"EVALUATED": 2, "PENDING": 1, "WAITING_FOR_DATA": 1, "FAILED": 1, "INSUFFICIENT_DATA": 1},
        "by_strategy": {"demo_momentum_top10": 3, "demo_low_vol_top10": 3},
        "annualized_metrics_available": False, "annualized_metrics_note": "DEMO: sample insufficient for annualized Sharpe/significance",
    }
    return _env(ctx, {
        "available": True, "metrics": metrics,
        "strategies": [
            {"strategy_id": "demo_momentum_top10", "strategy_version": "demo-1.0.0", "content_hash": "demo_hash_s1", "registered_at": "2026-12-08T01:00:00Z", "title": "DEMO momentum top10", "kind": "demo", "factor_expression": "demo_momentum", "n_observations": 3},
            {"strategy_id": "demo_low_vol_top10", "strategy_version": "demo-1.0.0", "content_hash": "demo_hash_s2", "registered_at": "2026-12-08T01:00:00Z", "title": "DEMO low volatility top10", "kind": "demo", "factor_expression": "demo_low_vol", "n_observations": 3},
        ],
        "separation": {"signal_observation": {"source": "DEMO", "count": len(_DEMO_OBS), "description": "DEMO synthetic observation ledger"}, "continuous_paper_account": {"source": "DEMO", "description": "DEMO accounts D001/D002 are synthetic portfolios, never forward evidence"}, "proof_versions": {"LEGACY_V1": "demo", "LEGACY_V2": "demo", "PERSISTENCE_CONFIRMED_V3": "demo"}, "v1_v2_v3_counts": metrics["proof_grade_counts"]},
        "evaluation_policy": {"valid_realized_return_requires": ["TRUE_PROSPECTIVE", "EVALUATED", "finite return", "no duplicates"], "legacy_insufficient_data_excluded": True, "backfilled_excluded_from_forward_evidence": True},
    }, source="DEMO synthetic forward ledger", as_of="2026-12-29")


def forward_observations(ctx: Any, *, provenance: str | None = None, strategy_id: str | None = None, status: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-target_execution_date", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    items = []
    for o in _DEMO_OBS:
        if provenance and o["provenance"] != provenance:
            continue
        if strategy_id and o["strategy_id"] != strategy_id:
            continue
        if status and o["evaluation_status"] != status and o["lifecycle_status"] != status:
            continue
        if start and o["signal_date"] < start:
            continue
        if end and o["target_execution_date"] > end:
            continue
        if q and q.lower() not in f"{o['observation_id']} {o['strategy_id']} {o['provenance']} {o['evaluation_status']}".lower():
            continue
        row = dict(o)
        row.update({"data_layer": "FORWARD_OBSERVATION", "is_true_prospective": o["provenance"] == "TRUE_PROSPECTIVE", "raw_evaluation_status": o["evaluation_status"]})
        items.append(row)
    try:
        items = sort_items(items, sort, {"signal_date": "signal_date", "target_execution_date": "target_execution_date", "strategy_id": "strategy_id", "provenance": "provenance", "evaluation_status": "evaluation_status", "generated_at": "generated_at", "realized_return": "realized_return"}, "-target_execution_date")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"provenance": provenance, "strategy_id": strategy_id, "status": status, "start": start, "end": end, "q": q}, "sort": sort, "data_layer": "FORWARD_OBSERVATION"}, source="DEMO synthetic forward ledger")


def forward_observation_detail(ctx: Any, observation_id: str) -> dict[str, Any] | None:
    o = next((x for x in _DEMO_OBS if x["observation_id"] == observation_id), None)
    if o is None:
        return None
    row = dict(o)
    row.update({
        "data_layer": "FORWARD_OBSERVATION", "is_true_prospective": o["provenance"] == "TRUE_PROSPECTIVE", "raw_evaluation_status": o["evaluation_status"],
        "timeline": [
            {"key": "data_available", "label": "Data Available", "at": o["data_available_at"], "status": "DONE"},
            {"key": "signal_computed", "label": "Signal Computed", "at": o["generated_at"], "status": "DONE"},
            {"key": "prediction_persisted", "label": "Prediction Persisted", "at": o["persistence_confirmed_at"], "status": "DONE" if o["persistence_confirmed_at"] else "LEGACY_V1"},
            {"key": "target_open", "label": "Target Open", "at": o["target_execution_time"], "status": "SCHEDULED"},
            {"key": "evaluation_matured", "label": "Evaluation Matured", "at": o["evaluated_at"], "status": "DONE" if o["evaluated_at"] else "WAITING"},
            {"key": "evaluated", "label": "Evaluated", "at": o["evaluated_at"] if o["evaluation_status"] == "EVALUATED" else None, "status": "DONE" if o["evaluation_status"] == "EVALUATED" else o["evaluation_status"]},
        ],
        "events": [{"ts": o["generated_at"], "event": "demo_prediction_written", "detail": {"demo": True}}, {"ts": o["evaluated_at"], "event": "demo_evaluated", "detail": {"status": o["evaluation_status"]}} if o["evaluated_at"] else {"ts": o["generated_at"], "event": "demo_pending", "detail": {}}],
        "strategy": {"strategy_id": o["strategy_id"], "strategy_version": "demo-1.0.0", "content_hash": "demo_hash", "registered_at": "2026-12-08T01:00:00Z", "title": f"DEMO {o['strategy_id']}", "kind": "demo", "factor_expression": "demo_factor", "selection": "DEMO synthetic selection", "universe_definition": {"demo": True}, "evaluation_protocol": {"entry": "next open", "exit": "next open", "demo": True}, "strategy_content_hash": "demo_hash"},
        "note": "DEMO synthetic observation — not real forward evidence",
    })
    return _env(ctx, {"available": True, "observation": row}, source="DEMO synthetic forward ledger", as_of=o["signal_date"])


def forward_performance(ctx: Any) -> dict[str, Any]:
    daily = [{"date": "2026-12-15", "true_prospective": 2, "backfilled": 0, "total": 2}, {"date": "2026-12-22", "true_prospective": 1, "backfilled": 0, "total": 1}, {"date": "2026-12-28", "true_prospective": 1, "backfilled": 0, "total": 1}, {"date": "2026-12-29", "true_prospective": 1, "backfilled": 0, "total": 1}]
    cum = [{"date": "2026-12-16", "cumulative_valid_observations": 0, "n_valid_today": 0}, {"date": "2026-12-17", "cumulative_valid_observations": 2, "n_valid_today": 2}, {"date": "2026-12-23", "cumulative_valid_observations": 2, "n_valid_today": 0}, {"date": "2026-12-29", "cumulative_valid_observations": 2, "n_valid_today": 0}]
    curve = [{"date": "2026-12-17", "observation_id": "demo_obs_0001", "strategy_id": "demo_momentum_top10", "realized_return": 0.0123, "cumulative_mean_return": 0.0123}, {"date": "2026-12-17", "observation_id": "demo_obs_0002", "strategy_id": "demo_low_vol_top10", "realized_return": -0.0041, "cumulative_mean_return": 0.0041}]
    rng = _rng(77)
    ic = [{"date": DATES[i], "rank_ic": round(0.03 + rng.uniform(-0.04, 0.04), 4), "rolling_20": round(0.02 + rng.uniform(-0.02, 0.02), 4)} for i in range(len(DATES))]
    decay = [{"horizon": h, "rank_ic": round(0.035 / (1 + 0.15 * h), 4)} for h in (1, 2, 3, 5, 10, 20)]
    hit = [{"date": DATES[i], "hit_rate": round(0.5 + rng.uniform(-0.08, 0.12), 3)} for i in range(4, len(DATES))]
    stability = [{"date": DATES[i], "rank_stability": round(0.62 + rng.uniform(-0.06, 0.06), 3)} for i in range(3, len(DATES))]
    dist = [{"observation_id": o["observation_id"], "strategy_id": o["strategy_id"], "realized_return": o["realized_return"]} for o in _DEMO_OBS if o["realized_return"] is not None]
    return _env(ctx, {
        "available": True,
        "series": {"daily_new_predictions": daily, "cumulative_valid_observations": cum, "forward_return_curve": curve, "prediction_return_distribution": dist, "rolling_rank_ic": ic, "ic_decay": decay, "hit_rate": hit, "signal_stability": stability},
        "cross_section": {"available": True, "reason": None, "rolling_rank_ic": ic, "ic_decay": decay, "hit_rate": hit, "signal_stability": stability, "min_independent_days_required": 20, "current_independent_days": 3, "note": "DEMO synthetic cross-section series, sample insufficient for inference"},
        "n_valid_realized_returns": 2,
        "note": "DEMO synthetic forward performance series — not real data",
    }, source="DEMO synthetic forward performance")


# ------------------------------------------------------------ factors demo

def _demo_factor_bundle() -> dict[str, Any]:
    registry = [
        {"factor_id": "demo_momentum_20", "name": "demo_momentum_20", "display_name": "DEMO 20日动量", "description": "DEMO synthetic momentum factor", "category": "Momentum", "formula": "close_t / close_{t-20} - 1", "required_fields": ["close"], "parameters": {"window": 20}, "lookback": 21, "min_observations": 20, "direction": "higher_is_better", "frequency": "daily", "version": "demo-1.0.0", "author": "quantlab-demo", "source": "demo:synthetic", "hypothesis": "DEMO: past winners continue to outperform (synthetic).", "dependency": ["close"], "enabled": True, "implementation_hash": "demo_hash_mom", "data_availability": "available"},
        {"factor_id": "demo_reversal_10", "name": "demo_reversal_10", "display_name": "DEMO 10日反转", "description": "DEMO synthetic reversal factor", "category": "Reversal", "formula": "-(close_t / close_{t-10} - 1)", "required_fields": ["close"], "parameters": {"window": 10}, "lookback": 11, "min_observations": 10, "direction": "higher_is_better", "frequency": "daily", "version": "demo-1.0.0", "author": "quantlab-demo", "source": "demo:synthetic", "hypothesis": "DEMO: short-term losers rebound (synthetic).", "dependency": ["close"], "enabled": True, "implementation_hash": "demo_hash_rev", "data_availability": "available"},
        {"factor_id": "demo_low_vol_20", "name": "demo_low_vol_20", "display_name": "DEMO 20日低波动", "description": "DEMO synthetic low-volatility factor", "category": "Volatility", "formula": "-std(return, 20)", "required_fields": ["close"], "parameters": {"window": 20}, "lookback": 21, "min_observations": 20, "direction": "higher_is_better", "frequency": "daily", "version": "demo-1.0.0", "author": "quantlab-demo", "source": "demo:synthetic", "hypothesis": "DEMO: lower volatility earns higher risk-adjusted returns (synthetic).", "dependency": ["close"], "enabled": True, "implementation_hash": "demo_hash_vol", "data_availability": "available"},
        {"factor_id": "demo_amihud_20", "name": "demo_amihud_20", "display_name": "DEMO 20日Amihud非流动性", "description": "DEMO synthetic illiquidity factor", "category": "Liquidity", "formula": "mean(|r| / amount, 20) * 1e9", "required_fields": ["close", "amount"], "parameters": {"window": 20}, "lookback": 21, "min_observations": 20, "direction": "higher_is_better", "frequency": "daily", "version": "demo-1.0.0", "author": "quantlab-demo", "source": "demo:synthetic", "hypothesis": "DEMO: illiquid stocks require a premium (synthetic).", "dependency": ["close", "amount"], "enabled": True, "implementation_hash": "demo_hash_amihud", "data_availability": "available"},
        {"factor_id": "demo_small_cap", "name": "demo_small_cap", "display_name": "DEMO 小市值", "description": "DEMO synthetic size factor", "category": "Size", "formula": "-log(market_cap)", "required_fields": ["float_shares", "close"], "parameters": {}, "lookback": 1, "min_observations": 1, "direction": "higher_is_better", "frequency": "daily", "version": "demo-1.0.0", "author": "quantlab-demo", "source": "demo:synthetic", "hypothesis": "DEMO: smaller companies earn a size premium (synthetic).", "dependency": ["float_shares", "close"], "enabled": True, "implementation_hash": "demo_hash_size", "data_availability": "available"},
    ]
    rng = _rng(55)
    metrics = {}
    for i, r in enumerate(registry):
        fid = r["factor_id"]
        yearly = {str(y): round(0.03 * (1 if i % 2 == 0 else -1) + rng.uniform(-0.02, 0.02), 4) for y in range(2016, 2026)}
        metrics[fid] = {
            "factor": fid, "family": r["category"], "rank_ic_5d": round(0.035 - i * 0.01, 4), "rank_icir_5d": round(0.25 - i * 0.04, 4),
            "rank_ic_hac_t": round(4.2 - i * 0.8, 2), "rank_ic_hac_p": 0.001 * (i + 1), "q_value_bh_5d": 0.005 * (i + 1),
            "coverage": round(0.97 - i * 0.02, 4), "top_decile_turnover_weekly": round(0.55 + i * 0.03, 3), "bottom_decile_turnover_weekly": round(0.45 + i * 0.02, 3),
            "monotonicity": round(0.8 - i * 0.1, 2), "yearly_sign_consistency": round(0.9 - i * 0.1, 2), "top_minus_bottom_5d": round(0.004 - i * 0.001, 5),
            "quintile_mean_forward_returns_5d": [round(-0.001 + j * 0.0012 * (1 if i % 2 == 0 else -1), 5) for j in range(5)],
            "style_rank_corr": {"log_market_cap": round(-0.1 * i, 3), "volatility_20": round(0.2 - 0.05 * i, 3)},
            "industry_rank_r2": round(0.1 + 0.02 * i, 3), "incremental_ic_approx": round(0.004 / (i + 1), 5),
            "estimated_roundtrip_cost_bps": round(120 + i * 40, 2), "status": "valid" if i != 3 else "warning", "bias_audit_overall": "WARNING" if i != 4 else "FAIL",
            "eligible_for_formal_alpha": i != 4, "severely_biased": i == 4, "barred_reasons": ["DEMO: synthetic bias bar"] if i == 4 else [], "reasons": [],
            "bias_checks": {"look_ahead": "PASS", "survivorship": "PASS" if i != 4 else "FAIL", "execution": "PASS", "data_snooping": "WARNING"},
            "implementation_hash": r["implementation_hash"], "data_availability": "available", "yearly_rank_ic": yearly,
            "same_formula_window_group": [fid], "high_corr_pairs": [], "opposite_equivalent_pairs": [],
        }
    ids = [r["factor_id"] for r in registry]
    corr = {}
    for a in ids:
        corr[a] = {b: (1.0 if a == b else round(0.8 if (a, b) in (("demo_momentum_20", "demo_reversal_10"), ("demo_reversal_10", "demo_momentum_20")) else rng.uniform(-0.3, 0.5), 4)) for b in ids}
    detailed = {}
    for fid in ("demo_momentum_20", "demo_reversal_10"):
        monthly = {f"2025-{m:02d}": round(rng.uniform(-0.03, 0.05), 4) for m in range(1, 13)}
        detailed[fid] = {
            "factor_id": fid,
            "ic": {"by_horizon": {f"h{h}": {"horizon": h, "rank_ic": {"mean": round(0.04 / (1 + h * 0.1), 4), "t_stat": round(3.5 / (1 + h * 0.2), 2), "n_dates": 511, "positive_pct": 0.58, "monthly_mean": monthly if h == 5 else {}}} for h in (1, 5, 10, 20)}},
            "quantile": {"h5_g5": {"n_groups": 5, "horizon": 5, "monotonicity": 0.8, "top_minus_bottom": 0.004, "universe_mean_forward_return": 0.001, "long_only_top": {"cumulative_return": 0.12}, "groups": [{"group": g, "mean_forward_return": round(-0.001 + g * 0.001, 5), "win_rate": 0.52, "turnover": 0.4, "n_dates": 511} for g in range(1, 6)]}},
            "decay": {"horizons": [{"horizon": h, "rank_ic_mean": round(0.04 / (1 + h * 0.1), 4), "ic_mean": 0.03, "spread_top_minus_bottom": 0.002, "turnover_one_way": 0.5, "annualized_cost_drag": 0.1} for h in (1, 5, 10, 20)], "warning": ["DEMO synthetic decay"]},
            "turnover": {"annualized_turnover_est": 50.2, "mean_cost_drag_bps": 12.0},
        }
    screen = {"data_version": "demo_dv_synthetic_v1", "n_factors_registered": len(registry), "n_factors_computed": len(registry), "n_factors_valid_screening": len(registry) - 1, "notes": ["DEMO synthetic factor screening (not real research)"], "bias_audit": {"level_counts": {"WARNING": 4, "FAIL": 1}}}
    library = {fid: {"annualized_turnover": 50.2, "annualized_cost_drag": 0.12} for fid in ids}
    return {"registry": registry, "metrics": metrics, "corr_matrix": corr, "library": library, "screen": screen, "detailed": detailed, "research_data_version": "demo_dv_synthetic_v1", "screening_notes": screen["notes"], "bias_audit": screen["bias_audit"]}


def factor_bundle() -> dict[str, Any]:
    return _demo_factor_bundle()


def list_alphas(ctx: Any, *, q: str | None = None, status: str | None = None, family: str | None = None, sort: str = "alpha_id", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    rows = [
        {"alpha_id": "demo_alpha_pending", "version": 1, "name": "DEMO alpha without explicit primary signal", "family": "paired_comparison", "status": "RESEARCHED", "created_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z", "primary_signal_id": None, "primary_metric_selection": {"status": "PENDING_CONFIRMATION", "primary_signal_id": None, "primary_factor_id": None, "primary_metric": None, "primary_horizon": None, "reason": "no explicit primary_signal_id recorded; primary metric pending confirmation (never defaults to the first Rank IC metric)"}, "primary_metric_status": "PENDING_CONFIRMATION", "rank_ic": 0.031, "ic": None, "icir": 0.22, "hac_t": 3.1, "annual_return": 0.08, "sharpe": 0.6, "max_drawdown": -0.22, "turnover": 42.0, "cost": 0.03, "quality_gate": {"overall_status": "WARNING", "failed_checks": [], "inconclusive_checks": ["capacity"]}, "forward_validation": {"status": "NOT_VALIDATED", "true_prospective_count": 0}, "factor_expression": "demo_momentum_20 - demo_reversal_10", "economic_rationale": "DEMO synthetic candidate", "description": "DEMO synthetic alpha candidate", "research_source": "DEMO", "layer": "RESEARCH_EXPLORATORY", "events": []},
        {"alpha_id": "demo_alpha_confirmed", "version": 1, "name": "DEMO alpha with explicit primary signal", "family": "baseline", "status": "REJECTED", "created_at": "2026-12-18T00:00:00Z", "updated_at": "2026-12-18T00:00:00Z", "primary_signal_id": "demo_low_vol_20", "primary_metric_selection": {"status": "CONFIRMED", "primary_signal_id": "demo_low_vol_20", "primary_factor_id": "demo_low_vol_20", "primary_metric": "rank_ic_5d", "primary_horizon": 5, "reason": "explicit primary_signal_id"}, "primary_metric_status": "CONFIRMED", "rank_ic": 0.018, "ic": None, "icir": 0.11, "hac_t": 1.4, "annual_return": -0.05, "sharpe": -0.3, "max_drawdown": -0.31, "turnover": 30.0, "cost": 0.02, "quality_gate": {"overall_status": "PASS", "failed_checks": [], "inconclusive_checks": []}, "forward_validation": {"status": "NOT_VALIDATED", "true_prospective_count": 0}, "factor_expression": "demo_low_vol_20", "economic_rationale": "DEMO synthetic candidate", "description": "DEMO synthetic alpha candidate", "research_source": "DEMO", "layer": "RESEARCH_EXPLORATORY", "events": []},
    ]
    items = [r for r in rows if (not q or q.lower() in f"{r['alpha_id']} {r['name']} {r['family']}".lower()) and (not status or r["status"] == status) and (not family or r["family"] == family)]
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"q": q, "status": status, "family": family}, "sort": sort, "facets": {"statuses": {"REJECTED": 1, "RESEARCHED": 1}, "families": {"baseline": 1, "paired_comparison": 1}, "primary_metric_statuses": {"CONFIRMED": 1, "PENDING_CONFIRMATION": 1}}, "layer": "RESEARCH_EXPLORATORY", "note": "DEMO synthetic alpha candidates"}, source="DEMO synthetic alpha library")


# ----------------------------------------------------------- research demo

def demo_research_phase6(ctx: Any) -> dict[str, Any]:
    hyps = [
        {"hypothesis_id": "phase6_h_demo_momentum", "version": 1, "parent_hypothesis": None, "title": "DEMO: Momentum persists over 20 days", "status": "SUPPORTED", "source": "DEMO", "recorded_at": "2026-12-10T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z", "content_hash": "demo_h1", "payload_json": json.dumps({"economic_rationale": "DEMO synthetic rationale", "expected_direction": "POSITIVE", "alternative_explanations": ["DEMO alternative"], "acceptance_criteria": [{"metric": "rank_ic.hac_t", "op": ">", "value": 2.0}], "factor_definitions": [{"name": "demo_momentum_20"}], "experiment_budget": {"max_experiments": 10}})},
        {"hypothesis_id": "phase6_h_demo_reversal", "version": 1, "parent_hypothesis": None, "title": "DEMO: Short-term reversal survives costs", "status": "REJECTED", "source": "DEMO", "recorded_at": "2026-12-10T00:00:00Z", "updated_at": "2026-12-21T00:00:00Z", "content_hash": "demo_h2", "payload_json": json.dumps({"economic_rationale": "DEMO synthetic rationale", "expected_direction": "POSITIVE", "alternative_explanations": ["DEMO alternative"], "acceptance_criteria": [{"metric": "sharpe", "op": ">", "value": 0.0}], "factor_definitions": [{"name": "demo_reversal_10"}], "experiment_budget": {"max_experiments": 10}})},
        {"hypothesis_id": "phase6_h_demo_vol", "version": 1, "parent_hypothesis": None, "title": "DEMO: Low volatility premium", "status": "INCONCLUSIVE", "source": "DEMO", "recorded_at": "2026-12-12T00:00:00Z", "updated_at": "2026-12-22T00:00:00Z", "content_hash": "demo_h3", "payload_json": json.dumps({"economic_rationale": "DEMO synthetic rationale", "expected_direction": "POSITIVE", "factor_definitions": [{"name": "demo_low_vol_20"}]})},
        {"hypothesis_id": "phase6_h_demo_value", "version": 1, "parent_hypothesis": None, "title": "DEMO: Fundamental value premium (draft)", "status": "DRAFT", "source": "DEMO", "recorded_at": "2026-12-23T00:00:00Z", "updated_at": "2026-12-23T00:00:00Z", "content_hash": "demo_h4", "payload_json": json.dumps({"economic_rationale": "DEMO synthetic draft", "expected_direction": "POSITIVE"})},
    ]
    events = []
    for i, (h, ev) in enumerate([("phase6_h_demo_momentum", "proposed"), ("phase6_h_demo_momentum", "status:RUNNING->SUPPORTED"), ("phase6_h_demo_reversal", "proposed"), ("phase6_h_demo_reversal", "status:RUNNING->REJECTED")]):
        events.append({"id": i + 1, "hypothesis_id": h, "version": 1, "ts": f"2026-12-{10+i:02d}T00:00:00Z", "event": ev, "detail_json": "{}"})
    gaps = [
        {"gap_id": "demo_gap_1", "signature": "demo:data_quality:limit", "title": "DEMO: Historical limit prices unavailable", "description": "DEMO synthetic data-quality gap", "gap_type": "DATA_QUALITY_GAP", "source_research_ids_json": "[]", "source_paper_ids_json": "[]", "source_experiment_ids_json": "[]", "evidence_refs_json": "[]", "affected_factors_json": "[\"demo_momentum_20\"]", "possible_explanations_json": "[\"DEMO\"]", "required_data_json": "[\"limit_status\"]", "required_operators_json": "[]", "estimated_cost": "medium", "confidence": "0.8", "priority_score": "0.72", "priority_components_json": "{\"confidence\": 0.8}", "status": "OPEN", "resolution": None, "created_at": "2026-12-15T00:00:00Z", "updated_at": "2026-12-15T00:00:00Z"},
        {"gap_id": "demo_gap_2", "signature": "demo:replication:momentum", "title": "DEMO: Cross-market momentum divergence", "description": "DEMO synthetic replication gap", "gap_type": "REPLICATION_GAP", "source_research_ids_json": "[]", "source_paper_ids_json": "[\"demo_paper_momentum\"]", "source_experiment_ids_json": "[]", "evidence_refs_json": "[]", "affected_factors_json": "[\"demo_momentum_20\"]", "possible_explanations_json": "[\"DEMO\"]", "required_data_json": "[]", "required_operators_json": "[]", "estimated_cost": "low", "confidence": "0.7", "priority_score": "0.61", "priority_components_json": "{}", "status": "OPEN", "resolution": None, "created_at": "2026-12-16T00:00:00Z", "updated_at": "2026-12-16T00:00:00Z"},
    ]
    families = [{"family_id": "demo_round1", "description": "DEMO synthetic trial family", "trial_count": 4, "hypothesis_count": 3, "budget_limit": 20, "used": 4, "observed_intervals_json": "[\"DEMO\"]", "pre_registrations_json": "[]", "updated_at": "2026-12-24T00:00:00Z"}]
    trial_events = [
        {"event_id": "demo_te_1", "ts": "2026-12-10T00:00:00Z", "kind": "hypothesis_proposed", "hypothesis_id": "phase6_h_demo_momentum", "research_id": "phase6_demo_momentum", "family_id": "demo_round1", "payload_json": "{}"},
        {"event_id": "demo_te_2", "ts": "2026-12-20T00:00:00Z", "kind": "run", "hypothesis_id": "phase6_h_demo_momentum", "research_id": "phase6_demo_momentum", "family_id": "demo_round1", "payload_json": "{\"status\": \"SUPPORTED\"}"},
        {"event_id": "demo_te_3", "ts": "2026-12-21T00:00:00Z", "kind": "failure", "hypothesis_id": "phase6_h_demo_reversal", "research_id": "phase6_demo_reversal", "family_id": "demo_round1", "payload_json": "{\"reason\": \"DEMO synthetic failure\"}"},
        {"event_id": "demo_te_4", "ts": "2026-12-21T00:00:00Z", "kind": "conclusion_change", "hypothesis_id": "phase6_h_demo_reversal", "research_id": "phase6_demo_reversal", "family_id": "demo_round1", "payload_json": "{\"to\": \"REJECTED\"}"},
    ]
    critic = [
        {"review_id": "demo_crit_1", "stage": "pre", "target_id": "phase6_h_demo_momentum", "hypothesis_id": "phase6_h_demo_momentum", "research_id": None, "independent_context": 0, "reviewer": "demo_critic", "verdict": "PASS", "payload_json": "{\"checks\": [{\"id\": \"demo_check\", \"ok\": true}], \"summary\": \"DEMO pre-review pass\"}", "created_at": "2026-12-11T00:00:00Z"},
        {"review_id": "demo_crit_2", "stage": "post", "target_id": "phase6_h_demo_reversal", "hypothesis_id": "phase6_h_demo_reversal", "research_id": None, "independent_context": 0, "reviewer": "demo_critic", "verdict": "FAIL", "payload_json": "{\"checks\": [{\"id\": \"demo_check\", \"ok\": false}], \"summary\": \"DEMO post-review findings\"}", "created_at": "2026-12-22T00:00:00Z"},
    ]
    budgets = [{"scope": "demo", "scope_id": "demo_budget", "max_hypotheses": 10, "max_experiments": 20, "max_configs": 20, "used_hypotheses": 4, "used_experiments": 8, "used_configs": 8, "approved_by": "DEMO", "approved_at": "2026-12-08T00:00:00Z", "note": "DEMO synthetic budget"}]
    alphas = [{"alpha_id": "alpha_phase6_demo_momentum", "version": 1, "status": "RESEARCHED", "payload_json": "{}"}, {"alpha_id": "alpha_phase6_demo_reversal", "version": 1, "status": "REJECTED", "payload_json": "{}"}]
    return {"available": True, "hypotheses": hyps, "hypothesis_events": events, "gaps": gaps, "trial_families": families, "trial_events": trial_events, "critic_reviews": critic, "budgets": budgets, "alphas": alphas}


def demo_research_phase4(ctx: Any) -> dict[str, Any]:
    return {
        "available": True,
        "studies": [{"research_id": "study_demo_v1", "version": 1, "title": "DEMO V1 Agent Study — synthetic", "status": "REVIEWED", "research_stage": "EXPLORATORY", "current_plan_hash": "demo_plan", "data_version": "demo_dv_synthetic_v1", "created_at": "2026-12-10T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z"}],
        "runs": [{"run_id": "demo_run_v1_1", "research_id": "study_demo_v1", "status": "COMPLETED", "started_at": "2026-12-10T00:00:00Z", "finished_at": "2026-12-10T00:10:00Z", "elapsed_seconds": 600.0, "peak_memory_mb": 1024.0, "error": None, "data_version": "demo_dv_synthetic_v1"}, {"run_id": "demo_run_v1_2", "research_id": "study_demo_v1", "status": "FAILED", "started_at": "2026-12-11T00:00:00Z", "finished_at": "2026-12-11T00:01:00Z", "elapsed_seconds": 60.0, "peak_memory_mb": 512.0, "error": "DEMO synthetic failure", "data_version": "demo_dv_synthetic_v1"}],
        "reviews": [{"review_id": "review_demo_v1", "research_id": "study_demo_v1", "version": 1, "status": "reviewed", "reviewer_role": "Independent Reviewer", "independent_context": 1, "verdict": "SUPPORTED", "payload_json": "{\"summary\": \"DEMO synthetic independent review supports the study with caveats.\", \"anomalies_reviewed\": [\"DEMO anomaly\"]}", "created_at": "2026-12-20T00:00:00Z"}],
        "memory_items": [
            {"id": 1, "source_key": "demo:memory:1", "kind": "Conclusion", "title": "DEMO memory: synthetic factor failure", "question": "DEMO question?", "hypothesis": "DEMO hypothesis", "economic_rationale": "DEMO rationale", "data_used": "DEMO", "factors_json": "[\"demo_momentum_20\"]", "strategy_params_json": "{}", "results_json": "{\"annualized_return\": -0.05}", "risk_metrics_json": None, "failure_reasons": "DEMO synthetic failure reason", "data_biases": "DEMO bias note", "known_defects": "DEMO defect note", "suitable_regimes": "DEMO", "unsuitable_regimes": "DEMO", "conclusion": "DEMO conclusion: synthetic memory item, not real research.", "future_suggestions": "DEMO", "linked_experiments_json": "[\"demo_run_v1_1\"]", "evidence_sources_json": "[\"docs/DEMO\"]", "confidence": "medium", "overturned_by": None, "overturned_conclusions_json": None, "attempted_parameter_ranges_json": "{}", "artifact_refs_json": "[]", "stage": "EXPLORATORY", "created_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z"},
            {"id": 2, "source_key": "demo:memory:2", "kind": "Insight", "title": "DEMO memory: synthetic momentum persistence", "question": "DEMO q2", "hypothesis": "DEMO h2", "economic_rationale": "DEMO r2", "data_used": "DEMO", "factors_json": "[\"demo_momentum_20\"]", "strategy_params_json": "{}", "results_json": "{}", "risk_metrics_json": None, "failure_reasons": None, "data_biases": None, "known_defects": None, "suitable_regimes": "DEMO", "unsuitable_regimes": "DEMO", "conclusion": "DEMO conclusion 2", "future_suggestions": None, "linked_experiments_json": "[]", "evidence_sources_json": "[\"docs/DEMO\"]", "confidence": "low", "overturned_by": None, "overturned_conclusions_json": None, "attempted_parameter_ranges_json": "{}", "artifact_refs_json": "[]", "stage": "EXPLORATORY", "created_at": "2026-12-21T00:00:00Z", "updated_at": "2026-12-21T00:00:00Z"},
        ],
        "memory_relations": [{"id": 1, "src_id": 1, "dst_id": 2, "relation": "CONTRADICTS", "note": "DEMO relation", "created_at": "2026-12-21T00:00:00Z"}],
        "experiment_attempts": [{"id": 1, "research_id": "study_demo_v1", "version": 1, "attempt_key": "demo_a1", "label": "DEMO baseline", "status": "COMPLETED", "started_at": "2026-12-10T00:00:00Z", "finished_at": "2026-12-10T00:10:00Z", "elapsed_seconds": 600.0}, {"id": 2, "research_id": "study_demo_v1", "version": 1, "attempt_key": "demo_a2", "label": "DEMO failed attempt", "status": "FAILED", "started_at": "2026-12-11T00:00:00Z", "finished_at": "2026-12-11T00:01:00Z", "elapsed_seconds": 60.0}],
        "workflow_steps": [],
    }


def demo_research_engine(ctx: Any) -> dict[str, Any]:
    specs = {
        "phase6_demo_momentum": {"acceptance_status": "SUPPORTED", "quality_gate_status": "WARNING", "n_experiments": 4, "headline_experiments": [{"name": "baseline", "status": "ok", "cumulative_return": 0.182, "sharpe": 0.71, "max_drawdown": -0.21}], "updated_at": "2026-12-20T00:00:00Z"},
        "phase6_demo_reversal": {"acceptance_status": "REJECTED", "quality_gate_status": "WARNING", "n_experiments": 4, "headline_experiments": [{"name": "baseline", "status": "ok", "cumulative_return": -0.094, "sharpe": -0.25, "max_drawdown": -0.34}], "updated_at": "2026-12-21T00:00:00Z"},
    }
    versions = []
    runs = []
    for rid, s in specs.items():
        versions.append({"research_id": rid, "version": 1, "status": "COMPLETED", "name": f"DEMO Study — {rid}", "research_stage": "EXPLORATORY", "spec_json": json.dumps({"kind": "demo_spec", "hypothesis": f"DEMO hypothesis for {rid}"}), "spec_hash": f"demo_spec_{rid}", "plan_hash": f"demo_plan_{rid}", "data_version": "demo_dv_synthetic_v1", "parent_version": None, "change_reason": None, "created_at": "2026-12-10T00:00:00Z", "updated_at": s["updated_at"], "registered_at": "2026-12-10T00:00:00Z", "git_commit": "demo", "runtime_env_json": "{}"})
        summ = {"acceptance": {"status": s["acceptance_status"], "n_metric_passed": 1 if s["acceptance_status"] == "SUPPORTED" else 0, "n_metric_failed": 0 if s["acceptance_status"] == "SUPPORTED" else 1, "n_rejection_triggered": 0 if s["acceptance_status"] == "SUPPORTED" else 1, "evaluations": [{"kind": "metric", "metric": "rank_ic.hac_t", "observed": 3.4 if s["acceptance_status"] == "SUPPORTED" else 0.8, "op": ">", "value": 2.0, "passed": s["acceptance_status"] == "SUPPORTED"}], "rejection_evaluations": []}, "quality_gate_summary": {"overall_status": s["quality_gate_status"], "failed_checks": [], "warning_checks": ["data_snooping"], "formal_alpha_allowed": False, "exploratory_allowed": True}, "n_experiments": s["n_experiments"], "results_summary": {"experiments": {"full": {"baseline": {"name": "baseline", "status": "ok", "metrics": {"cumulative_return": s["headline_experiments"][0]["cumulative_return"], "annualized_return": 0.02, "sharpe": s["headline_experiments"][0]["sharpe"], "max_drawdown": s["headline_experiments"][0]["max_drawdown"], "turnover": 40.2, "trade_count": 1200}}}}, "ic": {"demo_factor": {"full": {"rank_ic": 0.03, "hac_t": 3.4}}}, "multiple_testing": {"n_tests": 2, "n_significant_q_le_alpha": 1}}, "data_version": "demo_dv_synthetic_v1", "plan_hash": f"demo_plan_{rid}", "spec_hash": f"demo_spec_{rid}"}
        runs.append({"run_id": f"demo_run_{rid}", "research_id": rid, "version": 1, "plan_hash": f"demo_plan_{rid}", "spec_hash": f"demo_spec_{rid}", "status": "COMPLETED", "started_at": "2026-12-10T00:00:00Z", "finished_at": "2026-12-10T00:05:00Z", "elapsed_seconds": 300.0, "peak_memory_mb": 2048.0, "summary_json": json.dumps(summ), "error": None})
    return {"available": True, "research_versions": versions, "runs": runs}


# --------------------------------------------------------- experiments demo

def _demo_nav(seed: int, drift: float, vol: float) -> dict[str, Any]:
    rng = _rng(seed)
    nav = 1.0
    ew = 1.0
    idx = 1.0
    pts = []
    for d in DATES:
        r = drift + rng.uniform(-vol, vol)
        nav *= (1 + r)
        ew *= (1 + 0.0008 + rng.uniform(-0.003, 0.003))
        idx *= (1 + 0.001 + rng.uniform(-0.003, 0.003))
        pts.append({"date": d, "nav": round(nav, 6), "drawdown": 0.0, "benchmark_ew_nav": round(ew, 6), "benchmark_index_nav": round(idx, 6)})
    peak = 1.0
    for p in pts:
        peak = max(peak, p["nav"])
        p["drawdown"] = round(p["nav"] / peak - 1.0, 6)
    return {"available": True, "points": pts, "n_total": len(pts), "start_date": DATES[0], "end_date": DATES[-1], "first_day_nav": 1.0, "normalization": "DEMO synthetic normalized"}


def demo_experiment_nav(run_id: str) -> dict[str, Any]:
    seeds = {"demo_momentum_baseline": (1, 0.004, 0.008), "demo_momentum_lowcost": (2, 0.0045, 0.008), "demo_validation_repro": (1, 0.004, 0.008), "demo_lowvol_baseline": (3, 0.001, 0.005)}
    s = seeds.get(run_id)
    if not s:
        return {"available": False, "points": [], "reason": "DEMO run not found"}
    return _demo_nav(*s)


def demo_experiments(ctx: Any) -> dict[str, Any]:
    base_cfg = {"strategy": "demo_momentum_20", "factor": "demo_momentum_20", "top_n": 10, "start_date": "2026-12-08", "end_date": "2026-12-29", "benchmark_index": "000905", "commission_rate": 0.0003, "slippage_bps": 5.0, "rebalance": "weekly", "execution_schedule": "next_open", "fill_model": "open"}
    def mk(run_id, cfg, metrics, created):
        return {"run_id": run_id, "created_at": created, "config_json": json.dumps(cfg), "config_hash": f"demo_cfg_{run_id}", "input_hash": f"demo_in_{run_id}", "data_version": "demo_dv_synthetic_v1", "metrics_json": json.dumps({"metrics": metrics, "benchmark_metrics": {"equal_weight": {"cumulative_return": 0.008}, "index": {"cumulative_return": 0.012}}, "comparison": {"excess_return_vs_equal_weight": metrics["cumulative_return"] - 0.008, "excess_return_vs_index": metrics["cumulative_return"] - 0.012}}), "artifacts_dir": f"DEMO/{run_id}", "report_path": None, "_artifacts": [{"name": "metrics.json", "size_bytes": 2048}, {"name": "config.json", "size_bytes": 1024}, {"name": "nav.parquet", "size_bytes": 9000}], "_demo_nav": True}
    runs = [
        mk("demo_momentum_baseline", base_cfg, {"cumulative_return": 0.041, "annualized_return": 0.041, "annualized_volatility": 0.18, "sharpe": 0.62, "max_drawdown": -0.062, "final_nav": 1041000.0, "turnover": 40.0, "trade_count": 180, "order_count": 190, "rejected_order_count": 4, "total_costs": 1200.0, "avg_position_count": 10.0, "avg_cash_weight": 0.05, "exposure": 0.95, "n_days": 16}, "2026-12-29T08:00:00Z"),
        mk("demo_momentum_lowcost", {**base_cfg, "commission_rate": 0.0002, "slippage_bps": 2.0}, {"cumulative_return": 0.045, "annualized_return": 0.045, "annualized_volatility": 0.18, "sharpe": 0.68, "max_drawdown": -0.06, "final_nav": 1045000.0, "turnover": 40.0, "trade_count": 180, "order_count": 190, "rejected_order_count": 3, "total_costs": 900.0, "avg_position_count": 10.0, "avg_cash_weight": 0.05, "exposure": 0.95, "n_days": 16}, "2026-12-29T09:00:00Z"),
        mk("demo_validation_repro", base_cfg, {"cumulative_return": 0.041, "annualized_return": 0.041, "annualized_volatility": 0.18, "sharpe": 0.62, "max_drawdown": -0.062, "final_nav": 1041000.0, "turnover": 40.0, "trade_count": 180, "order_count": 190, "rejected_order_count": 4, "total_costs": 1200.0, "avg_position_count": 10.0, "avg_cash_weight": 0.05, "exposure": 0.95, "n_days": 16}, "2026-12-29T10:00:00Z"),
        mk("demo_lowvol_baseline", {**base_cfg, "strategy": "demo_low_vol_20", "factor": "demo_low_vol_20", "top_n": 10}, {"cumulative_return": -0.021, "annualized_return": -0.021, "annualized_volatility": 0.12, "sharpe": -0.31, "max_drawdown": -0.045, "final_nav": 979000.0, "turnover": 25.0, "trade_count": 90, "order_count": 95, "rejected_order_count": 2, "total_costs": 700.0, "avg_position_count": 10.0, "avg_cash_weight": 0.06, "exposure": 0.94, "n_days": 16}, "2026-12-29T11:00:00Z"),
    ]
    return {"available": True, "runs": runs, "dirs_only": []}


# --------------------------------------------------------------- papers demo

def demo_papers(ctx: Any) -> dict[str, Any]:
    papers = [
        {"paper_id": "demo_paper_momentum", "title": "[DEMO] Synthetic Momentum Paper — not a real paper", "authors_json": "[\"Demo Author\"]", "publication_year": 2000, "journal": "DEMO Journal", "doi": None, "arxiv_id": None, "ssrn_id": None, "source_url": None, "publication_version": "demo", "asset_class": "equity", "market": "Synthetic Market", "sample_period": "1990-01..1999-12 (DEMO)", "data_sources_json": "[\"DEMO synthetic data\"]", "keywords_json": "[\"demo\"]", "research_topics_json": "[\"momentum\"]", "license": "DEMO only", "local_file": None, "content_hash": "demo_paper_hash", "imported_at": "2026-12-20T00:00:00Z", "extraction_status": "DEMO_ONLY", "replication_status": "COMPLETED_CROSS_MARKET"},
        {"paper_id": "demo_paper_reversal", "title": "[DEMO] Synthetic Reversal Paper — not a real paper", "authors_json": "[\"Demo Author B\"]", "publication_year": 2001, "journal": "DEMO Journal", "doi": None, "arxiv_id": None, "ssrn_id": None, "source_url": None, "publication_version": "demo", "asset_class": "equity", "market": "Synthetic Market", "sample_period": "1991-01..2000-12 (DEMO)", "data_sources_json": "[\"DEMO synthetic data\"]", "keywords_json": "[\"demo\"]", "research_topics_json": "[\"reversal\"]", "license": "DEMO only", "local_file": None, "content_hash": "demo_paper_hash2", "imported_at": "2026-12-20T00:00:00Z", "extraction_status": "DEMO_ONLY", "replication_status": "ACCESS_BLOCKED"},
    ]
    versions = [{"version_id": "demo_v1", "paper_id": "demo_paper_momentum", "label": "demo", "imported_at": "2026-12-20T00:00:00Z", "notes": "DEMO"}]
    evidence = [
        {"evidence_id": "demo_ev_1", "paper_id": "demo_paper_momentum", "document_version": "demo", "evidence_type": "result", "page_number": 3, "section": "Table 1", "equation_number": None, "table_number": "1", "source_text": "DEMO synthetic evidence text: past winners earned +1.20% per month (synthetic).", "source_hash": "demo", "extraction_method": "demo", "confidence": "high", "verification_status": "DEMO", "note": "DEMO synthetic evidence"},
        {"evidence_id": "demo_ev_2", "paper_id": "demo_paper_momentum", "document_version": "demo", "evidence_type": "method", "page_number": 2, "section": "Method", "equation_number": "1", "table_number": None, "source_text": "DEMO synthetic formula: R_i(t-J, t) = P_it / P_i,t-J - 1.", "source_hash": "demo", "extraction_method": "demo", "confidence": "high", "verification_status": "DEMO", "note": "DEMO synthetic evidence"},
    ]
    entities = [{"entity_id": "paper:demo_paper_momentum", "entity_type": "Paper", "name": "DEMO Momentum Paper", "paper_id": "demo_paper_momentum"}, {"entity_id": "factor:demo_momentum_20", "entity_type": "Factor", "name": "demo_momentum_20", "paper_id": "demo_paper_momentum"}]
    relations = [{"relation_id": "demo_rel_1", "src_id": "paper:demo_paper_momentum", "rel": "USES_FACTOR", "dst_id": "factor:demo_momentum_20", "paper_id": "demo_paper_momentum", "note": "DEMO"}]
    return {"available": True, "papers": papers, "versions": versions, "evidence": evidence, "entities": entities, "relations": relations, "knowledge_available": True}


def demo_paper_understanding(paper_id: str) -> dict[str, Any] | None:
    if paper_id not in ("demo_paper_momentum", "demo_paper_reversal"):
        return None
    fields = {
        "research_question": {"label": "Research question", "value": "DEMO: Do synthetic past winners outperform?", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "economic_rationale": {"label": "Economic rationale", "value": "DEMO: synthetic behavioural underreaction mechanism.", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "original_formulas": {"label": "Original mathematical formulas", "value": "DEMO formula: R = P_t / P_{t-J} - 1", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "original_main_results": {"label": "Original main results", "value": "DEMO: synthetic long-short spread +1.20%/month (not real).", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "paper_limitations": {"label": "Paper limitations", "value": "DEMO: synthetic sample limitations.", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "universe": {"label": "Universe / 股票池", "value": "DEMO synthetic universe", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "sorting": {"label": "Sorting / 排序", "value": "DEMO decile sort", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "holding_period": {"label": "Holding period", "value": "DEMO 1 month", "status": "DEMO", "claim_type": "original_paper", "notes": None},
        "costs": {"label": "Costs", "value": None, "status": "MISSING", "claim_type": "missing", "notes": "DEMO: costs not modelled in paper"},
    }
    return {"paper_id": paper_id, "document_version": "demo", "fields": fields, "n_fields": len(fields), "replication_assumptions": ["DEMO synthetic assumption"], "schema": "demo.understanding.v1"}


def demo_paper_comparison(paper_id: str) -> dict[str, Any] | None:
    if paper_id not in ("demo_paper_momentum", "demo_paper_reversal"):
        return None
    return {
        "paper_id": paper_id,
        "honesty_note": "DEMO synthetic comparison — cross-market tests are not original replication.",
        "claim_type_legend": {"original_paper": "as reported by the paper", "quantlab_local": "computed locally (DEMO synthetic)", "agent_inference": "interpretation"},
        "understanding_summary": {"n_assumptions": 1, "status_counts": {"DEMO": 9}},
        "local_summary": {"cross_market": {"exists": True, "acceptance": {"status": "DEMO"}, "headline_metrics": {"experiment": "baseline [DEMO]", "cumulative_return": 0.041 if paper_id == "demo_paper_momentum" else -0.021, "sharpe": 0.62 if paper_id == "demo_paper_momentum" else -0.31, "max_drawdown": -0.062, "annualized_return": 0.041, "theoretical_ew_cumulative_return": 0.008}}},
        "original_results": [{"name": "DEMO Table 1", "value": "+1.20%/month (synthetic)", "page": 3}],
        "comparisons": [{"id": "demo_cmp_1", "paper_claim_id": "demo_claim_1", "paper_claim_value": 0.012, "paper_claim_unit": "decimal/month", "paper_claim_verified": True, "paper_evidence_ids": ["demo_ev_1"], "local_value": 0.041 if paper_id == "demo_paper_momentum" else -0.021, "local_path": "demo", "local_source": "DEMO synthetic", "status": "SUPPORTS" if paper_id == "demo_paper_momentum" else "CONTRADICTS", "reason": "DEMO synthetic comparison", "note": "DEMO only", "comparison_claim_type": "agent_inference", "local_claim_type": "quantlab_local"}],
    }


def demo_paper_formulas(paper_id: str) -> list[dict[str, Any]]:
    if paper_id not in ("demo_paper_momentum", "demo_paper_reversal"):
        return []
    return [{
        "formula_id": "demo_formula_1", "math": "R_i(t-J, t) = \\frac{P_{i,t}}{P_{i,t-J}} - 1", "quantlab_expression": "pct_change(close, 21)", "canonical_expression": "{\"op\":\"pct_change\",\"args\":[{\"op\":\"field\",\"name\":\"close\"}],\"kwargs\":{\"n\":21}}", "status": "DEMO", "page_number": 2, "equation_number": "1", "table_number": None, "assumptions": ["DEMO: 21 trading days ≈ 1 month"], "capability_gaps": [], "transformations": [], "timing_notes": "DEMO", "units_notes": "DEMO", "operators": ["pct_change"], "variables": [{"symbol": "P", "meaning": "price (DEMO)"}], "evidence_ids": ["demo_ev_2"], "expression_hash": "demo_expr_hash", "validation": {"status": "DEMO"},
    }]


def demo_paper_linked_studies(ctx: Any, paper_id: str) -> list[str]:
    return ["phase6_demo_momentum"] if paper_id == "demo_paper_momentum" else []


# ------------------------------------------------------------ data center demo

def demo_index_symbols() -> dict[str, Any]:
    names = {"000300": "沪深300", "000905": "中证500"}
    items = [{"symbol": s, "name": n, "rows": len(DATES), "min_date": DATES[0], "max_date": DATES[-1]} for s, n in names.items()]
    return {"count": len(items), "items": items}


def demo_data_center_meta(ctx: Any) -> dict[str, Any]:
    wh = demo_warehouse_meta()
    ds_ready = {
        "stock_bars": {"dataset_name": "stock_bars", "readiness_status": "READY", "expected_trading_date": "2026-12-30", "latest_date": DATES[-1], "coverage_ratio": 1.0, "expected_symbols": len(STOCKS), "received_symbols": len(STOCKS), "missing_symbols_count": 0, "missing_symbols_sample": [], "suspended_symbols_count": 0, "delisted_symbols_count": 0, "newly_listed_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": None, "ingested_at": "2026-12-30T04:00:00Z", "provider": "DEMO", "data_version": "demo_dv_synthetic_v1", "required_symbols": None},
        "index_bars": {"dataset_name": "index_bars", "readiness_status": "READY", "expected_trading_date": "2026-12-30", "latest_date": DATES[-1], "coverage_ratio": 1.0, "expected_symbols": 2, "received_symbols": 2, "missing_symbols_count": 0, "missing_symbols_sample": [], "suspended_symbols_count": 0, "delisted_symbols_count": 0, "newly_listed_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": None, "ingested_at": "2026-12-30T04:00:00Z", "provider": "DEMO", "data_version": "demo_dv_synthetic_v1", "required_symbols": ["000300", "000905"]},
        "trade_calendar": {"dataset_name": "trade_calendar", "readiness_status": "READY", "expected_trading_date": "2026-12-30", "latest_date": "2026-12-31", "coverage_ratio": 1.0, "expected_symbols": None, "received_symbols": None, "missing_symbols_count": 0, "missing_symbols_sample": [], "suspended_symbols_count": 0, "delisted_symbols_count": 0, "newly_listed_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": None, "ingested_at": "2026-12-30T04:00:00Z", "provider": "DEMO", "data_version": "demo_dv_synthetic_v1", "required_symbols": None},
        "corporate_actions": {"dataset_name": "corporate_actions", "readiness_status": "READY", "expected_trading_date": "2026-12-30", "latest_date": DATES[-1], "coverage_ratio": 1.0, "expected_symbols": 2, "received_symbols": 2, "missing_symbols_count": 0, "missing_symbols_sample": [], "suspended_symbols_count": 0, "delisted_symbols_count": 0, "newly_listed_symbols_count": 0, "duplicate_rows": 0, "invalid_rows": 0, "reason": None, "ingested_at": "2026-12-30T04:00:00Z", "provider": "DEMO", "data_version": "demo_dv_synthetic_v1", "required_symbols": None},
    }
    return {
        "warehouse": wh,
        "validation_reports": [{"validation_id": "demo_val_1", "created_at": "2026-12-30T04:00:00Z", "status": "passed_with_warnings", "errors": 0, "warnings": 2}],
        "gaps": [
            {"dataset": "st_status", "code": "sh_bj_history_unavailable", "message": "DEMO synthetic gap: ST history only SZSE covered", "recorded_at": "2026-12-30T04:00:00Z", "run_id": None},
            {"dataset": "limit_status", "code": "recent_days_only", "message": "DEMO synthetic gap: limit status recent days only", "recorded_at": "2026-12-30T04:00:00Z", "run_id": None},
        ],
        "data_versions": [
            {"version_id": "demo_dv_synthetic_v2", "created_at": "2026-12-30T04:00:00Z", "run_id": "demo_run_2", "note": "DEMO sync update", "n_datasets": 10, "total_rows": sum(d["rows"] for d in wh["datasets"].values()), "datasets": {k: {"rows": v["rows"], "min_date": v["min_date"], "max_date": v["max_date"], "sha256": f"demo_sha_{k}_v2"} for k, v in wh["datasets"].items()}},
            {"version_id": "demo_dv_synthetic_v1", "created_at": "2026-12-29T04:00:00Z", "run_id": "demo_run_1", "note": "DEMO initial", "n_datasets": 10, "total_rows": sum(d["rows"] for d in wh["datasets"].values()) - 24, "datasets": {k: {"rows": max(0, v["rows"] - (24 if k in ("stock_bars", "float_shares_daily") else 0)), "min_date": v["min_date"], "max_date": v["max_date"] if k not in ("stock_bars", "float_shares_daily") else DATES[-2], "sha256": f"demo_sha_{k}_v1"} for k, v in wh["datasets"].items()}},
        ],
        "runs": [{"run_id": "demo_run_2", "command": "data sync", "status": "succeeded", "started_at": "2026-12-30T03:50:00Z", "finished_at": "2026-12-30T04:00:00Z", "data_version": "demo_dv_synthetic_v2", "error": None, "summary": {}}, {"run_id": "demo_run_1", "command": "data sync", "status": "succeeded", "started_at": "2026-12-29T03:50:00Z", "finished_at": "2026-12-29T04:00:00Z", "data_version": "demo_dv_synthetic_v1", "error": None, "summary": {}}],
        "jobs": [{"job_id": "demo_job_1", "command": "data sync", "status": "succeeded", "started_at": "2026-12-30T03:50:00Z", "finished_at": "2026-12-30T04:00:00Z", "heartbeat_at": None, "error": None, "progress": {}}, {"job_id": "demo_job_2", "command": "data sync --datasets stock_bars", "status": "partial", "started_at": "2026-12-29T05:00:00Z", "finished_at": "2026-12-29T05:10:00Z", "heartbeat_at": None, "error": "DEMO synthetic partial failure: provider timeout", "progress": {}}],
        "latency_providers": [{"provider": "demo_provider", "n_records": 120, "avg_latency_s": 1.25, "max_latency_s": 8.4, "n_errors": 2}],
        "latency_sources": [{"provider": "demo_provider", "source_function": "demo_stock_bars", "n_records": 60, "avg_latency_s": 1.25, "max_latency_s": 8.4}],
        "checkpoint_status": {"done": 120, "failed": 2},
        "run_errors": [{"run_id": "demo_run_bad", "command": "data update", "started_at": "2026-12-29T05:00:00Z", "error": "DEMO synthetic provider timeout"}],
        "readiness": {
            "available": True, "file_date": "2026-12-30", "schema": "demo.dataset_readiness.v1", "assessed_at": "2026-12-30T04:00:00Z",
            "expected_trading_date": "2026-12-30", "overall_status": "READY", "publication_cutoff_cst": "2026-12-30T21:00:00+08:00", "data_version": "demo_dv_synthetic_v2",
            "datasets": ds_ready,
            "calendar": {"ok": True, "n_dates": len(DATES), "min_date": DATES[0], "max_date": "2026-12-31", "last_trading_day_2026": "2026-12-31", "first_trading_day_2027": "2027-01-04", "duplicate_dates": 0, "cross_year_continuous": True, "issues": [], "holiday_gaps_count": 0, "large_gaps_count": 0, "note": "DEMO synthetic calendar"},
        },
        "storage": {"data_dir_bytes": 1234567, "artifacts_dir_bytes": 2345678, "standardized_bytes": {"stock_bars": 500000, "index_bars": 20000}, "measured_at": "2026-12-30T04:00:00Z"},
    }


def demo_stock_bars(ctx: Any, symbol: str, *, start: str | None, end: str | None, limit: int, offset: int, order: str, adjust: str, ma_windows: list[int]) -> dict[str, Any]:
    if symbol not in {s[0] for s in STOCKS}:
        return None
    rng = _rng(int(symbol) % 100000)
    close = 20.0 + (int(symbol) % 50)
    all_days = []
    d0 = dt.date(2026, 7, 1)
    for i in range(130):
        d = d0 + dt.timedelta(days=i)
        if d.weekday() >= 5:
            continue
        r = rng.uniform(-0.025, 0.027)
        o = round(close * (1 + rng.uniform(-0.01, 0.01)), 2)
        c = round(close * (1 + r), 2)
        hi = round(max(o, c) * (1 + rng.uniform(0.0, 0.02)), 2)
        lo = round(min(o, c) * (1 - rng.uniform(0.0, 0.02)), 2)
        vol = round(rng.uniform(5e6, 5e7), 0)
        all_days.append({"date": d.isoformat(), "open": o, "high": hi, "low": lo, "close": c, "volume": vol, "amount": round(vol * c, 2), "pct_chg_pct": round(r * 100, 4), "turnover_rate_pct": round(rng.uniform(0.5, 4.0), 3), "source": "DEMO_SYNTHETIC"})
        close = c
    rows = all_days
    if start:
        rows = [r for r in rows if r["date"] >= start]
    if end:
        rows = [r for r in rows if r["date"] <= end]
    total = len(rows)
    for i, r in enumerate(rows):
        r["adjusted_close"] = round(r["close"] * (1.0 if adjust == "none" else 1.05), 4)
        for w in ma_windows:
            seg = rows[max(0, i - w + 1): i + 1]
            r[f"ma{w}"] = round(sum(x["adjusted_close" if adjust != "none" else "close"] for x in seg) / len(seg), 4) if len(seg) == w else None
    if order != "asc":
        rows = list(reversed(rows))
    sliced = rows[offset: offset + limit]
    meta = demo_stock_meta()[symbol]
    return {
        "symbol": symbol, "name": meta["name"], "industry": meta["industry"], "board": meta["board"], "exchange": meta["exchange"],
        "rows": sliced, "total": total, "available_range": {"min_date": all_days[0]["date"], "max_date": all_days[-1]["date"], "rows": len(all_days)},
        "adjustment": adjust, "ma_windows": ma_windows, "adjustment_note": "DEMO synthetic adjusted close", "ma_basis": "adjusted_close" if adjust != "none" else "close", "source": "DEMO_SYNTHETIC",
        "note": "DEMO synthetic OHLCV — not real market data",
    }


def demo_index_bars(ctx: Any, symbol: str, *, start: str | None, end: str | None, limit: int, offset: int, order: str) -> dict[str, Any] | None:
    if symbol not in ("000300", "000905"):
        return None
    rng = _rng(int(symbol))
    close = 3800.0 if symbol == "000300" else 5600.0
    rows = []
    for d in DATES:
        r = rng.uniform(-0.015, 0.016)
        c = round(close * (1 + r), 2)
        rows.append({"date": d, "open": round(close, 2), "high": round(max(close, c) * 1.004, 2), "low": round(min(close, c) * 0.996, 2), "close": c, "volume": round(rng.uniform(1e8, 5e8)), "amount": round(rng.uniform(1e11, 3e11), 2), "pct_chg_pct": round(r * 100, 4), "turnover_rate_pct": None, "source": "DEMO_SYNTHETIC"})
        close = c
    total = len(rows)
    if start:
        rows = [r for r in rows if r["date"] >= start]
    if end:
        rows = [r for r in rows if r["date"] <= end]
    if order != "asc":
        rows = list(reversed(rows))
    return _env(ctx, {"available": True, "symbol": symbol, "name": "沪深300" if symbol == "000300" else "中证500", "rows": rows[offset: offset + limit], "total": len(rows), "n_items": len(rows[offset: offset + limit]), "page": page_meta(len(rows), limit, offset), "available_range": {"min_date": DATES[0], "max_date": DATES[-1], "rows": total}, "filters": {"start": start, "end": end, "order": order}, "note": "DEMO synthetic index bars"}, source="DEMO synthetic index bars")


# --------------------------------------------------------------- operations demo

def _demo_steps(mode: str) -> list[dict[str, Any]]:
    steps = []
    for no in range(1, 18):
        name = ["Calendar Check", "Data Availability", "Incremental Update", "Data Quality Audit", "Corporate Actions", "Apply Prior Frozen Orders", "Simulate Executions", "Update Positions", "Settle Trades", "Mark to Market", "Account Reconciliation", "Evaluate Matured Forward Predictions", "Compute New Signals", "Freeze Next-Day Predictions", "Risk Analysis", "Daily Report", "Archive State"][no - 1]
        if mode == "SUCCESS":
            raw = "COMPLETED" if no != 10 else "COMPLETED_WITH_WARNINGS"
            reason = "DEMO: stale valuation warning" if no == 10 else None
        elif mode == "WAITING":
            raw = "COMPLETED" if no == 1 else ("WAITING_FOR_DATA" if no == 2 else "SKIPPED_GATE_CLOSED")
            reason = "DEMO: waiting for 2026-12-30 stock/index bars" if no == 2 else None
        else:
            raw = "COMPLETED" if no < 7 else ("FAILED" if no == 7 else "SKIPPED")
            reason = "DEMO: simulated execution failure at step 7" if no == 7 else None
        steps.append({"step_no": no, "step_name": name, "status": raw, "ui_status": STEP_UI_MAP.get(raw, "WAITING"), "recorded": True, "started_at": f"2026-12-29T06:00:{no:02d}Z", "finished_at": f"2026-12-29T06:00:{no+1:02d}Z", "elapsed_s": 0.05 + no * 0.02, "retry_count": 1 if no in (2, 7) else 0, "gate_ok": raw not in ("FAILED",), "error_code": "DEMO_EXEC_FAIL" if no == 7 else None, "reason": reason, "inputs": {}, "outputs": {"demo": True} if raw == "COMPLETED" else {}, "is_blocked": raw == "WAITING_FOR_DATA", "is_failed": raw == "FAILED"})
    return steps


STEP_UI_MAP = {"COMPLETED": "SUCCESS", "COMPLETED_WITH_WARNINGS": "DEGRADED", "SKIPPED": "SKIPPED", "SKIPPED_GATE_CLOSED": "SKIPPED", "FAILED": "FAILED", "WAITING_FOR_DATA": "WAITING", "RUNNING": "RUNNING", "BLOCKED": "BLOCKED"}


def _demo_run(run_id: str, date: str, status: str, mode: str) -> dict[str, Any]:
    steps = _demo_steps(mode)
    current = next((s for s in steps if s["is_failed"]), None) or next((s for s in steps if s["is_blocked"]), None)
    return {"pipeline_run_id": run_id, "trading_date": date, "mode": "FORWARD_PAPER", "status": status, "ui_status": STEP_UI_MAP.get({"success": "COMPLETED", "waiting": "WAITING_FOR_DATA", "failed": "FAILED"}.get(mode, ""), "WAITING"), "started_at": f"{date}T06:00:00Z", "completed_at": f"{date}T06:05:00Z", "duration_s": round(sum(s["elapsed_s"] for s in steps), 3), "data_version": "demo_dv_synthetic_v1", "config_hash": "demo_cfg", "protocol": "demo_protocol_v1", "n_steps_completed": sum(1 for s in steps if s["ui_status"] == "SUCCESS"), "error": "DEMO: simulated execution failure" if mode == "failed" else None, "blocked_reason": (current or {}).get("reason"), "current_step": {"step_no": current["step_no"], "step_name": current["step_name"], "status": current["status"], "ui_status": current["ui_status"], "reason": current["reason"]} if current else None, "steps": steps, "retries_total": sum(s["retry_count"] for s in steps), "n_retries": sum(1 for s in steps if s["retry_count"] > 0), "layer": "DEMO", "note": "DEMO synthetic daily pipeline"}


_DEMO_RUNS = [
    _demo_run("demo_day_20261229", "2026-12-29", "COMPLETED", "success"),
    _demo_run("demo_day_20261230", "2026-12-30", "WAITING_FOR_DATA", "waiting"),
    _demo_run("demo_day_20261226", "2026-12-26", "FAILED", "failed"),
]


def daily_runs(ctx: Any, *, status: str | None = None, start: str | None = None, end: str | None = None, q: str | None = None, sort: str = "-trading_date", limit: int = 30, offset: int = 0, detail: bool = False) -> dict[str, Any]:
    items = []
    for r in _DEMO_RUNS:
        if status and r["status"] != status:
            continue
        if q and q.lower() not in f"{r['pipeline_run_id']} {r['trading_date']} {r['status']}".lower():
            continue
        item = r if detail else {k: v for k, v in r.items() if k != "steps"} | {"steps_summary": [{"step_no": s["step_no"], "step_name": s["step_name"], "ui_status": s["ui_status"], "status": s["status"]} for s in r["steps"]]}
        items.append(item)
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"status": status, "start": start, "end": end, "q": q}, "sort": sort, "status_counts": {"COMPLETED": 1, "WAITING_FOR_DATA": 1, "FAILED": 1}, "latest": _DEMO_RUNS[0], "layer": "DEMO"}, source="DEMO synthetic daily pipeline")


def daily_run_detail(ctx: Any, run_id: str) -> dict[str, Any] | None:
    r = next((x for x in _DEMO_RUNS if x["pipeline_run_id"] == run_id), None)
    if r is None:
        return None
    return _env(ctx, {"available": True, "run": r}, source="DEMO synthetic daily pipeline", as_of=r["trading_date"])


def scheduler_status(ctx: Any) -> dict[str, Any]:
    return _env(ctx, {
        "available": True,
        "configured": {"label": "com.quantlab.paper.daily", "timezone": "Asia/Shanghai", "times": ["16:30", "17:30", "18:30"], "max_retries_per_day": 3, "timeout_minutes": 30, "mode": "forward", "note": "DEMO synthetic scheduler configuration"},
        "installed": False, "installed_state": "NOT_INSTALLED", "installed_note": "DEMO: no timer installed; configuration does NOT imply installation.", "launchd_plist_path": None,
        "last_run": {k: _DEMO_RUNS[0].get(k) for k in ("pipeline_run_id", "trading_date", "status", "ui_status", "started_at", "completed_at", "data_version")},
        "recent_runs": [{"pipeline_run_id": r["pipeline_run_id"], "trading_date": r["trading_date"], "mode": r["mode"], "status": r["status"], "ui_status": r["ui_status"], "started_at": r["started_at"], "finished_at": r["completed_at"], "data_version": r["data_version"], "error": r["error"]} for r in _DEMO_RUNS],
        "next_plan": {"retry_times_cst": ["16:30", "17:30", "18:30"], "timezone": "Asia/Shanghai", "note": "DEMO configured retry plan"},
        "heartbeat": {"present": True, "status": "WAITING_FOR_DATA", "run_id": "demo_day_20261230", "time_utc": "2026-12-30T04:00:00Z", "time_cst": "2026-12-30T12:00:00+08:00", "pid": 0, "detail": {"demo": True}, "age_seconds": 600.0},
        "auto_update": {"enabled": False, "editable": False, "note": "DEMO read-only"},
        "timezone": {"configured": "Asia/Shanghai", "system_timezone": "CST", "doctor_check": {"check": "system_timezone_is_asia_shanghai", "ok": True, "severity": "OK"}},
        "lock": {"exists": True, "locked": False, "last_holder": {"pid": 0, "acquired_at": "2026-12-30T04:00:00Z"}},
        "consecutive_failures": 0, "last_failure": {"run_id": "demo_day_20261226", "trading_date": "2026-12-26", "finished_at": "2026-12-26T06:05:00Z", "error": "DEMO: simulated execution failure"},
        "doctor": {"ok": True, "n_checks": 13, "n_failed": 0, "checks": [{"check": "demo", "ok": True, "severity": "OK"}]},
        "log_tail": ["DEMO scheduler log line 1", "DEMO scheduler log line 2"],
        "note": "DEMO synthetic scheduler status; no timer installed",
    }, source="DEMO synthetic scheduler")


_DEMO_LOGS = [{"ts": f"2026-12-30T04:{i:02d}:00Z", "level": ["INFO", "INFO", "WARNING", "ERROR"][i % 4], "component": ["daily_pipeline", "data_update", "risk"][i % 3], "event": ["step_finished", "data_ready", "alert"][i % 3], "trace_id": "demo_trace_1", "run_id": "demo_day_20261230", "message": f"DEMO synthetic log record {i}"} for i in range(12)]


def logs_list(ctx: Any, *, q: str | None = None, level: str | None = None, component: str | None = None, event: str | None = None, trace_id: str | None = None, run_id: str | None = None, sort: str = "-ts", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    items = [r for r in _DEMO_LOGS if (not level or r["level"] == level) and (not component or r["component"] == component) and (not q or q.lower() in json.dumps(r).lower()) and (not trace_id or r["trace_id"] == trace_id)]
    if sort.startswith("-"):
        items = sorted(items, key=lambda x: x["ts"], reverse=True)
    page_items, page = paginate(items, limit, offset)
    return _env(ctx, {"available": True, "items": page_items, "n_items": len(page_items), "total": page["total"], "page": page, "filters": {"q": q, "level": level, "component": component, "event": event, "trace_id": trace_id, "run_id": run_id}, "sort": sort, "facets": {"levels": {"INFO": 6, "WARNING": 3, "ERROR": 3}, "components": {"daily_pipeline": 4, "data_update": 4, "risk": 4}}, "error_count": 3, "warning_count": 3, "scanned_records": len(_DEMO_LOGS), "note": "DEMO synthetic logs"}, source="DEMO synthetic logs")


def trace(ctx: Any, trace_id: str) -> dict[str, Any]:
    items = [r for r in _DEMO_LOGS if r["trace_id"] == trace_id]
    return _env(ctx, {"available": bool(items), "trace_id": trace_id, "items": items, "n_items": len(items)}, source="DEMO synthetic logs")


def health(ctx: Any, section: str = "all") -> dict[str, Any]:
    states = {"data": "HEALTHY", "forward": "WAITING", "paper": "HEALTHY", "scheduler": "WAITING", "account": "HEALTHY"}
    return _env(ctx, {
        "available": True, "overall_state": "WAITING", "as_of_cst": "2026-12-30T12:00:00+08:00", "generated_at": "2026-12-30T04:00:00Z",
        "sections": {k: {"state": v, "summary": {"demo": True}} for k, v in states.items()}, "section_states": states,
        "run_state": {"pipeline_run_id": "demo_day_20261230", "trading_date": "2026-12-30", "status": "WAITING_FOR_DATA", "step_status": {"1": "COMPLETED", "2": "WAITING_FOR_DATA"}},
        "metrics": {"latest_trading_day": DATES[-1], "latest_stock_date": DATES[-1], "latest_index_date": DATES[-1], "missing_count": 0, "consecutive_success_days": 1, "consecutive_failures": 0, "reconciliation_anomalies": 0, "duplicate_orders": 0, "duplicate_trades": 0, "latest_backup": {"name": "demo_backup", "verification_ok": True}},
        "code_version": {"code_version": "0.1.0+demo", "git_commit": "demo"},
        "recent_errors": 1,
        "health_areas": {
            "data": {"state": "HEALTHY", "latest_trading_day": DATES[-1], "latest_stock_date": DATES[-1], "latest_index_date": DATES[-1], "data_version": "demo_dv_synthetic_v1", "readiness": {"overall_status": "READY", "datasets": {"stock_bars": {"readiness_status": "READY"}, "index_bars": {"readiness_status": "READY"}}}},
            "stock_bars": {"state": "READY", "expected_trading_date": "2026-12-30", "actual_latest_date": DATES[-1], "latest_date": DATES[-1], "expected_symbols": len(STOCKS), "received_symbols": len(STOCKS), "missing_symbols_count": 0, "reason": None},
            "index_bars": {"state": "READY", "expected_trading_date": "2026-12-30", "actual_latest_date": DATES[-1], "latest_date": DATES[-1], "required_symbols": ["000300", "000905"], "received_symbols": 2, "missing_symbols_count": 0, "reason": None},
            "corporate_actions": {"state": "READY"}, "trade_calendar": {"state": "READY", "latest_date": DATES[-1], "calendar": {"ok": True, "n_dates": len(DATES), "min_date": DATES[0], "max_date": DATES[-1], "last_trading_day_2026": DATES[-1], "first_trading_day_2027": None, "issues": [], "note": "DEMO synthetic calendar"}},
            "forward": {"state": "WAITING", "metrics": {"true_predictions": 5, "valid_evaluations": 2, "pending": 1, "waiting_for_data": 1, "failed": 1, "insufficient_data": 1}},
            "paper": {"state": "HEALTHY", "summary": {"n_accounts": 4, "n_paper_accounts": 2}}, "account_reconciliation": {"state": "HEALTHY", "summary": {"reconciliation_anomalies": 0}},
            "scheduler": {"state": "WAITING", "summary": {"plist_installed": False}}, "backup": {"state": "HEALTHY", "latest": {"name": "demo_backup"}},
        },
    }, source="DEMO synthetic health")


def backups(ctx: Any) -> dict[str, Any]:
    items = [{"backup_id": "demo_backup_20261230", "path_name": "demo_backup_20261230", "created_at": "2026-12-30T03:30:00Z", "label": "demo", "data_version": "demo_dv_synthetic_v1", "code_version": {"code_version": "0.1.0+demo"}, "schema": "quantlab.backup_manifest.v1", "legacy_format": False, "size_bytes": 123456, "n_files": 4, "integrity_ok": True, "integrity_issues": [], "n_files_checked": 4, "recording_verification": {"ok": True}, "databases": {"paper": {"present": True, "integrity_check": "ok", "size_bytes": 50000, "table_counts": {"accounts": 4}}, "forward": {"present": True, "integrity_check": "ok", "size_bytes": 30000, "table_counts": {"observations": 6}}}, "forward_payload_count": 6, "restore_drill": {"recorded": True, "result": {"ok": True, "demo": True}, "note": "DEMO synthetic restore drill result"}}]
    return _env(ctx, {"available": True, "n_backups": 1, "items": items, "latest": items[0], "space": {"total_bytes": 123456}, "restore_drill_note": "DEMO synthetic restore drill", "note": "DEMO backups"}, source="DEMO synthetic backups")


def parity(ctx: Any) -> dict[str, Any]:
    zh_names = ["原始数据", "股票池", "因子", "排序", "目标持仓", "订单", "成交", "费用", "现金与持仓", "净值"]
    en_names = ["Raw data", "Universe", "Factor", "Ranking", "Targets", "Orders", "Fills", "Fees", "Cash & positions", "NAV"]
    levels = [{"id": f"L{i}", "name": n, "name_zh": zh_names[i - 1], "description": f"DEMO level L{i} {n}", "description_zh": f"DEMO 合成层级 L{i} {zh_names[i - 1]}", "regressions": {"demo_60d": "PASS"}} for i, n in enumerate(en_names, start=1)]
    return _env(ctx, {
        "available": True, "overall_status": "DEMO_SYNTHETIC", "all_passed": True,
        "scope_warning": "DEMO synthetic parity result — not a real validation run.",
        "scope_warning_zh": "DEMO 合成对等性结果——不是真实验证运行。",
        "levels": levels,
        "engines": {"independent_reference": {"label": "DEMO independent reference", "label_zh": "DEMO 独立参考实现"}, "legacy_backtest_engine": {"label": "DEMO legacy engine", "label_zh": "DEMO 旧版引擎"}},
        "regressions": {"demo_60d": {"window": "DEMO", "days": 16, "accounts": ["D001", "D002"], "reference": "independent_reference", "scope": "DEMO synthetic L1–L10", "scope_zh": "DEMO 合成 L1–L10", "status": "PASS", "passed_levels": [f"L{i}" for i in range(1, 11)], "not_run_levels": [], "divergent_days": 0, "note": "DEMO synthetic", "note_zh": "DEMO 合成数据"}},
        "before_60d_phase7_prefix": [], "before_250d_phase7_prefix": [], "before_after_fix_60d": [], "root_causes": [], "disclosures": ["DEMO synthetic parity data only"], "disclosures_zh": ["仅 DEMO 合成对等性数据"],
        "source_doc": "DEMO", "raw_artifacts_available": False, "note": "DEMO synthetic parity view",
    }, source="DEMO synthetic parity")


def operations_overview(ctx: Any) -> dict[str, Any]:
    h = health(ctx)
    s = scheduler_status(ctx)
    b = backups(ctx)
    r = daily_runs(ctx, limit=5)
    lg = logs_list(ctx, limit=5)
    return _env(ctx, {
        "available": True,
        "health": {"overall_state": h["overall_state"], "sections": {k: (v.get("state") if isinstance(v, dict) else v) for k, v in (h["sections"] or {}).items()}, "run_state": h["run_state"], "code_version": h["code_version"]},
        "daily_runs": {"recent": r["items"], "total": r["total"], "latest": r["latest"]},
        "scheduler": {"installed": s["installed"], "installed_state": s["installed_state"], "heartbeat": s["heartbeat"], "last_run": s["last_run"], "next_plan": s["next_plan"], "consecutive_failures": s["consecutive_failures"]},
        "backups": {"n_backups": b["n_backups"], "latest": b["latest"]},
        "parity": {"overall_status": "DEMO_SYNTHETIC", "all_passed": True},
        "recent_logs": lg["items"], "recent_errors": lg["error_count"],
    }, source="DEMO synthetic operations")


# ------------------------------------------------------------------ overview demo

def overview(ctx: Any, range_: str = "3M") -> dict[str, Any]:
    from quantlab.web.services.overview import _filter_dates

    dates = _filter_dates(DATES, range_)
    accs = {aid: {p["trading_date"]: p for p in _ACCOUNT_CURVES[aid]} for aid in _ACCOUNT_CURVES}
    tradable = ["D001", "D002"]
    benchmarks = ["B901", "B902"]
    initial_total = 2_000_000.0
    agg_nav, agg_eq, agg_pnl, agg_ret, agg_dd, agg_cash, agg_util = [], [], [], [], [], [], []
    peak = None
    prev = None
    for d in dates:
        total_eq = sum(accs[a][d]["total_equity"] for a in tradable)
        nav = total_eq / initial_total
        peak = max(peak or nav, nav)
        agg_nav.append(round(nav, 6))
        agg_eq.append(total_eq)
        agg_pnl.append(round(sum(accs[a][d]["daily_pnl"] for a in tradable), 2))
        agg_ret.append(round(total_eq / prev - 1.0, 8) if prev else None)
        agg_dd.append(round(nav / peak - 1.0, 8))
        cr = sum(accs[a][d]["available_cash"] for a in tradable) / total_eq
        agg_cash.append(round(cr, 6))
        agg_util.append(round(1 - cr, 6))
        prev = total_eq
    strategies = []
    ranking = []
    for aid in tradable:
        pts = accs[aid]
        strategies.append({"account_id": aid, "strategy_id": _ACCOUNT_META[aid]["strategy_id"], "name": _ACCOUNT_META[aid]["name"], "status": "ACTIVE", "nav": [pts[d]["nav"] for d in dates], "daily_return": [pts[d]["daily_return"] for d in dates], "cumulative_return": [pts[d]["cumulative_return"] for d in dates], "total_equity_cny": [pts[d]["total_equity"] for d in dates]})
        last = pts[dates[-1]]
        bm = accs["B902"]
        bm_ret = bm[dates[-1]]["nav"] / bm[dates[0]]["nav"] - 1
        own_ret = last["cumulative_return"]
        mdd = min(p["drawdown"] for p in pts.values())
        ranking.append({"account_id": aid, "strategy_id": _ACCOUNT_META[aid]["strategy_id"], "name": _ACCOUNT_META[aid]["name"], "status": "ACTIVE", "nav": last["nav"], "daily_return": last["daily_return"], "cumulative_return": own_ret, "excess_return": own_ret - bm_ret, "excess_basis": "aligned to account NAV dates in selected range vs synthetic CSI500", "max_drawdown": mdd, "holdings_count": 8, "cash_ratio": round(last["available_cash"] / last["total_equity"], 4), "turnover": 0.42 if aid == "D001" else 0.31, "risk_state": "ALERT" if aid == "D002" else "NORMAL", "sparkline": [pts[d]["nav"] for d in dates[-30:]], "has_history": True})
    ranking.sort(key=lambda r: -r["cumulative_return"])
    bseries = [{"key": "ew_market" if bid == "B901" else "csi500", "account_id": bid, "strategy_id": _ACCOUNT_META[bid]["strategy_id"], "name": _ACCOUNT_META[bid]["name"], "nav": [accs[bid][d]["nav"] for d in dates]} for bid in benchmarks]
    total_assets = agg_eq[-1]
    cum = round(total_assets / initial_total - 1, 8)
    csi_ret = accs["B902"][dates[-1]]["nav"] / accs["B902"][dates[0]]["nav"] - 1
    ew_ret = accs["B901"][dates[-1]]["nav"] / accs["B901"][dates[0]]["nav"] - 1
    kpis = {
        "total_assets_cny": total_assets, "initial_capital_cny": initial_total, "tradable_account_count": 2, "benchmark_account_count": 2,
        "aggregation_method": "sum of 2 tradable PAPER accounts; 2 benchmark accounts excluded (DEMO)", "today_pnl_cny": agg_pnl[-1], "daily_return": agg_ret[-1],
        "cumulative_return": cum, "strategy_mean_cumulative_return": sum(x["cumulative_return"] for x in ranking) / len(ranking),
        "relative_csi500_return": cum - csi_ret, "relative_equal_weight_return": cum - ew_ret, "csi500_cumulative_return": csi_ret, "equal_weight_cumulative_return": ew_ret,
        "current_max_drawdown": min(agg_dd), "worst_account_max_drawdown": min(r["max_drawdown"] for r in ranking), "active_strategy_count": 2, "registered_strategy_count": 2,
        "strategy_status_counts": {"ACTIVE": 2}, "latest_nav_date": dates[-1], "history_generated": True,
        "return_semantics": "DEMO synthetic: non-null returns are synthetic values",
    }
    from quantlab.web.services import research

    findings = research.recent_findings(ctx, limit=4)
    tasks = [{"id": r["pipeline_run_id"], "kind": "DAILY_PIPELINE", "trading_date": r["trading_date"], "status": r["status"], "started_at": r["started_at"], "finished_at": r["completed_at"], "data_version": r["data_version"], "error": r["error"], "title": f"Daily pipeline {r['trading_date']} (DEMO)", "link": f"/operations?tab=pipeline&run_id={r['pipeline_run_id']}"} for r in _DEMO_RUNS]
    issues = [{"kind": "DATA_GAP", "dataset": "st_status", "status": "KNOWN_GAP", "message": "DEMO synthetic gap", "link": "/data-center?dataset=st_status&tab=gaps"}, {"kind": "READINESS", "dataset": "stock_bars", "status": "READY", "message": "DEMO synthetic data ready", "link": "/data-center?dataset=stock_bars"}]
    alerts = [dict(a, link=f"/paper?tab=risk&account={a['account_id']}") for a in _demo_alerts()]
    return _env(ctx, {
        "available": True, "range": (range_ or "3M").upper(), "dates": dates, "dates_available": {"start": DATES[0], "end": DATES[-1], "n_total": len(DATES)},
        "kpis": kpis,
        "benchmark_view": {
            "schema": "quantlab.paper_benchmark.v2", "view_label": "DEMO_SYNTHETIC_BENCHMARK", "status": "SYNTHETIC_DEMO",
            "reason": "DEMO synthetic dataset — benchmark series are synthetic, not real market data",
            "trading_date": dates[-1], "previous_trading_day": dates[-2] if len(dates) > 1 else None,
            "aggregate": {"absolute_return": cum, "benchmark_return": csi_ret, "benchmark_interval": "synthetic_demo", "benchmark_status": "SYNTHETIC_DEMO", "arithmetic_excess_return": cum - csi_ret, "geometric_relative_return": (1 + cum) / (1 + csi_ret) - 1, "standard_csi500_return": None, "matched_csi500_return": csi_ret, "matched_equal_weight_return": ew_ret},
            "restatement": {"label": "DEMO_SYNTHETIC_BENCHMARK", "note": "synthetic demo only — never forward evidence or real data"},
        },
        "accounting_reconciliation": {"status": "SYNTHETIC_DEMO", "ok": True, "date": dates[-1], "summary": {"n_results": 4, "n_pass": 4, "n_errors": 0, "n_warnings": 0}, "errors": [], "warnings": [], "source": "DEMO synthetic"},
        "series": {"available": True, "dates": dates, "strategies": strategies, "benchmarks": bseries, "aggregate": {"nav": agg_nav, "total_equity_cny": agg_eq, "daily_pnl_cny": agg_pnl, "daily_return": agg_ret, "drawdown": agg_dd, "cash_ratio": agg_cash, "capital_utilization": agg_util}, "empty_reason": None},
        "ranking": ranking, "comparison": ranking,
        "recent_tasks": tasks, "research_findings": findings, "data_issues": issues, "risk_alerts": alerts,
        "account_types": {"tradable_account_ids": tradable, "benchmark_account_ids": benchmarks, "excluded_from_total_assets": benchmarks},
        "notes": ["DEMO synthetic overview — not real paper trading or forward evidence."],
    }, source="DEMO synthetic overview", as_of=dates[-1])
