"""Research data panel: point-in-time bars + dense numpy matrices + metadata.

A :class:`ResearchPanel` is loaded once per research run from the versioned
warehouse:

* prepared bars (calendar-filtered, listing-window-filtered, OHLC-hygienic,
  raw prices for execution + total-return ``adj_close`` for signals/factor and
  forward returns);
* reference metadata (exchange, board, listing/delisting dates, listed status);
* historical ST status (tri-state: TRUE / FALSE for Shenzhen-covered symbols /
  UNKNOWN for uncovered exchanges — never backfilled from current snapshots);
* a trading calendar covering warm-up bars, the analysis window and a label
  buffer for forward returns.

Dense ``[date x symbol]`` numpy matrices let research analytics run vectorised
per date without repeated warehouse reads.  The panel never modifies the
warehouse.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import BacktestError
from quantlab.portfolio.data import prepare_bars
from quantlab.storage.store import DataStore
from quantlab.universe.universe import build_reference_universe

# reason codes for forward-return availability (int8)
REASON_OK = 0
REASON_NO_FUTURE_BAR = 1  # target date outside loaded calendar (tail)
REASON_SUSPENDED_AT_TARGET = 2  # bar missing at t+h but stock trades later
REASON_DELISTED_TERMINAL = 3  # no bar at/after target (delisted / data ended)
REASON_NO_BAR_IN_WINDOW = 4
REASON_NO_ENTRY = 5  # execution-aware: no tradable next-open entry
REASON_ENTRY_LIMIT_UP = 6
REASON_NO_EXIT = 7
REASON_DELISTED_SETTLED = 8
REASON_NO_T = 9
REASON_EXIT_MARKED_AT_LAST_CLOSE = 10

REASON_LABELS = {
    REASON_OK: "ok",
    REASON_NO_FUTURE_BAR: "tail_outside_loaded_calendar",
    REASON_SUSPENDED_AT_TARGET: "suspended_or_missing_at_target",
    REASON_DELISTED_TERMINAL: "delisted_or_terminal",
    REASON_NO_BAR_IN_WINDOW: "no_bar_in_horizon",
    REASON_NO_ENTRY: "no_tradable_entry",
    REASON_ENTRY_LIMIT_UP: "entry_limit_up",
    REASON_NO_EXIT: "no_tradable_exit",
    REASON_DELISTED_SETTLED: "delisted_settled_at_last_close",
    REASON_NO_T: "no_current_bar",
    REASON_EXIT_MARKED_AT_LAST_CLOSE: "exit_bar_missing_marked_last_close",
}


@dataclass
class PanelLoadStats:
    bars_rows: int = 0
    stock_symbols: int = 0
    calendar_days: int = 0
    window_days: int = 0
    warmup_days: int = 0
    label_buffer_days: int = 0
    bars_hygiene: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResearchPanel:
    store: DataStore
    data_version: str
    start_date: dt.date
    end_date: dt.date
    warmup_start: dt.date
    label_end: dt.date
    calendar: list[dt.date]
    window_dates: list[dt.date]
    symbols: list[str]
    bars: pl.DataFrame  # prepared long bars with row_idx / col_idx
    reference: pl.DataFrame
    benchmark_symbol: str
    benchmark_close: np.ndarray
    st_matrix: np.ndarray  # int8: 1 true, 0 false (covered), -1 unknown
    stats: PanelLoadStats
    market_cap_available: bool = False
    industry_available: bool = False
    _cache: dict[str, Any] = field(default_factory=dict)

    # ---------------------------------------------------------- indices
    @property
    def n_dates(self) -> int:
        return len(self.calendar)

    @property
    def n_symbols(self) -> int:
        return len(self.symbols)

    @property
    def date_to_row(self) -> dict[dt.date, int]:
        if "_date_to_row" not in self._cache:
            self._cache["_date_to_row"] = {d: i for i, d in enumerate(self.calendar)}
        return self._cache["_date_to_row"]

    @property
    def symbol_to_col(self) -> dict[str, int]:
        if "_symbol_to_col" not in self._cache:
            self._cache["_symbol_to_col"] = {s: j for j, s in enumerate(self.symbols)}
        return self._cache["_symbol_to_col"]

    @property
    def window_rows(self) -> np.ndarray:
        if "_window_rows" not in self._cache:
            wset = set(self.window_dates)
            self._cache["_window_rows"] = np.array(
                [i for i, d in enumerate(self.calendar) if d in wset], dtype=np.int64
            )
        return self._cache["_window_rows"]

    @property
    def calendar_np(self) -> np.ndarray:
        if "_calendar_np" not in self._cache:
            self._cache["_calendar_np"] = np.array(self.calendar, dtype="datetime64[D]")
        return self._cache["_calendar_np"]

    @property
    def symbol_meta(self) -> dict[str, dict[str, Any]]:
        if "_symbol_meta" not in self._cache:
            meta = {
                row["symbol"]: row
                for row in self.reference.to_dicts()
            }
            self._cache["_symbol_meta"] = meta
        return self._cache["_symbol_meta"]

    @property
    def board(self) -> np.ndarray:
        if "_board" not in self._cache:
            self._cache["_board"] = np.array(
                [str(self.symbol_meta.get(s, {}).get("board") or "") for s in self.symbols],
                dtype=object,
            )
        return self._cache["_board"]

    @property
    def exchange(self) -> np.ndarray:
        if "_exchange" not in self._cache:
            self._cache["_exchange"] = np.array(
                [str(self.symbol_meta.get(s, {}).get("exchange") or "") for s in self.symbols],
                dtype=object,
            )
        return self._cache["_exchange"]

    @property
    def list_idx(self) -> np.ndarray:
        """Row index of each symbol's list_date in the full calendar (-1 if unknown)."""
        if "_list_idx" not in self._cache:
            self._cache["_list_idx"] = self._build_date_index_column("list_date")
        return self._cache["_list_idx"]

    @property
    def delist_idx(self) -> np.ndarray:
        if "_delist_idx" not in self._cache:
            self._cache["_delist_idx"] = self._build_date_index_column("delist_date")
        return self._cache["_delist_idx"]

    def _build_date_index_column(self, field_name: str) -> np.ndarray:
        full = self.store.read_dataset("trade_calendar")
        full_dates = [d for d in full["trade_date"].to_list() if d is not None]
        full_map = {d: i for i, d in enumerate(full_dates)}
        out = np.full(self.n_symbols, -1, dtype=np.int64)
        for j, sym in enumerate(self.symbols):
            d = self.symbol_meta.get(sym, {}).get(field_name)
            if isinstance(d, dt.date):
                if d in full_map:
                    out[j] = full_map[d]
                elif d < full_dates[0]:
                    out[j] = 0
        return out

    @property
    def full_calendar_index(self) -> np.ndarray:
        if "_full_cal_idx" not in self._cache:
            full = self.store.read_dataset("trade_calendar")
            full_dates = [d for d in full["trade_date"].to_list() if d is not None]
            full_map = {d: i for i, d in enumerate(full_dates)}
            self._cache["_full_cal_idx"] = np.array(
                [full_map.get(d, -1) for d in self.calendar], dtype=np.int64
            )
        return self._cache["_full_cal_idx"]

    @property
    def listing_days(self) -> np.ndarray:
        """[T x S] trading-day count since list_date (-1 if unknown)."""
        if "_listing_days" not in self._cache:
            full_idx = self.full_calendar_index[:, None]
            li = self.list_idx[None, :]
            days = np.where(li >= 0, full_idx - li + 1, -1)
            self._cache["_listing_days"] = days.astype(np.int32)
        return self._cache["_listing_days"]

    # ---------------------------------------------------------- matrices
    def _matrix_from_indexed(self, frame: pl.DataFrame, column: str, dtype: Any = np.float64) -> np.ndarray:
        mat = np.full((self.n_dates, self.n_symbols), np.nan, dtype=dtype)
        if frame.height == 0 or column not in frame.columns:
            return mat
        rows = frame["_row_idx"].to_numpy()
        cols = frame["_col_idx"].to_numpy()
        vals = frame[column].to_numpy()
        if dtype is bool:
            mat = np.zeros((self.n_dates, self.n_symbols), dtype=bool)
            mat[rows, cols] = vals.astype(bool)
            return mat
        mat[rows, cols] = vals
        return mat

    def matrix_from_long(
        self, frame: pl.DataFrame, column: str = "factor_value", *, dtype: Any = np.float64
    ) -> np.ndarray:
        """Map a long ``symbol, date, <column>`` frame onto a dense [T x S] matrix."""
        mat = np.full((self.n_dates, self.n_symbols), np.nan, dtype=dtype)
        if frame is None or frame.height == 0 or column not in frame.columns:
            return mat
        f = frame
        if "_row_idx" not in f.columns:
            date_map = pl.DataFrame({"date": self.calendar}).with_row_index("_row_idx")
            f = f.join(date_map, on="date", how="inner")
        if "_col_idx" not in f.columns:
            sym_map = pl.DataFrame({"symbol": self.symbols}).with_row_index("_col_idx")
            f = f.join(sym_map, on="symbol", how="inner")
        if f.height == 0:
            return mat
        rows = f["_row_idx"].to_numpy()
        cols = f["_col_idx"].to_numpy()
        vals = f[column].to_numpy().astype(dtype, copy=False)
        mat[rows, cols] = vals
        return mat

    def matrix(self, column: str) -> np.ndarray:
        """Dense [T x S] matrix of a prepared-bar column (float64, NaN missing)."""
        key = f"mat::{column}"
        if key not in self._cache:
            self._cache[key] = self._matrix_from_indexed(self.bars, column)
        return self._cache[key]

    def bool_matrix(self, column: str) -> np.ndarray:
        key = f"bmat::{column}"
        if key not in self._cache:
            self._cache[key] = self._matrix_from_indexed(self.bars, column, dtype=bool)
        return self._cache[key]

    @property
    def adj_close(self) -> np.ndarray:
        if "adj_close" not in self._cache:
            self._cache["adj_close"] = self.matrix("adj_close")
        return self._cache["adj_close"]

    @property
    def raw_close(self) -> np.ndarray:
        if "_raw_close" not in self._cache:
            self._cache["_raw_close"] = self.matrix("close")
        return self._cache["_raw_close"]

    @property
    def raw_open(self) -> np.ndarray:
        if "_raw_open" not in self._cache:
            self._cache["_raw_open"] = self.matrix("open")
        return self._cache["_raw_open"]

    @property
    def adj_open(self) -> np.ndarray:
        if "_adj_open" not in self._cache:
            self._cache["_adj_open"] = self.matrix("adj_open")
        return self._cache["_adj_open"]

    @property
    def volume(self) -> np.ndarray:
        if "_volume" not in self._cache:
            self._cache["_volume"] = self.matrix("volume")
        return self._cache["_volume"]

    @property
    def amount(self) -> np.ndarray:
        if "_amount" not in self._cache:
            self._cache["_amount"] = self.matrix("amount")
        return self._cache["_amount"]

    @property
    def tradable(self) -> np.ndarray:
        if "_tradable" not in self._cache:
            self._cache["_tradable"] = self.bool_matrix("tradable")
        return self._cache["_tradable"]

    @property
    def has_bar(self) -> np.ndarray:
        if "_has_bar" not in self._cache:
            self._cache["_has_bar"] = np.isfinite(self.adj_close) & (self.adj_close > 0)
        return self._cache["_has_bar"]

    @property
    def last_bar_row(self) -> np.ndarray:
        """Last calendar row with a valid bar per symbol (-1 if never)."""
        if "_last_bar_row" not in self._cache:
            hb = self.has_bar
            rows = np.where(hb, np.arange(self.n_dates)[:, None], -1)
            self._cache["_last_bar_row"] = rows.max(axis=0)
        return self._cache["_last_bar_row"]

    def forward_ffill(self, arr: np.ndarray) -> np.ndarray:
        """Forward-fill a dense [T x S] matrix along the calendar within symbols."""
        out = arr.copy()
        valid = np.isfinite(out)
        idx = np.where(valid, np.arange(self.n_dates)[:, None], -1)
        last = np.maximum.accumulate(idx, axis=0)
        # gather: for missing cells, look up value at last valid row
        cols = np.broadcast_to(np.arange(self.n_symbols)[None, :], out.shape)
        filled = np.full_like(out, np.nan)
        ok = last >= 0
        filled[ok] = out[last[ok], cols[ok]]
        return filled

    # -------------------------------------------------- universe helpers
    def avg_amount(self, window: int = 20) -> np.ndarray:
        """Trailing mean amount over ``window`` trading rows (NaN-aware)."""
        key = f"avg_amount::{window}"
        if key not in self._cache:
            a = self.amount
            valid = np.isfinite(a)
            cs = np.nancumsum(np.where(valid, a, 0.0), axis=0)
            cnt = np.cumsum(valid.astype(np.int32), axis=0)
            if window >= self.n_dates:
                s = cs
                n = cnt
            else:
                s = cs - np.vstack([np.zeros((window, self.n_symbols)), cs[:-window]])
                n = cnt - np.vstack([np.zeros((window, self.n_symbols), dtype=np.int32), cnt[:-window]])
            with np.errstate(invalid="ignore", divide="ignore"):
                out = np.where(n >= window, s / n, np.nan)
            self._cache[key] = out.astype(np.float32)
        return self._cache[key]

    def return_volatility(self, window: int = 20) -> np.ndarray:
        """Trailing rolling std of dense daily returns over ``window`` trading rows."""
        key = f"vol::{window}"
        if key not in self._cache:
            c = self.adj_close
            ret = np.full_like(c, np.nan)
            ret[1:] = c[1:] / c[:-1] - 1.0
            valid = np.isfinite(ret)
            x = np.where(valid, ret, 0.0)
            n = valid.astype(np.float64)
            cs = np.cumsum(x, axis=0)
            cs2 = np.cumsum(x * x, axis=0)
            cn = np.cumsum(n, axis=0)
            if window >= self.n_dates:
                s, s2, cnt = cs, cs2, cn
            else:
                pad0 = np.zeros((window, self.n_symbols))
                s = cs - np.vstack([pad0, cs[:-window]])
                s2 = cs2 - np.vstack([pad0, cs2[:-window]])
                cnt = cn - np.vstack([pad0, cn[:-window]])
            with np.errstate(invalid="ignore", divide="ignore"):
                var = np.where(
                    cnt >= window, (s2 - s * s / np.maximum(cnt, 1)) / np.maximum(cnt - 1, 1), np.nan
                )
                out = np.sqrt(np.maximum(var, 0.0))
            self._cache[key] = out.astype(np.float32)
        return self._cache[key]

    # ---------------------------------------------------------------- meta
    def metadata(self) -> dict[str, Any]:
        return {
            "data_version": self.data_version,
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "warmup_start": self.warmup_start.isoformat(),
            "label_end": self.label_end.isoformat(),
            "calendar_days": self.n_dates,
            "window_days": len(self.window_dates),
            "warmup_days": int(np.sum(np.array(self.calendar) < self.start_date)),
            "label_buffer_days": int(np.sum(np.array(self.calendar) > self.end_date)),
            "symbols": self.n_symbols,
            "bars_rows": self.stats.bars_rows,
            "benchmark_symbol": self.benchmark_symbol,
            "market_cap_available": self.market_cap_available,
            "industry_available": self.industry_available,
            "neutralization_availability": {
                "market_cap": "unavailable: warehouse has only current snapshot, no historical free-float market cap",
                "industry": "unavailable: warehouse has only current snapshot, no historical industry classification",
            },
            "st_status": {
                "tri_state": "1=ST true, 0=ST false (covered exchange), -1=unknown",
                "covered_exchanges": ["SZ"],
                "coverage_note": "Historical ST reconstructed from Shenzhen short-name changes only",
            },
            "bar_hygiene": self.stats.bars_hygiene,
        }


def _load_st_matrix(
    panel_calendar: list[dt.date], symbols: list[str], st_status: pl.DataFrame
) -> np.ndarray:
    T, S = len(panel_calendar), len(symbols)
    st = np.full((T, S), -1, dtype=np.int8)
    sym_to_col = {s: j for j, s in enumerate(symbols)}
    # documented historical coverage: Shenzhen exchange only (name-change proxy)
    for j, sym in enumerate(symbols):
        if sym.startswith(("000", "001", "002", "003", "004", "300", "301")):
            st[:, j] = 0
    if st_status is None or st_status.height == 0:
        return st
    cal_np = np.array(panel_calendar, dtype="datetime64[D]")
    intervals: dict[str, list[tuple[dt.date, dt.date]]] = {}
    for row in st_status.select(
        pl.col("symbol").cast(pl.String),
        pl.col("start_date").cast(pl.Date),
        pl.col("end_date").cast(pl.Date),
    ).drop_nulls(["symbol", "start_date"]).to_dicts():
        start = row["start_date"]
        end = row["end_date"] if isinstance(row["end_date"], dt.date) else dt.date(9999, 12, 31)
        intervals.setdefault(row["symbol"], []).append((start, max(start, end)))
    for sym, spans in intervals.items():
        j = sym_to_col.get(sym)
        if j is None:
            continue
        for a, b in spans:
            i0 = int(np.searchsorted(cal_np, np.datetime64(a), side="left"))
            i1 = int(np.searchsorted(cal_np, np.datetime64(b), side="right"))
            if i1 > i0:
                st[i0:i1, j] = 1
    return st


def load_research_panel(
    store: DataStore,
    *,
    start_date: dt.date,
    end_date: dt.date,
    warmup_calendar_days: int = 420,
    label_buffer_calendar_days: int = 120,
    symbols: list[str] | None = None,
    markets: tuple[str, ...] = ("SH", "SZ"),
    boards: tuple[str, ...] = (),
    benchmark_symbol: str = "000905",
    data_version: str | None = None,
) -> ResearchPanel:
    """Load the research panel from the versioned warehouse (read-only)."""
    full_cal_df = store.read_dataset("trade_calendar")
    full_cal = sorted(d for d in full_cal_df["trade_date"].to_list() if d is not None)
    if not full_cal:
        raise BacktestError("trading calendar is unavailable; run `quantlab data sync --datasets reference`")
    warmup_start = start_date - dt.timedelta(days=int(warmup_calendar_days))
    if warmup_start < full_cal[0]:
        warmup_start = full_cal[0]
    label_end = end_date + dt.timedelta(days=int(label_buffer_calendar_days))
    label_end = min(label_end, full_cal[-1])
    calendar = [d for d in full_cal if warmup_start <= d <= label_end]
    window_dates = [d for d in calendar if start_date <= d <= end_date]
    if not window_dates:
        raise BacktestError(f"no trading dates in analysis window {start_date}..{end_date}")

    stock_list = store.read_dataset("stock_list")
    delistings = store.read_dataset("delistings")
    reference = build_reference_universe(stock_list, delistings)
    if reference.height == 0:
        raise BacktestError("reference universe is empty")
    if symbols:
        reference = reference.filter(pl.col("symbol").is_in(sorted(symbols)))
    if markets:
        reference = reference.filter(pl.col("exchange").is_in(sorted(markets)))
    if boards:
        reference = reference.filter(pl.col("board").str.to_lowercase().is_in([b.lower() for b in boards]))
    if reference.height == 0:
        raise BacktestError("universe filter produced an empty reference universe")
    reference = reference.sort("symbol")
    symbols_list = reference["symbol"].to_list()

    bars_raw = store.read_dataset("stock_bars", symbols=symbols_list, start=warmup_start, end=label_end)
    if bars_raw.height == 0:
        raise BacktestError("no stock_bars rows in the requested range")
    adj = store.read_dataset("adj_factors", symbols=symbols_list)
    divs = store.read_dataset("stock_dividends", symbols=symbols_list)
    prepared, hygiene = prepare_bars(
        bars_raw,
        trade_dates=calendar,
        universe=reference.select(
            "symbol",
            pl.col("list_date").cast(pl.Date),
            pl.col("delist_date").cast(pl.Date),
        ),
        adj_factors=adj,
        stock_dividends=divs,
    )
    if prepared.height == 0:
        raise BacktestError("prepared research bars are empty")
    prepared = prepared.with_columns((pl.col("open") * pl.col("signal_factor")).alias("adj_open"))
    # attach index columns and metadata
    date_map = pl.DataFrame({"date": calendar}).with_row_index("_row_idx")
    sym_map = pl.DataFrame({"symbol": symbols_list}).with_row_index("_col_idx")
    prepared = (
        prepared.join(date_map, on="date", how="inner")
        .join(sym_map, on="symbol", how="inner")
        .join(
            reference.select("symbol", "exchange", "board", "list_date", "delist_date", "is_delisted"),
            on="symbol",
            how="left",
        )
        .sort("symbol", "date")
    )
    # ST matrix
    st_status = store.read_dataset("st_status")
    st_mat = _load_st_matrix(calendar, symbols_list, st_status)

    # benchmark index close aligned to calendar
    bm_close = np.full(len(calendar), np.nan, dtype=np.float64)
    if benchmark_symbol:
        idx = store.read_dataset("index_bars", symbols=[benchmark_symbol], start=warmup_start, end=label_end)
        if idx.height:
            imap = {d: i for i, d in enumerate(calendar)}
            for d, c in zip(idx["date"].to_list(), idx["close"].to_list(), strict=True):
                if d in imap and c is not None:
                    bm_close[imap[d]] = float(c)

    stats = PanelLoadStats(
        bars_rows=int(prepared.height),
        stock_symbols=len(symbols_list),
        calendar_days=len(calendar),
        window_days=len(window_dates),
        warmup_days=int(np.sum(np.array(calendar) < start_date)),
        label_buffer_days=int(np.sum(np.array(calendar) > end_date)),
        bars_hygiene=hygiene,
    )
    dv = data_version or store.current_data_version()
    return ResearchPanel(
        store=store,
        data_version=dv,
        start_date=start_date,
        end_date=end_date,
        warmup_start=warmup_start,
        label_end=label_end,
        calendar=calendar,
        window_dates=window_dates,
        symbols=symbols_list,
        bars=prepared,
        reference=reference,
        benchmark_symbol=benchmark_symbol,
        benchmark_close=bm_close,
        st_matrix=st_mat,
        stats=stats,
    )
