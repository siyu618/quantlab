"""Trading calendar abstraction used by universe, factor and rebalance logic."""

from __future__ import annotations

import bisect
import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True)
class TradingCalendar:
    dates: tuple[dt.date, ...]

    def __post_init__(self) -> None:
        cleaned = tuple(sorted({d for d in self.dates if d is not None}))
        object.__setattr__(self, "dates", cleaned)
        object.__setattr__(self, "_set", frozenset(cleaned))

    @classmethod
    def from_frame(cls, frame: object, column: str = "trade_date") -> TradingCalendar:
        vals = frame[column].to_list()  # type: ignore[index]
        return cls(tuple(d for d in vals if isinstance(d, dt.date)))

    def is_trading_day(self, date: dt.date) -> bool:
        return date in self._set  # type: ignore[attr-defined]

    def previous_trading_day(self, date: dt.date) -> dt.date | None:
        """Latest trading day strictly before ``date``."""
        i = bisect.bisect_left(self.dates, date) - 1
        return self.dates[i] if i >= 0 else None

    def next_trading_day(self, date: dt.date) -> dt.date | None:
        """Earliest trading day strictly after ``date``."""
        i = bisect.bisect_right(self.dates, date)
        return self.dates[i] if i < len(self.dates) else None

    def dates_in_range(self, start: dt.date, end: dt.date) -> list[dt.date]:
        lo = bisect.bisect_left(self.dates, start)
        hi = bisect.bisect_right(self.dates, end)
        return list(self.dates[lo:hi])

    def count_trading_days(self, start: dt.date, end: dt.date) -> int:
        if start > end:
            return 0
        return max(0, bisect.bisect_right(self.dates, end) - bisect.bisect_left(self.dates, start))

    def listing_days(self, list_date: dt.date | None, date: dt.date) -> int:
        if list_date is None or list_date > date:
            return 0
        return self.count_trading_days(list_date, date)

    @staticmethod
    def _iso_week_key(d: dt.date) -> tuple[int, int]:
        iso = d.isocalendar()
        return int(iso[0]), int(iso[1])

    def rebalance_execution_dates(
        self,
        *,
        start: dt.date,
        end: dt.date,
        frequency: str,
        every_n: int = 5,
    ) -> list[tuple[dt.date, dt.date | None]]:
        """Return (execution_date, previous_trading_day) pairs inside the window.

        Execution dates are the first window day plus the first trading day of
        each new week/month (``daily`` = every day; ``every_n`` = every N window
        trading days). The signal date is always the preceding trading day, so
        close-of-day information is executed at the next trading day's open;
        holidays are handled by the actual trading calendar, never by assuming
        a Friday is a trading day.
        """
        window = self.dates_in_range(start, end)
        out: list[tuple[dt.date, dt.date | None]] = []
        for row, d in enumerate(window):
            prev = self.previous_trading_day(d)
            if row == 0 or frequency == "daily":
                is_reb = True
            elif frequency == "every_n":
                is_reb = row % max(1, every_n) == 0
            elif frequency == "biweekly":
                is_reb = row % 10 == 0
            elif prev is None:
                is_reb = False
            elif frequency == "weekly":
                is_reb = self._iso_week_key(d) != self._iso_week_key(prev)
            elif frequency == "monthly":
                is_reb = (d.year, d.month) != (prev.year, prev.month)
            elif frequency == "quarterly":
                is_reb = (d.year, (d.month - 1) // 3) != (prev.year, (prev.month - 1) // 3)
            elif frequency == "semiannual":
                is_reb = (d.year, (d.month - 1) // 6) != (prev.year, (prev.month - 1) // 6)
            elif frequency == "annual":
                is_reb = d.year != prev.year
            else:
                raise ValueError(f"unsupported rebalance frequency {frequency!r}")
            if is_reb:
                out.append((d, prev))
        return out

    def period_end_dates(
        self, *, start: dt.date, end: dt.date, sample: str
    ) -> list[dt.date]:
        """Last trading day of each week/month within [start, end]."""
        cal = self.dates_in_range(start, end)
        out: list[dt.date] = []
        for i, d in enumerate(cal):
            if i == len(cal) - 1:
                out.append(d)
                continue
            nxt = cal[i + 1]
            if sample == "monthly":
                if (nxt.year, nxt.month) != (d.year, d.month):
                    out.append(d)
            elif sample == "weekly":
                if self._iso_week_key(d) != self._iso_week_key(nxt):
                    out.append(d)
            else:
                raise ValueError(f"unsupported sample frequency {sample!r}")
        return out
