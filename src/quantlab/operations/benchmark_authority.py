"""Unified Derived Benchmark v2 authority (Phase 8.3.2).

There is exactly **one** benchmark algorithm: :func:`quantlab.paper.benchmark.benchmark_cumulative_nav`
(exposed through :func:`benchmark_check_for_paper_store`).  This module does not
implement another calculation — it wraps that resolver and normalises its output
into a stable, explicit restated-field contract consumed by:

* CLI / runtime export / dashboard / AI tools / study reports,
* web services (which additionally reuse the same resolver).

The original paper ledger is **never** rewritten.  When the stored first-day
benchmark NAV is the legacy ``1.000000`` placeholder, the derived value is shown
with an explicit ``restatement_reason`` and the original stored value is preserved
under ``original_stored_nav`` / ``original_daily_return``.

Contract fields per account/benchmark:
``original_stored_nav``, ``derived_nav``, ``original_daily_return``,
``derived_daily_return``, ``cumulative_return``, ``benchmark_status``,
``benchmark_source``, ``restatement_reason``, ``calculation_version``,
``matched_interval``.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any

from quantlab.paper.benchmark import (
    BENCHMARK_SCHEMA,
    READY,
    benchmark_check_for_paper_store,
    excess_return_metrics,
)
from quantlab.paper.util import iso_ts

AUTHORITY_SCHEMA = "quantlab.benchmark_authority.v2"
CALCULATION_VERSION = "quantlab.paper_benchmark.v2"
RESTATEMENT_LABEL = "RESTATED_DERIVED_BENCHMARK_VIEW"

RESTATEMENT_REASONS = {
    "placeholder_first_day": (
        "ORIGINAL_STORED_NAV_PLACEHOLDER: legacy first-day stored benchmark_nav=1.000000 was written before the "
        "matched-interval resolver existed; derived v2 recomputes the matched-interval path from local standardized "
        "index_bars/stock_bars. Original ledger rows are immutable and never rewritten."
    ),
    "stored_differs": (
        "DERIVED_V2_DIFFERS_FROM_STORED: stored ledger value does not match the canonical matched-interval "
        "benchmark calculation; derived value is authoritative for display/excess while the stored row stays immutable."
    ),
}


class _ROAdapter:
    def __init__(self, con: sqlite3.Connection):
        self._con = con

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self._con.execute(sql, params).fetchall()]

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        r = self._con.execute(sql, params).fetchone()
        return dict(r) if r is not None else None


def _ro_connect(path: Path) -> sqlite3.Connection:
    from quantlab.paper.db import read_only_uri

    con = sqlite3.connect(read_only_uri(path), uri=True, timeout=10.0)
    con.row_factory = sqlite3.Row
    return con


def _f(x: Any) -> float | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v


def capital_weighted_daily_return(*, total_equity: float | None, previous_total_equity: float | None, daily_pnl: float | None, initial_capital: float | None) -> tuple[float | None, str]:
    """Single shared capital-weighted portfolio daily return calculation.

    Uses total equity change vs the previous trading day's aggregate equity; falls back to
    daily PnL / initial capital only when no previous equity is available (first day).
    """
    if previous_total_equity and total_equity is not None:
        return total_equity / previous_total_equity - 1.0, "capital_weighted_total_equity_change"
    if initial_capital and daily_pnl is not None:
        return daily_pnl / initial_capital, "daily_pnl_over_initial_capital"
    if initial_capital and total_equity is not None and previous_total_equity is None:
        return total_equity / initial_capital - 1.0, "total_equity_over_initial_capital"
    return None, "unavailable"


def build_benchmark_authority(
    store: Any,
    *,
    date: str | None = None,
    paper_store: Any = None,
    paper_db: Path | str | None = None,
) -> dict[str, Any]:
    """Build the unified derived benchmark v2 authority view for ``date`` (latest if omitted)."""
    arts = Path(store.settings.artifacts_dir)
    pdb = Path(paper_db) if paper_db else (arts / "paper" / "paper.sqlite")
    if not pdb.exists():
        return {
            "schema": AUTHORITY_SCHEMA, "calculation_version": CALCULATION_VERSION, "view_label": RESTATEMENT_LABEL,
            "available": False, "reason": "paper.sqlite not found", "trading_date": date,
            "accounts": {}, "benchmarks": {}, "aggregate": None, "series": None,
            "source": "derived v2 from local standardized data (read-only)", "read_only": True, "generated_at": iso_ts(),
        }
    owned_con = None
    try:
        if paper_store is None:
            owned_con = _ro_connect(pdb)
            paper_store = _ROAdapter(owned_con)
        # determine target date and nav history
        if date is None:
            with contextlib.suppress(Exception):
                r = paper_store.fetchone("SELECT MAX(trading_date) d FROM nav_history")
                date = str(r["d"])[:10] if r and r.get("d") else None
        if date is None:
            return {
                "schema": AUTHORITY_SCHEMA, "calculation_version": CALCULATION_VERSION, "view_label": RESTATEMENT_LABEL,
                "available": False, "reason": "no nav_history rows", "trading_date": None,
                "accounts": {}, "benchmarks": {}, "aggregate": None, "series": None,
                "source": "derived v2 from local standardized data (read-only)", "read_only": True, "generated_at": iso_ts(),
            }
        from quantlab.paper.data import MarketData

        data = MarketData(store)
        try:
            check = benchmark_check_for_paper_store(paper_store, data, date)
        except Exception as exc:  # noqa: BLE001
            return {
                "schema": AUTHORITY_SCHEMA, "calculation_version": CALCULATION_VERSION, "view_label": RESTATEMENT_LABEL,
                "available": False, "reason": f"benchmark computation failed: {type(exc).__name__}: {exc}", "trading_date": date,
                "accounts": {}, "benchmarks": {}, "aggregate": None, "series": None,
                "source": "derived v2 from local standardized data (read-only)", "read_only": True, "generated_at": iso_ts(),
            }
        accounts_tbl = {str(r["account_id"]): r for r in paper_store.fetchall("SELECT * FROM accounts ORDER BY account_id")}
        nav_rows = paper_store.fetchall("SELECT * FROM nav_history ORDER BY trading_date, account_id")
        nav_by_acc: dict[str, list[dict[str, Any]]] = {}
        for r in nav_rows:
            nav_by_acc.setdefault(str(r["account_id"]), []).append(r)
        all_dates = sorted({str(r["trading_date"])[:10] for r in nav_rows if str(r["trading_date"])[:10] <= str(date)[:10]})
        accounts_out: dict[str, Any] = {}
        benchmarks_out: dict[str, Any] = {}
        paper_rows: list[dict[str, Any]] = []
        for rec in check.get("accounts", []):
            aid = str(rec["account_id"])
            acc = accounts_tbl.get(aid) or {}
            bm = rec.get("benchmark") or {}
            auth_status = rec.get("authoritative_status") or bm.get("status")
            auth_ready = auth_status == READY and rec.get("authoritative_nav") is not None
            if rec.get("account_type") == "PAPER":
                ex = rec.get("excess") or {}
                if not auth_ready:
                    ex = {**ex, "status": "UNAVAILABLE", "reason": rec.get("authoritative_reason") or "benchmark unavailable", "benchmark_return": None, "arithmetic_excess_return": None, "geometric_relative_return": None}
                nav_hist = nav_by_acc.get(aid, [])
                latest_row = next((r for r in reversed(nav_hist) if str(r["trading_date"])[:10] == str(date)[:10]), None)
                init = _f(acc.get("initial_capital"))
                eq = _f(latest_row.get("total_equity")) if latest_row is not None else _f(acc.get("total_equity"))
                cum = ((eq / init - 1.0) if (eq is not None and init) else None)
                abs_ret = _f(latest_row.get("daily_return")) if latest_row is not None else None
                rec_ex = excess_return_metrics(abs_ret, rec.get("authoritative_daily_return") if auth_ready else None,
                                               benchmark_status=str(auth_status), benchmark_reason=rec.get("authoritative_reason"),
                                               interval=bm.get("interval"))
                stored_account_nav = _f(latest_row.get("nav")) if latest_row is not None else _f(acc.get("nav"))
                stored_account_dr = _f(latest_row.get("daily_return")) if latest_row is not None else None
                derived_bm_nav = _f(rec.get("authoritative_benchmark_nav") or rec.get("authoritative_nav")) if auth_ready else None
                stored_bm_nav = _f(latest_row.get("benchmark_nav")) if latest_row is not None else None
                item = {
                    "account_id": aid, "strategy_id": rec.get("strategy_id"), "account_type": "PAPER",
                    "trading_date": str(date)[:10],
                    # Benchmark-level restatement contract (same meaning as B001/B002 rows)
                    "original_stored_nav": stored_bm_nav,
                    "derived_nav": derived_bm_nav,
                    "original_daily_return": None,  # benchmark daily return is not stored separately for PAPER rows
                    "derived_daily_return": rec.get("authoritative_daily_return") if auth_ready else None,
                    "benchmark_cumulative_return": (round(float(derived_bm_nav) - 1.0, 8) if derived_bm_nav is not None else None),
                    "benchmark_restatement_reason": None,
                    "benchmark_unavailable_reason": None if auth_ready else (rec.get("authoritative_reason") or bm.get("reason") or "benchmark unavailable"),
                    # Account-level NAV/return fields (explicit, never conflated with benchmark NAV)
                    "account_original_stored_nav": stored_account_nav,
                    "account_nav": stored_account_nav,
                    "account_original_daily_return": stored_account_dr,
                    "account_daily_return": abs_ret,
                    "account_cumulative_return": round(cum, 8) if cum is not None else None,
                    "account_nav_source": "nav_history.nav/original_ledger",
                    "cumulative_return": round(cum, 8) if cum is not None else None,
                    "total_equity_cny": round(eq, 2) if eq is not None else None,
                    "initial_capital_cny": init,
                    "daily_pnl_cny": _f(latest_row.get("daily_pnl")) if latest_row is not None else None,
                    "benchmark_account_id": "B001" if str(acc.get("benchmark_id") or "").upper() in ("B001", "EW_MARKET") else "B002",
                    "benchmark_status": str(auth_status),
                    "benchmark_source": rec.get("authoritative_source") or bm.get("source") or "local_standardized_data",
                    "benchmark_matched_return": rec.get("authoritative_daily_return") if auth_ready else None,
                    "benchmark_standard_daily_return": bm.get("standard_daily_return") if auth_ready else None,
                    "benchmark_nav": derived_bm_nav,
                    "stored_benchmark_nav": stored_bm_nav,
                    "arithmetic_excess_return": rec_ex.get("arithmetic_excess_return"),
                    "geometric_relative_return": rec_ex.get("geometric_relative_return"),
                    "matched_interval": bm.get("interval"),
                    "calculation_version": CALCULATION_VERSION,
                    "restatement_reason": None,
                    "restated": False,
                    "is_first_day": bool(rec.get("is_first_day")),
                }
                accounts_out[aid] = item
                paper_rows.append(item)
            else:
                stored_nav = _f(rec.get("stored_nav"))
                derived_nav = rec.get("authoritative_nav") if auth_ready else None
                stored_dr = _f(rec.get("stored_daily_return"))
                derived_dr = rec.get("authoritative_daily_return") if auth_ready else None
                raw_series = rec.get("authoritative_series") or []
                placeholder_dates = [
                    str(x.get("trading_date"))[:10] for x in raw_series if x.get("stored_is_placeholder")
                ]
                # The legacy first-day placeholder row contaminates the stored cumulative path
                # for every later date even when the latest stored row is no longer 1.0.
                placeholder = bool(
                    rec.get("stored_nav_is_placeholder")
                    or placeholder_dates
                    or (bm.get("is_first_day") and stored_nav is not None and abs(stored_nav - 1.0) < 1e-9 and derived_nav is not None and abs(float(derived_nav) - 1.0) > 1e-5)
                )
                differs = bool(
                    stored_nav is not None and derived_nav is not None and abs(stored_nav - float(derived_nav)) > 1e-5
                ) or bool(stored_dr is not None and derived_dr is not None and abs(stored_dr - float(derived_dr)) > 1e-5)
                reason = None
                if placeholder:
                    reason = RESTATEMENT_REASONS["placeholder_first_day"]
                elif differs:
                    reason = RESTATEMENT_REASONS["stored_differs"]
                series = []
                for x in raw_series:
                    series.append({
                        "trading_date": x.get("trading_date"), "derived_nav": _f(x.get("nav")),
                        "derived_daily_return": _f(x.get("daily_return")),
                        "original_stored_nav": _f(x.get("stored_nav")),
                        "original_daily_return": None,
                        "stored_is_placeholder": bool(x.get("stored_is_placeholder")),
                        "status": x.get("status"), "reason": x.get("reason"),
                    })
                item = {
                    "account_id": aid, "strategy_id": rec.get("strategy_id"), "account_type": rec.get("account_type"),
                    "trading_date": str(date)[:10],
                    "original_stored_nav": stored_nav,
                    "derived_nav": _f(derived_nav),
                    "original_daily_return": stored_dr,
                    "derived_daily_return": _f(derived_dr),
                    "cumulative_return": (round(float(derived_nav) - 1.0, 8) if derived_nav is not None else None),
                    "account_original_stored_nav": stored_nav,
                    "account_nav": _f(derived_nav),
                    "account_original_daily_return": stored_dr,
                    "account_daily_return": _f(derived_dr),
                    "account_cumulative_return": (round(float(derived_nav) - 1.0, 8) if derived_nav is not None else None),
                    "benchmark_cumulative_return": (round(float(derived_nav) - 1.0, 8) if derived_nav is not None else None),
                    "benchmark_status": str(auth_status),
                    "benchmark_reason": rec.get("authoritative_reason") or bm.get("reason"),
                    "reason": None if auth_ready else (rec.get("authoritative_reason") or bm.get("reason") or "benchmark unavailable"),
                    "benchmark_source": rec.get("authoritative_source") or bm.get("source") or "local_standardized_data",
                    "restatement_reason": reason,
                    "restated": reason is not None,
                    "is_placeholder_original": placeholder,
                    "placeholder_dates": placeholder_dates,
                    "stored_is_placeholder": placeholder,
                    "stored_nav_matches_authoritative": bool(rec.get("stored_nav_matches_authoritative")),
                    "matched_interval": bm.get("interval"),
                    "standard_daily_return": _f(bm.get("standard_daily_return")),
                    "calculation_version": CALCULATION_VERSION,
                    "derived_series": series,
                    "two_day": {
                        "derived_nav_latest": _f(derived_nav),
                        "original_stored_nav_latest": stored_nav,
                    },
                }
                benchmarks_out[aid] = item
                accounts_out[aid] = item
        # propagate benchmark placeholder/restatement reason to PAPER rows (consistent contract)
        for prow in paper_rows:
            bmk = benchmarks_out.get(str(prow.get("benchmark_account_id") or "")) or {}
            stored_bm = prow.get("original_stored_nav")
            derived_bm = prow.get("derived_nav")
            differs = stored_bm is not None and derived_bm is not None and abs(float(stored_bm) - float(derived_bm)) > 1e-5
            if differs or bmk.get("is_placeholder_original") or bmk.get("placeholder_dates"):
                reason = bmk.get("restatement_reason") or (RESTATEMENT_REASONS["stored_differs"] if differs else RESTATEMENT_REASONS["placeholder_first_day"])
                prow["restatement_reason"] = reason
                prow["benchmark_restatement_reason"] = reason
                prow["restated"] = True
            if prow.get("benchmark_status") != READY:
                prow["benchmark_unavailable_reason"] = prow.get("benchmark_unavailable_reason") or bmk.get("reason") or "benchmark unavailable"
        # aggregate across tradable PAPER accounts
        initial_total = sum((a.get("initial_capital_cny") or 0.0) for a in paper_rows)
        total_eq = sum((a.get("total_equity_cny") or 0.0) for a in paper_rows)
        total_pnl = sum((a.get("daily_pnl_cny") or 0.0) for a in paper_rows)
        agg_abs_cum = (total_eq / initial_total - 1.0) if initial_total > 0 and paper_rows else None
        prev_eq = None
        if all_dates:
            prev_date = None
            for d in all_dates:
                if d < str(date)[:10]:
                    prev_date = d
            if prev_date is not None:
                prev_eq = sum(
                    (_f(next((r for r in reversed(nav_by_acc.get(str(a["account_id"]), [])) if str(r["trading_date"])[:10] == prev_date), {}).get("total_equity")) or 0.0)
                    for a in paper_rows
                )
        agg_daily, agg_daily_basis = capital_weighted_daily_return(
            total_equity=total_eq if paper_rows else None, previous_total_equity=prev_eq,
            daily_pnl=total_pnl if paper_rows else None, initial_capital=initial_total if paper_rows else None,
        )
        if paper_rows and len(all_dates) == 1 and prev_eq is None:
            agg_daily = (total_pnl / initial_total) if initial_total > 0 else None
            agg_daily_basis = "daily_pnl_over_initial_capital"
        csi = benchmarks_out.get("B002") or {}
        ew = benchmarks_out.get("B001") or {}
        agg_ex = excess_return_metrics(agg_daily, csi.get("derived_daily_return"), benchmark_status=str(csi.get("benchmark_status") or "WAITING_FOR_DATA"), benchmark_reason=None if csi.get("benchmark_status") == READY else "benchmark unavailable", interval=csi.get("matched_interval"))
        aggregate = {
            "trading_date": str(date)[:10],
            "n_paper_accounts": len(paper_rows),
            "initial_capital_cny": round(initial_total, 2) if initial_total else None,
            "total_equity_cny": round(total_eq, 2) if paper_rows else None,
            "daily_pnl_cny": round(total_pnl, 2) if paper_rows else None,
            "derived_daily_return": agg_daily,
            "capital_weighted_daily_return": agg_daily,
            "derived_daily_return_basis": agg_daily_basis,
            "absolute_return": agg_daily,
            "derived_cumulative_return": agg_abs_cum,
            "cumulative_return": agg_abs_cum,
            "benchmark_status": csi.get("benchmark_status"),
            "benchmark_source": csi.get("benchmark_source"),
            "csi500_matched_return": csi.get("derived_daily_return"),
            "csi500_cumulative_return": csi.get("cumulative_return"),
            "csi500_derived_nav": csi.get("derived_nav"),
            "csi500_original_stored_nav": csi.get("original_stored_nav"),
            "equal_weight_matched_return": ew.get("derived_daily_return"),
            "equal_weight_cumulative_return": ew.get("cumulative_return"),
            "equal_weight_derived_nav": ew.get("derived_nav"),
            "arithmetic_excess_return": agg_ex.get("arithmetic_excess_return"),
            "geometric_relative_return": agg_ex.get("geometric_relative_return"),
            "matched_interval": csi.get("matched_interval"),
            "calculation_version": CALCULATION_VERSION,
        }
        # benchmark derived NAV series for charts (authoritative, never stored placeholders)
        series_dates = all_dates
        b_series = {}
        for bid in ("B001", "B002"):
            item = benchmarks_out.get(bid) or {}
            smap = {str(x.get("trading_date"))[:10]: x.get("derived_nav") for x in item.get("derived_series") or []}
            b_series[bid] = [smap.get(d) for d in series_dates]
        agg_nav: list[float | None] = []
        for d in series_dates:
            eq_d = sum((_f(r.get("total_equity")) or 0.0) for a in paper_rows for r in nav_by_acc.get(str(a["account_id"]), []) if str(r["trading_date"])[:10] == d)
            agg_nav.append(round(eq_d / initial_total, 8) if initial_total else None)
        return {
            "schema": AUTHORITY_SCHEMA,
            "benchmark_schema": BENCHMARK_SCHEMA,
            "calculation_version": CALCULATION_VERSION,
            "view_label": RESTATEMENT_LABEL,
            "available": True,
            "trading_date": str(date)[:10],
            "previous_trading_day": check.get("previous_trading_day"),
            "accounts": accounts_out,
            "benchmarks": benchmarks_out,
            "aggregate": aggregate,
            "series": {
                "dates": series_dates,
                "B001_equal_weight_derived_nav": b_series["B001"],
                "B002_csi500_derived_nav": b_series["B002"],
                "paper_aggregate_derived_nav": agg_nav,
            },
            "placeholder_rows_count": sum(
                len(
                    set(b.get("placeholder_dates") or [])
                    | ({str(date)[:10]} if b.get("is_placeholder_original") else set())
                )
                for b in benchmarks_out.values()
                if b.get("is_placeholder_original")
            ),
            "placeholders": [
                {
                    "account_id": aid, "trading_date": str(date)[:10],
                    "original_stored_nav": b.get("original_stored_nav"), "derived_nav": b.get("derived_nav"),
                    "placeholder_dates": b.get("placeholder_dates") or [],
                    "reason": b.get("restatement_reason"), "preserved_original": True,
                }
                for aid, b in benchmarks_out.items() if b.get("is_placeholder_original")
            ],
            "definitions": check.get("definitions"),
            "formulas": check.get("formulas"),
            "source": "derived v2 from local standardized index_bars/stock_bars (read-only; ORIGINAL paper DB never rewritten)",
            "restatement": {
                "label": RESTATEMENT_LABEL,
                "original_paper_db_modified": False,
                "note": "ORIGINAL nav_history placeholder/legacy benchmark rows are preserved; derived v2 is authoritative for display and relative returns.",
            },
            "read_only": True,
            "generated_at": iso_ts(),
        }
    finally:
        if owned_con is not None:
            owned_con.close()


__all__ = [
    "AUTHORITY_SCHEMA", "CALCULATION_VERSION", "RESTATEMENT_LABEL", "RESTATEMENT_REASONS",
    "capital_weighted_daily_return", "build_benchmark_authority",
]
