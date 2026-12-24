"""Unified tri-state historical status interface (TRUE / FALSE / UNKNOWN).

Rules:

* Missing status rows mean **UNKNOWN**, never FALSE/"clean".
* Current snapshots are never backfilled into history.
* ST: recorded intervals are authoritative TRUE; absence is FALSE only for
  exchanges with documented historical ST coverage (default SZ name-change
  proxy); all other exchanges are UNKNOWN.
* Limit status: TRUE/FALSE only on dates with stored limit-pool coverage; all
  other dates are UNKNOWN for both up and down.
* Suspension: a recorded suspension interval is TRUE (boundary: the resume date
  is excluded from the suspension interval); absence is UNKNOWN because the
  suspension dataset is not a complete history.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import polars as pl


class TriState(StrEnum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


@dataclass
class StatusResolver:
    st_intervals: dict[str, list[tuple[dt.date, dt.date]]] = field(default_factory=dict)
    st_covered_exchanges: tuple[str, ...] = ("SZ",)
    limit_up_by_date: dict[dt.date, set[str]] = field(default_factory=dict)
    limit_down_by_date: dict[dt.date, set[str]] = field(default_factory=dict)
    limit_covered_dates: set[dt.date] = field(default_factory=set)
    suspension_intervals: dict[str, list[tuple[dt.date, dt.date]]] = field(default_factory=dict)

    @classmethod
    def from_frames(
        cls,
        *,
        st_status: pl.DataFrame | None = None,
        limit_status: pl.DataFrame | None = None,
        suspensions: pl.DataFrame | None = None,
        limit_covered_dates: list[dt.date] | set[dt.date] | None = None,
        st_covered_exchanges: tuple[str, ...] = ("SZ",),
    ) -> StatusResolver:
        r = cls(st_covered_exchanges=tuple(x.upper() for x in st_covered_exchanges))
        if st_status is not None and st_status.height and {"symbol", "start_date", "end_date"} <= set(st_status.columns):
            for row in st_status.select(
                pl.col("symbol").cast(pl.String),
                pl.col("start_date").cast(pl.Date),
                pl.col("end_date").cast(pl.Date),
            ).drop_nulls(["symbol", "start_date"]).to_dicts():
                start = row["start_date"]
                end = row["end_date"] if isinstance(row["end_date"], dt.date) else dt.date(9999, 12, 31)
                r.st_intervals.setdefault(row["symbol"], []).append((start, max(start, end)))
        if limit_status is not None and limit_status.height and {"symbol", "trade_date", "limit_type"} <= set(limit_status.columns):
            for row in limit_status.select(
                pl.col("symbol").cast(pl.String),
                pl.col("trade_date").cast(pl.Date),
                pl.col("limit_type").cast(pl.String),
            ).drop_nulls().to_dicts():
                d = row["trade_date"]
                lt = str(row["limit_type"]).strip().lower()
                if "up" in lt:
                    r.limit_up_by_date.setdefault(d, set()).add(row["symbol"])
                elif "down" in lt:
                    r.limit_down_by_date.setdefault(d, set()).add(row["symbol"])
        if limit_covered_dates is not None:
            r.limit_covered_dates = set(limit_covered_dates)
        elif limit_status is not None and limit_status.height and "trade_date" in limit_status.columns:
            r.limit_covered_dates = set(
                d for d in limit_status["trade_date"].cast(pl.Date).drop_nulls().to_list()
            )
        if suspensions is not None and suspensions.height and {"symbol", "suspend_start"} <= set(suspensions.columns):
            for row in suspensions.to_dicts():
                sym = str(row["symbol"])
                start = row.get("suspend_start")
                if not isinstance(start, dt.date):
                    continue
                resume = row.get("resume_date")
                suspend_end = row.get("suspend_end")
                if isinstance(resume, dt.date):
                    end_excl = resume
                elif isinstance(suspend_end, dt.date):
                    end_excl = suspend_end + dt.timedelta(days=1)
                else:
                    end_excl = dt.date(9999, 12, 31)
                if end_excl <= start:
                    # resume on/at start: zero suspended days
                    continue
                r.suspension_intervals.setdefault(sym, []).append(
                    (start, end_excl - dt.timedelta(days=1))
                )
        return r

    def st_status(self, symbol: str, date: dt.date, exchange: str | None = None) -> TriState:
        for a, b in self.st_intervals.get(symbol, []):
            if a <= date <= b:
                return TriState.TRUE
        ex = str(exchange or "").upper()
        if not ex:
            from quantlab.symbols import stock_exchange

            try:
                ex = stock_exchange(symbol)
            except ValueError:
                ex = ""
        if ex in self.st_covered_exchanges:
            return TriState.FALSE
        return TriState.UNKNOWN

    def limit_status(self, symbol: str, date: dt.date) -> dict[str, TriState | bool]:
        if date not in self.limit_covered_dates:
            return {"covered": False, "up": TriState.UNKNOWN, "down": TriState.UNKNOWN}
        return {
            "covered": True,
            "up": TriState.TRUE if symbol in self.limit_up_by_date.get(date, set()) else TriState.FALSE,
            "down": TriState.TRUE if symbol in self.limit_down_by_date.get(date, set()) else TriState.FALSE,
        }

    def suspension_status(self, symbol: str, date: dt.date) -> TriState:
        for a, b in self.suspension_intervals.get(symbol, []):
            if a <= date <= b:
                return TriState.TRUE
        return TriState.UNKNOWN

    def has_st_history(self, symbol: str, exchange: str | None = None) -> bool:
        if symbol in self.st_intervals:
            return True
        ex = str(exchange or "").upper()
        if not ex:
            from quantlab.symbols import stock_exchange

            try:
                ex = stock_exchange(symbol)
            except ValueError:
                ex = ""
        return ex in self.st_covered_exchanges

    def coverage_summary(self) -> dict[str, Any]:
        return {
            "st_symbols_with_intervals": len(self.st_intervals),
            "st_covered_exchanges": list(self.st_covered_exchanges),
            "limit_covered_dates": len(self.limit_covered_dates),
            "suspension_symbols": len(self.suspension_intervals),
            "tri_state": "TRUE | FALSE | UNKNOWN (missing rows are UNKNOWN, never clean)",
        }
