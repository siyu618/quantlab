"""Walk-forward splits with purge and embargo (rolling/expanding/purged/nested)."""

from __future__ import annotations

import calendar as _cal
import datetime as dt
from dataclasses import dataclass, field
from typing import Any


def add_months(d: dt.date, months: int) -> dt.date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    day = min(d.day, _cal.monthrange(y, m)[1])
    return dt.date(y, m, day)


@dataclass
class WalkForwardSplit:
    window_id: int
    mode: str
    train_start: dt.date
    train_end: dt.date
    valid_start: dt.date | None
    valid_end: dt.date | None
    test_start: dt.date
    test_end: dt.date
    purge_horizon_days: int
    embargo_days: int
    label_cutoff_row: int | None = None  # max calendar row allowed for realized labels
    test_start_row: int | None = None
    test_end_row: int | None = None
    inner_splits: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "mode": self.mode,
            "train_start": str(self.train_start),
            "train_end": str(self.train_end),
            "valid_start": str(self.valid_start) if self.valid_start else None,
            "valid_end": str(self.valid_end) if self.valid_end else None,
            "test_start": str(self.test_start),
            "test_end": str(self.test_end),
            "purge_horizon_days": self.purge_horizon_days,
            "embargo_days": self.embargo_days,
            "label_cutoff_row": self.label_cutoff_row,
            "test_start_row": self.test_start_row,
            "test_end_row": self.test_end_row,
            "inner_splits": self.inner_splits,
        }


def _rows_between(calendar: list[dt.date], start: dt.date, end: dt.date) -> tuple[int, int] | None:
    lo = next((i for i, d in enumerate(calendar) if d >= start), None)
    if lo is None:
        return None
    hi = None
    for i in range(len(calendar) - 1, -1, -1):
        if calendar[i] <= end:
            hi = i
            break
    if hi is None or hi < lo:
        return None
    return int(lo), int(hi)


def make_walk_forward_splits(
    calendar: list[dt.date],
    *,
    start_date: dt.date = dt.date(2016, 1, 1),
    end_date: dt.date = dt.date(2025, 12, 31),
    mode: str = "rolling",
    train_years: float = 3.0,
    valid_months: int = 6,
    test_months: int = 6,
    step_months: int | None = None,
    horizon: int = 5,
    embargo_days: int = 5,
    purge: bool = True,
    nested: bool = False,
) -> list[WalkForwardSplit]:
    """Generate walk-forward splits.

    Modes
    -----
    * ``rolling``: fixed-length training window + validation + test, stepping.
    * ``expanding``: training window starts at ``start_date`` and grows.
    * ``purged``: rolling with explicit label purge (rows + horizon <= test_start-1-embargo).
    * ``nested``: rolling outer test windows with inner validation splits inside
      each training window for hyperparameter selection.

    ``train_years``/``valid_months``/``test_months`` are in calendar years/months
    approximated by month arithmetic; all dates are snapped to the trading
    calendar.  ``label_cutoff_row`` is the last calendar row whose forward label
    is fully realized before the test window minus embargo.
    """
    if mode not in ("rolling", "expanding", "purged", "nested"):
        raise ValueError(f"unknown walk-forward mode {mode!r}")
    cal = sorted(calendar)
    if not cal:
        return []
    step = int(step_months or test_months or 6)
    train_months = int(round(float(train_years) * 12))
    splits: list[WalkForwardSplit] = []
    wid = 0
    # first test window starts after train + valid
    cursor = add_months(start_date, train_months + valid_months)
    if mode == "expanding":
        # default supplemental 5y/1y/1y
        cursor = add_months(start_date, train_months + valid_months)
    while cursor <= end_date:
        test_start = max(cursor, start_date)
        test_end = min(add_months(cursor, test_months) - dt.timedelta(days=1), end_date)
        if test_end < test_start:
            break
        if mode == "expanding":
            train_start = start_date
            train_end = add_months(cursor, -valid_months) - dt.timedelta(days=1)
        else:
            train_end = add_months(cursor, -valid_months) - dt.timedelta(days=1)
            train_start = add_months(train_end + dt.timedelta(days=1), -train_months)
        valid_start = add_months(cursor, -valid_months) if valid_months > 0 else None
        valid_end = cursor - dt.timedelta(days=1) if valid_months > 0 else None
        # snap to calendar
        test_rows = _rows_between(cal, test_start, test_end)
        if test_rows is None:
            cursor = add_months(cursor, step)
            continue
        tr_rows = _rows_between(cal, train_start, train_end)
        va_rows = _rows_between(cal, valid_start, valid_end) if valid_start and valid_end else None
        if tr_rows is None:
            cursor = add_months(cursor, step)
            continue
        test_start_row, test_end_row = test_rows
        purge_len = int(horizon) if purge else 0
        # last row whose forward label is realized before the test window - embargo
        cutoff_row = test_start_row - 1 - int(embargo_days)
        inner: list[dict[str, Any]] = []
        if nested:
            # inner validation folds inside the outer training window (same purge rule)
            inner_step = max(1, (tr_rows[1] - tr_rows[0] + 1) // 3)
            for k in range(2):
                i_cut = tr_rows[0] + (k + 1) * inner_step
                i_end = min(i_cut + inner_step - 1, tr_rows[1])
                if i_end > i_cut:
                    inner.append(
                        {
                            "fold": k,
                            "inner_train_start_row": tr_rows[0],
                            "inner_train_end_row": i_cut - 1 - int(embargo_days),
                            "inner_valid_start_row": i_cut,
                            "inner_valid_end_row": i_end,
                        }
                    )
        splits.append(
            WalkForwardSplit(
                window_id=wid,
                mode=mode,
                train_start=cal[tr_rows[0]],
                train_end=cal[tr_rows[1]],
                valid_start=cal[va_rows[0]] if va_rows else None,
                valid_end=cal[va_rows[1]] if va_rows else None,
                test_start=cal[test_start_row],
                test_end=cal[test_end_row],
                purge_horizon_days=purge_len,
                embargo_days=int(embargo_days),
                label_cutoff_row=int(cutoff_row),
                test_start_row=int(test_start_row),
                test_end_row=int(test_end_row),
                inner_splits=inner,
            )
        )
        wid += 1
        cursor = add_months(cursor, step)
    return splits
