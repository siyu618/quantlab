"""Date/time helpers shared across modules."""

from __future__ import annotations

import datetime as dt
from typing import Any


def parse_date(value: Any) -> dt.date:
    """Parse a date-like value into ``datetime.date``."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if value is None:
        raise ValueError("cannot parse None as a date")
    text = str(value).strip()
    if not text or text.lower() in {"nan", "nat", "none", "null", "--"}:
        raise ValueError(f"empty or null date value: {value!r}")
    text = text[:10]
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date value: {value!r}")


def parse_optional_date(value: Any) -> dt.date | None:
    """Like :func:`parse_date` but returns ``None`` for empty values."""
    if value is None:
        return None
    try:
        return parse_date(value)
    except ValueError:
        return None


def to_yyyymmdd(value: dt.date | str) -> str:
    """Format a date as ``YYYYMMDD``."""
    d = parse_date(value)
    return d.strftime("%Y%m%d")


def to_iso(value: dt.date | dt.datetime | str) -> str:
    """Format a date/datetime as an ISO-8601 string (seconds precision)."""
    if isinstance(value, str):
        return value
    if isinstance(value, dt.datetime):
        return value.replace(microsecond=0).isoformat()
    return dt.datetime.combine(value, dt.time()).isoformat()


def utc_now() -> dt.datetime:
    """Timezone-aware UTC now, truncated to seconds."""
    return dt.datetime.now(dt.UTC).replace(microsecond=0)


def now_iso() -> str:
    """ISO timestamp for metadata records."""
    return utc_now().isoformat()


def today_utc() -> dt.date:
    """Current UTC date (used only as a default range boundary)."""
    return utc_now().date()
