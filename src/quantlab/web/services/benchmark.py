"""Read-only derived benchmark view for the web workspace (Phase 8.3.1).

Computes matched-interval benchmark returns from local standardized data on
demand (cached).  The original production paper DB is never modified; stored
placeholder benchmark NAV values are preserved and flagged as placeholders.
"""

from __future__ import annotations

from typing import Any

from quantlab.paper.benchmark import (
    BENCHMARK_DEFINITIONS,
    BENCHMARK_SCHEMA,
    EXCESS_FORMULAS,
    READY,
    benchmark_check_for_paper_store,
)
from quantlab.web.config import clean_number
from quantlab.web.sqlite_ro import ro_connection

SOURCE = "derived v2 from local standardized index_bars/stock_bars (read-only; ORIGINAL paper DB not rewritten)"
VIEW_LABEL = "RESTATED_DERIVED_BENCHMARK_VIEW"


class _ROAdapter:
    """Minimal read-only store adapter (fetchall/fetchone) over an open sqlite3 connection."""
    def __init__(self, con: Any):
        self._con = con

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self._con.execute(sql, params).fetchall()]

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        r = self._con.execute(sql, params).fetchone()
        return dict(r) if r is not None else None


def _latest_nav_date(ctx: Any) -> str | None:
    db = ctx.mode_ctx.paper_db
    if not db.exists():
        return None
    with ro_connection(db, snapshot=True) as con:
        r = con.execute("SELECT MAX(trading_date) d FROM nav_history").fetchone()
        return str(r["d"])[:10] if r and r["d"] else None


def _empty(reason: str, *, date: str | None = None, status: str = "WAITING_FOR_DATA", synthetic: bool = False) -> dict[str, Any]:
    return {
        "schema": BENCHMARK_SCHEMA, "view_label": VIEW_LABEL, "status": status, "reason": reason,
        "trading_date": date, "previous_trading_day": None, "available": False,
        "benchmarks": {}, "accounts": {}, "aggregate": None,
        "definitions": BENCHMARK_DEFINITIONS, "formulas": EXCESS_FORMULAS,
        "source": SOURCE, "synthetic_demo": synthetic, "read_only": True,
    }


def _build(ctx: Any, date: str | None) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        # DEMO synthetic benchmark check consistent with the synthetic account rows (never real benchmark data).
        base = _empty("DEMO synthetic dataset; synthetic benchmark view (not real market data)", date=date, status="SYNTHETIC_DEMO", synthetic=True)
        try:
            from quantlab.web.services import demo

            listed = demo.list_accounts(ctx, limit=100)
            items = listed.get("items") or []
            paper = [i for i in items if i.get("account_type") == "PAPER"]
            init = sum(float(i.get("initial_capital_cny") or 0.0) for i in paper)
            eq = sum(float(i.get("total_equity_cny") or 0.0) for i in paper)
            abs_ret = (eq / init - 1.0) if init > 0 and paper else None
            bms = [float(i.get("benchmark_return")) for i in paper if i.get("benchmark_return") is not None]
            bm_ret = (sum(bms) / len(bms)) if bms else None
            arith = (abs_ret - bm_ret) if (abs_ret is not None and bm_ret is not None) else None
            geo = ((1.0 + abs_ret) / (1.0 + bm_ret) - 1.0) if (abs_ret is not None and bm_ret is not None and (1.0 + bm_ret) != 0) else None
            accounts = {}
            for i in paper:
                accounts[str(i["account_id"])] = {
                    "account_id": i["account_id"], "strategy_id": i.get("strategy_id"), "account_type": "PAPER",
                    "absolute_return": i.get("cumulative_return"), "benchmark_return": i.get("benchmark_return"),
                    "benchmark_interval": i.get("benchmark_interval") or "synthetic_demo",
                    "benchmark_status": "SYNTHETIC_DEMO",
                    "standard_daily_return": None,
                    "arithmetic_excess_return": i.get("excess_return_arithmetic"),
                    "geometric_relative_return": i.get("excess_return_geometric"),
                    "daily_pnl_cny": i.get("daily_pnl_cny"), "total_equity_cny": i.get("total_equity_cny"),
                    "stored_benchmark_nav_is_placeholder": False,
                }
            base.update({
                "available": True,
                "trading_date": paper[0].get("last_nav_date") if paper else None,
                "accounts": accounts,
                "aggregate": {
                    "absolute_return": abs_ret, "benchmark_return": bm_ret, "benchmark_interval": "synthetic_demo",
                    "benchmark_status": "SYNTHETIC_DEMO",
                    "arithmetic_excess_return": arith, "geometric_relative_return": geo,
                    "standard_csi500_return": None, "matched_csi500_return": bm_ret, "matched_equal_weight_return": None,
                    "total_equity_cny": round(eq, 2) if paper else None,
                    "initial_capital_cny": round(init, 2) if paper else None,
                },
                "synthetic_demo": True,
            })
        except Exception as exc:  # noqa: BLE001
            base["reason"] = f"{base.get('reason')}; aggregate unavailable: {type(exc).__name__}"
        return base
    db = ctx.mode_ctx.paper_db
    if not db.exists():
        return _empty("paper.sqlite not found", date=date)
    day_s = date or _latest_nav_date(ctx)
    if not day_s:
        return _empty("no nav_history rows yet", date=date)
    try:
        from quantlab.paper.data import MarketData
        from quantlab.storage.store import DataStore

        store = DataStore(ctx.settings)
        data = MarketData(store)
        with ro_connection(db, snapshot=True) as con:
            wrapper = _ROAdapter(con)
            check = benchmark_check_for_paper_store(wrapper, data, day_s)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"benchmark computation failed: {type(exc).__name__}: {exc}", date=day_s, status="UNAVAILABLE")
    benchmarks: dict[str, Any] = {}
    accounts: dict[str, Any] = {}
    paper_rows: list[dict[str, Any]] = []
    for r in check.get("accounts", []):
        aid = str(r["account_id"])
        bm = r.get("benchmark") or {}
        auth_status = r.get("authoritative_status") or bm.get("status")
        auth_ready = auth_status == READY and r.get("authoritative_nav") is not None
        if r.get("account_type") == "PAPER":
            ex = r.get("excess") or {}
            if not auth_ready:
                ex = {**ex, "status": "UNAVAILABLE", "reason": r.get("authoritative_reason") or "benchmark cumulative history unavailable", "benchmark_return": None, "arithmetic_excess_return": None, "geometric_relative_return": None}
            rec = {
                "account_id": aid, "strategy_id": r.get("strategy_id"),
                "account_type": r.get("account_type"),
                "absolute_return": clean_number(r.get("absolute_return")),
                "benchmark_return": clean_number(bm.get("matched_interval_return")) if auth_ready else None,
                "benchmark_interval": bm.get("interval"),
                "benchmark_status": auth_status,
                "benchmark_reason": r.get("authoritative_reason") if not auth_ready else bm.get("reason"),
                "benchmark_evaluable": bool(auth_ready and bm.get("evaluable")),
                "standard_daily_return": clean_number(bm.get("standard_daily_return")) if auth_ready else None,
                "standard_return_interval": bm.get("standard_return_interval"),
                "arithmetic_excess_return": clean_number(ex.get("arithmetic_excess_return")) if auth_ready else None,
                "geometric_relative_return": clean_number(ex.get("geometric_relative_return")) if auth_ready else None,
                "excess_status": "READY" if auth_ready else "UNAVAILABLE", "excess_reason": None if auth_ready else (r.get("authoritative_reason") or "benchmark data unavailable"),
                "stored_benchmark_nav": clean_number(r.get("stored_benchmark_nav")),
                "stored_benchmark_nav_is_placeholder": bool(r.get("stored_benchmark_nav_is_placeholder")),
                "authoritative_benchmark_nav": clean_number(r.get("authoritative_benchmark_nav")),
                "authoritative_nav": clean_number(r.get("authoritative_nav")),
                "authoritative_prev_nav": clean_number(r.get("authoritative_prev_nav")),
                "authoritative_daily_return": clean_number(r.get("authoritative_daily_return")),
                "authoritative_status": auth_status,
                "authoritative_reason": r.get("authoritative_reason"),
                "authoritative_source": r.get("authoritative_source"),
                "daily_pnl_cny": clean_number(r.get("daily_pnl_cny")),
                "total_equity_cny": clean_number(r.get("total_equity_cny")),
                "is_first_day": bool(r.get("is_first_day")),
                "inception_date": r.get("inception_date"),
                "excess": ex, "formulas": EXCESS_FORMULAS,
            }
            accounts[aid] = rec
            paper_rows.append(rec)
        else:
            stored_nav = clean_number(r.get("stored_nav"))
            stored_placeholder = bool(r.get("stored_nav_is_placeholder") or (bm.get("is_first_day") and stored_nav is not None and abs(stored_nav - 1.0) < 1e-9))
            benchmarks[aid] = {
                **bm,
                "account_id": aid, "strategy_id": r.get("strategy_id"),
                "account_type": r.get("account_type"),
                "benchmark_status": auth_status,
                "benchmark_reason": r.get("authoritative_reason") if not auth_ready else bm.get("reason"),
                "benchmark_interval": bm.get("interval"),
                "benchmark_return": clean_number(r.get("authoritative_daily_return")) if auth_ready else None,
                "matched_interval_return": clean_number(r.get("authoritative_daily_return")) if auth_ready else None,
                "standard_daily_return": clean_number(bm.get("standard_daily_return")) if auth_ready else None,
                "authoritative_nav": clean_number(r.get("authoritative_nav")),
                "authoritative_prev_nav": clean_number(r.get("authoritative_prev_nav")),
                "authoritative_daily_return": clean_number(r.get("authoritative_daily_return")),
                "authoritative_status": auth_status,
                "authoritative_reason": r.get("authoritative_reason"),
                "authoritative_source": r.get("authoritative_source"),
                "authoritative_series": r.get("authoritative_series") or [],
                "stored_nav": stored_nav,
                "stored_daily_return": clean_number(r.get("stored_daily_return")),
                "stored_nav_is_placeholder": stored_placeholder,
                "stored_placeholder": stored_placeholder,
                "stored_nav_matches_authoritative": bool(r.get("stored_nav_matches_authoritative")),
                "deprecated_stored_value": clean_number(r.get("stored_daily_return")),
            }
    # aggregate across tradable PAPER accounts on the date
    initial_total = 0.0
    total_eq = 0.0
    total_pnl = 0.0
    for a in paper_rows:
        if a.get("total_equity_cny") is not None:
            total_eq += a["total_equity_cny"]
        if a.get("daily_pnl_cny") is not None:
            total_pnl += a["daily_pnl_cny"]
    # initial capital from accounts table to avoid guessing from returns
    try:
        with ro_connection(db, snapshot=True) as con:
            row = con.execute("SELECT COALESCE(SUM(CAST(initial_capital AS REAL)),0) s FROM accounts WHERE account_type='PAPER'").fetchone()
            initial_total = float(row["s"] or 0.0) if row else 0.0
    except Exception:  # noqa: BLE001
        initial_total = 0.0
    agg_abs = (total_pnl / initial_total) if initial_total > 0 and paper_rows else None
    csi = benchmarks.get("B002") or {}
    ew = benchmarks.get("B001") or {}
    bm_ret = csi.get("benchmark_return")
    bm_status = csi.get("benchmark_status")
    from quantlab.paper.benchmark import excess_return_metrics

    agg_ex = excess_return_metrics(agg_abs, bm_ret, benchmark_status=str(bm_status or "WAITING_FOR_DATA"), benchmark_reason=csi.get("reason"), interval=csi.get("interval"))
    aggregate = {
        "absolute_return": agg_abs,
        "benchmark_return": clean_number(bm_ret),
        "benchmark_interval": csi.get("interval"),
        "benchmark_status": bm_status,
        "benchmark_reason": csi.get("reason"),
        "arithmetic_excess_return": clean_number(agg_ex.get("arithmetic_excess_return")),
        "geometric_relative_return": clean_number(agg_ex.get("geometric_relative_return")),
        "standard_csi500_return": clean_number(csi.get("standard_daily_return")),
        "matched_csi500_return": clean_number(bm_ret),
        "authoritative_csi500_nav": clean_number(csi.get("authoritative_nav")),
        "authoritative_equal_weight_nav": clean_number(ew.get("authoritative_nav")),
        "matched_equal_weight_return": clean_number(ew.get("benchmark_return")),
        "standard_equal_weight_return": clean_number(ew.get("standard_daily_return")),
        "total_equity_cny": round(total_eq, 2) if paper_rows else None,
        "daily_pnl_cny": round(total_pnl, 2) if paper_rows else None,
        "initial_capital_cny": round(initial_total, 2) if initial_total else None,
        "excess": agg_ex,
    }
    overall_status = READY if bm_status == READY and csi.get("evaluable") else str(bm_status or "WAITING_FOR_DATA")
    return {
        "schema": BENCHMARK_SCHEMA,
        "view_label": VIEW_LABEL,
        "status": overall_status,
        "available": overall_status == READY,
        "reason": None if overall_status == READY else (csi.get("reason") or "benchmark not evaluable"),
        "trading_date": check.get("trading_date"),
        "previous_trading_day": check.get("previous_trading_day"),
        "benchmarks": benchmarks,
        "accounts": accounts,
        "aggregate": aggregate,
        "definitions": BENCHMARK_DEFINITIONS,
        "formulas": EXCESS_FORMULAS,
        "source": SOURCE,
        "restatement": {
            "label": VIEW_LABEL,
            "original_paper_db_modified": False,
            "note": "ORIGINAL nav_history benchmark_nav=1.000000 placeholder rows are preserved in the DB; this derived view computes matched-interval returns from local standardized data. The DB is never rewritten here.",
        },
        "synthetic_demo": False,
        "read_only": True,
    }


def get_benchmark_view(ctx: Any, date: str | None = None) -> dict[str, Any]:
    day_s = date[:10] if date else None
    key = {"date": day_s}
    try:
        return ctx.cached("benchmark_v2", key, lambda: _build(ctx, day_s), ttl=60.0)
    except Exception as exc:  # noqa: BLE001
        return _empty(f"benchmark view unavailable: {type(exc).__name__}: {exc}", date=day_s, status="UNAVAILABLE")


__all__ = ["get_benchmark_view", "VIEW_LABEL", "SOURCE"]
