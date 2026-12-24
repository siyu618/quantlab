"""Test helpers: synthetic fixtures (clearly labelled TEST DATA) and a fake provider.

Nothing in this module is real market data. Synthetic frames use source strings
starting with ``synthetic_test`` so they can never be confused with live data.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import polars as pl

from quantlab import schemas
from quantlab.providers.base import (
    DataProvider,
    FetchResult,
    GapRecord,
    RawFrame,
    SourceCall,
)


def business_days(start: dt.date, end: dt.date) -> list[dt.date]:
    out: list[dt.date] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def n_business_days(start: dt.date, n: int) -> list[dt.date]:
    out: list[dt.date] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def bars_from_closes(
    dates: list[dt.date],
    closes: list[float],
    *,
    symbol: str = "510300",
    open_offset: float = 0.0,
    spread: float = 0.02,
    source: str = "synthetic_test:bars",
) -> pl.DataFrame:
    """Build canonical unadjusted bar rows (TEST DATA)."""
    rows = []
    for d, close in zip(dates, closes, strict=True):
        open_p = close + open_offset
        high = max(open_p, close) + spread
        low = min(open_p, close) - spread
        rows.append(
            {
                "symbol": symbol,
                "date": d,
                "open": open_p,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1_000_000.0,
                "amount": 1_000_000.0 * close,
                "pct_chg_pct": None,
                "turnover_rate_pct": None,
                "source": source,
            }
        )
    return schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["etf_bars"])


def bars_with_flat_opens(
    dates: list[dt.date],
    opens: list[float],
    closes: list[float],
    *,
    symbol: str = "510300",
    source: str = "synthetic_test:bars",
) -> pl.DataFrame:
    rows = []
    for d, o, c in zip(dates, opens, closes, strict=True):
        rows.append(
            {
                "symbol": symbol,
                "date": d,
                "open": o,
                "high": max(o, c) + 0.01,
                "low": min(o, c) - 0.01,
                "close": c,
                "volume": 1_000_000.0,
                "amount": 1_000_000.0 * c,
                "pct_chg_pct": None,
                "turnover_rate_pct": None,
                "source": source,
            }
        )
    return schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["etf_bars"])


def _call(
    dataset: str,
    function: str,
    params: dict[str, Any],
    rows: int,
    status: str = "ok",
    error: str | None = None,
) -> SourceCall:
    return SourceCall(
        dataset=dataset,
        function=function,
        params=params,
        fetched_at="2026-01-01T00:00:00+00:00",
        status=status,
        rows=rows,
        latency_s=0.01,
        error=error,
    )


class FakeProvider(DataProvider):
    """Offline deterministic provider for sync/storage tests (TEST DATA)."""

    name = "fake"

    def __init__(
        self,
        *,
        fail_symbols: set[str] | None = None,
        fail_methods: set[str] | None = None,
        fail_once_methods: set[str] | None = None,
        fail_secondary_methods: set[str] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_symbols = set(fail_symbols or set())
        self.fail_methods = set(fail_methods or set())
        self.fail_once_methods = set(fail_once_methods or set())
        self.fail_secondary_methods = set(fail_secondary_methods or set())

    def _record(self, method: str, **kwargs: Any) -> bool:
        self.calls.append((method, kwargs))
        if method in self.fail_methods:
            return False
        if method in self.fail_once_methods:
            self.fail_once_methods.discard(method)
            return False
        return True

    def _error(self, dataset: str, method: str, params: dict[str, Any]) -> FetchResult:
        return FetchResult(
            dataset=dataset,
            standard=schemas.empty_frame(dataset),
            calls=[_call(dataset, method, params, 0, status="error", error="simulated failure")],
            complete=False,
        )

    def get_trade_calendar(self) -> FetchResult:
        if not self._record("get_trade_calendar"):
            return self._error("trade_calendar", "get_trade_calendar", {})
        dates = business_days(dt.date(2024, 1, 1), dt.date(2024, 12, 31))
        df = pl.DataFrame({"trade_date": dates}, schema={"trade_date": pl.Date})
        return FetchResult(
            dataset="trade_calendar",
            standard=schemas.normalize_frame(df, schemas.SPECS["trade_calendar"]),
            calls=[_call("trade_calendar", "calendar_trade_calendar", {}, len(dates))],
        )

    def get_stock_list(self) -> FetchResult:
        if not self._record("get_stock_list"):
            return self._error("stock_list", "get_stock_list", {})
        as_of = dt.date(2024, 12, 31)
        df = pl.DataFrame(
            {
                "symbol": ["000001", "600519"],
                "name": ["Synthetic A", "Synthetic B"],
                "exchange": ["SZ", "SH"],
                "board": ["main", "main"],
                "list_date": [dt.date(1991, 4, 3), dt.date(2001, 8, 27)],
                "as_of_date": [as_of, as_of],
                "source": ["synthetic_test:stock_list", "synthetic_test:stock_list"],
            },
            schema={
                "symbol": pl.String,
                "name": pl.String,
                "exchange": pl.String,
                "board": pl.String,
                "list_date": pl.Date,
                "as_of_date": pl.Date,
                "source": pl.String,
            },
        )
        return FetchResult(
            dataset="stock_list",
            standard=schemas.normalize_frame(df, schemas.SPECS["stock_list"]),
            calls=[_call("stock_list", "stock_list", {}, 2)],
        )

    def get_delistings(self) -> FetchResult:
        if not self._record("get_delistings"):
            return self._error("delistings", "get_delistings", {})
        df = pl.DataFrame(
            {
                "symbol": ["000999"],
                "name": ["Synthetic Delisted"],
                "exchange": ["SZ"],
                "list_date": [dt.date(2000, 1, 4)],
                "delist_date": [dt.date(2024, 6, 3)],
                "source": ["synthetic_test:delistings"],
            },
            schema={
                "symbol": pl.String,
                "name": pl.String,
                "exchange": pl.String,
                "list_date": pl.Date,
                "delist_date": pl.Date,
                "source": pl.String,
            },
        )
        return FetchResult(
            dataset="delistings",
            standard=schemas.normalize_frame(df, schemas.SPECS["delistings"]),
            calls=[_call("delistings", "delistings", {}, 1)],
        )

    def _bars(self, dataset: str, sym: str, start: dt.date, end: dt.date) -> FetchResult:
        dates = business_days(start, end)
        if not dates:
            return FetchResult(
                dataset=dataset,
                standard=schemas.empty_frame(dataset),
                calls=[_call(dataset, f"{dataset}_fetch", {"symbol": sym}, 0, status="empty")],
            )
        closes = [10.0 + 0.01 * i for i in range(len(dates))]
        df = bars_from_closes(dates, closes, symbol=sym, source=f"synthetic_test:{dataset}")
        df = schemas.normalize_frame(df, schemas.SPECS[dataset])
        return FetchResult(
            dataset=dataset,
            standard=df,
            raws=[
                RawFrame(
                    function=f"{dataset}_fetch",
                    params={"symbol": sym},
                    frame=pl.DataFrame({"date": dates, "close": closes}),
                )
            ],
            calls=[
                _call(
                    dataset,
                    f"{dataset}_fetch",
                    {"symbol": sym, "start": str(start), "end": str(end)},
                    df.height,
                )
            ],
        )

    def _bars_with_failures(
        self, method: str, dataset: str, sym: str, start: dt.date, end: dt.date
    ) -> FetchResult:
        ok = self._record(method, symbol=sym, start=str(start), end=str(end))
        if not ok or sym in self.fail_symbols:
            return self._error(dataset, method, {"symbol": sym})
        return self._bars(dataset, sym, start, end)

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        return self._bars_with_failures("get_stock_bars", "stock_bars", symbol, start_date, end_date)

    def get_etf_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        return self._bars_with_failures("get_etf_bars", "etf_bars", symbol, start_date, end_date)

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        return self._bars_with_failures("get_index_bars", "index_bars", symbol, start_date, end_date)

    def get_adj_factors(self, symbol: str) -> FetchResult:
        if not self._record("get_adj_factors", symbol=symbol):
            return self._error("adj_factors", "get_adj_factors", {"symbol": symbol})
        df = pl.DataFrame(
            {
                "symbol": [symbol, symbol],
                "effective_date": [dt.date(1900, 1, 1), dt.date(2024, 6, 17)],
                "hfq_factor": [1.0, 1.25],
                "source": ["synthetic_test:adj_factors", "synthetic_test:adj_factors"],
            },
            schema={
                "symbol": pl.String,
                "effective_date": pl.Date,
                "hfq_factor": pl.Float64,
                "source": pl.String,
            },
        )
        return FetchResult(
            dataset="adj_factors",
            standard=schemas.normalize_frame(df, schemas.SPECS["adj_factors"]),
            calls=[_call("adj_factors", "get_adj_factors", {"symbol": symbol}, 2)],
        )

    def get_etf_dividends(self, symbol: str) -> FetchResult:
        if not self._record("get_etf_dividends", symbol=symbol):
            return self._error("etf_dividends", "get_etf_dividends", {"symbol": symbol})
        df = pl.DataFrame(
            {
                "symbol": [symbol],
                "ex_date": [dt.date(2024, 1, 18)],
                "cumulative_dividend_per_share": [0.05],
                "dividend_per_share": [0.05],
                "source": ["synthetic_test:etf_dividends"],
            },
            schema={
                "symbol": pl.String,
                "ex_date": pl.Date,
                "cumulative_dividend_per_share": pl.Float64,
                "dividend_per_share": pl.Float64,
                "source": pl.String,
            },
        )
        return FetchResult(
            dataset="etf_dividends",
            standard=schemas.normalize_frame(df, schemas.SPECS["etf_dividends"]),
            calls=[_call("etf_dividends", "get_etf_dividends", {"symbol": symbol}, 1)],
        )

    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        if not self._record("get_st_status", symbols=symbols):
            return self._error("st_status", "get_st_status", {"symbols": symbols})
        df = pl.DataFrame(
            {
                "symbol": ["000005"],
                "start_date": [dt.date(2021, 5, 6)],
                "end_date": [dt.date(2024, 5, 6)],
                "st_name": ["ST Synthetic"],
                "source": ["synthetic_test:st_status"],
            },
            schema={
                "symbol": pl.String,
                "start_date": pl.Date,
                "end_date": pl.Date,
                "st_name": pl.String,
                "source": pl.String,
            },
        )
        return FetchResult(
            dataset="st_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["st_status"]),
            calls=[_call("st_status", "get_st_status", {"symbols": symbols}, 1)],
        )

    def get_suspensions(
        self, symbols: list[str] | None = None, dates: list[str] | None = None
    ) -> FetchResult:
        if not self._record("get_suspensions", symbols=symbols, dates=dates):
            return self._error("suspensions", "get_suspensions", {"symbols": symbols})
        df = pl.DataFrame(
            {
                "symbol": ["600519"],
                "name": ["Synthetic B"],
                "exchange": ["SH"],
                "market": ["上交所主板"],
                "suspend_start": [dt.date(2024, 3, 4)],
                "suspend_end": [dt.date(2024, 3, 4)],
                "resume_date": [dt.date(2024, 3, 5)],
                "duration_label": ["停牌一天"],
                "reason": ["synthetic"],
                "source": ["synthetic_test:suspensions"],
                "coverage_note": ["synthetic_test"],
            },
            schema=schemas.SPECS["suspensions"].schema,
        )
        calls = [_call("suspensions", "get_suspensions", {}, 1)]
        complete = True
        if "suspensions_secondary" in self.fail_secondary_methods:
            calls.append(
                _call(
                    "suspensions",
                    "get_suspensions_secondary",
                    {},
                    0,
                    status="error",
                    error="simulated secondary failure",
                )
            )
            complete = False
        return FetchResult(
            dataset="suspensions",
            standard=schemas.normalize_frame(df, schemas.SPECS["suspensions"]),
            calls=calls,
            complete=complete,
            gaps=[]
            if complete
            else [GapRecord("suspensions", "fetch_incomplete", "secondary simulated failure")],
        )

    def get_limit_status(
        self, dates: list[dt.date], symbols: list[str] | None = None
    ) -> FetchResult:
        if not self._record("get_limit_status", dates=[str(d) for d in dates], symbols=symbols):
            return self._error("limit_status", "get_limit_status", {"dates": [str(d) for d in dates]})
        rows = []
        for d in dates:
            rows.append(
                {
                    "symbol": "600519",
                    "name": "Synthetic B",
                    "trade_date": d,
                    "limit_type": "up",
                    "close": 10.5,
                    "pct_chg_pct": 10.0,
                    "turnover_rate_pct": 1.5,
                    "amount": 1e8,
                    "streak": 1.0,
                    "source": "synthetic_test:limit_status",
                }
            )
        df = pl.DataFrame(rows, schema=schemas.SPECS["limit_status"].schema)
        return FetchResult(
            dataset="limit_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["limit_status"]),
            calls=[_call("limit_status", "get_limit_status", {"dates": [str(d) for d in dates]}, df.height)],
        )


class SyntheticProvider(FakeProvider):
    """Pipeline provider producing a >40-day ETF series with a mid-window dividend.

    The price path is deterministic TEST DATA designed to cross the MA20 both
    ways so the integrated pipeline exercises buys, sells and dividends.
    """

    name = "synthetic_test"

    def __init__(self) -> None:
        super().__init__()
        self.start = dt.date(2024, 1, 2)
        self.dates = business_days(self.start, dt.date(2024, 3, 28))

        def price_path() -> list[float]:
            # Uptrend -> pullback -> recovery, deterministic synthetic prices.
            out: list[float] = []
            p = 3.50
            for i in range(len(self.dates)):
                if i < 30:
                    step = 0.02
                elif i < 40:
                    step = -0.04
                elif i < 55:
                    step = 0.03
                else:
                    step = -0.02
                p = round(p + step, 4)
                out.append(p)
            return out

        self.closes = price_path()
        # Synthetic dividend: 0.03 CNY/unit on the 22nd trading day.
        self.dividend_date = self.dates[21]
        self.dividend_per_share = 0.03

    def get_trade_calendar(self) -> FetchResult:
        dates = self.dates
        df = pl.DataFrame({"trade_date": dates}, schema={"trade_date": pl.Date})
        return FetchResult(
            dataset="trade_calendar",
            standard=schemas.normalize_frame(df, schemas.SPECS["trade_calendar"]),
            calls=[_call("trade_calendar", "synthetic_calendar", {}, len(dates))],
        )

    def get_etf_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        self.calls.append(("get_etf_bars", {"symbol": symbol, "start": str(start_date), "end": str(end_date)}))
        rows = []
        for d, base_close in zip(self.dates, self.closes, strict=True):
            if not (start_date <= d <= end_date):
                continue
            # Synthetic ex-date drop: the raw close falls by the dividend amount.
            c = (
                round(base_close - self.dividend_per_share, 4)
                if d == self.dividend_date
                else base_close
            )
            o = round(c - 0.005, 4)
            rows.append(
                {
                    "symbol": symbol,
                    "date": d,
                    "open": o,
                    "high": round(max(o, c) + 0.01, 4),
                    "low": round(min(o, c) - 0.01, 4),
                    "close": c,
                    "volume": 5_000_000.0,
                    "amount": 5_000_000.0 * c,
                    "pct_chg_pct": None,
                    "turnover_rate_pct": None,
                    "source": "synthetic_test:etf_bars",
                }
            )
        df = pl.DataFrame(rows, schema=schemas.SPECS["etf_bars"].schema)
        return FetchResult(
            dataset="etf_bars",
            standard=schemas.normalize_frame(df, schemas.SPECS["etf_bars"]),
            calls=[
                _call(
                    "etf_bars",
                    "synthetic_etf_bars",
                    {"symbol": symbol, "start": str(start_date), "end": str(end_date)},
                    df.height,
                )
            ],
        )

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        self.calls.append(("get_stock_bars", {"symbol": symbol}))
        dates = self.dates[:30]
        closes = [100.0 + 0.2 * i for i in range(len(dates))]
        df = bars_from_closes(dates, closes, symbol=symbol, source="synthetic_test:stock_bars")
        df = df.filter((pl.col("date") >= start_date) & (pl.col("date") <= end_date))
        df = schemas.normalize_frame(df, schemas.SPECS["stock_bars"])
        return FetchResult(
            dataset="stock_bars",
            standard=df,
            calls=[_call("stock_bars", "synthetic_stock_bars", {"symbol": symbol}, df.height)],
        )

    def get_etf_dividends(self, symbol: str) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": [symbol],
                "ex_date": [self.dividend_date],
                "cumulative_dividend_per_share": [self.dividend_per_share],
                "dividend_per_share": [self.dividend_per_share],
                "source": ["synthetic_test:etf_dividends"],
            },
            schema=schemas.SPECS["etf_dividends"].schema,
        )
        return FetchResult(
            dataset="etf_dividends",
            standard=schemas.normalize_frame(df, schemas.SPECS["etf_dividends"]),
            calls=[_call("etf_dividends", "synthetic_etf_dividends", {"symbol": symbol}, 1)],
        )

    def get_adj_factors(self, symbol: str) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": [symbol, symbol],
                "effective_date": [dt.date(1900, 1, 1), self.dates[15]],
                "hfq_factor": [1.0, 1.1],
                "source": ["synthetic_test:adj_factors", "synthetic_test:adj_factors"],
            },
            schema=schemas.SPECS["adj_factors"].schema,
        )
        return FetchResult(
            dataset="adj_factors",
            standard=schemas.normalize_frame(df, schemas.SPECS["adj_factors"]),
            calls=[_call("adj_factors", "synthetic_adj_factors", {"symbol": symbol}, 2)],
        )

    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": ["000005"],
                "start_date": [dt.date(2021, 5, 6)],
                "end_date": [dt.date(2024, 5, 6)],
                "st_name": ["ST Synthetic"],
                "source": ["synthetic_test:st_status"],
            },
            schema=schemas.SPECS["st_status"].schema,
        )
        return FetchResult(
            dataset="st_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["st_status"]),
            calls=[_call("st_status", "synthetic_st_status", {}, 1)],
        )

    def get_suspensions(
        self, symbols: list[str] | None = None, dates: list[str] | None = None
    ) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": ["600519"],
                "name": ["Synthetic B"],
                "exchange": ["SH"],
                "market": ["上交所主板"],
                "suspend_start": [self.dates[10]],
                "suspend_end": [self.dates[10]],
                "resume_date": [self.dates[11]],
                "duration_label": ["停牌一天"],
                "reason": ["synthetic"],
                "source": ["synthetic_test:suspensions"],
                "coverage_note": ["synthetic_test"],
            },
            schema=schemas.SPECS["suspensions"].schema,
        )
        return FetchResult(
            dataset="suspensions",
            standard=schemas.normalize_frame(df, schemas.SPECS["suspensions"]),
            calls=[_call("suspensions", "synthetic_suspensions", {}, 1)],
        )

    def get_limit_status(
        self, dates: list[dt.date], symbols: list[str] | None = None
    ) -> FetchResult:
        d = dates[0]
        df = pl.DataFrame(
            [
                {
                    "symbol": "600519",
                    "name": "Synthetic B",
                    "trade_date": d,
                    "limit_type": "up",
                    "close": 100.0,
                    "pct_chg_pct": 10.0,
                    "turnover_rate_pct": 1.2,
                    "amount": 1e8,
                    "streak": 1.0,
                    "source": "synthetic_test:limit_status",
                }
            ],
            schema=schemas.SPECS["limit_status"].schema,
        )
        return FetchResult(
            dataset="limit_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["limit_status"]),
            calls=[_call("limit_status", "synthetic_limit_status", {"date": str(d)}, 1)],
        )


def seed_synthetic_store(store: Any, *, today: dt.date = dt.date(2024, 3, 28)) -> dict[str, Any]:
    """Populate a DataStore through the real sync pipeline using SyntheticProvider."""
    from quantlab.data.sync import SyncOptions, run_sync

    provider = SyntheticProvider()
    opts = SyncOptions(
        datasets=["all"],
        stock_symbols=["600519"],
        etf_symbols=["510300"],
        index_symbols=[],
        start=provider.start,
        end=provider.dates[-1],
        limit_days=2,
    )
    summary = run_sync(store, provider, opts, today_fn=lambda: today)
    return {"provider": provider, "summary": summary, "options": opts}


def stock_bars_from_closes(
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    *,
    opens: list[float] | None = None,
    volumes: list[float] | None = None,
    amounts: list[float] | None = None,
    source: str = "synthetic_test:stock_bars",
) -> pl.DataFrame:
    """Canonical synthetic stock_bars frame (TEST DATA)."""
    rows = []
    for i, (d, c) in enumerate(zip(dates, closes, strict=True)):
        o = opens[i] if opens is not None else c
        v = volumes[i] if volumes is not None else 1_000_000.0
        amt = amounts[i] if amounts is not None else v * c
        rows.append(
            {
                "symbol": symbol,
                "date": d,
                "open": o,
                "high": max(o, c) + 0.02,
                "low": min(o, c) - 0.02,
                "close": c,
                "volume": v,
                "amount": amt,
                "pct_chg_pct": None,
                "turnover_rate_pct": None,
                "source": source,
            }
        )
    frame = pl.DataFrame(rows, schema=schemas.SPECS["stock_bars"].schema)
    return schemas.normalize_frame(frame, schemas.SPECS["stock_bars"])


class PortfolioSyntheticProvider(FakeProvider):
    """Multi-stock synthetic provider for portfolio integration tests (TEST DATA).

    6 symbols with bars (SH/SZ/ChiNext), 2 delisted symbols (one with no bars),
    cash dividend + bonus/transfer event (with known pay date and unknown pay
    date), ST interval, suspension record, limit-status recent dates, and index
    000300 bars.
    """

    name = "synthetic_test"

    def __init__(self) -> None:
        super().__init__()
        self.start = dt.date(2024, 1, 2)
        self.dates = n_business_days(self.start, 140)
        self.end_date = self.dates[-1]
        self.today = self.end_date
        self.symbols = ["000001", "000002", "300001", "600000", "600001", "000999"]
        self.no_bar_symbol = "000003"
        self.index_symbol = "000300"
        self.closes: dict[str, list[float]] = {}
        self.opens: dict[str, list[float]] = {}
        for si, sym in enumerate(self.symbols):
            p = 10.0 + 3.0 * si
            cs: list[float] = []
            os_: list[float] = []
            for i in range(len(self.dates)):
                # Deterministic waves with different phases so rankings rotate.
                step = 0.18 * np.sin((i + 7 * si) / 9.0) + 0.015 * ((si % 3) - 1)
                p = round(max(2.0, p * (1.0 + step * 0.05) + step * 0.15), 3)
                cs.append(p)
                os_.append(round(p * (1.0 + 0.002 * np.sin(i + si)), 4))
            self.closes[sym] = cs
            self.opens[sym] = os_
        # Delisted 000999: bars stop before delist_date (2024-06-28).
        self.delist_date = dt.date(2024, 6, 28)
        keep_idx = [i for i, d in enumerate(self.dates) if d <= dt.date(2024, 6, 20)]
        self.dates_for = {
            s: (keep_idx if s == "000999" else list(range(len(self.dates)))) for s in self.symbols
        }
        # Corporate action events: 000001 (cash + transfer, known pay date)
        # and 600000 (cash only, unknown pay date).
        self.ex_000001 = self.dates[60]
        self.pay_000001 = self.dates[64]
        self.cash_000001 = 0.5
        self.transfer_000001 = 0.2
        self.ex_600000 = self.dates[70]
        self.cash_600000 = 0.3
        self.factor_events: dict[str, list[tuple[dt.date, float]]] = {}
        for sym in self.symbols:
            evs = [(dt.date(1900, 1, 1), 1.0)]
            if sym == "000001":
                idx = self.dates.index(self.ex_000001)
                prev = self.closes[sym][idx - 1]
                ratio = prev * (1.0 + self.transfer_000001) / (prev - self.cash_000001)
                evs.append((self.ex_000001, round(ratio, 10)))
            if sym == "600000":
                idx = self.dates.index(self.ex_600000)
                prev = self.closes[sym][idx - 1]
                ratio = prev / (prev - self.cash_600000)
                evs.append((self.ex_600000, round(ratio, 10)))
            self.factor_events[sym] = evs
        self.st_start = self.dates[80]
        self.st_end = self.dates[100]
        self.susp_date = self.dates[30]

    def _call(self, dataset: str, function: str, params: dict[str, Any], rows: int, status: str = "ok") -> SourceCall:
        return SourceCall(
            dataset=dataset,
            function=function,
            params=params,
            fetched_at="2026-01-01T00:00:00+00:00",
            status=status,
            rows=rows,
            latency_s=0.001,
        )

    def get_trade_calendar(self) -> FetchResult:
        df = pl.DataFrame({"trade_date": self.dates}, schema={"trade_date": pl.Date})
        return FetchResult(
            dataset="trade_calendar",
            standard=schemas.normalize_frame(df, schemas.SPECS["trade_calendar"]),
            calls=[self._call("trade_calendar", "synthetic_calendar", {}, len(self.dates))],
        )

    def get_stock_list(self) -> FetchResult:
        as_of = self.end_date
        rows = [
            {
                "symbol": s,
                "name": f"Synthetic {s}",
                "exchange": "SZ" if s.startswith(("0", "3")) else "SH",
                "board": "chinext" if s.startswith("3") else "main",
                "list_date": dt.date(2010, 1, 4) if s != "300001" else dt.date(2018, 1, 2),
                "as_of_date": as_of,
                "source": "synthetic_test:stock_list",
            }
            for s in ["000001", "000002", "300001", "600000", "600001"]
        ]
        df = pl.DataFrame(rows, schema=schemas.SPECS["stock_list"].schema)
        return FetchResult(
            dataset="stock_list",
            standard=schemas.normalize_frame(df, schemas.SPECS["stock_list"]),
            calls=[self._call("stock_list", "synthetic_stock_list", {}, len(rows))],
        )

    def get_delistings(self) -> FetchResult:
        rows = [
            {
                "symbol": "000999",
                "name": "Synthetic Delisted",
                "exchange": "SZ",
                "list_date": dt.date(2015, 1, 5),
                "delist_date": self.delist_date,
                "source": "synthetic_test:delistings",
            },
            {
                "symbol": "000003",
                "name": "Synthetic Old Delisted",
                "exchange": "SZ",
                "list_date": dt.date(2000, 1, 4),
                "delist_date": dt.date(2014, 6, 30),
                "source": "synthetic_test:delistings",
            },
        ]
        df = pl.DataFrame(rows, schema=schemas.SPECS["delistings"].schema)
        return FetchResult(
            dataset="delistings",
            standard=schemas.normalize_frame(df, schemas.SPECS["delistings"]),
            calls=[self._call("delistings", "synthetic_delistings", {}, len(rows))],
        )

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        self.calls.append(("get_stock_bars", {"symbol": symbol, "start": str(start_date), "end": str(end_date)}))
        if symbol not in self.symbols:
            return FetchResult(
                dataset="stock_bars",
                standard=schemas.empty_frame("stock_bars"),
                calls=[self._call("stock_bars", "synthetic_stock_bars", {"symbol": symbol}, 0, status="empty")],
            )
        idxs = self.dates_for[symbol]
        dates = [self.dates[i] for i in idxs if start_date <= self.dates[i] <= end_date]
        if not dates:
            return FetchResult(
                dataset="stock_bars",
                standard=schemas.empty_frame("stock_bars"),
                calls=[self._call("stock_bars", "synthetic_stock_bars", {"symbol": symbol}, 0, status="empty")],
            )
        closes = [self.closes[symbol][self.dates.index(d)] for d in dates]
        opens = [self.opens[symbol][self.dates.index(d)] for d in dates]
        df = stock_bars_from_closes(symbol, dates, closes, opens=opens, source="synthetic_test:stock_bars")
        return FetchResult(
            dataset="stock_bars",
            standard=df,
            calls=[self._call("stock_bars", "synthetic_stock_bars", {"symbol": symbol}, df.height)],
        )

    def get_adj_factors(self, symbol: str) -> FetchResult:
        if symbol not in self.symbols:
            return FetchResult(
                dataset="adj_factors",
                standard=schemas.empty_frame("adj_factors"),
                calls=[self._call("adj_factors", "synthetic_adj_factors", {"symbol": symbol}, 0, status="empty")],
            )
        rows = [
            {"symbol": symbol, "effective_date": d, "hfq_factor": f, "source": "synthetic_test:adj_factors"}
            for d, f in self.factor_events[symbol]
        ]
        df = pl.DataFrame(rows, schema=schemas.SPECS["adj_factors"].schema)
        return FetchResult(
            dataset="adj_factors",
            standard=schemas.normalize_frame(df, schemas.SPECS["adj_factors"]),
            calls=[self._call("adj_factors", "synthetic_adj_factors", {"symbol": symbol}, len(rows))],
        )

    def get_stock_dividends(self, symbol: str) -> FetchResult:
        rows = []
        if symbol == "000001":
            rows.append(
                {
                    "symbol": symbol,
                    "ex_date": self.ex_000001,
                    "cash_dividend_per_share": self.cash_000001,
                    "bonus_shares_per_share": 0.0,
                    "transfer_shares_per_share": self.transfer_000001,
                    "record_date": self.ex_000001 - dt.timedelta(days=1),
                    "pay_date": self.pay_000001,
                    "plan_progress": "实施",
                    "source": "synthetic_test:stock_dividends",
                }
            )
        if symbol == "600000":
            rows.append(
                {
                    "symbol": symbol,
                    "ex_date": self.ex_600000,
                    "cash_dividend_per_share": self.cash_600000,
                    "bonus_shares_per_share": 0.0,
                    "transfer_shares_per_share": 0.0,
                    "record_date": self.ex_600000 - dt.timedelta(days=1),
                    "pay_date": None,
                    "plan_progress": "实施",
                    "source": "synthetic_test:stock_dividends",
                }
            )
        if not rows:
            return FetchResult(
                dataset="stock_dividends",
                standard=schemas.empty_frame("stock_dividends"),
                calls=[self._call("stock_dividends", "synthetic_stock_dividends", {"symbol": symbol}, 0, status="empty")],
            )
        df = pl.DataFrame(rows, schema=schemas.SPECS["stock_dividends"].schema)
        return FetchResult(
            dataset="stock_dividends",
            standard=schemas.normalize_frame(df, schemas.SPECS["stock_dividends"]),
            calls=[self._call("stock_dividends", "synthetic_stock_dividends", {"symbol": symbol}, len(rows))],
        )

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        self.calls.append(("get_index_bars", {"symbol": symbol}))
        dates = [d for d in self.dates if start_date <= d <= end_date]
        if not dates or symbol != self.index_symbol:
            return FetchResult(
                dataset="index_bars",
                standard=schemas.empty_frame("index_bars"),
                calls=[self._call("index_bars", "synthetic_index_bars", {"symbol": symbol}, 0, status="empty")],
            )
        closes = [3000.0 + 3.0 * i for i in range(len(dates))]
        df = stock_bars_from_closes(symbol, dates, closes, source="synthetic_test:index_bars")
        df = schemas.normalize_frame(df, schemas.SPECS["index_bars"])
        return FetchResult(
            dataset="index_bars",
            standard=df,
            calls=[self._call("index_bars", "synthetic_index_bars", {"symbol": symbol}, df.height)],
        )

    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": ["000002"],
                "start_date": [self.st_start],
                "end_date": [self.st_end],
                "st_name": ["ST Synthetic"],
                "source": ["synthetic_test:st_status"],
            },
            schema=schemas.SPECS["st_status"].schema,
        )
        return FetchResult(
            dataset="st_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["st_status"]),
            calls=[self._call("st_status", "synthetic_st_status", {}, 1)],
        )

    def get_suspensions(self, symbols: list[str] | None = None, dates: list[str] | None = None) -> FetchResult:
        df = pl.DataFrame(
            {
                "symbol": ["600001"],
                "name": ["Synthetic 600001"],
                "exchange": ["SH"],
                "market": ["sse_main"],
                "suspend_start": [self.susp_date],
                "suspend_end": [self.susp_date],
                "resume_date": [self.susp_date + dt.timedelta(days=1)],
                "duration_label": ["1 day"],
                "reason": ["synthetic"],
                "source": ["synthetic_test:suspensions"],
                "coverage_note": ["synthetic_test"],
            },
            schema=schemas.SPECS["suspensions"].schema,
        )
        return FetchResult(
            dataset="suspensions",
            standard=schemas.normalize_frame(df, schemas.SPECS["suspensions"]),
            calls=[self._call("suspensions", "synthetic_suspensions", {}, 1)],
        )

    def get_limit_status(self, dates: list[dt.date], symbols: list[str] | None = None) -> FetchResult:
        self.calls.append(("get_limit_status", {"dates": [str(d) for d in dates]}))
        rows = []
        if dates:
            rows.append(
                {
                    "symbol": "600000",
                    "name": "Synthetic 600000",
                    "trade_date": dates[-1],
                    "limit_type": "up",
                    "close": 10.0,
                    "pct_chg_pct": 10.0,
                    "turnover_rate_pct": 1.0,
                    "amount": 1e8,
                    "streak": 1.0,
                    "source": "synthetic_test:limit_status",
                }
            )
            if len(dates) > 1:
                rows.append(
                    {
                        "symbol": "000001",
                        "name": "Synthetic 000001",
                        "trade_date": dates[0],
                        "limit_type": "down",
                        "close": 9.0,
                        "pct_chg_pct": -10.0,
                        "turnover_rate_pct": 1.0,
                        "amount": 1e8,
                        "streak": 1.0,
                        "source": "synthetic_test:limit_status",
                    }
                )
        if not rows:
            return FetchResult(
                dataset="limit_status",
                standard=schemas.empty_frame("limit_status"),
                calls=[self._call("limit_status", "synthetic_limit_status", {"dates": [str(d) for d in dates]}, 0, status="empty")],
            )
        df = pl.DataFrame(rows, schema=schemas.SPECS["limit_status"].schema)
        return FetchResult(
            dataset="limit_status",
            standard=schemas.normalize_frame(df, schemas.SPECS["limit_status"]),
            calls=[self._call("limit_status", "synthetic_limit_status", {"dates": [str(d) for d in dates]}, len(rows))],
        )


def seed_portfolio_synthetic_store(store: Any) -> dict[str, Any]:
    """Populate a DataStore via the real sync pipeline using PortfolioSyntheticProvider."""
    from quantlab.data.sync import SyncOptions, run_sync

    provider = PortfolioSyntheticProvider()
    opts = SyncOptions(
        datasets=["all"],
        stock_symbols=[*provider.symbols, provider.no_bar_symbol],
        etf_symbols=[],
        index_symbols=[provider.index_symbol],
        start=provider.start,
        end=provider.end_date,
        limit_days=2,
    )
    summary = run_sync(store, provider, opts, today_fn=lambda: provider.today)
    return {"provider": provider, "summary": summary, "options": opts}
