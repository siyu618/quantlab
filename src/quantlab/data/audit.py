"""Coverage and data-quality report generation from the real warehouse.

Everything is computed from the standardized Parquet files, metadata DB
(dataset_files, provenance, gaps, revisions, runs, jobs) and the trading
calendar. No numbers are hard-coded; synthetic test warehouses produce their own
counts. Reports are written as Markdown + HTML + JSON under
``artifacts/data_reports/`` (git-ignored).
"""

from __future__ import annotations

import bisect
import contextlib
import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.data.fullmarket import latest_closed_trading_day
from quantlab.errors import QuantlabError
from quantlab.schemas import SPECS
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso, utc_now

EXTREME_RETURN_THRESHOLD = 0.25
ANALYSIS_START = dt.date(2015, 1, 1)
LONG_SUSPENSION_TRADING_DAYS = 20
MISSING_RUN_BUCKETS = ((1, 1), (2, 5), (6, 20), (21, 60), (61, 10**9))


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _pct(num: float, den: float) -> float:
    return round(100.0 * num / den, 4) if den else 0.0


def _symbol_from_partition(partition_key: str) -> str:
    return partition_key.split("=", 1)[-1]


def _merge_intervals(intervals: list[tuple[dt.date, dt.date]]) -> list[tuple[dt.date, dt.date]]:
    if not intervals:
        return []
    cleaned = sorted((a, b) for a, b in intervals if b >= a)
    merged: list[tuple[dt.date, dt.date]] = []
    for a, b in cleaned:
        if merged and a <= merged[-1][1] + dt.timedelta(days=1):
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _cal_count(cal: list[dt.date], start: dt.date, end: dt.date) -> int:
    if start > end:
        return 0
    return max(0, bisect.bisect_right(cal, end) - bisect.bisect_left(cal, start))


def _calendar_days_in_intervals(
    cal: list[dt.date], intervals: list[tuple[dt.date, dt.date]], missing: set[dt.date]
) -> int:
    total = 0
    for a, b in _merge_intervals(intervals):
        lo = bisect.bisect_left(cal, a)
        hi = bisect.bisect_right(cal, b)
        for d in cal[lo:hi]:
            if d in missing:
                total += 1
    return total


def _scan_bar_dataset(
    store: DataStore,
    dataset: str,
    cal: list[dt.date],
    cal_set: set[dt.date],
    *,
    analysis_start: dt.date,
    analysis_end: dt.date,
    list_dates: dict[str, dt.date | None] | None = None,
    delist_dates: dict[str, dt.date | None] | None = None,
    susp_map: dict[str, list[tuple[dt.date, dt.date]]] | None = None,
    symbol_meta: dict[str, tuple[str, str, bool]] | None = None,
    reference_symbols: dict[str, tuple[dt.date | None, dt.date | None]] | None = None,
) -> dict[str, Any]:
    """Stream per-symbol bar files: coverage, completeness, anomalies, duplicates."""
    files = store.dataset_files(dataset)
    list_dates = list_dates or {}
    delist_dates = delist_dates or {}
    susp_map = susp_map or {}

    quality: dict[str, Any] = {
        "rows": 0,
        "duplicate_rows": 0,
        "non_calendar_dates": 0,
        "null_ohlc_rows": 0,
        "ohlc_violations": 0,
        "nonpositive_prices": 0,
        "zero_price_rows": 0,
        "negative_volume_or_amount": 0,
        "zero_volume_rows": 0,
        "adjusted_source_rows": 0,
        "extreme_returns": 0,
        "max_abs_return": 0.0,
        "extreme_samples": [],
    }
    year_counts: dict[int, int] = {}
    symbol_rows: dict[str, int] = {}
    symbol_ranges: dict[str, tuple[dt.date, dt.date]] = {}
    per_symbol_missing: list[dict[str, Any]] = []
    agg = {
        "expected_listed_days": 0,
        "bar_days_in_listed_window": 0,
        "missing_days": 0,
        "suspension_recorded_days": 0,
        "normal_suspension_days": 0,
        "long_suspension_days": 0,
        "missing_unclassified_days": 0,
        "unknown_days": 0,
        "code_change_days": 0,
        "source_missing_days": 0,
        "not_yet_listed_days": 0,
        "already_delisted_days": 0,
        "symbols_with_bars": 0,
        "symbols_complete": 0,
        "symbols_with_missing": 0,
        "symbols_partial_missing": 0,
        "symbols_no_bars": 0,
        "first_date": None,
        "last_date": None,
        "pre_listing_bar_rows": 0,
    }
    symbol_meta = symbol_meta or {}
    reference_symbols = reference_symbols or {}
    dims_by_year: dict[int, dict[str, int]] = {}
    dims_by_exchange: dict[str, dict[str, int]] = {}
    dims_by_board: dict[str, dict[str, int]] = {}
    dims_by_status: dict[str, dict[str, int]] = {}
    missing_run_buckets: dict[str, int] = {f"{lo}-{hi if hi < 10**9 else '+'}": 0 for lo, hi in MISSING_RUN_BUCKETS}
    max_missing_run_global = 0

    def _dim_add(bucket: dict[str, int], key: Any) -> None:
        entry = bucket.setdefault(key, {"expected": 0, "have": 0, "missing": 0, "symbols": 0, "symbols_missing": 0, "symbols_no_bars": 0})
        entry["symbols"] += 1

    def _bucket_label(run_len: int) -> str:
        for lo, hi in MISSING_RUN_BUCKETS:
            if lo <= run_len <= hi:
                return f"{lo}-{hi if hi < 10**9 else '+'}"
        return ">"

    def _run_lengths(missing_dates_sorted: list[dt.date]) -> list[int]:
        if not missing_dates_sorted:
            return []
        runs: list[int] = []
        cur = 1
        for a, b in zip(missing_dates_sorted, missing_dates_sorted[1:], strict=False):
            if (b - a).days <= 4:  # adjacent trading days (weekends/holidays)
                cur += 1
            else:
                runs.append(cur)
                cur = 1
        runs.append(cur)
        return runs
    extreme_samples: list[dict[str, Any]] = []

    for path in files:
        sym = _symbol_from_partition(path.stem)
        cols = ["symbol", "date", "open", "high", "low", "close", "volume", "amount", "source"]
        df = pl.read_parquet(path, columns=cols)
        n = df.height
        quality["rows"] += n
        symbol_rows[sym] = n
        if n == 0:
            continue
        dates = df["date"].drop_nulls().to_list()
        if not dates:
            continue
        date_set = set(dates)
        uniq_dates = sorted(date_set)
        quality["duplicate_rows"] += n - len(date_set)
        first_d, last_d = uniq_dates[0], uniq_dates[-1]
        symbol_ranges[sym] = (first_d, last_d)
        agg["first_date"] = first_d if agg["first_date"] is None else min(agg["first_date"], first_d)
        agg["last_date"] = last_d if agg["last_date"] is None else max(agg["last_date"], last_d)
        for d in uniq_dates:
            year_counts[d.year] = year_counts.get(d.year, 0) + 1
        quality["non_calendar_dates"] += sum(1 for d in uniq_dates if d not in cal_set)

        null_mask = (
            pl.col("open").is_null()
            | pl.col("high").is_null()
            | pl.col("low").is_null()
            | pl.col("close").is_null()
        )
        quality["null_ohlc_rows"] += int(df.select(null_mask.sum()).item() or 0)
        zero_ohl = (
            (pl.col("open") == 0) & (pl.col("high") == 0) & (pl.col("low") == 0)
        ).fill_null(False)
        quality["zero_price_rows"] += int(df.select(zero_ohl.sum()).item() or 0)
        bad_high = ((pl.col("high") < pl.max_horizontal("open", "close", "low")).fill_null(False)) & ~zero_ohl
        bad_low = ((pl.col("low") > pl.min_horizontal("open", "close", "high")).fill_null(False)) & ~zero_ohl
        quality["ohlc_violations"] += int(df.select((bad_high | bad_low).sum()).item() or 0)
        nonpos = (
            (
                (pl.col("open") <= 0)
                | (pl.col("high") <= 0)
                | (pl.col("low") <= 0)
                | (pl.col("close") <= 0)
            )
            & ~zero_ohl
        ).fill_null(False)
        quality["nonpositive_prices"] += int(df.select(nonpos.sum()).item() or 0)
        neg = ((pl.col("volume") < 0) | (pl.col("amount") < 0)).fill_null(False)
        quality["negative_volume_or_amount"] += int(df.select(neg.sum()).item() or 0)
        zero_vol = (pl.col("volume") == 0).fill_null(False)
        quality["zero_volume_rows"] += int(df.select(zero_vol.sum()).item() or 0)
        adj_src = pl.col("source").fill_null("").str.contains("hfq|qfq")
        quality["adjusted_source_rows"] += int(df.select(adj_src.sum()).item() or 0)

        # Extreme close-to-close moves within the symbol (sorted by date).
        rets = (
            df.filter((pl.col("close") > 0) & (pl.col("open") > 0))
            .sort("date")
            .select(
                pl.col("date"),
                (pl.col("close") / pl.col("close").shift(1) - 1.0).alias("ret"),
            )
            .drop_nulls("ret")
            .filter(pl.col("ret").is_finite())
            .with_columns(pl.col("ret").abs().alias("absret"))
        )
        if rets.height:
            max_abs = float(rets["absret"].max())
            quality["max_abs_return"] = max(quality["max_abs_return"], round(max_abs, 6))
            extreme = rets.filter(pl.col("absret") > EXTREME_RETURN_THRESHOLD)
            quality["extreme_returns"] += extreme.height
            if extreme.height:
                for r in extreme.sort("absret", descending=True).head(2).to_dicts():
                    extreme_samples.append(
                        {
                            "symbol": sym,
                            "date": str(r["date"]),
                            "return": round(float(r["ret"]), 6),
                        }
                    )

        # Completeness: for stock_bars the denominator is the reference master
        # (stock_list + delistings) listing window, not just downloaded files;
        # symbols with no bars are added after the file loop.
        expected_start = max(analysis_start, first_d)
        expected_end = min(analysis_end, last_d)
        if dataset == "stock_bars":
            list_d = list_dates.get(sym) or first_d
            expected_start = max(analysis_start, list_d)
            delist_d = delist_dates.get(sym)
            if delist_d is not None:
                expected_end = min(delist_d, analysis_end)
                if delist_d < analysis_end:
                    agg["already_delisted_days"] += _cal_count(
                        cal, delist_d + dt.timedelta(days=1), analysis_end
                    )
            else:
                expected_end = analysis_end
            if list_d > analysis_start:
                agg["not_yet_listed_days"] += _cal_count(
                    cal, analysis_start, min(list_d, analysis_end) - dt.timedelta(days=1)
                )
            agg["pre_listing_bar_rows"] += sum(1 for d in uniq_dates if d < list_d)
        if expected_start <= expected_end:
            cal_lo = bisect.bisect_left(cal, expected_start)
            cal_hi = bisect.bisect_right(cal, expected_end)
            expected_dates = cal[cal_lo:cal_hi]
            expected_days = len(expected_dates)
            have = sum(1 for d in expected_dates if d in date_set)
            missing_dates = [d for d in expected_dates if d not in date_set]
            missing_days = len(missing_dates)
            missing_set = set(missing_dates)
            normal_susp = 0
            long_susp = 0
            if susp_map.get(sym):
                for a, b in susp_map[sym]:
                    a2 = max(a, expected_start)
                    b2 = min(b, expected_end)
                    if a2 > b2:
                        continue
                    matched = _calendar_days_in_intervals(cal, [(a2, b2)], missing_set)
                    if matched <= 0:
                        continue
                    if _cal_count(cal, a2, b2) > LONG_SUSPENSION_TRADING_DAYS:
                        long_susp += matched
                    else:
                        normal_susp += matched
            susp_days = normal_susp + long_susp
            unknown = max(0, missing_days - susp_days)
            agg["expected_listed_days"] += expected_days
            agg["bar_days_in_listed_window"] += have
            agg["missing_days"] += missing_days
            agg["suspension_recorded_days"] += susp_days
            agg["normal_suspension_days"] += normal_susp
            agg["long_suspension_days"] += long_susp
            agg["unknown_days"] += unknown
            agg["missing_unclassified_days"] += unknown
            runs = _run_lengths(missing_dates)
            for run_len in runs:
                missing_run_buckets[_bucket_label(run_len)] += 1
            max_run = max(runs) if runs else 0
            max_missing_run_global = max(max_missing_run_global, max_run)
            # Dimension breakdowns
            if expected_dates:
                for y in sorted({d.year for d in expected_dates}):
                    ye = dims_by_year.setdefault(
                        y,
                        {"expected": 0, "have": 0, "missing": 0, "symbols": 0, "symbols_missing": 0},
                    )
                    ye["symbols"] += 1
                    for d in expected_dates:
                        if d.year != y:
                            continue
                        ye["expected"] += 1
                        if d in date_set:
                            ye["have"] += 1
                        else:
                            ye["missing"] += 1
                    if any(d not in date_set for d in expected_dates if d.year == y):
                        ye["symbols_missing"] += 1
            ex, board, is_del = symbol_meta.get(sym, ("unknown", "unknown", False))
            if dataset != "stock_bars":
                ex, board, is_del = dataset.replace("_bars", "").upper(), dataset.replace("_bars", "").upper(), False
            status_key = "delisted" if is_del else "current"
            for bucket, key in (
                (dims_by_exchange, ex),
                (dims_by_board, board),
                (dims_by_status, status_key),
            ):
                entry = bucket.setdefault(
                    key,
                    {"expected": 0, "have": 0, "missing": 0, "symbols": 0, "symbols_missing": 0, "symbols_no_bars": 0},
                )
                entry["symbols"] += 1
                entry["expected"] += expected_days
                entry["have"] += have
                entry["missing"] += missing_days
                if missing_days > 0:
                    entry["symbols_missing"] += 1
            if missing_days > 0:
                agg["symbols_with_missing"] += 1
                agg["symbols_partial_missing"] += 1
                per_symbol_missing.append(
                    {
                        "symbol": sym,
                        "expected_days": expected_days,
                        "have_days": have,
                        "missing_days": missing_days,
                        "suspension_recorded_days": susp_days,
                        "normal_suspension_days": normal_susp,
                        "long_suspension_days": long_susp,
                        "unclassified_days": unknown,
                        "longest_missing_run": max_run,
                        "first_date": str(first_d),
                        "last_date": str(last_d),
                        "list_date": str(list_dates.get(sym)) if dataset == "stock_bars" and list_dates.get(sym) else None,
                        "delist_date": str(delist_dates.get(sym)) if dataset == "stock_bars" and delist_dates.get(sym) else None,
                    }
                )
            else:
                agg["symbols_complete"] += 1
        agg["symbols_with_bars"] += 1

    # Reference symbols with no bar file at all: include their listed window in
    # the completeness denominator (they contribute 0 present days).
    if dataset == "stock_bars" and reference_symbols:
        for sym, (list_d, delist_d) in reference_symbols.items():
            if sym in symbol_rows:
                continue
            agg["symbols_no_bars"] += 1
            ex, board, is_del = symbol_meta.get(sym, ("unknown", "unknown", False))
            status_key = "delisted" if is_del else "current"
            for bucket, key in (
                (dims_by_exchange, ex),
                (dims_by_board, board),
                (dims_by_status, status_key),
            ):
                entry = bucket.setdefault(
                    key,
                    {"expected": 0, "have": 0, "missing": 0, "symbols": 0, "symbols_missing": 0, "symbols_no_bars": 0},
                )
                entry["symbols"] += 1
                entry["symbols_no_bars"] += 1
            if list_d is not None and list_d > analysis_start:
                agg["not_yet_listed_days"] += _cal_count(
                    cal, analysis_start, min(list_d, analysis_end) - dt.timedelta(days=1)
                )
            if delist_d is not None and delist_d < analysis_end:
                agg["already_delisted_days"] += _cal_count(
                    cal, delist_d + dt.timedelta(days=1), analysis_end
                )
            exp_start = max(analysis_start, list_d or analysis_start)
            exp_end = min(analysis_end, delist_d or analysis_end)
            expected_dates = (
                cal[bisect.bisect_left(cal, exp_start) : bisect.bisect_right(cal, exp_end)]
                if exp_start <= exp_end
                else []
            )
            expected_days = len(expected_dates)
            if expected_days <= 0:
                continue
            agg["expected_listed_days"] += expected_days
            agg["missing_days"] += expected_days
            agg["unknown_days"] += expected_days
            agg["missing_unclassified_days"] += expected_days
            agg["symbols_with_missing"] += 1
            agg["symbols_partial_missing"] += 1
            runs = _run_lengths(expected_dates)
            for run_len in runs:
                missing_run_buckets[_bucket_label(run_len)] += 1
            max_missing_run_global = max(max_missing_run_global, max(runs) if runs else 0)
            for bucket, key in (
                (dims_by_exchange, ex),
                (dims_by_board, board),
                (dims_by_status, status_key),
            ):
                entry = bucket[key]
                entry["expected"] += expected_days
                entry["missing"] += expected_days
                entry["symbols_missing"] += 1
            for y in sorted({d.year for d in expected_dates}):
                ye = dims_by_year.setdefault(
                    y,
                    {"expected": 0, "have": 0, "missing": 0, "symbols": 0, "symbols_missing": 0},
                )
                ye["symbols"] += 1
                n_y = sum(1 for d in expected_dates if d.year == y)
                ye["expected"] += n_y
                ye["missing"] += n_y
                ye["symbols_missing"] += 1
            per_symbol_missing.append(
                {
                    "symbol": sym,
                    "expected_days": expected_days,
                    "have_days": 0,
                    "missing_days": expected_days,
                    "suspension_recorded_days": 0,
                    "normal_suspension_days": 0,
                    "long_suspension_days": 0,
                    "unclassified_days": expected_days,
                    "longest_missing_run": max(runs) if runs else 0,
                    "first_date": None,
                    "last_date": None,
                    "list_date": str(list_d) if list_d else None,
                    "delist_date": str(delist_d) if delist_d else None,
                }
            )

    quality["extreme_samples"] = sorted(
        extreme_samples, key=lambda x: abs(x["return"]), reverse=True
    )[:20]
    agg["completeness_rate_pct"] = _pct(
        agg["bar_days_in_listed_window"], agg["expected_listed_days"]
    )
    per_symbol_missing.sort(key=lambda x: x["missing_days"], reverse=True)
    return {
        "dataset": dataset,
        "files": len(files),
        "quality": quality,
        "years": {str(k): v for k, v in sorted(year_counts.items())},
        "symbol_rows": symbol_rows,
        "symbol_ranges": symbol_ranges,
        "completeness": agg,
        "dimensions": {
            "by_year": {str(k): v for k, v in sorted(dims_by_year.items())},
            "by_exchange": dict(sorted(dims_by_exchange.items())),
            "by_board": dict(sorted(dims_by_board.items())),
            "by_status": dict(sorted(dims_by_status.items())),
            "continuous_missing_run_distribution": dict(missing_run_buckets),
            "max_continuous_missing_run_trading_days": int(max_missing_run_global),
        },
        "top_missing_symbols": per_symbol_missing[:30],
    }


def _duplicate_rows_small(store: DataStore, dataset: str) -> int:
    spec = SPECS[dataset]
    try:
        frame = store.read_dataset(dataset)
    except Exception:  # noqa: BLE001
        return 0
    if frame.height == 0:
        return 0
    pk = list(spec.primary_key)
    return int(frame.height - frame.select(pk).unique().height)


def _corporate_action_coverage(
    store: DataStore, analysis_start: dt.date, analysis_end: dt.date
) -> dict[str, Any]:
    """Compare adj-factor changes with stock_dividends ex-date records (2015+)."""
    out: dict[str, Any] = {
        "basis": "adj_factors hfq_factor changes vs stock_dividends rows with non-zero cash/bonus/transfer",
        "adj_factor_change_events": 0,
        "matched_dividend_rows": 0,
        "missing_dividend_rows": 0,
        "share_rows_without_factor_change": 0,
        "samples_missing": [],
        "samples_share_without_change": [],
        "note": (
            "Sina hfq factors are authoritative for symbols with varying factors; the engine "
            "derives a value-preserving transfer ratio (factor_ratio - 1) for missing rows, "
            "reconciles disagreeing rows to the factor jump, and ignores share rows without a "
            "factor change (non-adjusting restructuring issuances)."
        ),
    }
    if not (store.has_rows("adj_factors") and store.has_rows("stock_dividends")):
        return out
    adj = store.read_dataset("adj_factors")
    divs = store.read_dataset("stock_dividends")
    if adj is None or adj.height == 0 or not {"symbol", "effective_date", "hfq_factor"} <= set(adj.columns):
        return out
    a = (
        adj.select(
            pl.col("symbol").cast(pl.String),
            pl.col("effective_date").cast(pl.Date),
            pl.col("hfq_factor").cast(pl.Float64),
        )
        .drop_nulls()
        .filter(pl.col("hfq_factor") > 0)
        .unique(subset=["symbol", "effective_date"], keep="last")
        .sort("symbol", "effective_date")
        .with_columns(pl.col("hfq_factor").shift(1).over("symbol").alias("prev_f"))
    )
    chg = a.filter(
        pl.col("prev_f").is_not_null()
        & (pl.col("effective_date") >= pl.lit(analysis_start, dtype=pl.Date))
        & (pl.col("effective_date") <= pl.lit(analysis_end, dtype=pl.Date))
        & ((pl.col("hfq_factor") / pl.col("prev_f") - 1.0).abs() > 1e-4)
    ).with_columns((pl.col("hfq_factor") / pl.col("prev_f")).alias("ratio"))
    out["adj_factor_change_events"] = int(chg.height)
    if chg.height == 0:
        return out
    div_keys = pl.DataFrame(schema={"symbol": pl.String, "effective_date": pl.Date})
    share_keys = pl.DataFrame(schema={"symbol": pl.String, "effective_date": pl.Date})
    if divs is not None and divs.height and {"symbol", "ex_date"} <= set(divs.columns):
        dv = divs.select(
            pl.col("symbol").cast(pl.String),
            pl.col("ex_date").cast(pl.Date).alias("effective_date"),
            (
                pl.col("cash_dividend_per_share").cast(pl.Float64).fill_null(0.0)
                if "cash_dividend_per_share" in divs.columns
                else pl.lit(0.0, dtype=pl.Float64)
            ).alias("cash"),
            (
                pl.col("bonus_shares_per_share").cast(pl.Float64).fill_null(0.0)
                if "bonus_shares_per_share" in divs.columns
                else pl.lit(0.0, dtype=pl.Float64)
            ).alias("bonus"),
            (
                pl.col("transfer_shares_per_share").cast(pl.Float64).fill_null(0.0)
                if "transfer_shares_per_share" in divs.columns
                else pl.lit(0.0, dtype=pl.Float64)
            ).alias("transfer"),
        ).drop_nulls(["symbol", "effective_date"])
        dv = dv.filter(
            (pl.col("cash") > 0) | (pl.col("bonus") > 0) | (pl.col("transfer") > 0)
        ).filter(
            (pl.col("effective_date") >= pl.lit(analysis_start, dtype=pl.Date))
            & (pl.col("effective_date") <= pl.lit(analysis_end, dtype=pl.Date))
        )
        varying_syms = set(
            a.filter((pl.col("hfq_factor") - 1.0).abs() > 1e-6)["symbol"].unique().to_list()
        )
        div_keys = dv.select("symbol", "effective_date").unique()
        share_keys = dv.filter(
            ((pl.col("bonus") > 0) | (pl.col("transfer") > 0))
            & pl.col("symbol").is_in(sorted(varying_syms))
        ).select("symbol", "effective_date").unique()
    joined = chg.select("symbol", "effective_date").join(
        div_keys.with_columns(pl.lit(True).alias("_m")), on=["symbol", "effective_date"], how="left"
    )
    missing = joined.filter(pl.col("_m").is_null()).sort("effective_date", "symbol")
    out["matched_dividend_rows"] = int(joined.height - missing.height)
    out["missing_dividend_rows"] = int(missing.height)
    out["samples_missing"] = [
        f"{r['symbol']}@{r['effective_date']}" for r in missing.head(20).to_dicts()
    ]
    if share_keys.height:
        sh = share_keys.join(
            chg.select("symbol", "effective_date").with_columns(pl.lit(True).alias("_m")),
            on=["symbol", "effective_date"],
            how="left",
        ).filter(pl.col("_m").is_null()).sort("effective_date", "symbol")
        out["share_rows_without_factor_change"] = int(sh.height)
        out["samples_share_without_change"] = [
            f"{r['symbol']}@{r['effective_date']}" for r in sh.head(20).to_dicts()
        ]
    return out


def collect_report(store: DataStore, *, now: dt.datetime | None = None) -> dict[str, Any]:
    """Collect coverage + data quality facts from the warehouse."""
    generated_at = now_iso()
    data_version = store.compute_data_version(record=False)

    # ------------------------------------------------------------- storage
    meta_files = store.db.list_dataset_files()
    by_ds: dict[str, list[dict[str, Any]]] = {}
    for m in meta_files:
        by_ds.setdefault(m["dataset"], []).append(m)
    dataset_storage: list[dict[str, Any]] = []
    for ds in SPECS:
        entries = by_ds.get(ds, [])
        size = 0
        for e in entries:
            p = store.data_dir / e["rel_path"]
            if p.exists():
                size += p.stat().st_size
        mins = [e["min_date"] for e in entries if e.get("min_date")]
        maxs = [e["max_date"] for e in entries if e.get("max_date")]
        dataset_storage.append(
            {
                "dataset": ds,
                "present": bool(entries),
                "rows": sum(int(e["rows"]) for e in entries),
                "partitions": len(entries),
                "min_date": min(mins) if mins else None,
                "max_date": max(maxs) if maxs else None,
                "bytes": size,
                "source_functions": sorted(
                    {
                        fn
                        for e in entries
                        for fn in (e.get("source_function") or "").split(",")
                        if fn
                    }
                ),
            }
        )
    storage = {
        "standardized_bytes": _dir_size(store.standardized_dir),
        "raw_bytes": _dir_size(store.raw_dir),
        "objects_bytes": _dir_size(store.data_dir / "objects"),
        "meta_db_bytes": store.settings.meta_db_path.stat().st_size
        if store.settings.meta_db_path.exists()
        else 0,
        "duckdb_bytes": store.settings.duckdb_path.stat().st_size
        if store.settings.duckdb_path.exists()
        else 0,
        "datasets": dataset_storage,
    }

    # ----------------------------------------------------------- reference
    calendar = store.read_dataset("trade_calendar")
    cal = sorted(d for d in calendar["trade_date"].to_list() if d is not None)
    cal_set = set(cal)
    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    stock_list_rows = stock_list.to_dicts() if stock_list.height else []
    delist_rows = delistings.to_dicts() if delistings.height else []

    try:
        latest_closed = latest_closed_trading_day(cal, now)
    except QuantlabError:
        latest_closed = cal[-1] if cal else dt.date.today()
    bar_max_dates: list[dt.date] = []
    for _ds in ("stock_bars", "etf_bars", "index_bars"):
        for _e in by_ds.get(_ds, []):
            if _e.get("max_date"):
                with contextlib.suppress(ValueError):
                    bar_max_dates.append(dt.date.fromisoformat(str(_e["max_date"])[:10]))
    # Completeness window ends at the last synced bar date, which may lag the
    # latest closed trading day if the warehouse has not been updated yet.
    analysis_end = min(latest_closed, max(bar_max_dates)) if bar_max_dates else latest_closed
    analysis_start = max(ANALYSIS_START, cal[0]) if cal else ANALYSIS_START

    by_exchange: dict[str, int] = {}
    by_board: dict[str, int] = {}
    list_dates: dict[str, dt.date | None] = {}
    for r in stock_list_rows:
        ex = r.get("exchange") or "?"
        by_exchange[ex] = by_exchange.get(ex, 0) + 1
        board = r.get("board") or "?"
        by_board[board] = by_board.get(board, 0) + 1
        list_dates[str(r["symbol"])] = r.get("list_date")
    current_syms = set(list_dates)
    delist_by_exchange: dict[str, int] = {}
    delist_dates: dict[str, dt.date | None] = {}
    for r in delist_rows:
        ex = r.get("exchange") or "?"
        delist_by_exchange[ex] = delist_by_exchange.get(ex, 0) + 1
        sym = str(r["symbol"])
        delist_dates[sym] = r.get("delist_date")
        if sym not in list_dates:
            # Delisted-only symbols get their listing date from delistings.
            list_dates[sym] = r.get("list_date")
    delisted_syms = set(delist_dates)
    delisted_only = sorted(delisted_syms - current_syms)

    # --------------------------------------------------------- suspensions
    susp = store.read_dataset("suspensions")
    susp_map: dict[str, list[tuple[dt.date, dt.date]]] = {}
    if susp.height:
        for r in susp.to_dicts():
            sym = str(r["symbol"])
            a = r.get("suspend_start")
            if a is None:
                continue
            resume = r.get("resume_date")
            suspend_end = r.get("suspend_end")
            # Boundary rule: the resume date is NOT a suspended day.
            if isinstance(resume, dt.date):
                end_excl = resume
            elif isinstance(suspend_end, dt.date):
                end_excl = suspend_end + dt.timedelta(days=1)
            else:
                end_excl = analysis_end + dt.timedelta(days=1)
            b = end_excl - dt.timedelta(days=1)
            if b < a:
                continue
            susp_map.setdefault(sym, []).append((a, min(b, analysis_end)))

    # ------------------------------------------------------------ bar scans
    def _infer_board(sym: str) -> str:
        if sym.startswith(("688", "689")):
            return "star"
        if sym.startswith(("300", "301")):
            return "chinext"
        if sym.startswith(("4", "8", "92")):
            return "bse"
        return "main"

    symbol_meta: dict[str, tuple[str, str, bool]] = {}
    for r in stock_list_rows:
        sym = str(r["symbol"])
        symbol_meta[sym] = (
            str(r.get("exchange") or "unknown"),
            str(r.get("board") or _infer_board(sym)),
            False,
        )
    for r in delist_rows:
        sym = str(r["symbol"])
        if sym not in symbol_meta:
            symbol_meta[sym] = (
                str(r.get("exchange") or "unknown"),
                _infer_board(sym),
                True,
            )
    reference_symbols = {
        sym: (list_dates.get(sym), delist_dates.get(sym))
        for sym in sorted(current_syms | delisted_syms)
    }
    stock_scan = _scan_bar_dataset(
        store,
        "stock_bars",
        cal,
        cal_set,
        analysis_start=analysis_start,
        analysis_end=analysis_end,
        list_dates=list_dates,
        delist_dates=delist_dates,
        susp_map=susp_map,
        symbol_meta=symbol_meta,
        reference_symbols=reference_symbols,
    )
    etf_scan = _scan_bar_dataset(
        store, "etf_bars", cal, cal_set, analysis_start=analysis_start, analysis_end=analysis_end
    )
    index_scan = _scan_bar_dataset(
        store, "index_bars", cal, cal_set, analysis_start=analysis_start, analysis_end=analysis_end
    )
    scans = {"stock_bars": stock_scan, "etf_bars": etf_scan, "index_bars": index_scan}
    stock_scan["completeness"]["symbols_without_bars"] = len(
        (current_syms | delisted_syms) - set(stock_scan["symbol_rows"])
    )
    stock_scan["completeness"]["symbols_no_bars"] = stock_scan["completeness"]["symbols_without_bars"]

    # --------------------------------------------------- other dataset stats
    duplicates_small: dict[str, int] = {}
    for ds in (
        "trade_calendar",
        "stock_list",
        "delistings",
        "adj_factors",
        "etf_dividends",
        "stock_dividends",
        "st_status",
        "suspensions",
        "limit_status",
    ):
        if by_ds.get(ds):
            duplicates_small[ds] = _duplicate_rows_small(store, ds)

    bar_symbols = {
        "stock_bars": set(stock_scan["symbol_rows"]),
        "etf_bars": set(etf_scan["symbol_rows"]),
        "index_bars": set(index_scan["symbol_rows"]),
    }

    # ----------------------------------------------------- factor/dividends
    adj_files = by_ds.get("adj_factors", [])
    adj_syms = {_symbol_from_partition(e["partition_key"]) for e in adj_files}
    adj_attempted = {
        _symbol_from_partition(k) for k in store.db.attempted_partitions("adj_factors")
    }
    stock_div_files = by_ds.get("stock_dividends", [])
    stock_div_syms = {_symbol_from_partition(e["partition_key"]) for e in stock_div_files}
    stock_div_attempted = {
        _symbol_from_partition(k) for k in store.db.attempted_partitions("stock_dividends")
    }
    etf_div_files = by_ds.get("etf_dividends", [])
    etf_div_syms = {_symbol_from_partition(e["partition_key"]) for e in etf_div_files}
    etf_div_attempted = {
        _symbol_from_partition(k) for k in store.db.attempted_partitions("etf_dividends")
    }
    stock_with_bars = bar_symbols["stock_bars"]
    factor_missing = sorted(stock_with_bars - adj_syms)
    dividends_missing = sorted(stock_with_bars - stock_div_syms)
    etf_factor_missing = sorted(bar_symbols["etf_bars"] - etf_div_syms)

    # ------------------------------------------------------------ delisted
    delisted_with_bars = sorted(s for s in delisted_syms if s in stock_with_bars)
    delisted_without_bars = sorted(s for s in delisted_syms if s not in stock_with_bars)
    delisted_bars_rows = sum(stock_scan["symbol_rows"].get(s, 0) for s in delisted_with_bars)

    # ------------------------------------------------------------------- ST
    st = store.read_dataset("st_status")
    st_syms = set(st["symbol"].unique().to_list()) if st.height else set()
    st_sz_syms = {s for s in st_syms if str(s).startswith(("0", "3"))}
    st_info = {
        "rows": st.height,
        "symbols": len(st_syms),
        "min_start": str(st["start_date"].min()) if st.height else None,
        "max_start": str(st["start_date"].max()) if st.height else None,
        "sz_symbols_with_st": len(st_sz_syms),
        "sz_current_symbols": sum(1 for r in stock_list_rows if str(r["symbol"]).startswith(("0", "3"))),
        "sh_bj_symbols_with_st": len(st_syms - st_sz_syms),
        "coverage_note": (
            "Shenzhen listings only (short-name change proxy); Shanghai/Beijing historical ST "
            "status is unavailable from AKShare 1.20.94 and is recorded as a data gap."
        ),
    }

    # ---------------------------------------------------------- limit pools
    limit = store.read_dataset("limit_status")
    limit_dates = sorted({d for d in limit["trade_date"].drop_nulls().to_list()}) if limit.height else []
    limit_info = {
        "rows": limit.height,
        "symbols": int(limit["symbol"].n_unique()) if limit.height else 0,
        "dates": len(limit_dates),
        "min_date": str(limit_dates[0]) if limit_dates else None,
        "max_date": str(limit_dates[-1]) if limit_dates else None,
        "by_type": limit.group_by("limit_type").len().sort("limit_type").to_dicts()
        if limit.height
        else [],
        "sign_anomalies": limit.filter(
            ((pl.col("limit_type") == "up") & (pl.col("pct_chg_pct") <= 0))
            | ((pl.col("limit_type") == "down") & (pl.col("pct_chg_pct") >= 0))
        ).to_dicts()
        if limit.height
        else [],
        "coverage_note": (
            "Eastmoney limit pools retain only recent trading days (~30); earlier dates are "
            "unavailable and recorded as a gap. Missing dates mean unknown, not no event."
        ),
    }

    # ------------------------------------------------------- provenance/runs
    prov = store.db.provenance_summary()
    durations = store.db.run_durations()
    jobs = store.db.list_jobs(limit=50)
    job_summaries = []
    for j in jobs:
        wall: float | None = None
        try:
            t0 = dt.datetime.fromisoformat(j["started_at"])
            t1 = (
                dt.datetime.fromisoformat(j["finished_at"])
                if j.get("finished_at")
                else None
            )
            if t1:
                wall = round(max(0.0, (t1 - t0).total_seconds()), 2)
        except Exception:  # noqa: BLE001
            wall = None
        job_summaries.append(
            {
                "job_id": j["job_id"],
                "command": j["command"],
                "status": j["status"],
                "started_at": j["started_at"],
                "finished_at": j.get("finished_at"),
                "wall_seconds": wall,
                "progress": j.get("progress", {}),
                "log_path": j.get("log_path"),
            }
        )

    # --------------------------------------------------------------- gaps
    gaps = store.db.list_gaps()
    revisions = store.db.revision_summary()
    recent_revisions = store.db.list_revisions(limit=20)
    latest_val = store.db.latest_validation()
    validation_summary = None
    if latest_val:
        vrep = latest_val.get("report", {})
        validation_summary = {
            "validation_id": latest_val["validation_id"],
            "created_at": latest_val["created_at"],
            "status": latest_val["status"],
            "errors": latest_val["errors"],
            "warnings": latest_val["warnings"],
            "report_path": latest_val.get("report_path"),
            "warning_checks": [
                {"dataset": c["dataset"], "check": c["check"], "message": c["message"]}
                for c in vrep.get("checks", [])
                if c.get("severity") in ("warning", "error")
            ],
        }

    # ------------------------------------------------------ quality summary
    quality_by_dataset: dict[str, dict[str, Any]] = {}
    for ds in ("stock_bars", "etf_bars", "index_bars"):
        q = dict(scans[ds]["quality"])
        q["duplicate_rows"] = q.get("duplicate_rows", 0)
        quality_by_dataset[ds] = q
    for ds, dups in duplicates_small.items():
        quality_by_dataset[ds] = {
            "rows": next((d["rows"] for d in dataset_storage if d["dataset"] == ds), 0),
            "duplicate_rows": dups,
        }

    missing_classification = {
        "stock_bars": {
            **stock_scan["completeness"],
            "note": (
                "Completeness denominator = trading days in [max(2015-01-01, list_date), "
                "min(delist_date or latest closed day)] for symbols with bars. 'not_yet_listed' "
                "and 'already_delisted' days are excluded from the denominator. Missing listed-window "
                "days matched to recorded suspension intervals are 'suspension_recorded'; the rest "
                "are 'missing_unclassified' (historical suspension history is unavailable, so a "
                "missing bar is most often a suspension or a source gap and cannot be split reliably). "
                "For delisted symbols bars often stop before delist_date (delisting/termination "
                "period), which appears as missing_unclassified unless covered by a suspension record."
            ),
        },
        "etf_bars": {
            **etf_scan["completeness"],
            "note": "Completeness measured between each ETF's first and last bar.",
        },
        "index_bars": {
            **index_scan["completeness"],
            "note": "Completeness measured between each index's first and last bar.",
        },
    }

    issues: list[dict[str, Any]] = []
    for g in gaps:
        issues.append(
            {"kind": "recorded_gap", "dataset": g["dataset"], "code": g["code"], "message": g["message"]}
        )
    for ds, q in quality_by_dataset.items():
        if q.get("additional", 0):
            issues.append({"kind": "quality", "dataset": ds, "message": str(q)})
        for key in (
            "duplicate_rows",
            "non_calendar_dates",
            "null_ohlc_rows",
            "ohlc_violations",
            "nonpositive_prices",
            "zero_price_rows",
            "negative_volume_or_amount",
            "adjusted_source_rows",
        ):
            if q.get(key, 0):
                issues.append(
                    {
                        "kind": "quality",
                        "dataset": ds,
                        "code": key,
                        "message": f"{q[key]} rows flagged by {key}",
                    }
                )
    if limit_info["sign_anomalies"]:
        issues.append(
            {
                "kind": "anomaly",
                "dataset": "limit_status",
                "code": "limit_sign",
                "message": (
                    f"{len(limit_info['sign_anomalies'])} pool rows have pct_chg contradicting "
                    "limit_type (preserved, not dropped)"
                ),
                "details": [
                    {
                        "symbol": r["symbol"],
                        "trade_date": str(r["trade_date"]),
                        "limit_type": r["limit_type"],
                        "pct_chg_pct": r["pct_chg_pct"],
                    }
                    for r in limit_info["sign_anomalies"][:10]
                ],
            }
        )
    for f in prov["by_function"]:
        if f["status"] in ("error", "skipped"):
            issues.append(
                {
                    "kind": "provider",
                    "dataset": f["dataset"],
                    "code": f"{f['status']}:{f['source_function']}",
                    "message": f"{f['calls']} calls with status={f['status']} ({f['rows']} rows)",
                }
            )
    if validation_summary:
        for chk in validation_summary["warning_checks"]:
            if not chk["check"].startswith("gap:"):
                issues.append(
                    {
                        "kind": "validation",
                        "dataset": chk["dataset"],
                        "code": chk["check"],
                        "message": chk["message"][:300],
                    }
                )

    comp_stock = stock_scan["completeness"]
    completeness_dimensions = {
        "stock_bars": {
            **stock_scan.get("dimensions", {}),
            "symbols_with_bars": comp_stock["symbols_with_bars"],
            "symbols_no_bars": comp_stock["symbols_no_bars"],
            "symbols_partial_missing": comp_stock["symbols_partial_missing"],
        },
        "etf_bars": etf_scan.get("dimensions", {}),
        "index_bars": index_scan.get("dimensions", {}),
    }
    missing_day_classification = {
        "basis": "reference master (stock_list + delistings) listing windows; symbols without bars contribute missing listed-window days",
        "normal_suspension_days": int(comp_stock["normal_suspension_days"]),
        "long_suspension_days": int(comp_stock["long_suspension_days"]),
        "long_suspension_threshold_trading_days": LONG_SUSPENSION_TRADING_DAYS,
        "pre_listing_days": int(comp_stock["not_yet_listed_days"]),
        "post_delisting_days": int(comp_stock["already_delisted_days"]),
        "code_change_days": 0,
        "source_missing_days": 0,
        "unknown_days": int(comp_stock["unknown_days"]),
        "suspension_boundary_rule": "resume_date is excluded from the suspension interval (suspended through resume_date - 1 day)",
        "notes": [
            "Normal vs long suspension splits recorded suspension-matched missing days by interval length (>20 trading days = long).",
            "Pre-listing and post-delisting days are excluded from the completeness denominator and reported separately.",
            "Code-change history is unavailable and provider source gaps cannot be separated from unknown suspensions; those days remain UNKNOWN (never assumed clean).",
        ],
    }
    anomaly_policy = {
        "zero_ohl_placeholder_rows": "preserved raw (flagged zero_price_rows); excluded from backtest bars and treated as missing bars (no trading, last close carried)",
        "non_calendar_bar_dates": "preserved raw (flagged non_calendar_dates); excluded from backtest panels and factor windows",
        "nonpositive_prices": "validation error if not a zero-OHL placeholder; excluded from backtest panels",
        "zero_volume_rows": "kept for valuation but marked non-tradable (no fill); selection can exclude via exclude_zero_volume/exclude_suspended",
        "pre_listing_bars": "preserved raw; excluded from backtest panels by list_date filter",
        "extreme_returns_and_non_monotonic_factors": "preserved raw; signals use hfq_factor adjusted closes, accounting uses raw prices + stock_dividends; NEEQ/BJ legacy and non-monotonic factors remain caveated",
        "etf_price_discontinuities": "unresolved (510500 2015-04-15, 512100 2022-09-05); stock portfolio layer does not include ETFs",
        "limit_pool_sign_anomaly": "preserved raw and flagged limit_sign; limit rows are not corrected in place",
        "suspension_boundary": "resume_date is not counted as a suspended day",
    }
    status_tri_state = {
        "tri_state": "TRUE | FALSE | UNKNOWN",
        "rule": "missing rows mean UNKNOWN, never FALSE/clean; current snapshots are never backfilled",
        "st_status": {
            "symbols_with_intervals": st_info["symbols"],
            "covered_exchanges_false": ["SZ"],
            "unknown_exchanges": ["SH", "BJ"],
            "note": st_info["coverage_note"],
        },
        "limit_status": {
            "covered_dates": limit_info["dates"],
            "min_date": limit_info["min_date"],
            "max_date": limit_info["max_date"],
            "note": limit_info["coverage_note"],
        },
        "suspensions": {
            "records": susp.height,
            "boundary_rule": "suspend_start <= date < resume_date (resume day not suspended)",
            "note": "historical suspension history incomplete; absence is UNKNOWN",
        },
    }
    corp_ca_cov = _corporate_action_coverage(store, analysis_start, analysis_end)
    if corp_ca_cov["missing_dividend_rows"]:
        issues.append(
            {
                "kind": "quality",
                "dataset": "stock_dividends",
                "message": (
                    f"{corp_ca_cov['missing_dividend_rows']} adj-factor change event(s) since "
                    f"{analysis_start} have no matching stock_dividends row; backtest accounting "
                    "reconciles them from the adj-factor ratio (derived transfer = ratio - 1)."
                ),
            }
        )
    if corp_ca_cov["share_rows_without_factor_change"]:
        issues.append(
            {
                "kind": "quality",
                "dataset": "stock_dividends",
                "message": (
                    f"{corp_ca_cov['share_rows_without_factor_change']} share bonus/transfer row(s) "
                    "have no adj-factor change on their ex-date (non-adjusting issuances or wrong "
                    "ex-date); backtest accounting ignores these rows for factor-covered symbols."
                ),
            }
        )
    return {
        "report_kind": "data_audit",
        "generated_at": generated_at,
        "data_version": data_version,
        "scope": {
            "analysis_start": str(analysis_start),
            "analysis_end": str(analysis_end),
            "latest_closed_trading_day": str(latest_closed),
            "calendar_start": str(cal[0]) if cal else None,
            "calendar_end": str(cal[-1]) if cal else None,
            "calendar_days": len(cal),
        },
        "storage": storage,
        "reference": {
            "current_stocks": len(stock_list_rows),
            "by_exchange": dict(sorted(by_exchange.items())),
            "by_board": dict(sorted(by_board.items())),
            "delistings": len(delist_rows),
            "delistings_by_exchange": dict(sorted(delist_by_exchange.items())),
            "delisted_only": len(delisted_only),
            "universe_current_plus_delisted": len(current_syms | delisted_syms),
            "list_date_min": str(stock_list["list_date"].min()) if stock_list.height and stock_list["list_date"].min() else None,
            "list_date_max": str(stock_list["list_date"].max()) if stock_list.height and stock_list["list_date"].max() else None,
        },
        "datasets": dataset_storage,
        "bars": {
            "rows_by_year": {ds: scans[ds]["years"] for ds in scans},
            "first_date": {ds: scans[ds]["completeness"]["first_date"] for ds in scans},
            "last_date": {ds: scans[ds]["completeness"]["last_date"] for ds in scans},
            "completeness": missing_classification,
            "top_missing_symbols": stock_scan["top_missing_symbols"],
        },
        "completeness_dimensions": completeness_dimensions,
        "missing_day_classification": missing_day_classification,
        "anomaly_policy": anomaly_policy,
        "status_tri_state": status_tri_state,
        "quality": quality_by_dataset,
        "adjustments": {
            "adj_factors": {
                "files": len(adj_files),
                "rows": sum(int(e["rows"]) for e in adj_files),
                "symbols": len(adj_syms),
                "attempted_symbols": len(adj_attempted),
                "stock_bars_symbols": len(stock_with_bars),
                "missing_for_stock_bars_symbols": len(factor_missing),
                "missing_samples": factor_missing[:20],
                "coverage_pct": _pct(len(adj_syms & stock_with_bars), len(stock_with_bars)),
                "min_date": min((e["min_date"] for e in adj_files if e.get("min_date")), default=None),
                "max_date": max((e["max_date"] for e in adj_files if e.get("max_date")), default=None),
            },
            "stock_dividends": {
                "files": len(stock_div_files),
                "rows": sum(int(e["rows"]) for e in stock_div_files),
                "symbols_with_events": len(stock_div_syms),
                "attempted_symbols": len(stock_div_attempted),
                "stock_bars_symbols": len(stock_with_bars),
                "missing_for_stock_bars_symbols": len(dividends_missing),
                "missing_samples": dividends_missing[:20],
                "coverage_pct": _pct(len(stock_div_syms & stock_with_bars), len(stock_with_bars)),
                "min_date": min((e["min_date"] for e in stock_div_files if e.get("min_date")), default=None),
                "max_date": max((e["max_date"] for e in stock_div_files if e.get("max_date")), default=None),
            },
            "etf_dividends": {
                "files": len(etf_div_files),
                "rows": sum(int(e["rows"]) for e in etf_div_files),
                "symbols": len(etf_div_syms),
                "attempted_symbols": len(etf_div_attempted),
                "etf_bars_symbols": len(bar_symbols["etf_bars"]),
                "missing_for_etf_bars_symbols": len(etf_factor_missing),
                "min_date": min((e["min_date"] for e in etf_div_files if e.get("min_date")), default=None),
                "max_date": max((e["max_date"] for e in etf_div_files if e.get("max_date")), default=None),
            },
            "corporate_action_coverage": corp_ca_cov,
        },
        "delisted": {
            "total": len(delisted_syms),
            "with_bars": len(delisted_with_bars),
            "without_bars": len(delisted_without_bars),
            "coverage_pct": _pct(len(delisted_with_bars), len(delisted_syms)),
            "bars_rows": delisted_bars_rows,
            "without_bars_samples": delisted_without_bars[:30],
        },
        "st_status": st_info,
        "suspensions": {
            "rows": susp.height,
            "symbols": int(susp["symbol"].n_unique()) if susp.height else 0,
            "min_start": str(susp["suspend_start"].min()) if susp.height else None,
            "max_start": str(susp["suspend_start"].max()) if susp.height else None,
            "max_end": str(susp["suspend_end"].max()) if susp.height and susp["suspend_end"].max() else None,
            "note": (
                "stock_tfp_em returns a loose trailing-window snapshot (one record per security), "
                "not a complete point-in-time suspension history."
            ),
        },
        "limit_status": limit_info,
        "revisions": {
            "summary": revisions,
            "recent": recent_revisions,
        },
        "provenance": prov,
        "download_time": {
            "runs": durations,
            "jobs": job_summaries,
        },
        "gaps": gaps,
        "validation": validation_summary,
        "issues": issues,
        "disclaimer": (
            "Generated from the local standardized warehouse; all counts are observed values "
            "from stored data. Not investment advice."
        ),
    }


# --------------------------------------------------------------- rendering
def _fmt_bytes(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{n} B"


def render_markdown(report: dict[str, Any]) -> str:
    L: list[str] = []
    L.append("# quantlab data coverage and quality report")
    L.append("")
    L.append(
        f"- Generated at (UTC): `{report['generated_at']}`\n"
        f"- Data version: `{report['data_version']}`\n"
        f"- Analysis window: `{report['scope']['analysis_start']}` .. `{report['scope']['analysis_end']}` "
        f"(latest closed trading day `{report['scope'].get('latest_closed_trading_day', report['scope']['analysis_end'])}`; "
        f"calendar `{report['scope']['calendar_start']}` .. `{report['scope']['calendar_end']}`, "
        f"{report['scope']['calendar_days']} days)"
    )
    L.append("")

    # Summary
    ref = report["reference"]
    bars = report["bars"]["completeness"]["stock_bars"]
    storage = report["storage"]
    prov = report["provenance"]["totals"]
    L.append("## 1. Summary")
    L.append("")
    L.append("| Item | Value |")
    L.append("|---|---|")
    L.append(f"| Current stocks (stock_list snapshot) | {ref['current_stocks']} |")
    L.append(f"| Delisted stocks (SSE+SZSE) | {ref['delistings']} |")
    L.append(f"| Universe (current + delisted) | {ref['universe_current_plus_delisted']} |")
    L.append(f"| Stocks with daily bars | {bars['symbols_with_bars']} |")
    L.append(f"| Universe symbols without bars | {bars.get('symbols_without_bars', 0)} |")
    L.append(f"| Stock bar rows | {report['quality']['stock_bars']['rows']} |")
    L.append(f"| Stock completeness rate | {bars['completeness_rate_pct']}% |")
    L.append(f"| Missing listed-window days (unclassified) | {bars['missing_unclassified_days']} |")
    L.append(f"| Standardized storage | {_fmt_bytes(storage['standardized_bytes'])} |")
    L.append(f"| Raw payload storage | {_fmt_bytes(storage['raw_bytes'])} |")
    L.append(f"| Object archive storage | {_fmt_bytes(storage['objects_bytes'])} |")
    L.append(f"| Upstream calls recorded | {prov.get('calls', 0)} (errors={prov.get('errors', 0)}, empty={prov.get('empty', 0)}) |")
    L.append(f"| Recorded gaps | {len(report['gaps'])} |")
    L.append(f"| Data revisions recorded | {sum(r['n'] for r in report['revisions']['summary'])} |")
    L.append("")

    # Reference
    L.append("## 2. Reference universe")
    L.append("")
    L.append(f"- Current stocks: **{ref['current_stocks']}** by exchange: "
             + ", ".join(f"{k}={v}" for k, v in ref["by_exchange"].items()))
    L.append("- By board: " + ", ".join(f"{k}={v}" for k, v in ref["by_board"].items()))
    L.append(f"- Listing dates: {ref['list_date_min']} .. {ref['list_date_max']}")
    L.append(f"- Delistings: **{ref['delistings']}** by exchange: "
             + ", ".join(f"{k}={v}" for k, v in ref["delistings_by_exchange"].items()))
    L.append("")

    # Datasets
    L.append("## 3. Dataset coverage and storage")
    L.append("")
    L.append("| dataset | rows | partitions | date range | size | source functions |")
    L.append("|---|---:|---:|---|---:|---|")
    for d in report["datasets"]:
        rng = f"{d['min_date']}..{d['max_date']}" if (d["min_date"] or d["max_date"]) else "-"
        src = ", ".join(d["source_functions"]) or "-"
        L.append(
            f"| `{d['dataset']}` | {d['rows']} | {d['partitions']} | {rng} | "
            f"{_fmt_bytes(d['bytes'])} | {src} |"
        )
    L.append("")

    # Bars by year
    L.append("## 4. Daily bar rows by year")
    L.append("")
    years: dict[str, dict[str, int]] = {}
    for ds, mapping in report["bars"]["rows_by_year"].items():
        for y, n in mapping.items():
            years.setdefault(y, {})[ds] = n
    L.append("| year | stock_bars | etf_bars | index_bars |")
    L.append("|---|---:|---:|---:|")
    for y in sorted(years):
        row = years[y]
        L.append(
            f"| {y} | {row.get('stock_bars', 0)} | {row.get('etf_bars', 0)} | "
            f"{row.get('index_bars', 0)} |"
        )
    L.append("")
    L.append(
        "Date ranges: "
        + "; ".join(
            f"`{ds}` {report['bars']['first_date'][ds]}..{report['bars']['last_date'][ds]}"
            for ds in report["bars"]["first_date"]
        )
    )
    L.append("")

    # Completeness
    L.append("## 5. Completeness and missing-day classification")
    L.append("")
    L.append("| dataset | expected listed/observed days | bar days | missing | suspension recorded | missing unclassified | not yet listed | already delisted | completeness |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for ds in ("stock_bars", "etf_bars", "index_bars"):
        c = report["bars"]["completeness"][ds]
        L.append(
            f"| `{ds}` | {c['expected_listed_days']} | {c['bar_days_in_listed_window']} | "
            f"{c['missing_days']} | {c['suspension_recorded_days']} | "
            f"{c['missing_unclassified_days']} | {c['not_yet_listed_days']} | "
            f"{c['already_delisted_days']} | {c['completeness_rate_pct']}% |"
        )
    L.append("")
    L.append("> " + report["bars"]["completeness"]["stock_bars"]["note"])
    pre_listing = report["bars"]["completeness"]["stock_bars"].get("pre_listing_bar_rows", 0)
    if pre_listing:
        L.append(
            f"> {pre_listing} stock bar rows precede the symbol's stock_list listing date "
            "(e.g. Beijing/NEEQ legacy history migrated to BSE codes); they are preserved and reported."
        )
    L.append("")
    top_missing = report["bars"]["top_missing_symbols"]
    if top_missing:
        L.append("Symbols with the most missing listed-window days (top 15):")
        L.append("")
        L.append("| symbol | expected | have | missing | suspension recorded | list_date | delist_date |")
        L.append("|---|---:|---:|---:|---:|---|---|")
        for r in top_missing[:15]:
            L.append(
                f"| {r['symbol']} | {r['expected_days']} | {r['have_days']} | {r['missing_days']} | "
                f"{r['suspension_recorded_days']} | {r['list_date'] or '-'} | {r['delist_date'] or '-'} |"
            )
        L.append("")

    # Quality
    L.append("## 6. Data quality checks")
    L.append("")
    L.append("| dataset | rows | duplicates | non-calendar dates | null OHLC | OHLC violations | non-positive prices | all-zero OHLC rows | negative vol/amount | zero volume | adjusted-source rows | extreme returns (>25%) | max abs return |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for ds, q in report["quality"].items():
        L.append(
            f"| `{ds}` | {q.get('rows', 0)} | {q.get('duplicate_rows', 0)} | "
            f"{q.get('non_calendar_dates', '-')} | {q.get('null_ohlc_rows', '-')} | "
            f"{q.get('ohlc_violations', '-')} | {q.get('nonpositive_prices', '-')} | "
            f"{q.get('zero_price_rows', '-')} | "
            f"{q.get('negative_volume_or_amount', '-')} | {q.get('zero_volume_rows', '-')} | "
            f"{q.get('adjusted_source_rows', '-')} | {q.get('extreme_returns', '-')} | "
            f"{q.get('max_abs_return', '-')} |"
        )
    L.append("")
    samples = report["quality"]["stock_bars"].get("extreme_samples", [])
    if samples:
        L.append("Largest stock close-to-close moves (verify splits/dividends/relisting; not corrected):")
        L.append("")
        L.append("| symbol | date | return |")
        L.append("|---|---|---:|")
        for s in samples[:10]:
            L.append(f"| {s['symbol']} | {s['date']} | {s['return'] * 100:.2f}% |")
        L.append("")

    # Adjustments
    L.append("## 7. Adjustment factors and dividends coverage")
    L.append("")
    L.append("| dataset | files | rows | symbols | attempted symbols | stock/ETF bars symbols | missing | coverage | date range |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    adj = report["adjustments"]
    a = adj["adj_factors"]
    L.append(
        f"| `adj_factors` | {a['files']} | {a['rows']} | {a['symbols']} | {a['attempted_symbols']} | "
        f"{a['stock_bars_symbols']} | {a['missing_for_stock_bars_symbols']} | {a['coverage_pct']}% | "
        f"{a['min_date']}..{a['max_date']} |"
    )
    d = adj["stock_dividends"]
    L.append(
        f"| `stock_dividends` | {d['files']} | {d['rows']} | {d['symbols_with_events']} | "
        f"{d['attempted_symbols']} | {d['stock_bars_symbols']} | {d['missing_for_stock_bars_symbols']} | "
        f"{d['coverage_pct']}% | {d['min_date']}..{d['max_date']} |"
    )
    e = adj["etf_dividends"]
    L.append(
        f"| `etf_dividends` | {e['files']} | {e['rows']} | {e['symbols']} | {e['attempted_symbols']} | "
        f"{e['etf_bars_symbols']} | {e['missing_for_etf_bars_symbols']} | - | {e['min_date']}..{e['max_date']} |"
    )
    L.append("")
    cov = adj.get("corporate_action_coverage") or {}
    if cov:
        L.append(
            f"- Corporate-action reconciliation basis: adj-factor changes in window = "
            f"**{cov.get('adj_factor_change_events', 0)}**; matched stock_dividends rows = "
            f"**{cov.get('matched_dividend_rows', 0)}**; missing dividend rows = "
            f"**{cov.get('missing_dividend_rows', 0)}** (derived from factor ratio by the engine); "
            f"share rows without factor change = **{cov.get('share_rows_without_factor_change', 0)}** "
            "(ignored for factor-covered symbols)."
        )
    L.append("")

    # Delisted
    de = report["delisted"]
    L.append("## 8. Delisted-stock coverage")
    L.append("")
    L.append(f"- Delisted symbols: **{de['total']}**; with stock bars: **{de['with_bars']}** "
             f"({de['coverage_pct']}%), rows={de['bars_rows']}; without bars: **{de['without_bars']}**.")
    if de["without_bars_samples"]:
        L.append(f"- Without bars (sample): {', '.join(de['without_bars_samples'][:20])}")
    L.append("")

    # ST
    st = report["st_status"]
    L.append("## 9. Historical ST coverage")
    L.append("")
    L.append(
        f"- `st_status`: {st['rows']} intervals across {st['symbols']} symbols, "
        f"start {st['min_start']} .. {st['max_start']}; SZ current symbols "
        f"{st['sz_current_symbols']}, SZ symbols with ST history {st['sz_symbols_with_st']}, "
        f"SH/BJ symbols with ST history {st['sh_bj_symbols_with_st']}."
    )
    L.append(f"- {st['coverage_note']}")
    L.append("")

    # Suspensions / limits
    su = report["suspensions"]
    li = report["limit_status"]
    L.append("## 10. Suspensions and limit-up/down status")
    L.append("")
    L.append(f"- `suspensions`: {su['rows']} records / {su['symbols']} symbols, start {su['min_start']} .. {su['max_start']}. {su['note']}")
    L.append(
        f"- `limit_status`: {li['rows']} rows / {li['symbols']} symbols over {li['dates']} trade dates "
        f"({li['min_date']} .. {li['max_date']}). {li['coverage_note']}"
    )
    if li["sign_anomalies"]:
        L.append(
            "- Flagged anomalies: "
            + "; ".join(
                f"{r['symbol']} {r['trade_date']} {r['limit_type']} pct_chg={r['pct_chg_pct']}"
                for r in li["sign_anomalies"][:5]
            )
        )
    L.append("")

    # Revisions
    L.append("## 11. Upstream revision tracking")
    L.append("")
    L.append(
        "Re-fetches are compared against stored rows before applying the documented "
        "newest-wins policy; changes are recorded in `data_revisions` (old/new values, run id, "
        "old/new file sha256)."
    )
    L.append("")
    if report["revisions"]["summary"]:
        L.append("| dataset | change_type | count |")
        L.append("|---|---|---:|")
        for r in report["revisions"]["summary"]:
            L.append(f"| `{r['dataset']}` | {r['change_type']} | {r['n']} |")
    else:
        L.append("No upstream revisions recorded in this warehouse.")
    L.append("")

    # Download time
    dt_ = report["download_time"]
    L.append("## 12. Download time and storage")
    L.append("")
    L.append("| command | runs | succeeded | partial | failed | wall seconds |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for cmd, v in sorted(dt_["runs"].items()):
        L.append(
            f"| `{cmd}` | {v['runs']} | {v['succeeded']} | {v['partial']} | {v['failed']} | {v['wall_seconds']} |"
        )
    if dt_["jobs"]:
        L.append("")
        L.append("Background/foreground job records (latest):")
        L.append("")
        L.append("| job | command | status | started | finished | wall seconds |")
        L.append("|---|---|---|---|---|---:|")
        for j in dt_["jobs"][:10]:
            L.append(
                f"| {j['job_id']} | {j['command']} | {j['status']} | {j['started_at']} | "
                f"{j['finished_at'] or '-'} | {j['wall_seconds'] if j['wall_seconds'] is not None else '-'} |"
            )
    L.append("")
    L.append(
        f"Storage: standardized {_fmt_bytes(storage['standardized_bytes'])}, raw "
        f"{_fmt_bytes(storage['raw_bytes'])}, objects {_fmt_bytes(storage['objects_bytes'])}, "
        f"meta.sqlite {_fmt_bytes(storage['meta_db_bytes'])}, duckdb {_fmt_bytes(storage['duckdb_bytes'])}."
    )
    L.append("")

    # Issues
    L.append("## 13. Unresolved data issues and recorded gaps")
    L.append("")
    if report["issues"]:
        for it in report["issues"]:
            prefix = f"[{it['kind']}] `{it.get('dataset', '-')}/{it.get('code', '-')}`: "
            L.append(f"- {prefix}{it['message']}")
    else:
        L.append("- None recorded.")
    L.append("")
    prov_rows = report["provenance"]["by_function"]
    if prov_rows:
        L.append("### Provider call summary")
        L.append("")
        L.append("| dataset | function | status | calls | rows | latency s |")
        L.append("|---|---|---|---:|---:|---:|")
        for r in prov_rows:
            L.append(
                f"| `{r['dataset']}` | `{r['source_function']}` | {r['status']} | {r['calls']} | "
                f"{r['rows']} | {round(float(r['latency_s']), 1)} |"
            )
        L.append("")
    val = report.get("validation")
    if val:
        L.append("### Latest validation report")
        L.append("")
        L.append(
            f"- `{val['validation_id']}` at {val['created_at']}: status={val['status']}, "
            f"errors={val['errors']}, warnings={val['warnings']} "
            f"(report: `{val.get('report_path')}`)"
        )
        L.append("")
    L.append(f"> {report['disclaimer']}")
    L.append("")
    return "\n".join(L)


# Minimal Markdown -> HTML for our generated report (headings, tables, lists, code).
def _inline(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    return out


def markdown_to_html(md: str, *, title: str = "quantlab data report") -> str:
    lines = md.splitlines()
    body: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("### "):
            body.append(f"<h3>{_inline(line[4:])}</h3>")
            i += 1
            continue
        if line.startswith("## "):
            body.append(f"<h2>{_inline(line[3:])}</h2>")
            i += 1
            continue
        if line.startswith("# "):
            body.append(f"<h1>{_inline(line[2:])}</h1>")
            i += 1
            continue
        if line.startswith("|"):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 1
            if i < len(lines) and set(lines[i].replace("|", "").replace("-", "").replace(":", "").strip()) == set() and "-" in lines[i]:
                i += 1
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body.append("<div class='table-wrap'><table><thead><tr>")
            body.extend(f"<th>{_inline(h)}</th>" for h in header)
            body.append("</tr></thead><tbody>")
            for r in rows:
                body.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            body.append("</tbody></table></div>")
            continue
        if line.startswith("> "):
            body.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
            i += 1
            continue
        if line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{_inline(lines[i][2:])}</li>")
                i += 1
            body.append("<ul>" + "".join(items) + "</ul>")
            continue
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "|", "- ", "> ")):
            para.append(lines[i])
            i += 1
        body.append("<p>" + "<br>".join(_inline(p) for p in para) + "</p>")
    css = """
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
margin:0;padding:24px 32px;color:#1f2937;background:#f8fafc;line-height:1.5}
h1{font-size:1.7rem;margin:0 0 16px}h2{font-size:1.25rem;margin:28px 0 10px;border-bottom:1px solid #e5e7eb;padding-bottom:4px}
h3{font-size:1.05rem;margin:18px 0 8px}
code{background:#eef2f7;padding:1px 4px;border-radius:3px;font-size:0.9em}
.table-wrap{overflow-x:auto;margin:8px 0 14px}
table{border-collapse:collapse;background:#fff;font-size:0.88rem;min-width:40%}
th,td{border:1px solid #e5e7eb;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#f1f5f9;font-weight:600}
tr:nth-child(even) td{background:#fafafa}
blockquote{border-left:4px solid #93c5fd;margin:10px 0;padding:6px 12px;background:#eff6ff;color:#334155}
ul{padding-left:22px}
"""
    return (
        "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title><style>{css}</style></head><body>\n"
        + "\n".join(body)
        + "\n</body></html>\n"
    )


def write_reports(
    store: DataStore,
    report: dict[str, Any],
    *,
    kind: str = "data_audit",
    output_dir: Path | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Write Markdown + HTML + JSON reports under artifacts (git-ignored)."""
    out_dir = output_dir or (store.settings.artifacts_dir / "data_reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or utc_now()).strftime("%Y%m%dT%H%M%SZ")
    md = render_markdown(report)
    html_text = markdown_to_html(md, title=f"quantlab {kind}")
    payload = dict(report)
    payload["report_kind"] = kind
    paths = {
        "markdown": out_dir / f"{kind}_{stamp}.md",
        "html": out_dir / f"{kind}_{stamp}.html",
        "json": out_dir / f"{kind}_{stamp}.json",
        "markdown_latest": out_dir / f"{kind}_latest.md",
        "html_latest": out_dir / f"{kind}_latest.html",
        "json_latest": out_dir / f"{kind}_latest.json",
    }
    paths["markdown"].write_text(md, encoding="utf-8")
    paths["html"].write_text(html_text, encoding="utf-8")
    paths["json"].write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    paths["markdown_latest"].write_text(md, encoding="utf-8")
    paths["html_latest"].write_text(html_text, encoding="utf-8")
    paths["json_latest"].write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return {k: str(v) for k, v in paths.items()}


def coverage_text(report: dict[str, Any]) -> str:
    """Compact coverage summary for terminal output."""
    ref = report["reference"]
    lines = [
        f"Data version: {report['data_version']}",
        f"Scope: {report['scope']['analysis_start']}..{report['scope']['analysis_end']}",
        f"Stocks: current={ref['current_stocks']} delisted={ref['delistings']} "
        f"universe={ref['universe_current_plus_delisted']}",
        "",
        f"{'dataset':<16} {'rows':>10} {'parts':>7} {'range':<25} {'size':>10}",
    ]
    for d in report["datasets"]:
        rng = f"{d['min_date']}..{d['max_date']}" if (d["min_date"] or d["max_date"]) else "-"
        lines.append(
            f"{d['dataset']:<16} {d['rows']:>10} {d['partitions']:>7} {rng:<25} "
            f"{_fmt_bytes(d['bytes']):>10}"
        )
    for ds in ("stock_bars", "etf_bars", "index_bars"):
        c = report["bars"]["completeness"][ds]
        lines.append(
            f"{ds} completeness: {c['completeness_rate_pct']}% "
            f"(expected={c['expected_listed_days']}, bars={c['bar_days_in_listed_window']}, "
            f"missing={c['missing_days']}, suspension_recorded={c['suspension_recorded_days']}, "
            f"unclassified={c['missing_unclassified_days']}, "
            f"not_yet_listed={c['not_yet_listed_days']}, delisted={c['already_delisted_days']})"
        )
    lines.append(
        f"Storage: standardized={_fmt_bytes(report['storage']['standardized_bytes'])} "
        f"raw={_fmt_bytes(report['storage']['raw_bytes'])} "
        f"objects={_fmt_bytes(report['storage']['objects_bytes'])}"
    )
    lines.append(f"Recorded gaps: {len(report['gaps'])}")
    return "\n".join(lines)
