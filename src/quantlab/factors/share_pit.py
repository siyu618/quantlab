"""PIT utilities for share-capital reference data (Phase 3.3).

The frozen Phase 3.2 rule is: cninfo share events are joined on
``available_date = max(effective_date, announcement_date)``; daily Sina
``outstanding_share`` values are available on their trade date.  To test the
look-ahead sensitivity of the float-market-cap factor, this module can delay
both sources by N trading days using the trading calendar.  Delaying can only
make information *less* available (never future-data backfill).
"""

from __future__ import annotations

import bisect
import datetime as dt
from typing import Any

import polars as pl


def _delay_dates(
    dates: list[dt.date | None], calendar: list[dt.date], delay: int
) -> list[dt.date | None]:
    """Map each date to the calendar date ``delay`` trading rows later."""
    if delay <= 0 or not calendar:
        return list(dates)
    n = len(calendar)
    out: list[dt.date | None] = []
    for d in dates:
        if not isinstance(d, dt.date):
            out.append(None)
            continue
        # first trading date >= d, then advance `delay` trading rows
        i = bisect.bisect_left(calendar, d)
        j = i + delay
        out.append(calendar[j] if j < n else None)
    return out


def delay_share_reference(
    reference: dict[str, Any] | None,
    delay_days: int,
    calendar: list[dt.date] | None,
) -> dict[str, Any] | None:
    """Return a copy of the reference bundle with share info delayed N trading days."""
    if not reference or delay_days <= 0:
        return reference
    cal = sorted(d for d in (calendar or reference.get("calendar") or []) if isinstance(d, dt.date))
    if not cal:
        raise ValueError("delay_share_reference requires a trading calendar")
    out = dict(reference)
    fsd = out.get("float_shares_daily")
    if isinstance(fsd, pl.DataFrame) and fsd.height and {"symbol", "date", "float_shares"} <= set(fsd.columns):
        new_dates = _delay_dates(fsd["date"].to_list(), cal, int(delay_days))
        shifted = fsd.with_columns(pl.Series("date", new_dates, dtype=pl.Date)).drop_nulls("date")
        # if several originals collapse to the same target date keep the latest original
        shifted = (
            shifted.sort(["symbol", "date"])
            .unique(subset=["symbol", "date"], keep="last")
            .sort(["symbol", "date"])
        )
        out["float_shares_daily"] = shifted
    sc = out.get("share_capital")
    if isinstance(sc, pl.DataFrame) and sc.height and {"symbol", "available_date"} <= set(sc.columns):
        new_avail = _delay_dates(sc["available_date"].to_list(), cal, int(delay_days))
        delayed = sc.with_columns(
            pl.Series("available_date", new_avail, dtype=pl.Date)
        ).drop_nulls("available_date")
        out["share_capital"] = delayed.sort(["symbol", "available_date"])
    return out
