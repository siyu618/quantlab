"""Warehouse-backed universe CLI services (list / show / stats / audit)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl

from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore
from quantlab.symbols import normalize_symbol
from quantlab.timeutil import parse_optional_date
from quantlab.universe.calendar import TradingCalendar
from quantlab.universe.statuses import StatusResolver
from quantlab.universe.universe import (
    UniverseFilters,
    build_reference_universe,
    compute_signal_date_snapshot,
    evaluate_universe_on_date,
)


def _load_reference(store: DataStore) -> pl.DataFrame:
    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    if stock_list.height == 0 and delistings.height == 0:
        raise QuantlabError(
            "reference universe unavailable; run `quantlab data sync --datasets reference` first"
        )
    return build_reference_universe(stock_list, delistings)


def universe_list(
    store: DataStore,
    *,
    exchange: str | None = None,
    board: str | None = None,
    include_delisted: bool = True,
    symbols: list[str] | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    ref = _load_reference(store)
    frame = ref
    if not include_delisted:
        frame = frame.filter(~pl.col("is_delisted"))
    if exchange:
        frame = frame.filter(pl.col("exchange") == exchange.upper())
    if board:
        frame = frame.filter(pl.col("board").str.to_lowercase() == board.lower())
    if symbols:
        norm = sorted({normalize_symbol(s) for s in symbols})
        frame = frame.filter(pl.col("symbol").is_in(norm))
    frame = frame.with_columns(
        pl.when(pl.col("delist_date").is_not_null())
        .then(pl.lit("delisted"))
        .otherwise(pl.lit("current"))
        .alias("status")
    )
    summary = {
        "rows": frame.height,
        "current": int(frame.filter(~pl.col("is_delisted")).height) if frame.height else 0,
        "delisted": int(frame.filter(pl.col("is_delisted")).height) if frame.height else 0,
        "by_exchange": dict(
            sorted(frame.group_by("exchange").len().iter_rows())
        )
        if frame.height
        else {},
    }
    return frame, summary


def _limit_covered_dates(store: DataStore) -> list[dt.date]:
    out: set[dt.date] = set()
    for rec in store.db.list_dataset_files("limit_status"):
        pkey = str(rec.get("partition_key") or "")
        if pkey.startswith("trade_date="):
            d = parse_optional_date(pkey.split("=", 1)[1])
            if d is not None:
                out.add(d)
    frame = store.read_dataset("limit_status")
    if frame.height and "trade_date" in frame.columns:
        for d in frame["trade_date"].drop_nulls().to_list():
            if isinstance(d, dt.date):
                out.add(d)
    return sorted(out)


def universe_show(
    store: DataStore,
    date: dt.date,
    *,
    filters: UniverseFilters | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    filters = filters or UniverseFilters()
    ref = _load_reference(store)
    cal_frame = store.read_dataset("trade_calendar")
    cal = TradingCalendar.from_frame(cal_frame)
    lookback = max(1, filters.lookback_for_amount)
    bars = store.read_dataset(
        "stock_bars",
        symbols=ref["symbol"].to_list(),
        start=date - dt.timedelta(days=max(60, lookback * 3)),
        end=date,
    )
    day_bars, avg_map = compute_signal_date_snapshot(bars, date, calendar=cal, lookback=lookback)
    st_status = store.read_dataset("st_status")
    susp = store.read_dataset("suspensions")
    limit_status = store.read_dataset("limit_status", start=date, end=date)
    resolver = StatusResolver.from_frames(
        st_status=st_status,
        limit_status=limit_status,
        suspensions=susp,
        limit_covered_dates=set(_limit_covered_dates(store)),
        st_covered_exchanges=filters.st_covered_exchanges,
    )
    members, summary = evaluate_universe_on_date(
        ref,
        date,
        calendar=cal,
        day_bars=day_bars,
        avg_amount_20=avg_map,
        status_resolver=resolver,
        filters=filters,
    )
    summary["window_calendar_days_loaded"] = 1 if cal.is_trading_day(date) else 0
    summary["is_trading_day"] = cal.is_trading_day(date)
    if not cal.is_trading_day(date):
        summary["notes"].append(f"{date} is not a trading-calendar day; missing bars/zero eligibility expected.")
    return members, summary


def universe_stats(store: DataStore) -> dict[str, Any]:
    ref = _load_reference(store)
    bar_files = store.db.list_dataset_files("stock_bars")
    bar_syms: dict[str, dict[str, Any]] = {}
    for rec in bar_files:
        pkey = str(rec.get("partition_key") or "")
        sym = pkey.split("=", 1)[-1]
        bar_syms[sym] = {
            "rows": int(rec.get("rows") or 0),
            "min_date": rec.get("min_date"),
            "max_date": rec.get("max_date"),
        }
    rows = ref.to_dicts()
    by_exchange: dict[str, dict[str, int]] = {}
    by_board: dict[str, dict[str, int]] = {}
    current = delisted = with_bars = without_bars = delisted_with_bars = 0
    delisted_without_bars = 0
    current_without_bars = 0
    for r in rows:
        sym = r["symbol"]
        ex = str(r.get("exchange") or "unknown")
        board = str(r.get("board") or "unknown")
        has = sym in bar_syms
        ex_e = by_exchange.setdefault(ex, {"total": 0, "current": 0, "delisted": 0, "with_bars": 0, "without_bars": 0})
        bd_e = by_board.setdefault(board, {"total": 0, "with_bars": 0, "without_bars": 0})
        ex_e["total"] += 1
        bd_e["total"] += 1
        if r.get("is_delisted"):
            delisted += 1
            ex_e["delisted"] += 1
            if has:
                delisted_with_bars += 1
            else:
                delisted_without_bars += 1
        else:
            current += 1
            ex_e["current"] += 1
            if not has:
                current_without_bars += 1
        if has:
            with_bars += 1
            ex_e["with_bars"] += 1
            bd_e["with_bars"] += 1
        else:
            without_bars += 1
            ex_e["without_bars"] += 1
            bd_e["without_bars"] += 1
    cal = store.read_dataset("trade_calendar")
    return {
        "data_version": store.compute_data_version(record=False),
        "reference": {
            "total": len(rows),
            "current": current,
            "delisted": delisted,
            "with_bars_partition": with_bars,
            "without_bars_partition": without_bars,
            "current_without_bars_partition": current_without_bars,
            "delisted_with_bars_partition": delisted_with_bars,
            "delisted_without_bars_partition": delisted_without_bars,
            "by_exchange": dict(sorted(by_exchange.items())),
            "by_board": dict(sorted(by_board.items())),
        },
        "bars": {
            "files": len(bar_files),
            "rows": sum(v["rows"] for v in bar_syms.values()),
            "min_date": min((v["min_date"] for v in bar_syms.values() if v["min_date"]), default=None),
            "max_date": max((v["max_date"] for v in bar_syms.values() if v["max_date"]), default=None),
        },
        "calendar": {
            "days": cal.height,
            "min_date": str(cal["trade_date"].min()) if cal.height else None,
            "max_date": str(cal["trade_date"].max()) if cal.height else None,
        },
        "note": (
            "Universe statistics use the reference master (current stock_list + delistings), not "
            "only downloaded bar files; symbols without bars are counted explicitly."
        ),
    }


def universe_audit(store: DataStore) -> dict[str, Any]:
    from quantlab.data.audit import collect_report

    report = collect_report(store)
    ref = _load_reference(store)
    ref_syms = set(ref["symbol"].to_list())
    bar_syms = {
        str(rec["partition_key"]).split("=", 1)[-1]
        for rec in store.db.list_dataset_files("stock_bars")
    }
    missing = sorted(ref_syms - bar_syms)
    extra = sorted(bar_syms - ref_syms)
    out = {
        "report_kind": "universe_audit",
        "generated_at": report["generated_at"],
        "data_version": report["data_version"],
        "reference": report["reference"],
        "missing_symbols": {
            "count": len(missing),
            "samples": missing[:50],
            "by_exchange": dict(
                sorted(
                    ref.filter(pl.col("symbol").is_in(missing[:5000]))
                    .group_by("exchange")
                    .len()
                    .iter_rows()
                )
            )
            if missing
            else {},
        },
        "extra_bar_symbols_not_in_reference": {
            "count": len(extra),
            "samples": extra[:20],
        },
        "completeness": report["bars"]["completeness"],
        "completeness_dimensions": report.get("completeness_dimensions", {}),
        "missing_day_classification": report.get("missing_day_classification", {}),
        "quality": report["quality"],
        "anomaly_policy": report.get("anomaly_policy", {}),
        "status_tri_state": report.get("status_tri_state", {}),
        "gaps": report["gaps"],
        "issues": report["issues"],
    }
    return out
