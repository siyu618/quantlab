"""Read-only market data accessor for the paper broker and daily pipeline.

All lookups are point-in-time with respect to the requested trading date: bars
are keyed by date, previous close/ADV use only bars strictly before the
execution date, and corporate actions are applied only on their ex-date.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl

from quantlab.paper.util import fnum


class MarketData:
    def __init__(self, store: Any):
        self.store = store
        self._calendar: list[dt.date] | None = None
        self._delistings: dict[str, dict[str, Any]] | None = None
        self._cache: dict[tuple[Any, ...], pl.DataFrame] = {}
        self._frames: dict[str, pl.DataFrame] = {}
        self._bars: pl.DataFrame | None = None
        self._index_bars: pl.DataFrame | None = None
        self._ew_cache: dict[tuple[dt.date, dt.date], tuple[float | None, int]] = {}
        self._prior_cache: dict[tuple[dt.date, int], dict[str, dict[str, float]]] = {}
        self._latest_cache: dict[str, Any] | None = None
        self._industry_maps: dict[str, dict[str, list[tuple[dt.date, str]]]] | None = None
        self._day_cache: dict[dt.date, dict[str, dict[str, Any]]] = {}
        self._index_day_cache: dict[dt.date, dict[str, dict[str, Any]]] = {}

    def prepare_range(self, start: dt.date, end: dt.date) -> None:
        """Load stock bars for a date range once (memory-cheap and fast for replay)."""
        self._bars = self.store.read_dataset("stock_bars", start=start, end=end)
        self._index_bars = self.store.read_dataset("index_bars", start=start, end=end)

    def frame(self, dataset: str) -> pl.DataFrame:
        if dataset not in self._frames:
            self._frames[dataset] = self.store.read_dataset(dataset)
        return self._frames[dataset]

    def ew_market_return(self, prev_day: dt.date, day: dt.date) -> tuple[float | None, int]:
        key = (prev_day, day)
        if key in self._ew_cache:
            return self._ew_cache[key]
        if self._bars is not None:
            a = self._bars.filter(pl.col("date") == prev_day).select(pl.col("symbol"), pl.col("close").alias("c0"))
            b = self._bars.filter(pl.col("date") == day).select(pl.col("symbol"), pl.col("close").alias("c1"))
        else:
            raw = self.store.read_dataset("stock_bars", start=prev_day, end=day)
            a = raw.filter(pl.col("date") == prev_day).select(pl.col("symbol"), pl.col("close").alias("c0"))
            b = raw.filter(pl.col("date") == day).select(pl.col("symbol"), pl.col("close").alias("c1"))
        joined = a.join(b, on="symbol", how="inner").filter((pl.col("c0") > 0) & (pl.col("c1") > 0))
        if joined.height == 0:
            self._ew_cache[key] = (None, 0)
            return self._ew_cache[key]
        r = joined.select((pl.col("c1") / pl.col("c0") - 1.0).mean()).item()
        self._ew_cache[key] = (float(r) if r is not None else 0.0, joined.height)
        return self._ew_cache[key]

    # ------------------------------------------------------------------ calendar
    def calendar(self) -> list[dt.date]:
        if self._calendar is None:
            cal = self.store.read_dataset("trade_calendar")
            if cal.height == 0 or "trade_date" not in cal.columns:
                self._calendar = []
            else:
                self._calendar = sorted(d for d in cal["trade_date"].to_list() if isinstance(d, dt.date))
        return self._calendar

    def is_trading_day(self, day: dt.date) -> bool:
        return day in set(self.calendar())

    def next_trading_day(self, day: dt.date) -> dt.date | None:
        for d in self.calendar():
            if d > day:
                return d
        return None

    def prev_trading_day(self, day: dt.date) -> dt.date | None:
        prev = None
        for d in self.calendar():
            if d < day:
                prev = d
            else:
                break
        return prev

    def trading_days_between(self, start: str | dt.date, end: str | dt.date) -> int:
        s = dt.date.fromisoformat(start) if isinstance(start, str) else start
        e = dt.date.fromisoformat(end) if isinstance(end, str) else end
        return sum(1 for d in self.calendar() if s <= d <= e)

    def trading_days_since(self, entry_date: str | dt.date, current: str | dt.date) -> int:
        s = dt.date.fromisoformat(entry_date) if isinstance(entry_date, str) else entry_date
        e = dt.date.fromisoformat(current) if isinstance(current, str) else current
        return sum(1 for d in self.calendar() if s < d <= e)

    def _window_start(self, day: dt.date, n_days: int) -> dt.date:
        cal = self.calendar()
        prior = [d for d in cal if d < day]
        if len(prior) >= n_days:
            return prior[-n_days]
        return (prior[0] if prior else day) - dt.timedelta(days=n_days)

    # ------------------------------------------------------------------ bars
    def stock_day(self, day: dt.date, symbols: list[str] | None = None) -> dict[str, dict[str, Any]]:
        if self._bars is not None:
            if day not in self._day_cache:
                df = self._bars.filter(pl.col("date") == day)
                self._day_cache[day] = {str(r["symbol"]): r for r in df.to_dicts()} if df.height else {}
            daymap = self._day_cache[day]
            if symbols:
                return {s: daymap[s] for s in symbols if s in daymap}
            return daymap
        key = ("stock_day", day, tuple(sorted(symbols)) if symbols else None)
        if key in self._cache:
            df = self._cache[key]
        else:
            df = self.store.read_dataset("stock_bars", symbols=symbols, start=day, end=day)
            self._cache[key] = df
        if df.height == 0:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for r in df.filter(pl.col("date") == day).to_dicts():
            out[str(r["symbol"])] = r
        return out

    def stock_history(self, symbols: list[str], start: dt.date, end: dt.date) -> pl.DataFrame:
        if not symbols:
            return pl.DataFrame()
        key = ("stock_hist", tuple(sorted(symbols)), start, end)
        if key not in self._cache:
            if self._bars is not None:
                self._cache[key] = self._bars.filter(
                    pl.col("date").is_between(start, end) & pl.col("symbol").is_in(symbols)
                )
            else:
                self._cache[key] = self.store.read_dataset("stock_bars", symbols=symbols, start=start, end=end)
        return self._cache[key]

    def prior_stats(self, symbols: list[str], day: dt.date, *, window: int = 20) -> dict[str, dict[str, float]]:
        """Per-symbol previous close, prior-day volume/amount and ADV20 strictly before ``day``."""
        if not symbols:
            return {}
        if self._bars is not None:
            key = (day, window)
            cached = self._prior_cache.get(key)
            if cached is None:
                hist = self._bars.filter(pl.col("date") < day)
                out_all: dict[str, dict[str, float]] = {}
                if hist.height:
                    agg = (
                        hist.sort(["symbol", "date"])
                        .group_by("symbol", maintain_order=True)
                        .agg([
                            pl.col("close").last().alias("prev_close"),
                            pl.col("open").last().alias("prev_open"),
                            pl.col("volume").last().alias("prev_volume"),
                            pl.col("amount").last().alias("prev_amount"),
                            pl.col("volume").tail(window).mean().alias("adv20_volume"),
                            pl.col("amount").tail(window).mean().alias("adv20_amount"),
                            pl.len().alias("n_history_bars"),
                        ])
                    )
                    for r in agg.to_dicts():
                        out_all[str(r["symbol"])] = {
                            "prev_close": fnum(r["prev_close"]), "prev_open": fnum(r["prev_open"]),
                            "prev_volume": fnum(r["prev_volume"]), "prev_amount": fnum(r["prev_amount"]),
                            "adv20_volume": fnum(r["adv20_volume"]), "adv20_amount": fnum(r["adv20_amount"]),
                            "n_history_bars": int(r["n_history_bars"]),
                        }
                self._prior_cache[key] = out_all
            return {s: self._prior_cache[key][s] for s in symbols if s in self._prior_cache[key]}
        start = self._window_start(day, window + 2)
        end = day - dt.timedelta(days=1)
        hist = self.stock_history(symbols, start, end)
        out: dict[str, dict[str, float]] = {}
        if hist.height == 0:
            return out
        for sym in symbols:
            sub = hist.filter(pl.col("symbol") == sym).sort("date")
            if sub.height == 0:
                continue
            closes = sub["close"].to_list()
            opens = sub["open"].to_list()
            vols = sub["volume"].to_list()
            amts = sub["amount"].to_list()
            last_close = fnum(closes[-1])
            last_open = fnum(opens[-1])
            n = min(window, len(vols))
            out[sym] = {
                "prev_close": last_close,
                "prev_open": last_open,
                "prev_volume": fnum(vols[-1]),
                "prev_amount": fnum(amts[-1]),
                "adv20_volume": sum(fnum(v) for v in vols[-n:]) / max(n, 1),
                "adv20_amount": sum(fnum(a) for a in amts[-n:]) / max(n, 1),
                "n_history_bars": len(vols),
            }
        return out

    def last_valid_close(self, symbol: str, on_or_before: dt.date, *, lookback_days: int = 30) -> tuple[float | None, str | None]:
        start = on_or_before - dt.timedelta(days=lookback_days)
        df = self.store.read_dataset("stock_bars", symbols=[symbol], start=start, end=on_or_before)
        if df.height == 0:
            return None, None
        sub = df.sort("date")
        row = sub.tail(1).to_dicts()[0]
        return fnum(row["close"]), row["date"].isoformat() if isinstance(row["date"], dt.date) else str(row["date"])[:10]

    def index_day(self, day: dt.date, symbols: list[str] | None = None) -> dict[str, dict[str, Any]]:
        if self._index_bars is not None:
            if day not in self._index_day_cache:
                df = self._index_bars.filter(pl.col("date") == day)
                self._index_day_cache[day] = {str(r["symbol"]): r for r in df.to_dicts()} if df.height else {}
            daymap = self._index_day_cache[day]
            if symbols:
                return {s: daymap[s] for s in symbols if s in daymap}
            return daymap
        key = ("index_day", day, tuple(sorted(symbols)) if symbols else None)
        if key in self._cache:
            df = self._cache[key]
        else:
            df = self.store.read_dataset("index_bars", symbols=symbols, start=day, end=day)
            self._cache[key] = df
        if df.height == 0:
            return {}
        return {str(r["symbol"]): r for r in df.filter(pl.col("date") == day).to_dicts()}

    def index_history(self, symbol: str, start: dt.date, end: dt.date) -> pl.DataFrame:
        key = ("index_hist", symbol, start, end)
        if key not in self._cache:
            if self._index_bars is not None:
                self._cache[key] = self._index_bars.filter(
                    (pl.col("symbol") == symbol) & pl.col("date").is_between(start, end)
                ).sort("date")
            else:
                self._cache[key] = self.store.read_dataset("index_bars", symbols=[symbol], start=start, end=end).sort("date")
        return self._cache[key]

    def index_close(self, symbol: str, day: dt.date) -> float | None:
        df = self.index_history(symbol, day, day)
        if df.height == 0:
            return None
        return fnum(df["close"].to_list()[-1])

    # ------------------------------------------------------------------ status / actions
    def dividends_on(self, day: dt.date) -> list[dict[str, Any]]:
        df = self.frame("stock_dividends").filter(pl.col("ex_date") == day)
        if df.height == 0:
            return []
        return df.filter(pl.col("ex_date") == day).to_dicts()

    def adj_factors(self, symbols: list[str], start: dt.date, end: dt.date) -> pl.DataFrame:
        if not symbols:
            return pl.DataFrame()
        return self.store.read_dataset("adj_factors", symbols=symbols, start=start, end=end)

    def delistings_map(self) -> dict[str, dict[str, Any]]:
        if self._delistings is None:
            df = self.frame("delistings")
            self._delistings = {}
            if df.height:
                for r in df.to_dicts():
                    d = r.get("delist_date")
                    self._delistings[str(r["symbol"])] = {
                        "list_date": r.get("list_date"),
                        "delist_date": d.isoformat() if isinstance(d, dt.date) else (str(d)[:10] if d else None),
                        "name": r.get("name"),
                    }
        return self._delistings

    def delisting_status(self, symbol: str, day: dt.date) -> str:
        info = self.delistings_map().get(symbol)
        if not info or not info.get("delist_date"):
            return "LISTED"
        dd = dt.date.fromisoformat(info["delist_date"][:10]) if isinstance(info["delist_date"], str) else info["delist_date"]
        return "DELISTED" if day >= dd else "LISTED"

    def suspension_status(self, symbol: str, day: dt.date, *, has_bar: bool = True) -> str:
        df = self.frame("suspensions")
        if df.height and {"symbol", "suspend_start"} <= set(df.columns):
            sub = df.filter(pl.col("symbol") == symbol)
            for r in sub.to_dicts():
                ss = r.get("suspend_start")
                se = r.get("suspend_end")
                resume = r.get("resume_date")
                ss_d = ss if isinstance(ss, dt.date) else (dt.date.fromisoformat(str(ss)[:10]) if ss else None)
                se_d = se if isinstance(se, dt.date) else (dt.date.fromisoformat(str(se)[:10]) if se else None)
                re_d = resume if isinstance(resume, dt.date) else (dt.date.fromisoformat(str(resume)[:10]) if resume else None)
                if ss_d is not None and ss_d <= day:
                    if se_d is not None and day <= se_d:
                        return "SUSPENDED"
                    if se_d is None and re_d is not None and day < re_d:
                        return "SUSPENDED"
                    if se_d is None and re_d is None:
                        return "SUSPENDED"
        if not has_bar:
            return "UNKNOWN"
        return "TRADING"

    def st_status(self, symbol: str, day: dt.date) -> bool | None:
        """Tri-state ST: True/False when covered, None when unknown."""
        df = self.frame("st_status")
        if df.height == 0 or "symbol" not in df.columns:
            return None
        sub = df.filter(pl.col("symbol") == symbol)
        covered = False
        for r in sub.to_dicts():
            s = r.get("start_date")
            e = r.get("end_date")
            sd = s if isinstance(s, dt.date) else (dt.date.fromisoformat(str(s)[:10]) if s else None)
            ed = e if isinstance(e, dt.date) else (dt.date.fromisoformat(str(e)[:10]) if e else None)
            if sd is None:
                continue
            covered = True
            if sd <= day and (ed is None or day <= ed):
                return True
        # presence of the symbol row means covered; absence unknown in research mode
        return False if covered else None

    def industry(self, symbol: str, day: dt.date) -> str | None:
        import bisect

        if self._industry_maps is None:
            self._industry_maps = {}
            for ds, date_col in (("industry_csrc", "date"), ("industry_sw", "effective_date")):
                df = self.frame(ds)
                m: dict[str, list[tuple[dt.date, str]]] = {}
                if df.height and "symbol" in df.columns:
                    for r in df.select("symbol", date_col, "industry_name").drop_nulls().to_dicts():
                        d = r.get(date_col)
                        if isinstance(d, dt.date):
                            m.setdefault(str(r["symbol"]), []).append((d, str(r["industry_name"])))
                for sym in m:
                    m[sym].sort(key=lambda x: x[0])
                self._industry_maps[ds] = m
        for ds in ("industry_csrc", "industry_sw"):
            rows = self._industry_maps.get(ds, {}).get(symbol)
            if rows:
                dates = [r[0] for r in rows]
                idx = bisect.bisect_right(dates, day) - 1
                if idx >= 0:
                    return rows[idx][1]
        return None

    def float_cap(self, symbol: str, day: dt.date) -> float | None:
        df = self.frame("float_shares_daily").filter((pl.col("symbol") == symbol) & (pl.col("date") == day))
        if df.height:
            return fnum(df["float_shares"].to_list()[0])
        return None

    def reset_caches(self) -> None:
        """Clear in-memory caches after an incremental warehouse update."""
        self._calendar = None
        self._delistings = None
        self._cache = {}
        self._frames = {}
        self._bars = None
        self._index_bars = None
        self._ew_cache = {}
        self._prior_cache = {}
        self._latest_cache = None
        self._industry_maps = None
        self._day_cache = {}
        self._index_day_cache = {}

    def latest_dates(self) -> dict[str, Any]:
        if self._latest_cache is not None:
            return dict(self._latest_cache)
        out: dict[str, Any] = {}
        for ds, col in (("stock_bars", "date"), ("index_bars", "date"), ("trade_calendar", "trade_date"), ("stock_dividends", "ex_date")):
            try:
                if ds == "stock_bars" and self._bars is not None:
                    df = self._bars
                elif ds == "index_bars" and self._index_bars is not None:
                    df = self._index_bars
                else:
                    df = self.store.read_dataset(ds)
                if df.height and col in df.columns:
                    m = df[col].max()
                    out[ds] = m.isoformat() if isinstance(m, dt.date) else str(m)[:10]
                else:
                    out[ds] = None
            except Exception:  # noqa: BLE001
                out[ds] = None
        self._latest_cache = dict(out)
        return out
