"""Point-in-time dynamic universe construction and filter evaluation."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import polars as pl

from quantlab.symbols import normalize_symbol
from quantlab.universe.calendar import TradingCalendar
from quantlab.universe.statuses import StatusResolver, TriState


@dataclass(frozen=True)
class UniverseFilters:
    markets: tuple[str, ...] = ("SH", "SZ", "BJ")
    boards: tuple[str, ...] = ()
    custom_symbols: tuple[str, ...] = ()
    min_listing_days: int = 0
    exclude_st: bool = True
    exclude_suspended: bool = True
    exclude_zero_volume: bool = True
    exclude_missing_bar: bool = True
    min_price: float = 0.0
    min_avg_amount_20: float = 0.0
    mode: str = "research"  # research | strict
    st_covered_exchanges: tuple[str, ...] = ("SZ",)
    lookback_for_amount: int = 20


REFERENCE_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "name": pl.String,
    "exchange": pl.String,
    "board": pl.String,
    "list_date": pl.Date,
    "delist_date": pl.Date,
    "is_delisted": pl.Boolean,
}


def build_reference_universe(
    stock_list: pl.DataFrame | None, delistings: pl.DataFrame | None
) -> pl.DataFrame:
    parts: list[pl.DataFrame] = []
    for frame, is_del in ((delistings, True), (stock_list, False)):
        if frame is None or frame.height == 0:
            continue
        cols = frame.columns
        exprs: list[pl.Expr] = [
            pl.col("symbol").cast(pl.String).str.strip_chars().alias("symbol"),
            (
                pl.col("name").cast(pl.String)
                if "name" in cols
                else pl.lit(None, dtype=pl.String).alias("name")
            ),
            (
                pl.col("exchange").cast(pl.String)
                if "exchange" in cols
                else pl.lit(None, dtype=pl.String).alias("exchange")
            ),
            (
                pl.col("board").cast(pl.String)
                if "board" in cols
                else pl.lit(None, dtype=pl.String).alias("board")
            ),
            (
                pl.col("list_date").cast(pl.Date)
                if "list_date" in cols
                else pl.lit(None, dtype=pl.Date).alias("list_date")
            ),
            (
                pl.col("delist_date").cast(pl.Date)
                if is_del and "delist_date" in cols
                else pl.lit(None, dtype=pl.Date).alias("delist_date")
            ),
            pl.lit(is_del, dtype=pl.Boolean).alias("is_delisted"),
        ]
        parts.append(frame.select(exprs))
    if not parts:
        return pl.DataFrame(schema=REFERENCE_SCHEMA)
    combined = pl.concat(parts, how="vertical")
    combined = combined.filter(pl.col("symbol").is_not_null() & (pl.col("symbol") != ""))
    combined = combined.unique(subset=["symbol"], keep="first")
    # Derive board when the source omits it (delistings have no board column):
    # never leave a delisted symbol without a board, otherwise a board filter
    # would silently drop delisted names (survivorship bias).
    sym = pl.col("symbol").cast(pl.String)
    ex = pl.col("exchange").cast(pl.String).str.to_uppercase()
    derived_board = (
        pl.when(pl.col("board").is_not_null() & (pl.col("board").cast(pl.String).str.strip_chars() != ""))
        .then(pl.col("board").cast(pl.String).str.to_lowercase())
        .when(sym.str.starts_with("688") | sym.str.starts_with("689"))
        .then(pl.lit("star"))
        .when(sym.str.starts_with("300") | sym.str.starts_with("301"))
        .then(pl.lit("chinext"))
        .when(
            (ex == "BJ")
            | sym.str.starts_with("43")
            | sym.str.starts_with("83")
            | sym.str.starts_with("87")
            | sym.str.starts_with("92")
        )
        .then(pl.lit("bse"))
        .otherwise(pl.lit("main"))
        .alias("board")
    )
    combined = combined.with_columns(derived_board).sort("symbol")
    return combined


def _valid_ohlc(df: pl.DataFrame) -> pl.Expr:
    return (
        pl.col("open").is_not_null()
        & pl.col("high").is_not_null()
        & pl.col("low").is_not_null()
        & pl.col("close").is_not_null()
        & (pl.col("open") > 0)
        & (pl.col("high") > 0)
        & (pl.col("low") > 0)
        & (pl.col("close") > 0)
    )


def evaluate_universe_on_date(
    reference: pl.DataFrame,
    date: dt.date,
    *,
    calendar: TradingCalendar,
    day_bars: pl.DataFrame | None = None,
    avg_amount_20: dict[str, float] | None = None,
    status_resolver: StatusResolver | None = None,
    filters: UniverseFilters | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Evaluate eligibility for every reference symbol on ``date``.

    Returns ``(members, summary)``. Every filtered symbol keeps its reason(s);
    status-unknown handling follows ``filters.mode``: ``strict`` excludes
    unknown ST status (and the engine rejects orders on unknown limit-status
    dates); ``research`` allows recorded approximations and reports the caveat.
    """
    filters = filters or UniverseFilters()
    resolver = status_resolver or StatusResolver()
    ref = reference
    if filters.custom_symbols:
        allowed = {normalize_symbol(s) for s in filters.custom_symbols}
        ref = ref.filter(pl.col("symbol").is_in(sorted(allowed)))
    bars = day_bars
    if bars is None or bars.height == 0:
        bars = pl.DataFrame(
            schema={
                "symbol": pl.String,
                "open": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "close": pl.Float64,
                "volume": pl.Float64,
                "amount": pl.Float64,
            }
        )
    else:
        bars = bars.select(
            pl.col("symbol").cast(pl.String),
            pl.col("open").cast(pl.Float64),
            pl.col("high").cast(pl.Float64),
            pl.col("low").cast(pl.Float64),
            pl.col("close").cast(pl.Float64),
            (
                pl.col("volume").cast(pl.Float64).fill_null(0.0)
                if "volume" in bars.columns
                else pl.lit(0.0, dtype=pl.Float64).alias("volume")
            ),
            (
                pl.col("amount").cast(pl.Float64).fill_null(0.0)
                if "amount" in bars.columns
                else pl.lit(0.0, dtype=pl.Float64).alias("amount")
            ),
        ).unique(subset=["symbol"], keep="last")
    joined = ref.join(bars, on="symbol", how="left")
    rows = joined.to_dicts()
    out_rows: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    warning_counts: dict[str, int] = {}
    unknown_st = 0
    for r in rows:
        sym = r["symbol"]
        ex = str(r.get("exchange") or "").upper()
        board = str(r.get("board") or "").lower()
        list_date = r.get("list_date")
        delist_date = r.get("delist_date")
        open_p = r.get("open")
        close_p = r.get("close")
        high_p = r.get("high")
        low_p = r.get("low")
        volume = r.get("volume")
        amount = r.get("amount")
        has_bar = all(v is not None for v in (open_p, high_p, low_p, close_p))
        valid_bar = bool(
            has_bar and open_p > 0 and high_p > 0 and low_p > 0 and close_p > 0
        )
        list_days = calendar.listing_days(list_date, date) if isinstance(list_date, dt.date) else 0
        reasons: list[str] = []
        warnings: list[str] = []
        if filters.markets and ex not in filters.markets:
            reasons.append("market_excluded")
        if filters.boards and board not in {b.lower() for b in filters.boards}:
            reasons.append("board_excluded")
        if not isinstance(list_date, dt.date):
            reasons.append("unknown_list_date")
        elif date < list_date:
            reasons.append("not_listed")
        if isinstance(delist_date, dt.date) and date >= delist_date:
            reasons.append("delisted_or_delisting")
        if filters.min_listing_days > 0 and isinstance(list_date, dt.date) and list_days < filters.min_listing_days:
            reasons.append("listing_days_below_min")
        missing_bar = not valid_bar
        if missing_bar:
            reasons.append("missing_bar" if has_bar or filters.exclude_missing_bar else "no_bar")
        elif not has_bar:
            reasons.append("missing_bar")
        suspended_record = resolver.suspension_status(sym, date)
        if suspended_record is TriState.TRUE:
            reasons.append("suspended_recorded")
            warnings.append("suspension_status_true")
        elif suspended_record is TriState.UNKNOWN:
            warnings.append("suspension_status_unknown")
        zero_volume = valid_bar and float(volume or 0.0) <= 0
        if filters.exclude_zero_volume and zero_volume:
            reasons.append("zero_volume")
        if (
            filters.exclude_suspended
            and valid_bar
            and zero_volume
            and "suspended_observed_zero_volume" not in reasons
        ):
            reasons.append("suspended_observed_zero_volume")
        if filters.exclude_st:
            st_state = resolver.st_status(sym, date, ex)
            if st_state is TriState.TRUE:
                reasons.append("st")
            elif st_state is TriState.UNKNOWN:
                unknown_st += 1
                if filters.mode == "strict":
                    reasons.append("st_unknown_strict")
                else:
                    warnings.append("st_status_unknown_research")
        if filters.min_price > 0 and (not valid_bar or float(close_p) < filters.min_price):
            reasons.append("below_min_price")
        avg_amt = (avg_amount_20 or {}).get(sym)
        if filters.min_avg_amount_20 > 0 and (avg_amt is None or avg_amt < filters.min_avg_amount_20):
            reasons.append("below_min_avg_amount_20")
        # De-duplicate while preserving deterministic order
        reasons = list(dict.fromkeys(reasons))
        warnings = list(dict.fromkeys(warnings))
        eligible = len(reasons) == 0
        for reason in reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        for w in warnings:
            warning_counts[w] = warning_counts.get(w, 0) + 1
        out_rows.append(
            {
                "symbol": sym,
                "name": r.get("name"),
                "exchange": ex,
                "board": board,
                "list_date": list_date,
                "delist_date": delist_date,
                "is_delisted": bool(r.get("is_delisted") or False),
                "listing_days": int(list_days),
                "close": float(close_p) if valid_bar else None,
                "volume": float(volume) if valid_bar else None,
                "amount": float(amount) if valid_bar else None,
                "avg_amount_20": float(avg_amt) if avg_amt is not None else None,
                "valid_bar": bool(valid_bar),
                "zero_volume": bool(zero_volume),
                "eligible": eligible,
                "reasons": reasons,
                "warnings": warnings,
            }
        )
    out = pl.DataFrame(out_rows) if out_rows else pl.DataFrame(schema={"symbol": pl.String, "eligible": pl.Boolean})
    if out.height:
        out = out.sort("symbol")
    eligible_count = int(out.filter(pl.col("eligible")).height) if out.height else 0
    summary = {
        "date": str(date),
        "mode": filters.mode,
        "label": (
            "strict_point_in_time"
            if filters.mode == "strict"
            else "research_approximate_status_coverage"
        ),
        "reference_symbols": len(rows),
        "eligible": eligible_count,
        "filtered": len(rows) - eligible_count,
        "reason_counts": dict(sorted(reason_counts.items())),
        "warning_counts": dict(sorted(warning_counts.items())),
        "st_unknown_symbols": unknown_st,
        "status_coverage": resolver.coverage_summary(),
        "notes": [
            "Missing historical status rows mean UNKNOWN, never clean; UNKNOWN ST status does not "
            "exclude symbols in research mode and excludes them in strict mode.",
            "Missing bars/zero-volume bars block trading; historical suspension completeness is "
            "unavailable, so missing bars are treated as non-tradable rather than proven suspended.",
            "No current-snapshot status is backfilled into historical dates.",
        ],
    }
    return out, summary


def compute_signal_date_snapshot(
    bars: pl.DataFrame,
    date: dt.date,
    *,
    calendar: TradingCalendar,
    lookback: int = 20,
) -> tuple[pl.DataFrame, dict[str, float]]:
    """Build day bars and trailing average amount for ``date`` from raw bars."""
    work = bars
    if work.height == 0:
        return pl.DataFrame(), {}
    work = work.filter(pl.col("date") <= pl.lit(date, dtype=pl.Date)).sort("symbol", "date")
    valid = work.filter(_valid_ohlc(work))
    avg_frame = (
        valid.with_columns(
            pl.col("amount").cast(pl.Float64).fill_null(0.0).rolling_mean(
                window_size=lookback, min_samples=lookback
            ).over("symbol").alias("avg_amount_20")
        )
        .filter(pl.col("date") == pl.lit(date, dtype=pl.Date))
    )
    avg_map = {
        str(r["symbol"]): float(r["avg_amount_20"])
        for r in avg_frame.to_dicts()
        if r.get("avg_amount_20") is not None
    }
    day_bars = work.filter(pl.col("date") == pl.lit(date, dtype=pl.Date))
    return day_bars, avg_map
