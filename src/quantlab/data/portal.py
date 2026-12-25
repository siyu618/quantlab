"""DataPortal: batch load versioned warehouse frames once before a backtest.

The engine and factor code never query SQLite/Parquet/AKShare in their inner
loops; the portal loads calendar, reference universe, bar panel, corporate
actions, status datasets and benchmark index bars once (with in-memory caching)
and returns plain Polars frames (converted to NumPy matrices by the engine).
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from quantlab.errors import BacktestError
from quantlab.storage.store import DataStore
from quantlab.timeutil import parse_optional_date
from quantlab.universe.universe import build_reference_universe


@dataclass
class PortalInputs:
    warmup_start: dt.date
    calendar: pl.DataFrame
    trade_dates: list[dt.date]
    all_trade_dates: list[dt.date]
    stock_list: pl.DataFrame
    delistings: pl.DataFrame
    universe: pl.DataFrame
    bars: pl.DataFrame
    adj_factors: pl.DataFrame
    stock_dividends: pl.DataFrame
    st_status: pl.DataFrame = field(default_factory=pl.DataFrame)
    limit_status: pl.DataFrame = field(default_factory=pl.DataFrame)
    limit_covered_dates: list[dt.date] = field(default_factory=list)
    index_bars: pl.DataFrame = field(default_factory=pl.DataFrame)


class DataPortal:
    def __init__(self, store: DataStore) -> None:
        self.store = store
        self._cache: dict[Any, Any] = {}
        self.timings: dict[str, float] = {}

    def _timed(self, name: str, fn: Any) -> Any:
        t0 = time.perf_counter()
        value = fn()
        self.timings[name] = round(time.perf_counter() - t0, 4)
        return value

    def calendar(self, start: dt.date, end: dt.date) -> pl.DataFrame:
        key = ("calendar", start, end)
        if key not in self._cache:
            self._cache[key] = self._timed(
                f"load_calendar_{start}_{end}",
                lambda: self.store.read_dataset("trade_calendar", start=start, end=end),
            )
        return self._cache[key]

    def all_calendar_dates(self) -> list[dt.date]:
        if "all_calendar_dates" not in self._cache:
            frame = self._timed(
                "load_full_calendar", lambda: self.store.read_dataset("trade_calendar")
            )
            self._cache["all_calendar_dates"] = sorted(
                d for d in frame["trade_date"].to_list() if d is not None
            )
        return self._cache["all_calendar_dates"]

    def reference(self) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        if "reference" not in self._cache:
            def _load() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
                stock_list = self.store.read_dataset("stock_list")
                delistings = self.store.read_dataset("delistings")
                universe = build_reference_universe(stock_list, delistings)
                return stock_list, delistings, universe

            self._cache["reference"] = self._timed("load_reference", _load)
        return self._cache["reference"]

    def bars(self, symbols: list[str], start: dt.date, end: dt.date) -> pl.DataFrame:
        key = ("bars", tuple(symbols), start, end)
        if key not in self._cache:
            self._cache[key] = self._timed(
                "load_bars",
                lambda: self.store.read_dataset(
                    "stock_bars", symbols=symbols, start=start, end=end
                ),
            )
        return self._cache[key]

    def adj_factors(self, symbols: list[str], end: dt.date) -> pl.DataFrame:
        key = ("adj_factors", tuple(symbols), end)
        if key not in self._cache:
            def _load() -> pl.DataFrame:
                frame = self.store.read_dataset("adj_factors", symbols=symbols)
                if frame.height:
                    frame = frame.filter(
                        pl.col("effective_date").is_null()
                        | (pl.col("effective_date") <= pl.lit(end, dtype=pl.Date))
                    )
                return frame

            self._cache[key] = self._timed("load_adj_factors", _load)
        return self._cache[key]

    def stock_dividends(self, symbols: list[str], end: dt.date) -> pl.DataFrame:
        key = ("stock_dividends", tuple(symbols), end)
        if key not in self._cache:
            def _load() -> pl.DataFrame:
                frame = self.store.read_dataset("stock_dividends", symbols=symbols)
                if frame.height:
                    frame = frame.filter(
                        pl.col("ex_date").is_null()
                        | (pl.col("ex_date") <= pl.lit(end, dtype=pl.Date))
                    )
                return frame

            self._cache[key] = self._timed("load_stock_dividends", _load)
        return self._cache[key]

    def st_status(self) -> pl.DataFrame:
        if "st_status" not in self._cache:
            self._cache["st_status"] = self._timed(
                "load_st_status", lambda: self.store.read_dataset("st_status")
            )
        return self._cache["st_status"]

    def limit_status(self, start: dt.date, end: dt.date) -> pl.DataFrame:
        key = ("limit_status", start, end)
        if key not in self._cache:
            self._cache[key] = self._timed(
                "load_limit_status",
                lambda: self.store.read_dataset("limit_status", start=start, end=end),
            )
        return self._cache[key]

    def limit_covered_dates(self, limit_status: pl.DataFrame | None = None) -> list[dt.date]:
        if "limit_covered" not in self._cache:
            covered: set[dt.date] = set()
            for rec in self.store.db.list_dataset_files("limit_status"):
                pkey = str(rec.get("partition_key") or "")
                if pkey.startswith("trade_date="):
                    d = parse_optional_date(pkey.split("=", 1)[1])
                    if d is not None:
                        covered.add(d)
            if limit_status is not None and limit_status.height and "trade_date" in limit_status.columns:
                for d in limit_status["trade_date"].drop_nulls().to_list():
                    if isinstance(d, dt.date):
                        covered.add(d)
            self._cache["limit_covered"] = sorted(covered)
        return self._cache["limit_covered"]

    def index_bars(self, symbol: str, start: dt.date, end: dt.date) -> pl.DataFrame:
        if not symbol:
            return pl.DataFrame()
        key = ("index_bars", symbol, start, end)
        if key not in self._cache:
            self._cache[key] = self._timed(
                "load_index_bars",
                lambda: self.store.read_dataset(
                    "index_bars", symbols=[symbol], start=start, end=end
                ),
            )
        return self._cache[key]

    # ------------------------------------------ Phase 3.2 PIT reference data
    def share_capital(self, symbols: list[str]) -> pl.DataFrame:
        key = ("share_capital", tuple(symbols))
        if key not in self._cache:
            if self.store.has_rows("share_capital"):
                frame = self._timed(
                    "load_share_capital",
                    lambda: self.store.read_dataset("share_capital", symbols=symbols),
                )
            else:
                frame = pl.DataFrame()
            self._cache[key] = frame
        return self._cache[key]

    def float_shares_daily(
        self, symbols: list[str], start: dt.date, end: dt.date
    ) -> pl.DataFrame:
        key = ("float_shares_daily", tuple(symbols), start, end)
        if key not in self._cache:
            if self.store.has_rows("float_shares_daily"):
                frame = self._timed(
                    "load_float_shares_daily",
                    lambda: self.store.read_dataset(
                        "float_shares_daily", symbols=symbols, start=start, end=end
                    ),
                )
            else:
                frame = pl.DataFrame()
            self._cache[key] = frame
        return self._cache[key]

    def trading_status_history(self, symbols: list[str]) -> pl.DataFrame:
        key = ("trading_status_history", tuple(symbols))
        if key not in self._cache:
            if self.store.has_rows("trading_status_history"):
                frame = self._timed(
                    "load_trading_status_history",
                    lambda: self.store.read_dataset(
                        "trading_status_history", symbols=symbols
                    ),
                )
            else:
                frame = pl.DataFrame()
            self._cache[key] = frame
        return self._cache[key]

    def industry_csrc(self, start: dt.date | None = None, end: dt.date | None = None) -> pl.DataFrame:
        key = ("industry_csrc", start, end)
        if key not in self._cache:
            if self.store.has_rows("industry_csrc"):
                frame = self._timed(
                    "load_industry_csrc",
                    lambda: self.store.read_dataset("industry_csrc", start=start, end=end),
                )
            else:
                frame = pl.DataFrame()
            self._cache[key] = frame
        return self._cache[key]

    def industry_sw(self) -> pl.DataFrame:
        if "industry_sw" not in self._cache:
            if self.store.has_rows("industry_sw"):
                self._cache["industry_sw"] = self._timed(
                    "load_industry_sw", lambda: self.store.read_dataset("industry_sw")
                )
            else:
                self._cache["industry_sw"] = pl.DataFrame()
        return self._cache["industry_sw"]

    def index_constituents(self, index_symbols: list[str] | None = None) -> pl.DataFrame:
        key = ("index_constituents", tuple(index_symbols or ()))
        if key not in self._cache:
            if self.store.has_rows("index_constituents"):
                frame = self._timed(
                    "load_index_constituents",
                    lambda: self.store.read_dataset("index_constituents"),
                )
                if index_symbols:
                    frame = frame.filter(pl.col("index_symbol").is_in(list(index_symbols)))
            else:
                frame = pl.DataFrame()
            self._cache[key] = frame
        return self._cache[key]

    def load_portfolio_inputs(
        self,
        *,
        start_date: dt.date,
        end_date: dt.date,
        warmup_calendar_days: int,
        benchmark_index: str = "",
        universe_symbols: tuple[str, ...] = (),
    ) -> PortalInputs:
        warmup_start = start_date - dt.timedelta(days=warmup_calendar_days)
        calendar = self.calendar(warmup_start, end_date)
        if calendar.height == 0:
            raise BacktestError(
                "trading calendar is not available for the requested range; run "
                "`quantlab data sync --datasets reference` first"
            )
        trade_dates = [d for d in calendar["trade_date"].to_list() if d is not None]
        all_trade_dates = self.all_calendar_dates()
        stock_list, delistings, universe = self.reference()
        if stock_list.height == 0:
            raise BacktestError(
                "stock_list is not available; run `quantlab data sync --datasets reference` first"
            )
        if universe.height == 0:
            raise BacktestError("universe is empty: stock_list/delistings contain no symbols")
        if universe_symbols:
            universe = universe.filter(pl.col("symbol").is_in(list(universe_symbols)))
            if universe.height == 0:
                raise BacktestError(
                    "custom universe_symbols do not match any reference symbol"
                )
        symbols = universe["symbol"].to_list()
        bars = self.bars(symbols, warmup_start, end_date)
        if bars.height == 0:
            raise BacktestError(
                f"no stock_bars rows for the universe in {warmup_start}..{end_date}; "
                "run `quantlab data sync-all` for stock bars first"
            )
        adj = self.adj_factors(symbols, end_date)
        divs = self.stock_dividends(symbols, end_date)
        st = self.st_status()
        limit = self.limit_status(start_date, end_date)
        covered = self.limit_covered_dates(limit)
        idx = self.index_bars(benchmark_index, start_date, end_date)
        return PortalInputs(
            warmup_start=warmup_start,
            calendar=calendar,
            trade_dates=trade_dates,
            all_trade_dates=all_trade_dates,
            stock_list=stock_list,
            delistings=delistings,
            universe=universe,
            bars=bars,
            adj_factors=adj,
            stock_dividends=divs,
            st_status=st,
            limit_status=limit,
            limit_covered_dates=covered,
            index_bars=idx,
        )
