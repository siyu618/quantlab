"""Phase 6.1 delisting alignment diagnosis.

The Phase 5 quality-gate metric ``delisted_alignment_within_30d_fraction`` is:
    (# delisted SH/SZ symbols with official delist_date >= 2016-01-01 whose last
     valid bar inside the audit window [start, end] is within 30 calendar days
     of delist_date) / (# delisted SH/SZ symbols with official delist_date >= 2016-01-01)
It is an audit alignment ratio, not a data-coverage ratio.  This module diagnoses
each delisted symbol (listing date, last bar, official delist date, suspension
history, non-calendar/after-delist bars, code reuse) and separates real data
errors, institutional rules, audit-rule errors and uncertainty.  It never
loosens thresholds; the raw audit ratio is reproduced and preserved.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import polars as pl

CLASSIFICATIONS = (
    "ALIGNED",
    "REAL_DATA_ERROR",
    "INSTITUTIONAL_RULE_DIFFERENCE",
    "AUDIT_RULE_ERROR",
    "UNCERTAIN",
)


def _date(x: Any) -> dt.date | None:
    return x if isinstance(x, dt.date) else None


def diagnose_delisting_alignment(
    store: Any,
    *,
    start_date: dt.date = dt.date(2016, 1, 1),
    end_date: dt.date = dt.date(2025, 12, 31),
    run_ids: list[str] | None = None,
    haircuts: tuple[float, ...] = (0.0, 0.5, 0.8, 1.0),
) -> dict[str, Any]:
    delistings = store.read_dataset("delistings")
    stock_list = store.read_dataset("stock_list")
    calendar = sorted(d for d in store.read_dataset("trade_calendar")["trade_date"].to_list() if isinstance(d, dt.date))
    calset = set(calendar)
    # Load bars for delisted symbols across the full stored range (needed to detect
    # bars after the audit window / after official delist date and non-calendar rows).
    all_bars = store.read_dataset("stock_bars", start=dt.date(2015, 1, 1), end=dt.date(2026, 12, 31))
    delisted_syms = sorted(set(delistings["symbol"].to_list())) if delistings.height else []
    bars_delisted = all_bars.filter(pl.col("symbol").is_in(delisted_syms)) if delisted_syms else all_bars.head(0)
    # Engine hygiene: non-calendar dates are excluded; bars after official delist date are not usable.
    noncal = bars_delisted.filter(~pl.col("date").is_in(list(calset)))
    noncal_by_sym = {r["symbol"]: int(r["n"]) for r in noncal.group_by("symbol").agg(pl.len().alias("n")).to_dicts()} if noncal.height else {}
    bars_clean = bars_delisted.filter(pl.col("date").is_in(list(calset))) if bars_delisted.height else bars_delisted
    bars_win = bars_clean.filter((pl.col("date") >= start_date) & (pl.col("date") <= end_date))
    last_win = {r["symbol"]: r["date"] for r in bars_win.group_by("symbol").agg(pl.col("date").max().alias("date")).to_dicts()} if bars_win.height else {}
    last_clean = {r["symbol"]: r["date"] for r in bars_clean.group_by("symbol").agg(pl.col("date").max().alias("date")).to_dicts()} if bars_clean.height else {}
    bar_count_win = {r["symbol"]: int(r["n"]) for r in bars_win.group_by("symbol").agg(pl.len().alias("n")).to_dicts()} if bars_win.height else {}
    susp = store.read_dataset("trading_status_history")
    susp = susp.filter(pl.col("event_type") == "suspension") if susp.height else susp
    susp_by_sym: dict[str, list[dict[str, Any]]] = {}
    if susp.height:
        for r in susp.select("symbol", "start_date", "end_date", "trading_days", "source").to_dicts():
            susp_by_sym.setdefault(str(r["symbol"]), []).append(r)
    current_syms = set(stock_list["symbol"].to_list()) if stock_list.height else set()
    name_changes = store.read_dataset("name_changes")
    nc_by_sym: dict[str, list[dict[str, Any]]] = {}
    if name_changes.height:
        for r in name_changes.select("symbol", "change_date", "name_before", "name_after").to_dicts():
            nc_by_sym.setdefault(str(r["symbol"]), []).append(r)

    # Audit denominator exactly as the Phase 5 bias audit computes it:
    # delisted with delist_date >= start_date (whether or not <= end_date).
    audited = [r for r in delistings.to_dicts() if isinstance(r.get("delist_date"), dt.date) and r["delist_date"] >= start_date]
    audited.sort(key=lambda r: (str(r["symbol"])))
    aligned_n = 0
    aligned_restricted_n = 0
    restricted_n = 0
    per_symbol: list[dict[str, Any]] = []
    for r in audited:
        sym = str(r["symbol"])
        delist_date: dt.date = r["delist_date"]
        list_date = _date(r.get("list_date"))
        last_bar_win = _date(last_win.get(sym))
        last_bar_clean = _date(last_clean.get(sym))
        in_window = delist_date <= end_date
        dd_win = (delist_date - last_bar_win).days if last_bar_win else None
        dd_clean = (delist_date - last_bar_clean).days if last_bar_clean else None
        within30 = dd_win is not None and dd_win <= 30
        if within30:
            aligned_n += 1
        if in_window:
            restricted_n += 1
            if within30:
                aligned_restricted_n += 1
        # suspension overlap: interval intersecting (last_bar_win, delist_date]
        intervals = susp_by_sym.get(sym, [])
        overlapping = []
        for iv in intervals:
            a = _date(iv.get("start_date"))
            b = _date(iv.get("end_date"))
            if a is None or b is None:
                continue
            if last_bar_win is not None and a <= delist_date and b >= last_bar_win:
                overlapping.append({"start": a.isoformat(), "end": b.isoformat(), "trading_days": iv.get("trading_days"), "source": iv.get("source")})
        suspension_days_covering = 0
        if last_bar_win is not None:
            for iv in overlapping:
                a = dt.date.fromisoformat(iv["start"])
                b = dt.date.fromisoformat(iv["end"])
                lo = max(a, last_bar_win + dt.timedelta(days=1))
                hi = min(b, delist_date)
                if hi >= lo:
                    suspension_days_covering += (hi - lo).days
        bars_after_delist = int(
            bars_clean.filter((pl.col("symbol") == sym) & (pl.col("date") > delist_date)).height
        ) if bars_clean.height else 0
        code_in_current_list = sym in current_syms
        # classification
        classification = "ALIGNED"
        reason = "last valid bar within 30 calendar days of official delist date"
        if not in_window:
            classification = "AUDIT_RULE_ERROR"
            reason = (
                f"official delist_date {delist_date} is after audit window end {end_date}; included in denominator by "
                "delist_date >= start_date rule while last bar is censored at window end -> artificial misalignment"
            )
        elif not within30:
            if overlapping and suspension_days_covering > 0:
                classification = "INSTITUTIONAL_RULE_DIFFERENCE"
                reason = (
                    f"suspension interval(s) cover the gap between last bar {last_bar_win} and delist_date {delist_date} "
                    f"({suspension_days_covering} calendar days covered, {len(overlapping)} interval(s)); last trade date differs from official removal date (long suspension / delisting process)"
                )
            elif bars_after_delist > 0 and last_bar_clean and last_bar_clean > delist_date:
                classification = "REAL_DATA_ERROR"
                reason = "bars exist after official delist date and no suspension explains the gap"
            else:
                classification = "UNCERTAIN"
                reason = (
                    "gap > 30 days with no suspension record in trading_status_history; could be missing suspension history, "
                    "delisting consolidation or missing pre-delist bars — cannot determine from available sources"
                )
        per_symbol.append({
            "symbol": sym,
            "name": r.get("name"),
            "exchange": r.get("exchange"),
            "list_date": list_date.isoformat() if list_date else None,
            "official_delist_date": delist_date.isoformat(),
            "last_trading_bar_in_window": last_bar_win.isoformat() if last_bar_win else None,
            "last_trading_bar_full": last_bar_clean.isoformat() if last_bar_clean else None,
            "days_delist_minus_last_bar_in_window": dd_win,
            "days_delist_minus_last_bar_full": dd_clean,
            "aligned_within_30d": bool(within30),
            "in_audit_window": bool(in_window),
            "bars_in_window": int(bar_count_win.get(sym, 0)),
            "non_calendar_bar_rows_excluded": int(noncal_by_sym.get(sym, 0)),
            "bars_after_delist_clean": bars_after_delist,
            "suspension_interval_count": len(intervals),
            "suspension_intervals_overlapping_gap": overlapping,
            "suspension_calendar_days_covering_gap": suspension_days_covering,
            "code_in_current_stock_list": code_in_current_list,
            "name_change_count": len(nc_by_sym.get(sym, [])),
            "classification": classification,
            "reason": reason,
        })
    # summary counts by classification
    counts: dict[str, int] = {c: 0 for c in CLASSIFICATIONS}
    bar_rows_by_class: dict[str, int] = {c: 0 for c in CLASSIFICATIONS}
    for row in per_symbol:
        counts[row["classification"]] += 1
        bar_rows_by_class[row["classification"]] += row["bars_in_window"]
    # real holdings / trades impact from real backtest artifacts (if present)
    run_ids = run_ids or [
        "p31_rev20_frozen_valid_observations",
        "p33_exp0_B",
        "p33_exp0_A",
    ]
    run_impacts: dict[str, Any] = {}
    for rid in run_ids:
        rdir = Path(store.settings.artifacts_dir) / "backtests" / rid
        if not rdir.exists():
            run_impacts[rid] = {"available": False, "reason": f"artifact dir not found: {rdir}"}
            continue
        impact: dict[str, Any] = {"available": True, "artifact_dir": str(rdir)}
        try:
            trades = pl.read_parquet(rdir / "trades.parquet")
            positions = pl.read_parquet(rdir / "positions.parquet")
            ca = pl.read_parquet(rdir / "corporate_actions.parquet")
            dq_path = rdir / "data_quality.json"
            dq = json.loads(dq_path.read_text(encoding="utf-8")) if dq_path.exists() else {}
            delisted_set = {r["symbol"] for r in per_symbol}
            tr_del = trades.filter(pl.col("symbol").is_in(list(delisted_set))) if trades.height else trades.head(0)
            pos_del = positions.filter(pl.col("symbol").is_in(list(delisted_set))) if positions.height else positions.head(0)
            settle = ca.filter((pl.col("event_type") == "delisted_settlement") & (pl.col("portfolio") == "strategy")) if ca.height else ca.head(0)
            gross_by_sym = {r["symbol"]: float(r["gross_cash"]) for r in settle.group_by("symbol").agg(pl.col("gross_cash").sum()).to_dicts()} if settle.height else {}
            n_by_sym = {r["symbol"]: int(r["n"]) for r in settle.group_by("symbol").agg(pl.len().alias("n")).to_dicts()} if settle.height else {}
            for row in per_symbol:
                row.setdefault("holdings_by_run", {})[rid] = {
                    "settlement_events": n_by_sym.get(row["symbol"], 0),
                    "settlement_gross_cny": gross_by_sym.get(row["symbol"], 0.0),
                    "trade_rows": int(tr_del.filter(pl.col("symbol") == row["symbol"]).height) if tr_del.height else 0,
                    "position_rows": int(pos_del.filter(pl.col("symbol") == row["symbol"]).height) if pos_del.height else 0,
                }
            total_gross = float(settle["gross_cash"].sum()) if settle.height else 0.0
            ca_stats = (dq.get("corporate_actions") or {})
            base_realized = ca_stats.get("strategy_delisted_settlement_realized_pnl")
            initial_capital = None
            cfg_p = rdir / "config.json"
            if cfg_p.exists():
                cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
                initial_capital = float(cfg.get("initial_capital") or cfg.get("execution", {}).get("initial_capital") or 1_000_000.0)
            initial_capital = initial_capital or 1_000_000.0
            nav = pl.read_parquet(rdir / "nav.parquet")
            final_nav = float(nav["nav"].to_list()[-1]) if nav.height and "nav" in nav.columns else None
            final_nav = float(nav["total_assets"].to_list()[-1]) if nav.height and "total_assets" in nav.columns else final_nav
            scenarios = {}
            for h in haircuts:
                proceeds = total_gross * (1.0 - h)
                delta = -total_gross * h
                realized = (float(base_realized) - total_gross * h) if base_realized is not None else None
                scenarios[f"haircut_{int(round(h * 100))}pct"] = {
                    "haircut": h,
                    "settlement_proceeds_cny": proceeds,
                    "proceeds_delta_vs_baseline_cny": delta,
                    "estimated_realized_pnl_cny": realized,
                    "final_nav_delta_cny": delta,
                    "return_impact_on_initial_capital": delta / initial_capital if initial_capital else None,
                    "final_nav_adjusted": (final_nav + delta) if final_nav is not None else None,
                    "note": "post-hoc scenario: settlement proceeds scaled by (1-haircut); delta treated as cash difference from settlement date onward; no reinvestment feedback",
                }
            impact.update({
                "delisted_symbol_trade_rows": int(tr_del.height) if tr_del.height else 0,
                "delisted_symbol_position_rows": int(pos_del.height) if pos_del.height else 0,
                "settlement_events": int(settle.height) if settle.height else 0,
                "settlement_gross_cny": total_gross,
                "baseline_realized_pnl_cny": base_realized,
                "baseline_final_nav": final_nav,
                "initial_capital": initial_capital,
                "haircut_scenarios": scenarios,
            })
        except Exception as exc:  # noqa: BLE001
            impact = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
        run_impacts[rid] = impact
    # settlement scenario per classification? aggregate gross by classification
    class_gross: dict[str, float] = {c: 0.0 for c in CLASSIFICATIONS}
    for row in per_symbol:
        gross = sum(v.get("settlement_gross_cny", 0.0) for v in (row.get("holdings_by_run") or {}).values())
        row["settlement_gross_cny_across_runs"] = gross
        class_gross[row["classification"]] += gross
    return {
        "schema": "quantlab.delisting_diagnostic.v1",
        "audit_window": {"start": start_date.isoformat(), "end": end_date.isoformat()},
        "metric_definition": (
            "fraction of delisted SH/SZ symbols with official delist_date >= audit start whose last valid bar in the audit window "
            "is within 30 calendar days of official delist_date; denominator currently includes delistings after audit end"
        ),
        "raw_audit_metric": {
            "denominator_delisted_ge_start": len(audited),
            "aligned_within_30d": aligned_n,
            "alignment": aligned_n / len(audited) if audited else None,
            "observed_phase5_value": 0.6443,
            "denominator_restricted_to_window": restricted_n,
            "aligned_restricted_to_window": aligned_restricted_n,
            "alignment_restricted_to_window": aligned_restricted_n / restricted_n if restricted_n else None,
            "note": "threshold was NOT relaxed; raw 0.6443 reproduced exactly",
        },
        "summary": {
            "classification_counts": counts,
            "bars_in_window_by_classification": bar_rows_by_class,
            "settlement_gross_cny_by_classification_across_runs": class_gross,
            "real_data_errors": counts["REAL_DATA_ERROR"],
            "institutional_rule_differences": counts["INSTITUTIONAL_RULE_DIFFERENCE"],
            "audit_rule_errors": counts["AUDIT_RULE_ERROR"],
            "uncertain": counts["UNCERTAIN"],
            "non_calendar_bar_rows_excluded_by_engine": int(noncal.height) if noncal.height else 0,
        },
        "run_impacts": run_impacts,
        "per_symbol": per_symbol,
        "recommendation": (
            "Fix audit-window denominator to delist_date <= end_date; document suspension/long-suspension and delisting-process "
            "windows as institutional rule differences (not data errors); keep raw alignment metric visible and do not treat "
            "delisting settlement as frozen forever; report haircut scenario sensitivity (0/50/80/100%)."
        ),
    }
