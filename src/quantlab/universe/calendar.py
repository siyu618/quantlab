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
        day_offset: int = 0,
        anchor: str = "first",
        months: tuple[int, ...] = (),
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
            months_start = (
                bool(months)
                and frequency in ("quarterly", "semiannual", "annual", "monthly")
                and prev is not None
                and (d.year, d.month) != (prev.year, prev.month)
                and d.month in months
            )
            if months_start or row == 0 or frequency == "daily":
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
            if not is_reb:
                continue
            # --- Phase 3.3 schedule offsets: keep signal = previous trading day
            # of the (possibly shifted) execution date; never rebalance across
            # period boundary for weekly / month-phase schedules.
            target = d
            if frequency != "daily" and frequency != "every_n":
                cal_all = self.dates
                idx = bisect.bisect_left(cal_all, d)
                if months and not months_start and frequency in ("quarterly", "semiannual", "annual", "monthly"):
                    continue
                if frequency == "monthly":
                    # all trading days of d's month within the requested window
                    # (clip to start/end so a mid-month start does not schedule
                    # an execution date before the window)
                    month_days = [
                        x for x in cal_all
                        if x.year == d.year and x.month == d.month and start <= x <= end
                    ]
                    if month_days:
                        if anchor == "middle":
                            target = min(month_days, key=lambda x: abs(x.day - 15))
                        elif anchor == "last":
                            target = month_days[-1]
                        else:
                            target = month_days[0]
                        if day_offset:
                            ti = month_days.index(target)
                            target = month_days[min(len(month_days) - 1, ti + day_offset)]
                elif frequency == "weekly":
                    if day_offset:
                        week_days = [x for x in cal_all if self._iso_week_key(x) == self._iso_week_key(d)]
                        target = week_days[min(len(week_days) - 1, day_offset)]
                else:
                    if anchor == "middle":
                        # period start month: trading day closest to the 15th
                        month_days = [x for x in cal_all if x.year == d.year and x.month == d.month]
                        if month_days:
                            target = min(month_days, key=lambda x: abs(x.day - 15))
                    elif anchor == "last":
                        month_days = [x for x in cal_all if x.year == d.year and x.month == d.month]
                        if month_days:
                            target = month_days[-1]
                    if day_offset:
                        target = cal_all[min(len(cal_all) - 1, idx + day_offset)]
                        # keep within the same month for monthly-clamped phases
                        if (target.year, target.month) != (d.year, d.month):
                            month_days = [x for x in cal_all if x.year == d.year and x.month == d.month]
                            target = month_days[-1]
                prev_t = self.previous_trading_day(target)
            else:
                prev_t = prev
            out.append((target, prev_t))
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
