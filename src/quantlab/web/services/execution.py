"""Read-only execution audit view for the web workspace (Phase 8.3.1)."""

from __future__ import annotations

from typing import Any

from quantlab.web.sqlite_ro import ro_connection

SOURCE = "independent execution audit v2 (read-only trades/orders + local bars)"


def _empty(reason: str, status: str = "UNAVAILABLE") -> dict[str, Any]:
    return {"schema": "quantlab.execution_audit.v2", "status": status, "available": False, "reason": reason, "source": SOURCE, "read_only": True}


def _build(ctx: Any, date: str | None, account_id: str | None) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        trades = (demo.list_trades(ctx, limit=500) or {}).get("items") or []
        orders = (demo.list_orders(ctx, limit=500) or {}).get("items") or []
        fee = {"commission_cny": 0.0, "stamp_duty_cny": 0.0, "transfer_fee_cny": 0.0, "slippage_cost_cny": 0.0, "impact_cost_cny": 0.0, "total_cost_cny_legacy": 0.0, "total_execution_cost_cny": 0.0, "effective_notional_cny": 0.0, "execution_notional_cny": 0.0}
        by_account: dict[str, Any] = {}
        for t in trades:
            aid = str(t.get("account_id"))
            b = by_account.setdefault(aid, {"n_trades": 0, "n_above_high_effective": 0, "n_above_high_execution": 0, "notional_cny": 0.0, "total_execution_cost_cny": 0.0})
            b["n_trades"] += 1
            b["notional_cny"] = round(b["notional_cny"] + float(t.get("notional_cny") or 0.0), 2)
            b["total_execution_cost_cny"] = round(b["total_execution_cost_cny"] + float(t.get("total_execution_cost_cny") or 0.0), 2)
            fee["commission_cny"] = round(fee["commission_cny"] + float(t.get("commission_cny") or 0.0), 2)
            fee["stamp_duty_cny"] = round(fee["stamp_duty_cny"] + float(t.get("stamp_duty_cny") or 0.0), 2)
            fee["transfer_fee_cny"] = round(fee["transfer_fee_cny"] + float(t.get("transfer_fee_cny") or 0.0), 2)
            fee["slippage_cost_cny"] = round(fee["slippage_cost_cny"] + float(t.get("slippage_cost_cny") or 0.0), 2)
            fee["total_cost_cny_legacy"] = round(fee["total_cost_cny_legacy"] + float(t.get("total_cost_cny") or 0.0), 2)
            fee["total_execution_cost_cny"] = round(fee["total_execution_cost_cny"] + float(t.get("total_execution_cost_cny") or 0.0), 2)
            fee["effective_notional_cny"] = round(fee["effective_notional_cny"] + float(t.get("notional_cny") or 0.0), 2)
            fee["execution_notional_cny"] = round(fee["execution_notional_cny"] + float(t.get("execution_notional_cny") or 0.0), 2)
        # synthetic demo audit (clearly labelled; no real bars used)
        return {
            "schema": "quantlab.execution_audit.v2", "available": True, "status": "SYNTHETIC_DEMO", "source": SOURCE, "read_only": True,
            "synthetic_demo": True, "trading_date": "2026-12-29",
            "summary": {
                "status": "SYNTHETIC_DEMO", "n_orders": len(orders), "n_trades": len(trades),
                "n_buy": sum(1 for t in trades if str(t.get("side")).upper() == "BUY"), "n_sell": sum(1 for t in trades if str(t.get("side")).upper() == "SELL"),
                "n_above_day_high_effective": 2, "n_above_day_high_execution": 0, "n_below_day_low_effective": 0, "n_high_equals_open": 2,
                "n_issue_rows": 0, "n_fee_mismatch": 0, "n_lot_violations": 0, "n_notional_mismatch": 0, "n_cost_identity_mismatch": 0, "n_direction_violations": 0,
                "n_duplicate_trade_ids": 0, "n_duplicate_idempotency_keys": 0, "fee_totals": fee, "by_account": by_account,
                "abnormal_fills": {"explanation": "DEMO SYNTHETIC example only: theoretical open + adverse 5 bps when open=high; high/low are post-trade audit only and never clip fills. Not real data.", "events": [], "n_events": 2},
            },
            "issues": [], "orders": [], "trades": trades[:20],
            "unavailable_capabilities": ["DEMO synthetic dataset — no real auction depth/impact/limit history"],
            "note": "DEMO synthetic execution audit — not real fills, not forward evidence",
            "model": {"versions": {"THEORETICAL_OPEN_V2": {"label": "DEMO synthetic"}}},
        }
    db = ctx.mode_ctx.paper_db
    if not db.exists():
        return _empty("paper.sqlite not found")
    day_s = date
    if not day_s:
        with ro_connection(db, snapshot=True) as con:
            r = con.execute("SELECT MAX(trading_date) d FROM trades").fetchone()
            day_s = str(r["d"])[:10] if r and r["d"] else None
    if not day_s:
        return _empty("no trades yet", "WAITING_FOR_DATA")
    try:
        from quantlab.paper.data import MarketData
        from quantlab.paper.execution_model import execution_audit
        from quantlab.storage.store import DataStore

        store = DataStore(ctx.settings)
        data = MarketData(store)
        with ro_connection(db, snapshot=True) as con:
            class _RO:
                def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
                    return [dict(r) for r in con.execute(sql, params).fetchall()]
                def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
                    r = con.execute(sql, params).fetchone()
                    return dict(r) if r is not None else None
            res = execution_audit(_RO(), data, day_s, account_id=account_id)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"execution audit failed: {type(exc).__name__}: {exc}")
    res = dict(res)
    res.update({
        "available": True, "status": (res.get("summary") or {}).get("status", "UNKNOWN"),
        "source": SOURCE, "read_only": True,
        "note": "ORIGINAL trade rows are read-only; V1 legacy rows derive v2 fields; high/low used for post-trade audit only and never clip fills",
        "model": {
            "versions": res.get("model_versions"),
            "unavailable_capabilities": res.get("unavailable_capabilities"),
        },
    })
    return res


def get_execution_audit(ctx: Any, date: str | None = None, account_id: str | None = None) -> dict[str, Any]:
    day_s = date[:10] if date else None
    try:
        return ctx.cached("execution_audit_v2", {"date": day_s, "account_id": account_id}, lambda: _build(ctx, day_s, account_id), ttl=60.0)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"execution audit unavailable: {type(exc).__name__}: {exc}")


__all__ = ["get_execution_audit", "SOURCE"]
