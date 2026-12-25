"""Market-panel preparation for portfolio backtests.

Pure functions shared by the portfolio engine and the factor diagnostics
runner. All rules are explicit and documented in ``docs/PHASE2_RESULTS.md``:

* **Universe**: current ``stock_list`` plus ``delistings`` (point-in-time
  eligibility uses ``list_date`` / ``delist_date``; symbols without bars cannot
  be traded and are reported, not invented).
* **Bar hygiene**: rows outside the trading calendar, outside a symbol's
  listing window, duplicated (symbol, date) rows, and non-positive OHLC rows
  (including the 200 zero-OHL placeholder rows flagged by Phase 1.5) are dropped
  with counters. A dropped row behaves like a missing bar: no trading that day,
  valuation carries the last valid close forward. Rows with valid OHLC but
  ``volume <= 0`` (suspension/carried-close rows) remain for valuation but are
  marked non-tradable.
* **Signal adjustment**: ``adj_close = raw_close * signal_factor``. Stocks with
  ``adj_factors`` use the latest ``hfq_factor`` with ``effective_date <= date``.
  Symbols without any factor table fall back to a total-return factor derived
  from ``stock_dividends`` events ``factor *= prev_close * (1 + bonus + transfer)
  / (prev_close - cash)`` (ignored before the first loaded bar where a constant
  scale does not change trailing-window comparisons). Raw prices remain the only
  basis for execution, cash and valuation, so dividends/bonus shares are never
  double counted.
"""

from __future__ import annotations

import bisect
import datetime as dt
from typing import Any

import polars as pl

from quantlab.errors import BacktestError

UNIVERSE_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "list_date": pl.Date,
    "delist_date": pl.Date,
    "exchange": pl.String,
    "board": pl.String,
    "is_delisted": pl.Boolean,
}

PREPARED_BARS_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "date": pl.Date,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "amount": pl.Float64,
    "turnover_rate_pct": pl.Float64,
    "signal_factor": pl.Float64,
    "adj_close": pl.Float64,
    "tradable": pl.Boolean,
}


def _empty_universe() -> pl.DataFrame:
    return pl.DataFrame(schema=UNIVERSE_SCHEMA)


def _universe_part(frame: pl.DataFrame | None, *, is_delisted: bool) -> pl.DataFrame:
    if frame is None or frame.height == 0:
        return _empty_universe()
    out = frame
    defaults: list[pl.Expr] = []
    if "exchange" not in out.columns:
        defaults.append(pl.lit(None, dtype=pl.String).alias("exchange"))
    if "board" not in out.columns:
        defaults.append(pl.lit(None, dtype=pl.String).alias("board"))
    if "list_date" not in out.columns:
        defaults.append(pl.lit(None, dtype=pl.Date).alias("list_date"))
    if is_delisted:
        if "delist_date" not in out.columns:
            defaults.append(pl.lit(None, dtype=pl.Date).alias("delist_date"))
    else:
        defaults.append(pl.lit(None, dtype=pl.Date).alias("delist_date"))
    if defaults:
        out = out.with_columns(defaults)
    return out.select(
        pl.col("symbol").cast(pl.String).str.strip_chars().alias("symbol"),
        pl.col("list_date").cast(pl.Date),
        pl.col("delist_date").cast(pl.Date),
        pl.col("exchange").cast(pl.String),
        pl.col("board").cast(pl.String),
        pl.lit(is_delisted, dtype=pl.Boolean).alias("is_delisted"),
    )


def build_universe(
    stock_list: pl.DataFrame | None, delistings: pl.DataFrame | None
) -> pl.DataFrame:
    """Point-in-time universe metadata from current snapshot + delistings.

    Delisted rows come first so a symbol present in both lists is treated as
    delisted (conservative: never buy on/after a known delisting date).
    """
    delisted = _universe_part(delistings, is_delisted=True)
    current = _universe_part(stock_list, is_delisted=False)
    if delisted.height == 0 and current.height == 0:
        return _empty_universe()
    combined = pl.concat([delisted, current], how="vertical")
    combined = combined.filter(pl.col("symbol").is_not_null() & (pl.col("symbol") != ""))
    combined = combined.unique(subset=["symbol"], keep="first").sort("symbol")
    return combined


def _empty_prepared() -> pl.DataFrame:
    return pl.DataFrame(schema=PREPARED_BARS_SCHEMA)


def _dividend_factor_series(
    dates: list[dt.date],
    closes: list[float],
    events: list[dict[str, Any]],
) -> tuple[list[float], dict[str, int]]:
    """Total-return factor series from stock_dividends events for one symbol."""
    stats = {"pre_bar_events": 0, "invalid_events": 0}
    if not dates:
        return [], stats
    scheduled: list[tuple[int, float]] = []
    for ev in events:
        ex = ev.get("ex_date")
        if ex is None:
            continue
        cash = float(ev.get("cash_dividend_per_share") or 0.0)
        bonus = float(ev.get("bonus_shares_per_share") or 0.0)
        transfer = float(ev.get("transfer_shares_per_share") or 0.0)
        ratio_add = bonus + transfer
        if cash <= 0 and ratio_add <= 0:
            continue
        idx = bisect.bisect_left(dates, ex)
        if idx <= 0:
            # Before (or on) the first loaded bar: constant scale does not change
            # trailing-window comparisons.
            stats["pre_bar_events"] += 1
            continue
        if idx >= len(dates):
            continue
        prev_close = closes[idx - 1]
        if prev_close <= 0 or prev_close - cash <= 0:
            stats["invalid_events"] += 1
            continue
        ratio = prev_close * (1.0 + ratio_add) / (prev_close - cash)
        if ratio > 0 and ratio == ratio:
            scheduled.append((idx, ratio))
    if not scheduled:
        return [1.0] * len(dates), stats
    scheduled.sort()
    factor = [1.0] * len(dates)
    ei = 0
    running = 1.0
    for i in range(len(dates)):
        while ei < len(scheduled) and scheduled[ei][0] <= i:
            running *= scheduled[ei][1]
            ei += 1
        factor[i] = running
    return factor, stats


def prepare_bars(
    bars: pl.DataFrame,
    *,
    trade_dates: list[dt.date],
    universe: pl.DataFrame,
    adj_factors: pl.DataFrame | None = None,
    stock_dividends: pl.DataFrame | None = None,
    notes: list[str] | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Filter/clean raw bars and attach signal adjustment factors.

    Returns ``(prepared, stats)`` where ``prepared`` has schema
    :data:`PREPARED_BARS_SCHEMA`.
    """
    notes = notes if notes is not None else []
    stats: dict[str, Any] = {
        "bars_input_rows": int(bars.height) if bars is not None else 0,
        "bars_symbols_not_in_universe": 0,
        "bars_excluded_non_calendar": 0,
        "bars_non_calendar_dates": [],
        "bars_before_list_date": 0,
        "bars_after_delist_date": 0,
        "bars_duplicate_rows": 0,
        "zero_ohl_placeholder_rows": 0,
        "invalid_price_rows": 0,
        "zero_volume_rows": 0,
        "bars_used": 0,
        "symbols_with_bars": 0,
        "adj_factor_symbols": 0,
        "fallback_factor_symbols": 0,
        "fallback_factor_symbol_list": [],
        "adj_factor_rows": int(adj_factors.height) if adj_factors is not None else 0,
        "dividend_event_rows": int(stock_dividends.height) if stock_dividends is not None else 0,
        "pre_bar_dividend_events": 0,
        "invalid_dividend_events": 0,
    }
    if bars is None or bars.height == 0:
        return _empty_prepared(), stats
    trade_dates_sorted = sorted({d for d in trade_dates if d is not None})
    if not trade_dates_sorted:
        raise BacktestError("no trading dates supplied for bar preparation")
    calendar_set = set(trade_dates_sorted)

    required = {"symbol", "date", "open", "high", "low", "close"}
    missing = required - set(bars.columns)
    if missing:
        raise BacktestError(f"bars frame missing required columns: {sorted(missing)}")
    frame = bars.select(
        pl.col("symbol").cast(pl.String),
        pl.col("date").cast(pl.Date),
        pl.col("open").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
        pl.col("close").cast(pl.Float64),
        (
            pl.col("volume").cast(pl.Float64).fill_null(0.0)
            if "volume" in bars.columns
            else pl.lit(0.0, dtype=pl.Float64)
        ).alias("volume"),
        (
            pl.col("amount").cast(pl.Float64).fill_null(0.0)
            if "amount" in bars.columns
            else pl.lit(0.0, dtype=pl.Float64)
        ).alias("amount"),
        (
            pl.col("turnover_rate_pct").cast(pl.Float64)
            if "turnover_rate_pct" in bars.columns
            else pl.lit(None, dtype=pl.Float64)
        ).alias("turnover_rate_pct"),
    ).drop_nulls(["symbol", "date"])

    universe_df = universe
    if universe_df is None or universe_df.height == 0:
        raise BacktestError("universe is empty (stock_list and delistings unavailable)")
    uni = universe_df.select(
        pl.col("symbol").cast(pl.String),
        pl.col("list_date").cast(pl.Date),
        pl.col("delist_date").cast(pl.Date),
    ).unique(subset=["symbol"], keep="first")
    before_universe = frame.height
    frame = frame.join(uni, on="symbol", how="inner")
    stats["bars_symbols_not_in_universe"] = int(before_universe - frame.height)

    # Calendar filter (non-calendar dates such as 300104 2021-06-27 are excluded).
    cal_mask = pl.col("date").is_in(list(calendar_set))
    non_cal = frame.filter(~cal_mask)
    if non_cal.height:
        stats["bars_excluded_non_calendar"] = int(non_cal.height)
        stats["bars_non_calendar_dates"] = sorted(
            str(d) for d in non_cal["date"].unique().to_list()
        )
    frame = frame.filter(cal_mask)

    # Listing-window filter: never use bars before listing or after delisting.
    before_list = frame.filter(
        pl.col("list_date").is_not_null() & (pl.col("date") < pl.col("list_date"))
    ).height
    after_delist = frame.filter(
        pl.col("delist_date").is_not_null() & (pl.col("date") > pl.col("delist_date"))
    ).height
    stats["bars_before_list_date"] = int(before_list)
    stats["bars_after_delist_date"] = int(after_delist)
    frame = frame.filter(
        (pl.col("list_date").is_null() | (pl.col("date") >= pl.col("list_date")))
        & (pl.col("delist_date").is_null() | (pl.col("date") <= pl.col("delist_date")))
    )

    # Duplicate (symbol, date) rows: keep the last stored row deterministically.
    frame = frame.sort("symbol", "date")
    unique_rows = frame.unique(subset=["symbol", "date"], keep="last").height
    stats["bars_duplicate_rows"] = int(frame.height - unique_rows)
    frame = frame.unique(subset=["symbol", "date"], keep="last").sort("symbol", "date")

    # OHLC hygiene: zero-OHL placeholders and non-positive prices are excluded.
    price_cols = ["open", "high", "low", "close"]
    invalid_mask = pl.any_horizontal(
        [pl.col(c).is_null() | (pl.col(c) <= 0) for c in price_cols]
    )
    zero_ohl_mask = (
        pl.col("open").is_not_null()
        & pl.col("high").is_not_null()
        & pl.col("low").is_not_null()
        & (pl.col("open") == 0)
        & (pl.col("high") == 0)
        & (pl.col("low") == 0)
    )
    stats["zero_ohl_placeholder_rows"] = int(frame.filter(invalid_mask & zero_ohl_mask).height)
    stats["invalid_price_rows"] = int(frame.filter(invalid_mask).height)
    frame = frame.filter(~invalid_mask)
    stats["zero_volume_rows"] = int(frame.filter(pl.col("volume") <= 0).height)

    # ------------------------------------------------------ signal factors
    hfq_frame = pl.DataFrame(
        schema={
            "symbol": pl.String,
            "effective_date": pl.Date,
            "hfq_factor": pl.Float64,
        }
    )
    adj_symbols: set[str] = set()
    if adj_factors is not None and adj_factors.height:
        if not {"symbol", "effective_date", "hfq_factor"} <= set(adj_factors.columns):
            raise BacktestError(
                "adj_factors frame must contain symbol, effective_date, hfq_factor"
            )
        hfq_frame = (
            adj_factors.select(
                pl.col("symbol").cast(pl.String),
                pl.col("effective_date").cast(pl.Date),
                pl.col("hfq_factor").cast(pl.Float64),
            )
            .drop_nulls(["symbol", "effective_date", "hfq_factor"])
            .filter(pl.col("hfq_factor") > 0)
            .unique(subset=["symbol", "effective_date"], keep="last")
            .sort("symbol", "effective_date")
        )
        adj_symbols = set(hfq_frame["symbol"].unique().to_list())
    stats["adj_factor_symbols"] = len(adj_symbols)

    if frame.height == 0:
        return _empty_prepared(), stats
    frame = frame.sort("symbol", "date")
    if hfq_frame.height:
        frame = frame.join_asof(
            hfq_frame,
            left_on="date",
            right_on="effective_date",
            by="symbol",
            strategy="backward",
            check_sortedness=False,
        )
        frame = frame.drop("effective_date")
    else:
        frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias("hfq_factor"))

    symbols = sorted(frame["symbol"].unique().to_list())
    fallback_symbols = [s for s in symbols if s not in adj_symbols]
    stats["fallback_factor_symbols"] = len(fallback_symbols)
    stats["fallback_factor_symbol_list"] = fallback_symbols[:50]

    fallback_rows: list[dict[str, Any]] = []
    if fallback_symbols and stock_dividends is not None and stock_dividends.height:
        if not {"symbol", "ex_date"} <= set(stock_dividends.columns):
            raise BacktestError("stock_dividends frame must contain symbol, ex_date")
        div_cols = stock_dividends.columns
        for name in ("cash_dividend_per_share", "bonus_shares_per_share", "transfer_shares_per_share"):
            if name not in div_cols:
                stock_dividends = stock_dividends.with_columns(
                    pl.lit(0.0, dtype=pl.Float64).alias(name)
                )
        div_events = (
            stock_dividends.select(
                pl.col("symbol").cast(pl.String),
                pl.col("ex_date").cast(pl.Date),
                pl.col("cash_dividend_per_share").cast(pl.Float64).fill_null(0.0),
                pl.col("bonus_shares_per_share").cast(pl.Float64).fill_null(0.0),
                pl.col("transfer_shares_per_share").cast(pl.Float64).fill_null(0.0),
            )
            .drop_nulls(["symbol", "ex_date"])
            .filter(pl.col("symbol").is_in(fallback_symbols))
            .unique(subset=["symbol", "ex_date"], keep="last")
            .sort("symbol", "ex_date")
        )
        events_by_symbol: dict[str, list[dict[str, Any]]] = {}
        for row in div_events.to_dicts():
            events_by_symbol.setdefault(row["symbol"], []).append(row)
        sub = frame.filter(pl.col("symbol").is_in(fallback_symbols)).select(
            "symbol", "date", "close"
        )
        grouped = {key[0]: g for key, g in sub.partition_by("symbol", as_dict=True).items()}
        for sym in fallback_symbols:
            g = grouped.get(sym)
            if g is None or g.height == 0:
                continue
            dates = g["date"].to_list()
            closes = [float(x) for x in g["close"].to_list()]
            factors, ev_stats = _dividend_factor_series(
                dates, closes, events_by_symbol.get(sym, [])
            )
            stats["pre_bar_dividend_events"] += ev_stats["pre_bar_events"]
            stats["invalid_dividend_events"] += ev_stats["invalid_events"]
            for d, f in zip(dates, factors, strict=True):
                fallback_rows.append({"symbol": sym, "date": d, "div_factor": float(f)})
    if fallback_rows:
        fallback_df = pl.DataFrame(
            fallback_rows,
            schema={"symbol": pl.String, "date": pl.Date, "div_factor": pl.Float64},
        )
        frame = frame.join(fallback_df, on=["symbol", "date"], how="left")
    else:
        frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias("div_factor"))

    has_hfq = pl.col("hfq_factor").is_not_null() & pl.col("hfq_factor").is_finite() & (
        pl.col("hfq_factor") > 0
    )
    has_div = pl.col("div_factor").is_not_null() & pl.col("div_factor").is_finite() & (
        pl.col("div_factor") > 0
    )
    frame = frame.with_columns(
        pl.when(has_hfq)
        .then(pl.col("hfq_factor"))
        .when(has_div)
        .then(pl.col("div_factor"))
        .otherwise(1.0)
        .alias("signal_factor")
    )
    frame = frame.with_columns(
        (pl.col("close") * pl.col("signal_factor")).alias("adj_close"),
        (pl.col("volume") > 0).alias("tradable"),
    )
    frame = frame.with_columns(
        pl.when(pl.col("adj_close").is_finite() & (pl.col("adj_close") > 0))
        .then(pl.col("adj_close"))
        .otherwise(pl.col("close"))
        .alias("adj_close")
    )
    prepared = frame.select(list(PREPARED_BARS_SCHEMA.keys())).sort("symbol", "date")
    stats["bars_used"] = int(prepared.height)
    stats["symbols_with_bars"] = int(prepared["symbol"].n_unique())

    if stats["bars_excluded_non_calendar"]:
        notes.append(
            f"Excluded {stats['bars_excluded_non_calendar']} bar row(s) on non-calendar "
            f"dates ({', '.join(stats['bars_non_calendar_dates'][:5])}); treated as missing bars."
        )
    if stats["zero_ohl_placeholder_rows"]:
        notes.append(
            f"Excluded {stats['zero_ohl_placeholder_rows']} zero-OHL placeholder row(s) "
            "(open=high=low=0); treated as missing bars (no trading, valuation carries last close)."
        )
    if stats["invalid_price_rows"] > stats["zero_ohl_placeholder_rows"]:
        other = stats["invalid_price_rows"] - stats["zero_ohl_placeholder_rows"]
        notes.append(f"Excluded {other} bar row(s) with non-positive/null OHLC.")
    if stats["bars_before_list_date"] or stats["bars_after_delist_date"]:
        notes.append(
            "Excluded bars outside the reference listing window: "
            f"{stats['bars_before_list_date']} before list_date, "
            f"{stats['bars_after_delist_date']} after delist_date."
        )
    if fallback_symbols:
        if stock_dividends is not None and stock_dividends.height:
            notes.append(
                f"Signal factor for {len(fallback_symbols)} symbol(s) without an adj_factors table "
                "was derived from stock_dividends events (cash + bonus/transfer shares); "
                "raw prices are still used for execution and NAV."
            )
        else:
            notes.append(
                f"{len(fallback_symbols)} symbol(s) without an adj_factors table and no "
                "stock_dividends events use signal factor 1.0 (raw close for signals); raw "
                "prices are still used for execution and NAV."
            )
    if stats["invalid_dividend_events"]:
        notes.append(
            f"Skipped {stats['invalid_dividend_events']} dividend event(s) with "
            "prev_close <= cash while deriving a signal factor."
        )
    return prepared, stats
