"""Read-only reconciliation view for the web workspace (Phase 8.3.1)."""

from __future__ import annotations

from typing import Any

from quantlab.web.sqlite_ro import ro_connection

SOURCE = "independent reconciliation v2 (read-only raw tables + local bars)"


def _empty(reason: str, status: str = "UNAVAILABLE") -> dict[str, Any]:
    return {"schema": "quantlab.paper_reconciliation_view.v2", "status": status, "ok": False, "available": False, "reason": reason, "accounts": {}, "errors": [], "warnings": [], "source": SOURCE, "read_only": True}


def _build(ctx: Any, date: str | None) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        return _empty("DEMO synthetic dataset: independent reconciliation is not applicable", "DEMO_SYNTHETIC_NOT_APPLICABLE")
    db = ctx.mode_ctx.paper_db
    if not db.exists():
        return _empty("paper.sqlite not found")
    day_s = date
    if not day_s:
        with ro_connection(db, snapshot=True) as con:
            r = con.execute("SELECT MAX(trading_date) d FROM nav_history").fetchone()
            day_s = str(r["d"])[:10] if r and r["d"] else None
    if not day_s:
        return _empty("no nav_history rows yet", "WAITING_FOR_DATA")
    try:
        from quantlab.paper.data import MarketData
        from quantlab.paper.reconciliation import reconcile_paper_store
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
            res = reconcile_paper_store(_RO(), data, date=day_s)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"reconciliation failed: {type(exc).__name__}: {exc}")
    accounts = {}
    for r in res.get("results", []):
        accounts[str(r["account_id"])] = {
            "account_id": r["account_id"], "date": r["date"], "status": r.get("status"),
            "level": r.get("level"), "ok": bool(r.get("ok")), "valid": bool(r.get("valid")),
            "n_errors": len(r.get("errors") or []), "n_warnings": len(r.get("warnings") or []),
            "errors": r.get("errors") or [], "warnings": r.get("warnings") or [],
            "totals": r.get("totals"), "checks": r.get("checks"),
            "attribution_status": (r.get("attribution") or {}).get("status"),
            "excess_publishable": (r.get("benchmark") or {}).get("excess_publishable") if r.get("account_type") == "PAPER" else None,
        }
    level = res.get("level") or ("PASS" if res.get("valid") else "ERROR")
    return {
        "schema": "quantlab.paper_reconciliation_view.v2",
        "status": level if level != "PASS" else ("PASS" if res.get("valid") else "FAIL"),
        "level": level,
        "ok": bool(res.get("valid")),
        "available": True,
        "date": day_s,
        "accounts": accounts,
        "summary": res.get("summary"),
        "errors": res.get("errors") or [],
        "warnings": res.get("warnings") or [],
        "publishable_absolute": res.get("publishable_absolute"),
        "excess_publishable": res.get("excess_publishable"),
        "source": SOURCE,
        "read_only": True,
        "note": "independent raw-table reconciliation; ORIGINAL DB is only read; benchmark warnings reflect preserved placeholder rows and derived v2 view; benchmark unavailable suppresses excess publication while keeping verified absolute accounting",
    }


def get_reconciliation_view(ctx: Any, date: str | None = None) -> dict[str, Any]:
    day_s = date[:10] if date else None
    try:
        return ctx.cached("reconciliation_v2", {"date": day_s}, lambda: _build(ctx, day_s), ttl=30.0)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"reconciliation view unavailable: {type(exc).__name__}: {exc}")


__all__ = ["get_reconciliation_view", "SOURCE"]
