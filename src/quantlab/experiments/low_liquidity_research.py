"""Phase 3.2 vectorised cross-sectional research analytics.

Implements the research layer for:
* Experiment 2 — double-sort (5x5 / 10x10) theoretical group returns using
  rebalance-to-rebalance adjusted-open returns on the same PIT universe;
* Experiment 3 — daily cross-sectional neutralisation regressions (OLS /
  rank-OLS / Huber IRLS), IC diagnostics with Newey-West HAC inference,
  decile/extreme group returns, collinearity (VIF) and Fama-MacBeth
  incremental predictive regressions.

All inputs are loaded once from the versioned warehouse through DataPortal
(prepared bars + PIT share capital, float shares, industry snapshots, ST /
suspension history).  Nothing is back-filled from current snapshots and no
full-sample statistics enter factor preprocessing or neutralisation: every
regression / rank transform is per date.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.data.portal import DataPortal
from quantlab.errors import BacktestError
from quantlab.factors.compute import compute_factor_panel
from quantlab.factors.registry import factor_spec
from quantlab.portfolio.data import prepare_bars
from quantlab.storage.store import DataStore
from quantlab.universe.calendar import TradingCalendar


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def _write_parquet(path: Path, rows: list[dict[str, Any]] | pl.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = (
        rows
        if isinstance(rows, pl.DataFrame)
        else pl.DataFrame(rows, infer_schema_length=None)
    )
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.write_parquet(tmp)
    tmp.replace(path)


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if np.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


# ----------------------------------------------------------------- stats helpers
def newey_west_tstat(series: np.ndarray, lag: int) -> dict[str, float]:
    """Newey-West HAC t-stat for the mean of a time series."""
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 3:
        return {"mean": float(x.mean()) if n else float("nan"), "t": float("nan"),
                "se": float("nan"), "n": n, "lag": int(lag)}
    mu = float(x.mean())
    u = x - mu
    gamma0 = float(np.dot(u, u) / n)
    var = gamma0
    max_lag = min(int(lag), n - 1)
    for lag_i in range(1, max_lag + 1):
        w = 1.0 - lag_i / (max_lag + 1.0)
        gl = float(np.dot(u[lag_i:], u[:-lag_i]) / n)
        var += 2.0 * w * gl
    se = float(np.sqrt(max(var, 0.0) / n))
    t = mu / se if se > 0 else float("nan")
    return {"mean": mu, "t": t, "se": se, "n": n, "lag": int(lag)}


def _mean_ci_t(series: np.ndarray) -> dict[str, float]:
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    if len(x) < 2:
        return {"mean": float(x.mean()) if len(x) else float("nan"), "t": float("nan")}
    sd = float(np.std(x, ddof=1))
    t = float(np.mean(x) / (sd / np.sqrt(len(x)))) if sd > 0 else float("nan")
    return {"mean": float(x.mean()), "std": sd, "t": t, "n": int(len(x))}


def _block_bootstrap_t(series: np.ndarray, *, block: int = 20, n_boot: int = 500, seed: int = 0) -> dict[str, float]:
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < block * 2:
        return {"t": float("nan"), "p_two_sided": float("nan")}
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block))
    starts = np.arange(0, max(1, n - block))
    means = []
    obs = float(x.mean())
    for _ in range(n_boot):
        s = rng.choice(starts, size=n_blocks, replace=True)
        sample = np.concatenate([x[i : i + block] for i in s])[:n]
        means.append(float(sample.mean()))
    arr = np.asarray(means)
    se = float(np.std(arr, ddof=1))
    t = obs / se if se > 0 else float("nan")
    p = 2.0 * min(float((arr <= 0).mean()), float((arr >= 0).mean()))
    return {"t": t, "p_two_sided": min(1.0, p), "boot_se": se, "n_boot": n_boot, "block": block}


# ------------------------------------------------------------------- panel
@dataclass
class LLResearchPanel:
    store: DataStore
    data_version: str
    start_date: dt.date
    end_date: dt.date
    calendar: list[dt.date]  # warmup..label_end
    window_dates: list[dt.date]
    symbols: list[str]
    exchange: list[str]
    board: list[str]
    list_date_ord: np.ndarray
    delist_date_ord: np.ndarray
    adj_close: np.ndarray  # [n_days, n_syms]
    adj_open: np.ndarray
    close: np.ndarray
    amount: np.ndarray
    volume: np.ndarray
    valid: np.ndarray  # valid bar
    tradable: np.ndarray  # valid & volume > 0
    st_legacy: np.ndarray
    st_bao: np.ndarray
    st_known_legacy: np.ndarray  # [n_syms] static coverage
    st_known_bao: np.ndarray
    industry_code: np.ndarray  # [n_days, n_syms] int16 (0 = unknown)
    industry_labels: list[str]
    date_to_row: dict[dt.date, int]
    reference: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def n_days(self) -> int:
        return len(self.calendar)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    def date_row(self, d: dt.date) -> int | None:
        return self.date_to_row.get(d)

    def eligibility(
        self,
        *,
        st_source: str = "legacy",
        min_listing_days: int = 250,
        exclude_st: bool = True,
        require_tradable: bool = True,
    ) -> np.ndarray:
        """PIT eligibility [n_days, n_syms]: SH+SZ, listed, not delisted, bar present."""
        cal_ord = np.array([d.toordinal() for d in self.calendar], dtype=np.int64)
        # listing_days per day/symbol: calendar index of the listing date
        cal_ord_list = [d.toordinal() for d in self.calendar]
        listing_pos = np.array(
            [
                bisect.bisect_left(cal_ord_list, int(d)) if int(d) < 10**9 else 10**9
                for d in self.list_date_ord
            ],
            dtype=np.int64,
        )
        day_ord = cal_ord[:, None]
        # Match the engine's PIT selection boundaries: a signal on row r is
        # executed at the next trading row r+1, so delisting is excluded at the
        # execution date and ST is checked on both the signal and execution
        # dates; listing-day age is sig_list_pos - list_pos (inclusive of the
        # signal day), i.e. day_idx + 1 - listing_pos.
        day_idx = np.arange(self.n_days, dtype=np.int64)
        exec_ord = cal_ord[np.minimum(day_idx + 1, self.n_days - 1)][:, None]
        listed = (self.list_date_ord[None, :] <= day_ord) & (self.list_date_ord[None, :] < 10**9)
        delisted = (self.delist_date_ord[None, :] <= exec_ord)
        mask = self.tradable if require_tradable else self.valid
        mask = mask & listed & (~delisted)
        if min_listing_days > 0:
            age = (day_idx[:, None] + 1) - listing_pos[None, :]
            mask &= age >= int(min_listing_days)
        if exclude_st:
            if st_source == "legacy":
                st_true = self.st_legacy
                unknown = ~self.st_known_legacy[None, :]
            elif st_source == "bao":
                st_true = self.st_bao
                unknown = ~self.st_known_bao[None, :]
            elif st_source == "merged":
                st_true = self.st_legacy | self.st_bao
                unknown = ~(self.st_known_legacy | self.st_known_bao)[None, :]
            else:
                raise ValueError(f"unknown st_source {st_source!r}")
            if st_true.shape[0] > 1:
                st_eff = st_true.copy()
                st_eff[:-1] |= st_true[1:]
            else:
                st_eff = st_true
            mask &= ~st_eff
            # research mode keeps unknown ST (only SH/BJ legacy); strict mode would exclude
            _ = unknown
        return mask

    def factor_dense(
        self,
        factor: str,
        *,
        window_mode: str = "trading_days",
        max_calendar_span: int | None = None,
        reference: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> np.ndarray:
        """Compute a registered factor and pivot to [n_days, n_syms] float32."""
        prepared = self.reference.get("prepared")
        if prepared is None:
            raise BacktestError("panel prepared bars missing")
        spec = factor_spec(factor)
        panel = compute_factor_panel(
            prepared,
            factor,
            spec.window,
            window_mode=window_mode,
            max_calendar_span=max_calendar_span,
            calendar=self.calendar,
            reference=reference if reference is not None else self.reference,
            parameters=parameters,
        )
        out = np.full((self.n_days, self.n_syms), np.nan, dtype=np.float32)
        if panel.height == 0:
            return out
        date_map = pl.DataFrame(
            {"date": self.calendar, "row": np.arange(self.n_days, dtype=np.int64)}
        )
        sym_map = pl.DataFrame(
            {"symbol": self.symbols, "col": np.arange(self.n_syms, dtype=np.int64)}
        )
        j = (
            panel.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            )
            .join(date_map, on="date", how="inner")
            .join(sym_map, on="symbol", how="inner")
        )
        if j.height:
            out[j["row"].to_numpy(), j["col"].to_numpy()] = j["factor_value"].to_numpy()
        return out


def load_research_panel(
    store: DataStore,
    *,
    start_date: dt.date,
    end_date: dt.date,
    warmup_calendar_days: int = 400,
    label_buffer_days: int = 40,
    symbols_filter: tuple[str, ...] = (),
    progress: Any = None,
    float_shares_overlay: pl.DataFrame | None = None,
) -> LLResearchPanel:
    def log(msg: str) -> None:
        if progress is not None:
            progress(msg)

    portal = DataPortal(store)
    warmup_start = start_date - dt.timedelta(days=int(warmup_calendar_days))
    label_end = end_date + dt.timedelta(days=int(label_buffer_days))
    log("loading calendar & reference")
    cal_frame = portal.calendar(warmup_start, label_end)
    calendar = sorted(d for d in cal_frame["trade_date"].to_list() if d is not None)
    if not calendar:
        raise BacktestError("no trading calendar in research window")
    stock_list, delistings, universe = portal.reference()
    if symbols_filter:
        universe = universe.filter(pl.col("symbol").is_in(list(symbols_filter)))
    # SH+SZ by default (Phase 3.1 investable universe)
    if "exchange" in universe.columns:
        universe = universe.filter(pl.col("exchange").cast(pl.String).str.to_uppercase().is_in(["SH", "SZ"]))
    universe = universe.sort("symbol")
    symbols = universe["symbol"].to_list()
    exchanges = [str(x).upper() if x is not None else "UNKNOWN" for x in universe["exchange"].to_list()]
    boards = [str(x or "") for x in universe["board"].to_list()]
    list_dates = universe["list_date"].to_list()
    delist_dates = universe["delist_date"].to_list()
    BIG = 10**9
    list_ord = np.array([d.toordinal() if isinstance(d, dt.date) else BIG for d in list_dates], dtype=np.int64)
    delist_ord = np.array([d.toordinal() if isinstance(d, dt.date) else BIG for d in delist_dates], dtype=np.int64)
    log(f"loading bars for {len(symbols)} symbols {warmup_start}..{label_end}")
    bars = portal.bars(symbols, warmup_start, label_end)
    adj = portal.adj_factors(symbols, label_end)
    divs = portal.stock_dividends(symbols, label_end)
    notes: list[str] = []
    prepared, prep_stats = prepare_bars(
        bars,
        trade_dates=calendar,
        universe=universe,
        adj_factors=adj,
        stock_dividends=divs,
        notes=notes,
    )
    n_days = len(calendar)
    n_syms = len(symbols)
    date_map = pl.DataFrame({"date": calendar, "row": np.arange(n_days, dtype=np.int64)})
    sym_map = pl.DataFrame({"symbol": symbols, "col": np.arange(n_syms, dtype=np.int64)})
    j = (
        prepared.select(
            "symbol",
            "date",
            "open",
            "close",
            "volume",
            "amount",
            "adj_close",
            "tradable",
        )
        .with_columns((pl.col("open") * pl.col("adj_close") / pl.col("close")).alias("adj_open"))
        .join(date_map, on="date", how="inner")
        .join(sym_map, on="symbol", how="inner")
    )
    rows = j["row"].to_numpy().astype(np.int64)
    cols = j["col"].to_numpy().astype(np.int64)
    adj_close = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    adj_open = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    close = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    amount = np.zeros((n_days, n_syms), dtype=np.float64)
    volume = np.zeros((n_days, n_syms), dtype=np.float64)
    valid = np.zeros((n_days, n_syms), dtype=bool)
    tradable = np.zeros((n_days, n_syms), dtype=bool)
    adj_close[rows, cols] = j["adj_close"].to_numpy().astype(np.float64)
    adj_open[rows, cols] = j["adj_open"].to_numpy().astype(np.float64)
    close[rows, cols] = j["close"].to_numpy().astype(np.float64)
    amount[rows, cols] = j["amount"].to_numpy().astype(np.float64)
    volume[rows, cols] = j["volume"].to_numpy().astype(np.float64)
    valid[rows, cols] = True
    tradable[rows, cols] = j["tradable"].to_numpy().astype(bool)
    # ------------------------------------------------------------ ST history
    def _intervals_dense(frame: pl.DataFrame, event_type: str | None = None) -> np.ndarray:
        out = np.zeros((n_days, n_syms), dtype=bool)
        if frame is None or frame.height == 0:
            return out
        df = frame
        if event_type is not None and "event_type" in df.columns:
            df = df.filter(pl.col("event_type").cast(pl.String) == event_type)
        if not {"symbol", "start_date", "end_date"} <= set(df.columns):
            return out
        cal_ord = np.array([d.toordinal() for d in calendar], dtype=np.int64)
        for rec in df.select("symbol", "start_date", "end_date").to_dicts():
            c = sym_map_idx.get(str(rec["symbol"]))
            if c is None:
                continue
            a = rec["start_date"]
            b = rec["end_date"]
            if not isinstance(a, dt.date):
                continue
            lo_ord = a.toordinal()
            hi_ord = b.toordinal() if isinstance(b, dt.date) else 10**9
            lo = int(np.searchsorted(cal_ord, lo_ord, side="left"))
            hi = int(np.searchsorted(cal_ord, hi_ord, side="right"))
            if hi > lo:
                out[lo:hi, c] = True
        return out

    sym_map_idx = {s: i for i, s in enumerate(symbols)}
    st_status = portal.st_status()
    st_legacy = _intervals_dense(st_status)
    tsh = portal.trading_status_history(symbols)
    st_bao = _intervals_dense(tsh, "st")
    legacy_st_symbols = set(st_status["symbol"].to_list()) if st_status is not None and st_status.height and "symbol" in st_status.columns else set()
    st_known_legacy = np.array(
        [(ex in ("SZ",)) or (s in legacy_st_symbols) for s, ex in zip(symbols, exchanges, strict=True)],
        dtype=bool,
    )
    # BaoStock coverage is per symbol (coverage marker rows and/or ST intervals
    # exist for successfully queried symbols; failed symbols stay unknown).
    bao_known_symbols = (
        set(tsh["symbol"].cast(pl.String).to_list())
        if tsh is not None and tsh.height and "symbol" in tsh.columns
        else set()
    )
    st_known_bao = np.array([s in bao_known_symbols for s in symbols], dtype=bool)
    # ------------------------------------------------------- industry (CSRC)
    ind = portal.industry_csrc()
    industry_code = np.zeros((n_days, n_syms), dtype=np.int16)
    labels: list[str] = [""]
    if ind is not None and ind.height > 0:
        ind_df = ind.select(
            pl.col("symbol").cast(pl.String),
            pl.col("date").cast(pl.Date),
            pl.col("industry_code").cast(pl.String),
        ).drop_nulls(["symbol", "date", "industry_code"]).filter(pl.col("symbol").is_in(symbols))
        uniq = sorted(set(ind_df["industry_code"].to_list()))
        code_map = {c: i + 1 for i, c in enumerate(uniq)}
        labels = [""] + uniq
        by_date: dict[dt.date, tuple[np.ndarray, np.ndarray]] = {}
        for d, sub in ind_df.partition_by("date", as_dict=True).items():
            dd = d[0] if isinstance(d, tuple) else d
            cols_arr = np.array([sym_map_idx[s] for s in sub["symbol"].to_list() if s in sym_map_idx], dtype=np.int64)
            codes_arr = np.array([code_map[c] for c in sub["industry_code"].to_list() if c in code_map], dtype=np.int16)
            if len(cols_arr) == len(codes_arr):
                by_date[dd] = (cols_arr, codes_arr)
        cur = np.zeros(n_syms, dtype=np.int16)
        snap_dates = sorted(by_date.keys())
        sp = 0
        for i, d in enumerate(calendar):
            while sp < len(snap_dates) and snap_dates[sp] <= d:
                ca, cb = by_date[snap_dates[sp]]
                cur[ca] = cb
                sp += 1
            industry_code[i] = cur
    # ---------------------------------------------------------- share refs
    log("loading PIT share capital / float shares")
    share_cap = portal.share_capital(symbols)
    fsd = portal.float_shares_daily(symbols, warmup_start, label_end)
    if float_shares_overlay is not None and getattr(float_shares_overlay, "height", 0):
        from quantlab.data.remediation import merge_float_overlay

        fsd = merge_float_overlay(fsd, float_shares_overlay)
    reference = {
        "prepared": prepared,
        "share_capital": share_cap,
        "float_shares_daily": fsd,
        "list_dates": universe.select("symbol", "list_date"),
        "calendar": calendar,
        "industry_csrc": ind,
    }
    window_dates = [d for d in calendar if start_date <= d <= end_date]
    panel = LLResearchPanel(
        store=store,
        data_version=store.compute_data_version(record=False),
        start_date=start_date,
        end_date=end_date,
        calendar=calendar,
        window_dates=window_dates,
        symbols=symbols,
        exchange=exchanges,
        board=boards,
        list_date_ord=list_ord,
        delist_date_ord=delist_ord,
        adj_close=adj_close,
        adj_open=adj_open,
        close=close,
        amount=amount,
        volume=volume,
        valid=valid,
        tradable=tradable,
        st_legacy=st_legacy,
        st_bao=st_bao,
        st_known_legacy=st_known_legacy,
        st_known_bao=st_known_bao,
        industry_code=industry_code,
        industry_labels=labels,
        date_to_row={d: i for i, d in enumerate(calendar)},
        reference=reference,
        stats={
            "n_days": n_days,
            "n_symbols": n_syms,
            "warmup_start": str(warmup_start),
            "label_end": str(label_end),
            "prep_stats": {k: v for k, v in prep_stats.items() if not isinstance(v, list)},
            "share_capital_rows": int(share_cap.height),
            "float_shares_daily_rows": int(fsd.height),
            "industry_rows": int(ind.height) if ind is not None and ind.height else 0,
            "st_legacy_rows": int(st_status.height) if st_status is not None else 0,
            "st_bao_events": int(tsh.height) if tsh is not None else 0,
        },
    )
    return panel


# ------------------------------------------------------------ forward returns
def execution_aware_forward_returns(panel: LLResearchPanel, horizon: int) -> np.ndarray:
    """Next-open entry -> close at t+h (marked at last valid close on gaps).

    Returns [n_days, n_syms] float32; NaN when no valid entry or no exit price
    within the horizon.
    """
    n_days, n_syms = panel.n_days, panel.n_syms
    out = np.full((n_days, n_syms), np.nan, dtype=np.float32)
    if n_days <= horizon + 1:
        return out
    adj_o = panel.adj_open
    adj_c = panel.adj_close
    valid = panel.valid
    tradable = panel.tradable
    entry_ok = np.zeros((n_days, n_syms), dtype=bool)
    entry_price = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    entry_ok[:-1] = valid[1:] & tradable[1:] & np.isfinite(adj_o[1:]) & (adj_o[1:] > 0)
    entry_price[:-1] = adj_o[1:]
    exit_price = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    # scan backward from t+h to t+1; first valid close encountered backwards is
    # the latest available close within the horizon (mark at last close / target).
    for k in range(horizon, 0, -1):
        src_v = np.zeros((n_days, n_syms), dtype=bool)
        src_p = np.full((n_days, n_syms), np.nan, dtype=np.float64)
        src_v[:-k] = valid[k:] & np.isfinite(adj_c[k:]) & (adj_c[k:] > 0)
        src_p[:-k] = adj_c[k:]
        fill = src_v & ~np.isfinite(exit_price)
        exit_price[fill] = src_p[fill]
    ok = entry_ok & np.isfinite(exit_price)
    out[ok] = ((exit_price[ok] / entry_price[ok]) - 1.0).astype(np.float32)
    return out


# ----------------------------------------------------- Experiment 2 theoretical
def weekly_rebalance_pairs(panel: LLResearchPanel, start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    cal = TradingCalendar(tuple(panel.calendar))
    pairs = cal.rebalance_execution_dates(start=start, end=end, frequency="weekly")
    out = []
    for exec_d, prev in pairs:
        if prev is None:
            continue
        out.append((exec_d, prev))  # (execution date, signal date)
    return out


def _period_returns(
    panel: LLResearchPanel,
    exec_rows: list[int],
    cols: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Equal-weight gross return per rebalance period for given columns.

    Returns (period_return [n_periods], effective_n [n_periods]).  Entry at
    exec date adjusted open (requires tradable); exit at next exec date
    adjusted open, falling back to the last valid adjusted close before exit.
    """
    n_p = len(exec_rows) - 1
    rets = np.zeros(n_p, dtype=np.float64)
    counts = np.zeros(n_p, dtype=np.int64)
    if not len(cols):
        return rets, counts
    adj_o = panel.adj_open
    adj_c = panel.adj_close
    valid = panel.valid
    tradable = panel.tradable
    for p in range(n_p):
        r0 = exec_rows[p]
        r1 = exec_rows[p + 1]
        entry_ok = (
            tradable[r0, cols]
            & np.isfinite(adj_o[r0, cols])
            & (adj_o[r0, cols] > 0)
        )
        c_ok = cols[entry_ok]
        if len(c_ok) == 0:
            continue
        entry = adj_o[r0, c_ok]
        exit_v = (adj_o[r1, c_ok] > 0) & np.isfinite(adj_o[r1, c_ok]) & tradable[r1, c_ok]
        exit_p = np.where(exit_v, adj_o[r1, c_ok], np.nan)
        # fallback: last valid close in [r0, r1-1]
        if not exit_v.all():
            missing = np.flatnonzero(~exit_v)
            for j in missing:
                col = c_ok[j]
                seg_v = valid[r0:r1, col] & np.isfinite(adj_c[r0:r1, col]) & (adj_c[r0:r1, col] > 0)
                idx = np.flatnonzero(seg_v)
                if idx.size:
                    exit_p[j] = adj_c[r0 + idx[-1], col]
        ok = np.isfinite(exit_p) & (exit_p > 0)
        if ok.any():
            rets[p] = float(np.mean(exit_p[ok] / entry[ok] - 1.0))
            counts[p] = int(ok.sum())
    return rets, counts


def run_exp2_theoretical(
    panel: LLResearchPanel,
    *,
    sort_pairs: list[dict[str, Any]],
    buckets: list[int],
    out_dir: Path,
) -> dict[str, Any]:
    """Double-sort theoretical group returns (gross + estimated-cost)."""
    pairs = weekly_rebalance_pairs(panel, panel.start_date, panel.end_date)
    exec_dates = [p[0] for p in pairs]
    exec_rows = [panel.date_row(d) for d in exec_dates]
    if any(r is None for r in exec_rows):
        raise BacktestError("execution date missing from calendar")
    exec_rows_i = [int(r) for r in exec_rows]  # type: ignore[arg-type]
    # factor panels (daily dense; restrict to needed factors)
    needed = sorted({s["primary"] for s in sort_pairs} | {s["secondary"] for s in sort_pairs})
    factors: dict[str, np.ndarray] = {}
    for f in needed:
        factors[f] = panel.factor_dense(
            f, window_mode="trading_days", max_calendar_span=None
        )
    elig = panel.eligibility(st_source="legacy")  # baseline Phase 3.1 universe
    sig_rows = [panel.date_row(p[1]) for p in pairs]
    # trade cost assumption for theoretical net (documented approximation)
    round_trip_cost = 0.0003 * 2 + 0.0005 + 0.00001 * 2 + 0.0005 * 2
    rows_out: list[dict[str, Any]] = []
    yearly_rows: list[dict[str, Any]] = []
    navs_out: dict[str, dict[str, list[float]]] = {}
    for pair in sort_pairs:
        pid = str(pair["id"])
        f1 = factors[pair["primary"]]
        f2 = factors[pair["secondary"]]
        for B in buckets:
            group_navs: dict[tuple[int, int], list[float]] = {}
            group_dates: list[str] = []
            for bi in range(1, B + 1):
                for bj in range(1, B + 1):
                    group_navs[(bi, bj)] = [1.0]
            prev_sets: dict[tuple[int, int], set[int]] = {}
            turnover_rec: dict[tuple[int, int], list[float]] = {}
            names_rec: dict[tuple[int, int], list[int]] = {}
            priced_rec: dict[tuple[int, int], list[int]] = {}
            for pi in range(len(exec_rows_i) - 1):
                sr = sig_rows[pi]
                if sr is None:
                    continue
                ok = (
                    elig[sr]
                    & np.isfinite(f1[sr])
                    & np.isfinite(f2[sr])
                )
                cols = np.flatnonzero(ok)
                if len(cols) == 0:
                    continue
                v1 = f1[sr, cols].astype(np.float64)
                v2 = f2[sr, cols].astype(np.float64)
                # equal-count buckets 1..B (ascending)
                o1 = np.lexsort((cols, v1))
                o2 = np.lexsort((cols, v2))
                b1 = np.empty(len(cols), dtype=np.int32)
                b2 = np.empty(len(cols), dtype=np.int32)
                rk = np.arange(len(cols))
                b1[o1] = np.minimum(rk * B // len(cols), B - 1) + 1
                b2[o2] = np.minimum(rk * B // len(cols), B - 1) + 1
                r0 = exec_rows_i[pi]
                r1 = exec_rows_i[pi + 1]
                # per-stock returns over this period
                stock_ret = _stock_period_returns(panel, r0, r1, cols)
                for bi in range(1, B + 1):
                    for bj in range(1, B + 1):
                        cell = (b1 == bi) & (b2 == bj)
                        cell_cols = cols[cell]
                        ret_cell = stock_ret[cell]
                        good = np.isfinite(ret_cell)
                        gr = float(np.mean(ret_cell[good])) if good.any() else 0.0
                        key = (bi, bj)
                        group_navs[key].append(group_navs[key][-1] * (1.0 + gr))
                        names_rec.setdefault(key, []).append(int(len(cell_cols)))
                        priced_rec.setdefault(key, []).append(int(good.sum()))
                        cur_set = set(int(c) for c in cell_cols)
                        if key in prev_sets and prev_sets[key]:
                            prev_set = prev_sets[key]
                            overlap = len(cur_set & prev_set)
                            # equal-weight one-way turnover = mean(sold fraction,
                            # bought fraction) of the two rebalance sets
                            sell_frac = 1.0 - overlap / max(len(prev_set), 1)
                            buy_frac = 1.0 - overlap / max(len(cur_set), 1)
                            turnover_rec.setdefault(key, []).append(
                                0.5 * (sell_frac + buy_frac)
                            )
                        prev_sets[key] = cur_set
                group_dates.append(str(exec_dates[pi]))
            # metrics per group
            for (bi, bj), nav in group_navs.items():
                arr = np.asarray(nav, dtype=np.float64)
                rets_p = arr[1:] / arr[:-1] - 1.0
                n_periods = len(rets_p)
                if n_periods > 0:
                    cum = float(arr[-1] / arr[0] - 1.0)
                    periods_per_year = 252.0 / 5.0  # weekly rebalance on trading days
                    years = n_periods / periods_per_year
                    ann = float((arr[-1] / arr[0]) ** (1.0 / years) - 1.0) if years > 0 else float("nan")
                    vol = float(np.std(rets_p, ddof=1) * np.sqrt(periods_per_year)) if n_periods > 1 else float("nan")
                    sharpe = float(ann / vol) if vol and np.isfinite(vol) and vol > 0 else float("nan")
                    peak = np.maximum.accumulate(arr)
                    mdd = float(np.min(arr / peak - 1.0))
                    to = float(np.mean(turnover_rec.get((bi, bj), [0.0]))) if turnover_rec.get((bi, bj)) else 0.0
                    est_cost = to * round_trip_cost * periods_per_year
                    row = {
                        "pair_id": pid,
                        "primary": pair["primary"],
                        "secondary": pair["secondary"],
                        "buckets": int(B),
                        "primary_bucket": int(bi),
                        "secondary_bucket": int(bj),
                        "n_periods": int(n_periods),
                        "cumulative_return_gross": cum,
                        "annualized_return_gross": ann,
                        "annualized_volatility": vol,
                        "sharpe_gross": sharpe,
                        "max_drawdown_gross": mdd,
                        "mean_one_way_turnover_per_rebalance": to,
                        "avg_names_per_rebalance": float(np.mean(names_rec.get((bi, bj), [0.0]))),
                        "avg_priced_names_per_rebalance": float(np.mean(priced_rec.get((bi, bj), [0.0]))),
                        "mean_period_return": float(np.mean(rets_p)),
                        "estimated_annual_cost_ratio": est_cost,
                        "annualized_return_net_estimated": float(
                            (1.0 + ann) * (1.0 - min(est_cost, 0.99)) - 1.0
                        ) if np.isfinite(ann) else float("nan"),
                    }
                    rows_out.append(row)
                navs_out[f"{pid}_B{B}_{bi}_{bj}"] = {
                    "dates": group_dates,
                    "nav": [float(x) for x in arr[1:]],
                }
            # yearly returns per group from nav (aligned dates)
            if group_dates:
                yr_slices: dict[str, list[int]] = {}
                for idx, ds in enumerate(group_dates):
                    yr_slices.setdefault(ds[:4], []).append(idx)
                for (bi, bj), nav in group_navs.items():
                    for yr, idxs in yr_slices.items():
                        start_idx = idxs[0]
                        end_idx = idxs[-1] + 1
                        if end_idx < len(nav):
                            yr_ret = nav[end_idx] / nav[start_idx] - 1.0
                            yearly_rows.append(
                                {
                                    "pair_id": pid,
                                    "buckets": int(B),
                                    "primary_bucket": int(bi),
                                    "secondary_bucket": int(bj),
                                    "year": yr,
                                    "return": float(yr_ret),
                                }
                            )
    summary = {
        "n_rebalance_periods": len(exec_rows_i) - 1,
        "round_trip_cost_assumption": round_trip_cost,
        "cost_note": (
            "Theoretical group returns use adjusted open-to-open returns on the same PIT "
            "eligible universe and weekly schedule (gross). Net columns subtract an estimated "
            "one-way turnover x assumed round-trip cost (commission 3bp x2 + stamp 5bp + "
            "transfer 0.1bp x2 + slippage 5bp x2); they are approximations, not engine results."
        ),
        "groups": rows_out,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "double_sort_theoretical.json", _clean(summary))
    _write_parquet(out_dir / "double_sort_theoretical_groups.parquet", rows_out)
    _write_parquet(out_dir / "double_sort_theoretical_yearly.parquet", yearly_rows)
    return {"summary": _clean(summary), "navs": navs_out, "groups": rows_out}


def _stock_period_returns(
    panel: LLResearchPanel, r0: int, r1: int, cols: np.ndarray
) -> np.ndarray:
    adj_o = panel.adj_open
    adj_c = panel.adj_close
    valid = panel.valid
    tradable = panel.tradable
    entry_ok = (
        tradable[r0, cols] & np.isfinite(adj_o[r0, cols]) & (adj_o[r0, cols] > 0)
    )
    out = np.full(len(cols), np.nan, dtype=np.float64)
    if not entry_ok.any():
        return out
    entry = adj_o[r0, cols]
    exit_v = (
        tradable[r1, cols] & np.isfinite(adj_o[r1, cols]) & (adj_o[r1, cols] > 0)
    )
    exit_p = np.where(exit_v, adj_o[r1, cols], np.nan)
    missing = np.flatnonzero(entry_ok & ~exit_v)
    for j in missing:
        col = int(cols[j])
        seg_v = valid[r0:r1, col] & np.isfinite(adj_c[r0:r1, col]) & (adj_c[r0:r1, col] > 0)
        idx = np.flatnonzero(seg_v)
        if idx.size:
            exit_p[j] = adj_c[r0 + idx[-1], col]
    ok = entry_ok & np.isfinite(exit_p) & (exit_p > 0)
    out[ok] = exit_p[ok] / entry[ok] - 1.0
    return out


# ------------------------------------------------ Experiment 3 neutralisation
def _rank01(x: np.ndarray) -> np.ndarray:
    """Cross-sectional percentile rank mapped to (0, 1); deterministic ties."""
    n = len(x)
    if n == 0:
        return x.astype(np.float64)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(n, dtype=np.float64)
    ranks[order] = (np.arange(n, dtype=np.float64) + 0.5) / n
    return ranks


def _gram_solve(X: np.ndarray, y: np.ndarray, w: np.ndarray | None = None) -> np.ndarray:
    """Solve weighted least squares via the Cholesky factor of X' W X.

    Falls back to ``np.linalg.lstsq`` when the Gram matrix is not positive
    definite (rank-deficient design, e.g. a zero industry dummy or a variable
    constant within a date).  Numerically this matches lstsq on the
    standardized per-date designs used here (verified in tests) and is ~10x
    faster, which matters for ~2,400 cross-sectional dates x 18 regressions.
    """
    if w is None:
        XtX = X.T @ X
        Xty = X.T @ y
    else:
        Xw = X * w[:, None]
        XtX = X.T @ Xw
        Xty = Xw.T @ y
    try:
        L = np.linalg.cholesky(XtX)
        z = np.linalg.solve(L, Xty)
        beta = np.linalg.solve(L.T, z)
        if np.isfinite(beta).all():
            return beta
    except np.linalg.LinAlgError:
        pass
    if w is None:
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    else:
        sw = np.sqrt(np.maximum(w, 0.0))
        beta, *_ = np.linalg.lstsq(X * sw[:, None], y * sw, rcond=None)
    return beta


def _ols_fit(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """OLS (Cholesky normal equations with lstsq fallback); returns (beta, resid, r2)."""
    beta = _gram_solve(X, y)
    resid = y - X @ beta
    ss_res = float(np.dot(resid, resid))
    yc = y - y.mean()
    ss_tot = float(np.dot(yc, yc))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return beta, resid, r2


def _huber_resid(y: np.ndarray, X: np.ndarray, *, c: float = 1.345, iters: int = 6) -> np.ndarray:
    beta = _gram_solve(X, y)
    for _ in range(iters):
        resid = y - X @ beta
        mad = float(np.median(np.abs(resid - np.median(resid))))
        scale = 1.4826 * mad if mad > 0 else float(np.std(resid))
        if not np.isfinite(scale) or scale <= 0:
            break
        u = resid / scale
        w = np.where(np.abs(u) <= c, 1.0, c / np.maximum(np.abs(u), 1e-12))
        beta = _gram_solve(X, y, w)
    return y - X @ beta


def _standardize_cols(mat: np.ndarray) -> np.ndarray:
    if mat.ndim == 1:
        mat = mat[:, None]
    out = np.empty_like(mat, dtype=np.float64)
    for j in range(mat.shape[1]):
        col = mat[:, j]
        mu = float(np.nanmean(col))
        sd = float(np.nanstd(col))
        out[:, j] = (col - mu) / sd if sd > 0 else 0.0
    return out


def _p_from_t(t: float) -> float:
    import math

    if not np.isfinite(t):
        return float("nan")
    return float(math.erfc(abs(t) / math.sqrt(2.0)))


def run_exp3_neutralization(
    panel: LLResearchPanel,
    *,
    factor: str = "amihud_20",
    horizon: int = 5,
    out_dir: Path,
    residual_weekly_dir: Path | None = None,
    progress: Any = None,
) -> dict[str, Any]:
    """Daily cross-sectional neutralisation, IC diagnostics and Fama-MacBeth."""

    def log(msg: str) -> None:
        if progress is not None:
            progress(msg)

    log("computing factor & exposure panels")
    a_liq = panel.factor_dense(factor, window_mode="trading_days")
    cap = panel.factor_dense("log_market_cap", window_mode="trading_days")
    p_price = panel.factor_dense("log_price", window_mode="trading_days")
    vol = panel.factor_dense("volatility_20", window_mode="trading_days")
    # fallback: if market cap panel is empty (no share data) abort honestly
    if not np.isfinite(cap).any():
        raise BacktestError(
            "Experiment 3 requires point-in-time market cap data (share_capital); none available"
        )
    fwd = execution_aware_forward_returns(panel, horizon).astype(np.float64)
    elig = panel.eligibility(st_source="legacy")
    ind = panel.industry_code
    # The requested start/end may fall on non-trading days (e.g. 2016-01-01):
    # snap to the first/last trading row inside [start_date, end_date].
    start_row = int(bisect.bisect_left(panel.calendar, panel.start_date))
    end_row = int(bisect.bisect_right(panel.calendar, panel.end_date)) - 1
    if start_row >= panel.n_days or end_row < start_row:
        raise BacktestError("window dates not in panel calendar")
    variants = {
        "raw": [],
        "cap_neutral": ["cap"],
        "industry_neutral": ["industry"],
        "cap_industry_neutral": ["cap", "industry"],
        "cap_industry_price_neutral": ["cap", "industry", "price"],
        "cap_industry_price_vol_neutral": ["cap", "industry", "price", "vol"],
    }
    methods = ("ols", "rank_ols", "huber_irls")
    ic_records: dict[tuple[str, str], list[tuple[dt.date, float, float, float]]] = {}
    resid_std_rec: dict[tuple[str, str], list[float]] = {}
    r2_rec: dict[str, list[float]] = {}
    group_records: list[dict[str, Any]] = []
    extreme_records: list[dict[str, Any]] = []
    group_series: dict[tuple[str, str], list[list[float]]] = {}
    extreme_series: dict[tuple[str, str], list[list[float]]] = {}
    fm_models = {
        "M1_liq": ["liq"],
        "M2_liq_cap": ["liq", "cap"],
        "M3_liq_cap_ind": ["liq", "cap", "industry"],
        "M4_liq_cap_ind_price": ["liq", "cap", "industry", "price"],
        "M5_liq_cap_ind_price_vol": ["liq", "cap", "industry", "price", "vol"],
    }
    fm_coefs: dict[tuple[str, str], dict[str, list[float]]] = {
        (m, tr): {name: [] for name in ("liq", "cap", "industry", "price", "vol", "const")}
        for m in fm_models
        for tr in ("raw", "rank")
    }
    fm_r2: dict[tuple[str, str], list[float]] = {(m, tr): [] for m in fm_models for tr in ("raw", "rank")}
    fm_rows: list[dict[str, Any]] = []
    corr_acc: list[np.ndarray] = []
    vif_acc: dict[str, list[float]] = {k: [] for k in ("liq", "cap", "price", "vol")}
    sample_residuals: list[np.ndarray] = []
    n_days_used = 0
    days = list(range(start_row, min(end_row + 1, panel.n_days - horizon)))
    # weekly signal dates (for engine backtests of neutralised factor panels)
    sig_rows_set: set[int] = set()
    if residual_weekly_dir is not None:
        for _exec_d, _sig_d in weekly_rebalance_pairs(panel, panel.start_date, panel.end_date):
            _r = panel.date_row(_sig_d)
            if _r is not None:
                sig_rows_set.add(int(_r))
    weekly_residual_rows: dict[str, list[tuple[int, int, float]]] = {
        _v: [] for _v in variants
    }

    def _base_ok_row(di: int) -> np.ndarray:
        return (
            elig[di]
            & np.isfinite(a_liq[di])
            & np.isfinite(cap[di])
            & np.isfinite(p_price[di])
            & np.isfinite(vol[di])
            & np.isfinite(fwd[di])
            & (ind[di] > 0)
        )

    # The engine's first rebalance uses the signal date immediately before the
    # window (e.g. 2015-12-31 -> execution 2016-01-04).  Compute OLS-level
    # weekly residuals for those pre-window signal rows so the neutralised
    # override panels cover the first rebalance; they are excluded from the
    # in-window IC / Fama-MacBeth statistics.
    for di in sorted(r for r in sig_rows_set if r < start_row and 0 <= r < panel.n_days):
        cols = np.flatnonzero(_base_ok_row(di))
        if len(cols) < 60:
            continue
        liq = a_liq[di, cols].astype(np.float64)
        x_cap = cap[di, cols].astype(np.float64)
        x_price = p_price[di, cols].astype(np.float64)
        x_vol = vol[di, cols].astype(np.float64)
        codes = ind[di, cols]
        uniq_codes = np.unique(codes)
        dummy = np.zeros((len(cols), len(uniq_codes) - 1), dtype=np.float64)
        for j, c in enumerate(uniq_codes[1:]):
            dummy[:, j] = (codes == c).astype(np.float64)
        _ones = np.ones((len(cols), 1), dtype=np.float64)
        z_liq = _standardize_cols(liq)
        z_cap = _standardize_cols(x_cap)
        z_price = _standardize_cols(x_price)
        z_vol = _standardize_cols(x_vol)
        for vname, exposures in variants.items():
            if vname == "raw":
                resid_levels = z_liq[:, 0]
            else:
                parts = [_ones]
                if "cap" in exposures:
                    parts.append(z_cap)
                if "price" in exposures:
                    parts.append(z_price)
                if "vol" in exposures:
                    parts.append(z_vol)
                if "industry" in exposures and dummy.shape[1] > 0:
                    parts.append(dummy)
                _, resid_levels, _ = _ols_fit(z_liq[:, 0], np.hstack(parts))
            for _j, _c in enumerate(cols):
                weekly_residual_rows[vname].append((di, int(_c), float(resid_levels[_j])))

    for di in days:
        base_ok = _base_ok_row(di)
        cols = np.flatnonzero(base_ok)
        if len(cols) < 60:
            continue
        n_days_used += 1
        y = fwd[di, cols]
        liq = a_liq[di, cols].astype(np.float64)
        x_cap = cap[di, cols].astype(np.float64)
        x_price = p_price[di, cols].astype(np.float64)
        x_vol = vol[di, cols].astype(np.float64)
        codes = ind[di, cols]
        uniq_codes = np.unique(codes)
        dummy = np.zeros((len(cols), len(uniq_codes) - 1), dtype=np.float64)
        for j, c in enumerate(uniq_codes[1:]):
            dummy[:, j] = (codes == c).astype(np.float64)
        ones = np.ones((len(cols), 1), dtype=np.float64)
        # standardized numerics (levels)
        z_liq = _standardize_cols(liq)
        z_cap = _standardize_cols(x_cap)
        z_price = _standardize_cols(x_price)
        z_vol = _standardize_cols(x_vol)
        # rank transforms
        r_liq = _rank01(liq).reshape(-1, 1)
        r_cap = _rank01(x_cap).reshape(-1, 1)
        r_price = _rank01(x_price).reshape(-1, 1)
        r_vol = _rank01(x_vol).reshape(-1, 1)
        # collinearity diagnostics (sample every 5th day)
        if (di - start_row) % 5 == 0:
            mat = np.column_stack([z_liq, z_cap, z_price, z_vol])
            cmat = np.corrcoef(mat, rowvar=False)
            if np.isfinite(cmat).all():
                corr_acc.append(cmat)
            for name, j in (("liq", 0), ("cap", 1), ("price", 2), ("vol", 3)):
                others = [k for k in range(4) if k != j]
                Xo = np.column_stack([ones, mat[:, others]])
                _, _, r2v = _ols_fit(mat[:, j], Xo)
                vif = 1.0 / max(1e-9, 1.0 - r2v)
                vif_acc[name].append(float(vif))
        # regressions per variant
        for vname, exposures in variants.items():
            if vname == "raw":
                resid_levels = z_liq[:, 0]
                resid_rank = r_liq[:, 0]
                resid_huber = z_liq[:, 0]
                r2_ols = 0.0
            else:
                parts_level = [ones]
                parts_rank = [ones]
                if "cap" in exposures:
                    parts_level.append(z_cap)
                    parts_rank.append(r_cap)
                if "price" in exposures:
                    parts_level.append(z_price)
                    parts_rank.append(r_price)
                if "vol" in exposures:
                    parts_level.append(z_vol)
                    parts_rank.append(r_vol)
                if "industry" in exposures and dummy.shape[1] > 0:
                    parts_level.append(dummy)
                    parts_rank.append(dummy)
                X_level = np.hstack(parts_level)
                X_rank = np.hstack(parts_rank)
                _, res_l, r2_ols = _ols_fit(z_liq[:, 0], X_level)
                _, res_r, _ = _ols_fit(r_liq[:, 0], X_rank)
                resid_levels = res_l
                resid_rank = res_r
                resid_huber = _huber_resid(z_liq[:, 0], X_level)
                r2_rec.setdefault(vname, []).append(float(r2_ols))
            res_map = {
                "ols": resid_levels,
                "rank_ols": resid_rank,
                "huber_irls": resid_huber,
            }
            if residual_weekly_dir is not None and di in sig_rows_set:
                for _j, _c in enumerate(cols):
                    weekly_residual_rows[vname].append((di, int(_c), float(resid_levels[_j])))
            for meth, resid in res_map.items():
                key = (vname, meth)
                if not np.std(resid) > 0:
                    continue
                pear = float(np.corrcoef(resid, y)[0, 1])
                r_pear = float(np.corrcoef(_rank01(resid), _rank01(y))[0, 1])
                ic_records.setdefault(key, []).append((panel.calendar[di], pear, r_pear, r2_ols))
                resid_std_rec.setdefault(key, []).append(float(np.std(resid)))
                if di % 10 == 0 and meth == "ols":
                    sample_residuals.append(resid.copy())
                # group & extreme returns for ols / rank_ols
                if meth in ("ols", "rank_ols"):
                    order = np.argsort(resid, kind="mergesort")
                    n = len(order)
                    groups = np.array_split(order, 10)
                    gmeans = [float(np.mean(y[g])) for g in groups]
                    group_series.setdefault(key, []).append(gmeans)
                    top_n = min(30, n // 10)
                    ext = [
                        float(np.mean(y[order[-top_n:]])),
                        float(np.mean(y[order[:top_n]])),
                    ]
                    extreme_series.setdefault(key, []).append(ext)
        # Fama-MacBeth models (levels & ranks)
        for tr, (y_liq, y_cap, y_price, y_vol) in (
            ("raw", (z_liq[:, 0], z_cap[:, 0], z_price[:, 0], z_vol[:, 0])),
            ("rank", (r_liq[:, 0], r_cap[:, 0], r_price[:, 0], r_vol[:, 0])),
        ):
            for mname, terms in fm_models.items():
                cols_x = [ones, y_liq.reshape(-1, 1)]
                idx_map: dict[str, int] = {"liq": 1}
                if "cap" in terms:
                    cols_x.append(y_cap.reshape(-1, 1))
                    idx_map["cap"] = len(cols_x) - 1
                if "industry" in terms and dummy.shape[1] > 0:
                    cols_x.append(dummy)
                    idx_map["industry"] = len(cols_x) - 1
                if "price" in terms:
                    cols_x.append(y_price.reshape(-1, 1))
                    idx_map["price"] = len(cols_x) - 1
                if "vol" in terms:
                    cols_x.append(y_vol.reshape(-1, 1))
                    idx_map["vol"] = len(cols_x) - 1
                X = np.hstack(cols_x)
                beta, _, r2 = _ols_fit(y, X)
                rec = fm_coefs[(mname, tr)]
                rec["const"].append(float(beta[0]))
                rec["liq"].append(float(beta[idx_map["liq"]]))
                for tname in ("cap", "price", "vol"):
                    if tname in idx_map:
                        rec[tname].append(float(beta[idx_map[tname]]))
                if "industry" in idx_map:
                    # average industry dummy coefficient (deviation from base sector)
                    rec["industry"].append(float(np.mean(beta[idx_map["industry"] : idx_map["industry"] + dummy.shape[1]])))
                fm_r2[(mname, tr)].append(float(r2))
        if n_days_used % 200 == 0:
            log(f"neutralisation: {n_days_used} dates processed")
    # aggregate IC
    ic_summary = []
    for (vname, meth), recs in sorted(ic_records.items()):
        pears = np.array([r[1] for r in recs], dtype=np.float64)
        ranks = np.array([r[2] for r in recs], dtype=np.float64)
        nw_p = newey_west_tstat(pears, lag=horizon - 1)
        nw_r = newey_west_tstat(ranks, lag=horizon - 1)
        boot = _block_bootstrap_t(ranks, block=20, n_boot=300, seed=0)
        ic_summary.append(
            {
                "variant": vname,
                "method": meth,
                "n_dates": int(len(recs)),
                "ic_mean": float(np.mean(pears)),
                "ic_std": float(np.std(pears, ddof=1)) if len(pears) > 1 else float("nan"),
                "icir": float(np.mean(pears) / np.std(pears, ddof=1)) if len(pears) > 1 and np.std(pears, ddof=1) > 0 else float("nan"),
                "rank_ic_mean": float(np.mean(ranks)),
                "rank_ic_std": float(np.std(ranks, ddof=1)) if len(ranks) > 1 else float("nan"),
                "rank_icir": float(np.mean(ranks) / np.std(ranks, ddof=1)) if len(ranks) > 1 and np.std(ranks, ddof=1) > 0 else float("nan"),
                "hac_lag": int(horizon - 1),
                "ic_hac_t": nw_p["t"],
                "ic_hac_p": _p_from_t(nw_p["t"]),
                "rank_ic_hac_t": nw_r["t"],
                "rank_ic_hac_p": _p_from_t(nw_r["t"]),
                "rank_ic_block_bootstrap_t": boot["t"],
                "rank_ic_block_bootstrap_p": boot["p_two_sided"],
                "mean_r2": float(np.mean(r2_rec.get(vname, [0.0]))),
                "mean_residual_std": float(np.mean(resid_std_rec.get((vname, meth), [np.nan]))),
            }
        )
    _write_parquet(out_dir / "neutralization_ic_series.parquet", [
        {
            "variant": vname, "method": meth, "date": r[0],
            "pearson_ic": r[1], "rank_ic": r[2], "r2": r[3],
        }
        for (vname, meth), recs in ic_records.items()
        for r in recs
    ])
    # group returns & extremes
    for (vname, meth), gs in sorted(group_series.items()):
        arr = np.asarray(gs, dtype=np.float64)  # [n_dates, 10]
        n_d = arr.shape[0]
        for g in range(10):
            s = arr[:, g]
            nw = newey_west_tstat(s, lag=horizon - 1)
            group_records.append(
                {
                    "variant": vname, "method": meth, "group": g + 1,
                    "mean_5d_return": float(np.mean(s)),
                    "hac_t": nw["t"],
                    "hac_p": _p_from_t(nw["t"]),
                    "annualized_approx": float((1.0 + np.mean(s)) ** (252.0 / horizon) - 1.0),
                    "n_dates": int(n_d),
                }
            )
    for (vname, meth), es in sorted(extreme_series.items()):
        arr = np.asarray(es, dtype=np.float64)
        # Direction-neutral labels: group 0 = top-30 highest residual of the
        # analysed factor, group 1 = bottom-30 lowest residual (for low-amount
        # factors high residual = more liquid; for Amihud high = more illiquid).
        for label, idx in (("top30_high_residual", 0), ("bottom30_low_residual", 1)):
            s = arr[:, idx]
            nw = newey_west_tstat(s, lag=horizon - 1)
            extreme_records.append(
                {
                    "variant": vname, "method": meth, "tail": label,
                    "mean_5d_return": float(np.mean(s)),
                    "hac_t": nw["t"],
                    "hac_p": _p_from_t(nw["t"]),
                    "mean_30d_compounded": float((1.0 + np.mean(s)) ** (30.0 / horizon) - 1.0),
                    "n_dates": int(len(s)),
                }
            )
    # Fama-MacBeth summary
    for (mname, tr), rec in sorted(fm_coefs.items()):
        nw = newey_west_tstat(np.asarray(rec["liq"], dtype=np.float64), lag=horizon - 1)
        row = {
            "model": mname,
            "transform": tr,
            "n_dates": len(rec["liq"]),
            "liq_slope_mean": nw["mean"],
            "liq_slope_hac_t": nw["t"],
            "liq_slope_hac_p": _p_from_t(nw["t"]),
            "mean_r2": float(np.mean(fm_r2[(mname, tr)])) if fm_r2[(mname, tr)] else float("nan"),
        }
        for cname in ("cap", "industry", "price", "vol"):
            if rec[cname]:
                nwc = newey_west_tstat(np.asarray(rec[cname], dtype=np.float64), lag=horizon - 1)
                row[f"{cname}_slope_mean"] = nwc["mean"]
                row[f"{cname}_hac_t"] = nwc["t"]
        fm_rows.append(row)
    # collinearity summary
    collinearity: dict[str, Any] = {}
    if corr_acc:
        mean_corr = np.mean(np.stack(corr_acc), axis=0)
        collinearity["mean_correlation_matrix"] = {
            "columns": ["liquidity", "log_market_cap", "log_price", "volatility_20"],
            "matrix": mean_corr.tolist(),
        }
    collinearity["mean_vif"] = {
        k: float(np.mean(v)) if v else None for k, v in vif_acc.items()
    }
    collinearity["vif_note"] = (
        "VIF from cross-sectional auxiliary OLS of each standardized variable on the other "
        "three (industry dummies excluded); averaged over sampled dates."
    )
    # residual distribution summary
    resid_summary = {}
    if sample_residuals:
        allr = np.concatenate(sample_residuals)
        resid_summary = {
            "pooled_sample_quantiles": {
                q: float(np.quantile(allr, float(q) / 100.0))
                for q in (1, 5, 25, 50, 75, 95, 99)
            },
            "mean": float(np.mean(allr)),
            "std": float(np.std(allr)),
        }
    summary = {
        "factor": factor,
        "horizon_days": int(horizon),
        "n_dates_used": int(n_days_used),
        "variants": list(variants.keys()),
        "methods": list(methods),
        "ic": ic_summary,
        "group_returns": group_records,
        "extreme_returns": extreme_records,
        "fama_macbeth": fm_rows,
        "collinearity": collinearity,
        "residual_distribution": resid_summary,
        "notes": [
            "All regressions are per-date cross-sectional (no full-sample parameter fitting, no look-ahead).",
            "Forward return: next-open entry -> close t+5 (execution-aware label, marked at last valid close).",
            "Industry dummies: CSRC industry_code prefix (from BaoStock quarterly snapshots, PIT as-of).",
            "rank_ols uses per-date percentile ranks; huber_irls applies Huber weights to standardized levels.",
            "IC HAC t uses Newey-West lag h-1; block bootstrap is an additional overlap-robust check.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    residual_paths: dict[str, str] = {}
    if residual_weekly_dir is not None:
        residual_weekly_dir.mkdir(parents=True, exist_ok=True)
        for _v, _rows in weekly_residual_rows.items():
            path = residual_weekly_dir / f"residual_{_v}.parquet"
            if _rows:
                _df = pl.DataFrame(
                    {
                        "symbol": [panel.symbols[c] for _, c, _ in _rows],
                        "date": [panel.calendar[r] for r, _, _ in _rows],
                        "factor_value": [val for _, _, val in _rows],
                    },
                    schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64},
                )
            else:
                _df = pl.DataFrame(
                    schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64}
                )
            _write_parquet(path, _df)
            residual_paths[_v] = str(path)
        summary["residual_weekly_panels"] = residual_paths
    _write_json(out_dir / "neutralization_summary.json", _clean(summary))
    _write_parquet(out_dir / "neutralization_groups.parquet", group_records)
    _write_parquet(out_dir / "neutralization_extreme.parquet", extreme_records)
    _write_parquet(out_dir / "fama_macbeth.parquet", fm_rows)
    return _clean(summary)
