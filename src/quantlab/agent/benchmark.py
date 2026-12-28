"""Benchmark system and benchmark audit (Phase 4 P0 correction).

Benchmark families (kept strictly distinct in every artifact):

1. ``theoretical_equal_weight`` — fractional shares, zero costs/slippage/lots,
   weekly rebalanced over the full SH/SZ research universe, total return
   (cash dividends credited on ex-date, bonus shares applied).  Research /
   comparison benchmark.  Implemented here *independently* of the portfolio
   engine and cross-validated against the engine's ``benchmark_ew_nav``.
2. ``tradable_equal_weight`` — real cash account, integer board lots,
   commission/min-commission, stamp duty/transfer fee, slippage, suspension /
   limit constraints.  Depends on initial capital; exposure is an explicit
   diagnostic, never hidden.
3. ``csi300`` / ``csi500`` / ``csi1000`` — official **price indices** (exclude
   dividends), labelled as such.
4. ``random_top_n`` — deterministic uniform random Top-N selection.
5. ``style_matched_random`` — PIT style-matched random control.
6. ``cash`` — constant NAV cash benchmark (0% or configured risk-free rate).

All series carry ``return_type`` (price_index / total_return_portfolio /
cash) and ``period`` so reports never mix conventions.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.data.portal import DataPortal
from quantlab.errors import QuantlabError
from quantlab.storage.store import DataStore

# ---------------------------------------------------------------- thresholds
DEFAULT_THRESHOLDS: dict[str, dict[str, float]] = {
    "cash_ratio": {
        "warning": 0.15,
        "fail": 0.30,
        "rationale": (
            "A fully invested equal-weight/stock-selection benchmark is expected to hold close "
            "to (1 - cash_buffer) in positions. Average cash > 15% signals board-lot/capital "
            "idle-cash distortion; > 30% makes the series a cash proxy, not an equity benchmark."
        ),
    },
    "volatility_ratio": {
        "warning": 0.50,
        "fail": 0.25,
        "rationale": (
            "Annualized volatility below 50% (warning) / 25% (fail) of the contemporaneous "
            "theoretical equal-weight market volatility while labelled as an equity benchmark "
            "is inconsistent with full market exposure (usually idle cash or a return-scale bug)."
        ),
    },
    "weight_gap": {
        "warning": 0.10,
        "fail": 0.25,
        "rationale": (
            "Mean absolute gap between target portfolio weight and realised position weight "
            "(or |1 - avg_invested_ratio|) above 10%/25% indicates target-vs-actual execution loss."
        ),
    },
    "capital_utilization": {
        "warning": 0.85,
        "fail": 0.60,
        "rationale": (
            "Average position value / NAV below 85% (warning) / 60% (fail) means capital "
            "utilization is severely constrained (board lots, min commission, caps, liquidity)."
        ),
    },
    "date_alignment": {"max_missing_calendar_days": 0, "rationale": "Benchmark and strategy must share exact trading dates."},
    "return_gap": {
        "warning": 0.20,
        "fail": 0.50,
        "rationale": (
            "Absolute cumulative-return gap between independent theoretical EW implementations "
            "above 20%/50% indicates an implementation or convention error."
        ),
    },
    "ew_cross_validation_daily_diff": {"warning": 0.002, "fail": 0.01, "rationale": "Mean absolute daily return difference between independent EW implementations."},
    "ew_cross_validation_cum_diff": {"warning": 0.02, "fail": 0.05, "rationale": "Absolute cumulative return difference between independent EW implementations."},
    "min_period_days": {"warning": 20, "fail": 5, "rationale": "Too few observations to judge a benchmark."},
}


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


# ------------------------------------------------------------ series metrics
def series_metrics(
    dates: list[dt.date],
    nav: np.ndarray,
    *,
    risk_free_rate: float = 0.0,
    initial_nav: float | None = None,
) -> dict[str, Any]:
    nav = np.asarray(nav, dtype=np.float64)
    ok = np.isfinite(nav) & (nav > 0)
    if ok.sum() < 2:
        return {"n_days": int(ok.sum()), "error": "insufficient observations"}
    d = [x for x, k in zip(dates, ok, strict=True) if k]
    v = nav[ok]
    base = float(initial_nav) if initial_nav is not None else float(v[0])
    if initial_nav is not None and base > 0:
        # include the first-day return from initial capital to first observed NAV
        full = np.r_[base, v]
        r = np.diff(full) / full[:-1]
        n_ret = len(r)
    else:
        r = np.diff(v) / v[:-1]
        n_ret = max(len(r), 1)
    cum = float(v[-1] / base - 1.0)
    # Trading-day annualization 252/N (consistent with the portfolio engine).
    ann = float((v[-1] / base) ** (252.0 / max(n_ret, 1)) - 1.0) if v[-1] / base > 0 else -1.0
    vol = float(np.std(r, ddof=1) * math.sqrt(252.0)) if len(r) > 1 else 0.0
    mean_excess = float(np.mean(r) * 252.0 - risk_free_rate)
    sharpe = mean_excess / vol if vol > 0 else None
    peak = np.maximum.accumulate(v)
    dd = v / peak - 1.0
    return {
        "n_days": int(len(v)),
        "start_date": str(d[0]),
        "end_date": str(d[-1]),
        "cumulative_return": cum,
        "annualized_return": ann,
        "annualized_volatility": vol,
        "sharpe": sharpe,
        "max_drawdown": float(np.min(dd)),
        "final_nav": float(v[-1]),
        "daily_mean": float(np.mean(r)) if len(r) else None,
        "daily_std": float(np.std(r, ddof=1)) if len(r) > 1 else None,
    }


# --------------------------------------- independent theoretical EW benchmark
def _weekly_execution_dates(calendar: list[dt.date], start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date | None]]:
    window = [d for d in calendar if start <= d <= end]
    out: list[tuple[dt.date, dt.date | None]] = []
    for i, d in enumerate(window):
        prev = window[i - 1] if i > 0 else (calendar[bisect.bisect_left(calendar, d) - 1] if bisect.bisect_left(calendar, d) > 0 else None)
        if i == 0 or (prev is not None and d.isocalendar()[:2] != prev.isocalendar()[:2]):
            out.append((d, prev))
    return out


def independent_theoretical_ew(
    store: DataStore,
    start_date: dt.date,
    end_date: dt.date,
    *,
    markets: tuple[str, ...] = ("SH", "SZ"),
    rebalance: str = "weekly",
    rebalance_every_n: int = 5,
    min_listing_days: int = 250,
    max_listing_days: int = 0,
    min_price: float = 0.0,
    min_avg_amount_20: float = 0.0,
    boards: tuple[str, ...] = (),
    exclude_suspended: bool = True,
    exclude_zero_volume: bool = True,
    exclude_st: bool = True,
    st_mode: str = "research",
) -> dict[str, Any]:
    """Fractional-share gross EW benchmark implemented independently from raw Parquet.

    Rules (documented in docs/BENCHMARK_AUDIT.md): SH/SZ reference universe,
    rebalance at open on the first trading day of each ISO week (and first day
    of the window); target = all symbols with a valid bar, volume > 0 and
    positive open on the execution day, equal weight; shares held between
    rebalances; cash dividends credited on ex-date; bonus/transfer shares
    applied; delisted holdings settled at last valid close; zero costs/lots.
    """
    portal = DataPortal(store)
    warmup_start = start_date - dt.timedelta(days=30)
    cal_frame = portal.calendar(warmup_start, end_date)
    calendar = sorted(d for d in cal_frame["trade_date"].to_list() if d is not None)
    _, delistings, universe = portal.reference()
    if "exchange" in universe.columns:
        universe = universe.filter(
            pl.col("exchange").cast(pl.String).str.to_uppercase().is_in([m.upper() for m in markets])
        )
    if boards and "board" in universe.columns:
        universe = universe.filter(pl.col("board").cast(pl.String).str.to_lowercase().is_in([str(b).lower() for b in boards]))
    universe = universe.sort("symbol")
    symbols = universe["symbol"].to_list()
    n_syms = len(symbols)
    sym_idx = {s: i for i, s in enumerate(symbols)}
    bars = portal.bars(symbols, warmup_start, end_date)
    divs = portal.stock_dividends(symbols, end_date)
    st_status = portal.st_status()
    all_calendar = portal.all_calendar_dates()
    n_days = len(calendar)
    dmap = {d: i for i, d in enumerate(calendar)}
    list_ord = np.full(n_syms, 10**9, dtype=np.int64)
    list_pos = np.full(n_syms, 10**9, dtype=np.int64)
    delist_ord = np.full(n_syms, 10**9, dtype=np.int64)
    for rec in universe.select("symbol", "list_date", "delist_date").to_dicts():
        c = sym_idx.get(rec["symbol"])
        if c is None:
            continue
        ld = rec.get("list_date")
        if isinstance(ld, dt.date):
            list_ord[c] = ld.toordinal()
            list_pos[c] = bisect.bisect_left(all_calendar, ld)
        dd = rec.get("delist_date")
        if isinstance(dd, dt.date):
            delist_ord[c] = dd.toordinal()
    # ST intervals (legacy SZ name-change history; research mode excludes known ST)
    st_true = np.zeros((n_days, n_syms), dtype=bool)
    if st_status is not None and st_status.height and {"symbol", "start_date", "end_date"} <= set(st_status.columns):
        cal_ord = np.array([d.toordinal() for d in calendar], dtype=np.int64)
        for rec in st_status.select("symbol", "start_date", "end_date").to_dicts():
            c = sym_idx.get(rec["symbol"])
            a = rec.get("start_date")
            if c is None or not isinstance(a, dt.date):
                continue
            b = rec.get("end_date")
            lo = int(np.searchsorted(cal_ord, a.toordinal(), side="left"))
            hi = int(np.searchsorted(cal_ord, b.toordinal() if isinstance(b, dt.date) else 10**9, side="right"))
            if hi > lo:
                st_true[lo:hi, c] = True
    open_m = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    close_m = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    vol_m = np.zeros((n_days, n_syms), dtype=np.float64)
    amount_m = np.zeros((n_days, n_syms), dtype=np.float64)
    if bars.height:
        b = bars.select("symbol", "date", "open", "high", "low", "close", "volume", "amount").filter(
            pl.col("symbol").is_in(symbols)
        )
        b = b.with_columns(
            pl.col("date").replace_strict(dmap, default=None, return_dtype=pl.Int64).alias("_row"),
            pl.col("symbol").replace_strict({s: i for i, s in enumerate(symbols)}, default=None, return_dtype=pl.Int64).alias("_col"),
        ).drop_nulls(["_row", "_col"])
        b = b.filter(
            (pl.col("open") > 0) & (pl.col("high") > 0) & (pl.col("low") > 0) & (pl.col("close") > 0)
        )
        ri = b["_row"].to_numpy().astype(np.int64)
        ci = b["_col"].to_numpy().astype(np.int64)
        # drop bars before listing date
        op_arr = b["open"].to_numpy().astype(np.float64)
        cl_arr = b["close"].to_numpy().astype(np.float64)
        vol_arr = b["volume"].to_numpy().astype(np.float64)
        amt_arr = np.nan_to_num(b["amount"].to_numpy().astype(np.float64), nan=0.0)
        rowwise_ok = np.array([calendar[r].toordinal() >= list_ord[c] for r, c in zip(ri, ci, strict=True)], dtype=bool)
        open_m[ri[rowwise_ok], ci[rowwise_ok]] = op_arr[rowwise_ok]
        close_m[ri[rowwise_ok], ci[rowwise_ok]] = cl_arr[rowwise_ok]
        vol_m[ri[rowwise_ok], ci[rowwise_ok]] = vol_arr[rowwise_ok]
        amount_m[ri[rowwise_ok], ci[rowwise_ok]] = amt_arr[rowwise_ok]
    # signal-date eligibility (matches documented bench universe rules independently)
    sig_age_ok = np.zeros((n_days, n_syms), dtype=bool)
    for row in range(n_days):
        sig_ord = calendar[row].toordinal()
        sig_pos = bisect.bisect_right(all_calendar, calendar[row])
        listed = (list_ord <= sig_ord) & (list_ord < 10**9)
        age_ok = (sig_pos - list_pos) >= int(min_listing_days)
        sig_age_ok[row] = listed & age_ok
    if min_avg_amount_20 > 0:
        # dense trailing 20-row mean amount including the signal row (matches engine prepared-grid rolling mean)
        cs = np.vstack([np.zeros((1, n_syms)), np.cumsum(amount_m, axis=0)])
        rows_idx = np.arange(n_days)
        lo = np.maximum(rows_idx - 19, 0)
        avg20 = (cs[rows_idx + 1] - cs[lo]) / 20.0
        avg20[rows_idx < 19] = np.nan
    else:
        avg20 = None
    sig_univ_ok = np.ones((n_days, n_syms), dtype=bool)
    if max_listing_days > 0:
        for row in range(n_days):
            sig_pos = bisect.bisect_right(all_calendar, calendar[row])
            sig_univ_ok[row] &= (sig_pos - list_pos) <= int(max_listing_days)
    if min_price > 0:
        sig_univ_ok &= np.isfinite(close_m) & (close_m >= float(min_price))
    if avg20 is not None:
        sig_univ_ok &= np.isfinite(avg20) & (avg20 >= float(min_avg_amount_20))
    valid_bar = np.isfinite(open_m) & np.isfinite(close_m) & ((vol_m > 0) if (exclude_suspended or exclude_zero_volume) else True)
    # dividend events per row -> list of (col, cash_ps, share_mult)
    events_by_row: dict[int, list[tuple[int, float, float]]] = {}
    if divs is not None and divs.height:
        dv = divs.select(
            "symbol", "ex_date", "cash_dividend_per_share",
            "bonus_shares_per_share", "transfer_shares_per_share",
        ).filter(pl.col("symbol").is_in(symbols))
        for rec in dv.to_dicts():
            ex = rec["ex_date"]
            c = sym_idx.get(rec["symbol"])
            if c is None or not isinstance(ex, dt.date) or ex not in dmap:
                continue
            cash = float(rec["cash_dividend_per_share"] or 0.0)
            mult = 1.0 + float(rec["bonus_shares_per_share"] or 0.0) + float(rec["transfer_shares_per_share"] or 0.0)
            if cash > 0 or mult != 1.0:
                events_by_row.setdefault(dmap[ex], []).append((c, cash, mult))
    window = [d for d in calendar if start_date <= d <= end_date]
    if not window:
        raise QuantlabError("no trading days in requested benchmark window")
    if rebalance == "weekly":
        exec_pairs = _weekly_execution_dates(calendar, start_date, end_date)
    else:
        from quantlab.universe.calendar import TradingCalendar

        _cal = TradingCalendar(tuple(calendar))
        exec_pairs = _cal.rebalance_execution_dates(
            start=start_date, end=end_date, frequency=rebalance, every_n=int(rebalance_every_n)
        )
    exec_rows = {dmap[d] for d, _ in exec_pairs}
    # previous calendar row index for each execution row (signal date)
    sig_row_for_exec = {}
    for d, _prev in exec_pairs:
        r = dmap[d]
        sig_row_for_exec[r] = r - 1 if r > 0 else r
    first_row = dmap[window[0]]
    last_row = dmap[window[-1]]
    shares = np.zeros(n_syms, dtype=np.float64)
    cash = 1.0
    last_close = np.zeros(n_syms, dtype=np.float64)
    navs: list[float] = []
    dates: list[dt.date] = []
    turnovers: list[float] = []
    for row in range(first_row, last_row + 1):
        # 1) corporate actions on prior holdings (ex-date), before trading
        for c, cash_ps, mult in events_by_row.get(row, []):
            if shares[c] > 0:
                if cash_ps > 0:
                    cash += shares[c] * cash_ps
                if mult != 1.0:
                    shares[c] *= mult
        d = calendar[row]
        d_ord = d.toordinal()
        op = open_m[row]
        cl = close_m[row]
        valid = np.isfinite(op) & (op > 0) & (vol_m[row] > 0)
        # 2) settlement of delisted holdings at last valid close
        settle = np.flatnonzero((shares > 0) & (delist_ord <= d_ord))
        for c in settle:
            px = last_close[c] if last_close[c] > 0 else (cl[c] if np.isfinite(cl[c]) else 0.0)
            cash += shares[c] * px
            shares[c] = 0.0
        # 3) rebalance at open
        if row in exec_rows:
            srow = sig_row_for_exec.get(row, row - 1 if row > 0 else row)
            # signal-day eligibility + execution-day tradability/open
            sig_tradable = valid_bar[srow] if srow >= 0 else valid_bar[row]
            st_mask = (st_true[srow] | st_true[row]) if (exclude_st and srow >= 0) else (st_true[srow] if exclude_st and srow >= 0 else st_true[row] if exclude_st else np.zeros(n_syms, dtype=bool))
            elig = sig_age_ok[srow] & sig_tradable & (~st_mask) & (delist_ord > d_ord) & sig_univ_ok[srow if srow >= 0 else row]
            tgt = np.flatnonzero(valid & elig)
            if len(tgt):
                val_p = np.where(np.isfinite(op), op, last_close)
                val_p = np.nan_to_num(val_p, nan=0.0)
                equity = cash + float(np.dot(shares, val_p))
                float(np.dot(shares, val_p))
                new_shares = np.zeros(n_syms, dtype=np.float64)
                new_shares[tgt] = equity * (1.0 / len(tgt)) / op[tgt]
                turnover = float(np.sum(np.abs(new_shares - shares) * val_p) / (2.0 * equity)) if equity > 0 else 0.0
                turnovers.append(turnover)
                shares = new_shares
                cash = 0.0
        # 4) mark to market at close (carry last close on gaps)
        good = np.isfinite(cl) & (cl > 0)
        last_close[good] = cl[good]
        marks = np.where(np.isfinite(last_close), last_close, 0.0)
        nav = cash + float(np.dot(shares, marks))
        navs.append(nav)
        dates.append(d)
    nav_arr = np.asarray(navs, dtype=np.float64)
    metrics = series_metrics(dates, nav_arr, initial_nav=1.0)
    metrics["first_day_return"] = float(nav_arr[0] - 1.0)
    if turnovers:
        metrics["avg_rebalance_turnover"] = float(np.mean(turnovers))
        metrics["n_rebalances"] = len(turnovers)
    return {
        "benchmark_id": "theoretical_equal_weight",
        "return_type": "total_return_portfolio",
        "frequency": rebalance,
        "method": (
            f"independent raw-Parquet fractional-share EW: {rebalance} open rebalance, "
            "cash dividends on ex-date, bonus shares, delist settle at last close, zero costs/lots"
        ),
        "dates": dates,
        "nav": nav_arr,
        "metrics": metrics,
        "n_symbols": n_syms,
    }


def index_benchmark(store: DataStore, symbol: str, start_date: dt.date, end_date: dt.date) -> dict[str, Any]:
    portal = DataPortal(store)
    df = portal.index_bars(symbol, start_date, end_date)
    if df is None or df.height < 2:
        return {
            "benchmark_id": f"csi_{symbol}",
            "return_type": "price_index",
            "symbol": symbol,
            "dates": [],
            "nav": np.array([]),
            "metrics": {"error": "index bars unavailable"},
            "note": "official price index excludes dividends",
        }
    df = df.sort("date")
    dates_raw = df["date"].to_list()
    closes = df["close"].to_numpy().astype(np.float64)
    opens = df["open"].to_numpy().astype(np.float64) if "open" in df.columns else closes
    ok = np.isfinite(closes) & (closes > 0) & np.isfinite(opens) & (opens > 0)
    dates = [d for d, k in zip(dates_raw, ok, strict=True) if isinstance(d, dt.date) and k]
    closes = closes[ok]
    opens = opens[ok]
    # align with the portfolio engine: enter at first trading day OPEN, mark at close
    base_open = float(opens[0]) if len(opens) else 1.0
    nav = closes / base_open
    metrics = series_metrics(dates, nav, initial_nav=1.0)
    return {
        "benchmark_id": f"csi_{symbol}",
        "return_type": "price_index",
        "symbol": symbol,
        "dates": dates,
        "nav": nav,
        "metrics": metrics,
        "convention": "entry at first trading day open, mark at close; includes first-day return (matches engine index benchmark); price index excludes dividends",
        "note": "Official price index (excludes dividends); not directly comparable to total-return portfolios without disclosure.",
    }


def cash_benchmark(dates: list[dt.date], *, annual_rate: float = 0.0) -> dict[str, Any]:
    n = len(dates)
    if n == 0:
        return {"benchmark_id": "cash", "return_type": "cash", "dates": [], "nav": np.array([]), "metrics": {"error": "empty"}}
    days = np.array([(d - dates[0]).days for d in dates], dtype=np.float64)
    nav = (1.0 + annual_rate) ** (days / 365.25)
    return {
        "benchmark_id": "cash",
        "return_type": "cash",
        "frequency": "daily",
        "dates": list(dates),
        "nav": nav,
        "metrics": series_metrics(list(dates), nav, risk_free_rate=annual_rate),
        "annual_rate": annual_rate,
    }


# ----------------------------------------------------------- cross validation
def cross_validate_ew(
    independent: dict[str, Any],
    engine_daily: pl.DataFrame,
    *,
    engine_initial_capital: float = 1_000_000.0,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    th = (thresholds or DEFAULT_THRESHOLDS)
    d_ind = independent.get("dates") or []
    nav_ind = np.asarray(independent.get("nav"), dtype=np.float64)
    if engine_daily is None or engine_daily.height < 2 or "benchmark_ew_nav" not in engine_daily.columns:
        return {
            "status": "INCONCLUSIVE",
            "reason": "engine benchmark_ew_nav not available for cross-validation",
            "independent": independent.get("metrics"),
        }
    eng = {d: float(v) / float(engine_initial_capital) for d, v in zip(
        engine_daily["date"].to_list(), engine_daily["benchmark_ew_nav"].to_list(), strict=True
    ) if v is not None}
    common = [d for d in d_ind if d in eng]
    if len(common) < 5:
        return {"status": "INCONCLUSIVE", "reason": "few common dates", "n_common": len(common)}
    i_idx = {d: i for i, d in enumerate(d_ind)}
    a = np.array([nav_ind[i_idx[d]] for d in common], dtype=np.float64)
    b = np.array([eng[d] for d in common], dtype=np.float64)
    ra = np.r_[a[0] - 1.0, np.diff(a) / a[:-1]]
    rb = np.r_[b[0] - 1.0, np.diff(b) / b[:-1]]
    a = np.r_[1.0, a]
    b = np.r_[1.0, b]
    diff = np.abs(ra - rb)
    mean_diff = float(np.mean(diff))
    max_diff = float(np.max(diff))
    cum_a = float(a[-1] - 1.0)
    cum_b = float(b[-1] - 1.0)
    cum_diff = abs(cum_a - cum_b)
    corr = float(np.corrcoef(ra, rb)[0, 1]) if np.std(ra) > 0 and np.std(rb) > 0 else None
    status = "PASS"
    if cum_diff > th["ew_cross_validation_cum_diff"]["fail"] or mean_diff > th["ew_cross_validation_daily_diff"]["fail"]:
        status = "FAIL"
    elif cum_diff > th["ew_cross_validation_cum_diff"]["warning"] or mean_diff > th["ew_cross_validation_daily_diff"]["warning"]:
        status = "WARNING"
    return {
        "status": status,
        "n_common_days": len(common),
        "start_date": str(common[0]),
        "end_date": str(common[-1]),
        "independent_cumulative_return": cum_a,
        "engine_cumulative_return": cum_b,
        "cumulative_return_diff": cum_diff,
        "mean_abs_daily_return_diff": mean_diff,
        "max_abs_daily_return_diff": max_diff,
        "daily_return_correlation": corr,
        "thresholds_used": {
            "mean_abs_daily_return_diff": th["ew_cross_validation_daily_diff"],
            "cumulative_return_diff": th["ew_cross_validation_cum_diff"],
        },
        "note": "Independent implementation reads raw Parquet bars/dividends directly; residual difference comes from eligibility edge cases (suspension/delisting/corporate-action ordering).",
    }


# ------------------------------------------------------------------ audit
def _check(name: str, status: str, evidence: dict[str, Any], reason: str, threshold: Any = None) -> dict[str, Any]:
    return {
        "check": name,
        "status": status,
        "reason": reason,
        "evidence": _clean(evidence),
        "threshold": threshold,
    }


def audit_benchmark_series(
    *,
    name: str,
    daily: pl.DataFrame,
    role: str = "benchmark",
    expected_fully_invested: bool = True,
    market_vol: float | None = None,
    benchmark_start: dt.date | None = None,
    benchmark_end: dt.date | None = None,
    thresholds: dict[str, Any] | None = None,
    benchmark_label: str | None = None,
) -> dict[str, Any]:
    """Audit one strategy/benchmark daily series against configurable thresholds."""
    th = thresholds or DEFAULT_THRESHOLDS
    checks: list[dict[str, Any]] = []
    n = daily.height if daily is not None else 0
    if n == 0:
        checks.append(_check("non_empty", "FAIL", {"rows": 0}, "no daily observations"))
        return {"name": name, "overall_status": "FAIL", "checks": checks}
    cols = set(daily.columns)
    dates = daily["date"].to_list()
    nav = daily["nav"].to_numpy().astype(np.float64) if "nav" in cols else None
    if nav is None:
        checks.append(_check("nav_present", "FAIL", {"columns": sorted(cols)}, "nav column missing"))
        return {"name": name, "overall_status": "FAIL", "checks": checks}

    # 1) cash ratio anomaly
    avg_cash = None
    if "cash_weight" in cols:
        cw = daily["cash_weight"].drop_nulls()
        if cw.len():
            avg_cash = float(cw.mean())
    if avg_cash is None:
        checks.append(_check("cash_ratio", "INCONCLUSIVE", {"avg_cash_weight": None}, "cash_weight column unavailable (cannot verify idle cash)"))
    elif not expected_fully_invested:
        status = "PASS" if avg_cash <= th["cash_ratio"]["fail"] else "WARNING"
        checks.append(_check("cash_ratio", status, {"avg_cash_weight": avg_cash}, "non-fully-invested series; cash ratio informational", th["cash_ratio"]))
    else:
        status = "PASS"
        if avg_cash >= th["cash_ratio"]["fail"]:
            status = "FAIL"
        elif avg_cash >= th["cash_ratio"]["warning"]:
            status = "WARNING"
        checks.append(_check(
            "cash_ratio",
            status,
            {"avg_cash_weight": avg_cash, "max_cash_weight": float(daily["cash_weight"].max()) if "cash_weight" in cols else None},
            "abnormal cash ratio" if status != "PASS" else "cash ratio within threshold",
            th["cash_ratio"],
        ))

    # 2) abnormal low volatility
    m = series_metrics(dates, nav)
    vol = m.get("annualized_volatility")
    if vol is None or market_vol is None or market_vol <= 0:
        checks.append(_check("abnormal_low_volatility", "INCONCLUSIVE", {"annualized_volatility": vol, "market_vol": market_vol}, "market volatility reference unavailable"))
    else:
        ratio = vol / market_vol
        status = "PASS"
        if ratio <= th["volatility_ratio"]["fail"]:
            status = "FAIL"
        elif ratio <= th["volatility_ratio"]["warning"]:
            status = "WARNING"
        checks.append(_check(
            "abnormal_low_volatility",
            status,
            {"annualized_volatility": vol, "market_vol": market_vol, "vol_ratio": ratio},
            "annualized volatility suspiciously low vs market" if status != "PASS" else "volatility consistent with market",
            th["volatility_ratio"],
        ))

    # 3) target vs actual weight gap / position count
    avg_pos = None
    if "n_positions" in cols:
        avg_pos = float(daily["n_positions"].mean()) if daily["n_positions"].drop_nulls().len() else None
    avg_invested = None
    if avg_cash is not None:
        avg_invested = 1.0 - avg_cash
    elif "position_weight" in cols and daily["position_weight"].drop_nulls().len():
        avg_invested = float(daily["position_weight"].mean())
    gap = abs(1.0 - avg_invested) if avg_invested is not None else None
    if gap is None:
        checks.append(_check("target_vs_actual_weight_gap", "INCONCLUSIVE", {"avg_invested_ratio": None}, "position/cash weights unavailable"))
    else:
        status = "PASS"
        if expected_fully_invested:
            if gap >= th["weight_gap"]["fail"]:
                status = "FAIL"
            elif gap >= th["weight_gap"]["warning"]:
                status = "WARNING"
        checks.append(_check(
            "target_vs_actual_weight_gap",
            status,
            {"avg_invested_ratio": avg_invested, "mean_abs_gap_from_full_exposure": gap, "avg_positions": avg_pos},
            "realised weights materially below target full exposure" if status != "PASS" else "realised exposure close to target",
            th["weight_gap"],
        ))

    # 4) capital utilization anomaly
    util = avg_invested
    if util is None:
        checks.append(_check("capital_utilization", "INCONCLUSIVE", {}, "no position/cash weight data"))
    else:
        status = "PASS"
        if expected_fully_invested:
            if util < th["capital_utilization"]["fail"]:
                status = "FAIL"
            elif util < th["capital_utilization"]["warning"]:
                status = "WARNING"
        checks.append(_check(
            "capital_utilization",
            status,
            {"avg_position_weight": util, "avg_positions": avg_pos},
            "capital utilization anomaly (idle cash / lot rounding)" if status != "PASS" else "acceptable capital utilization",
            th["capital_utilization"],
        ))

    # 5) date misalignment
    sorted_ok = all(dates[i] <= dates[i + 1] for i in range(len(dates) - 1))
    dup = len(dates) != len(set(dates))
    date_problems: list[str] = []
    if not sorted_ok:
        date_problems.append("dates_not_sorted")
    if dup:
        date_problems.append("duplicate_dates")
    if benchmark_start is not None and dates[0] != benchmark_start:
        date_problems.append(f"start_mismatch:{dates[0]}!={benchmark_start}")
    if benchmark_end is not None and dates[-1] != benchmark_end:
        date_problems.append(f"end_mismatch:{dates[-1]}!={benchmark_end}")
    checks.append(_check(
        "date_alignment",
        "PASS" if not date_problems else "FAIL",
        {"start": str(dates[0]), "end": str(dates[-1]), "n_days": n, "problems": date_problems},
        "dates aligned" if not date_problems else "; ".join(date_problems),
        th["date_alignment"],
    ))

    # 6) return convention mismatch
    conventions: list[str] = []
    label = (benchmark_label or name).lower()
    if ("csi" in label or "index" in label) and "benchmark_index_nav" not in label:
        conventions.append("csi_index_benchmark")
    if "benchmark_index_nav" in cols:
        idx_vals = daily["benchmark_index_nav"].drop_nulls()
        if idx_vals.len() >= 2:
            conventions.append("price_index_series_present")
    conv_ok = True
    notes = []
    if "price_index" in role.lower() and benchmark_label and "total" in benchmark_label.lower():
        conv_ok = False
        notes.append("price index labelled as total return")
    checks.append(_check(
        "return_convention",
        "PASS" if conv_ok else "FAIL",
        {"role": role, "label": benchmark_label or name, "conventions": conventions},
        "convention declared: price index excludes dividends; portfolio series is total return" if conv_ok else "; ".join(notes),
    ))

    # 7) same-period comparison error: strategy/benchmark windows must match
    if benchmark_start is not None or benchmark_end is not None:
        mismatch = date_problems
        status = "PASS" if not mismatch else "FAIL"
        checks.append(_check(
            "same_period_comparison",
            status,
            {"series_start": str(dates[0]), "series_end": str(dates[-1]),
             "target_start": str(benchmark_start) if benchmark_start else None,
             "target_end": str(benchmark_end) if benchmark_end else None},
            "same-period comparison window matches" if status == "PASS" else "strategy vs benchmark period mismatch",
        ))
    else:
        checks.append(_check("same_period_comparison", "NOT_APPLICABLE", {}, "no reference period supplied"))

    # 8) label vs implementation role check (equal_weight_all with lots is NOT theoretical EW)
    if "equal_weight" in role.lower() and expected_fully_invested and avg_cash is not None and avg_cash >= th["cash_ratio"]["fail"]:
        checks.append(_check(
            "benchmark_definition_consistency",
            "FAIL",
            {"role": role, "avg_cash_weight": avg_cash, "avg_positions": avg_pos},
            "series labelled equal-weight market benchmark but holds mostly cash; it is a capital-constrained tradable strategy, not a market benchmark",
        ))
    else:
        checks.append(_check(
            "benchmark_definition_consistency",
            "PASS",
            {"role": role, "avg_cash_weight": avg_cash},
            "label consistent with realised exposure or explicitly tradable role",
        ))

    # 9) length
    min_days = th.get("min_period_days", {"warning": 20, "fail": 5})
    status = "PASS"
    if n < min_days["fail"]:
        status = "FAIL"
    elif n < min_days["warning"]:
        status = "WARNING"
    checks.append(_check("sufficient_history", status, {"n_days": n}, "series length check", min_days))

    failed = [c["check"] for c in checks if c["status"] == "FAIL"]
    warned = [c["check"] for c in checks if c["status"] == "WARNING"]
    inconclusive = [c["check"] for c in checks if c["status"] == "INCONCLUSIVE"]
    overall = "FAIL" if failed else ("WARNING" if warned else ("INCONCLUSIVE" if inconclusive else "PASS"))
    return {
        "name": name,
        "role": role,
        "overall_status": overall,
        "failed_checks": failed,
        "warning_checks": warned,
        "inconclusive_checks": inconclusive,
        "checks": checks,
        "metrics": _clean(m),
        "thresholds": th,
    }


def audit_backtest_artifact(
    store: DataStore,
    run_id: str,
    *,
    artifact_dir: Path | str | None = None,
    role: str = "strategy",
    expected_fully_invested: bool = True,
    benchmark_start: dt.date | None = None,
    benchmark_end: dt.date | None = None,
    market_vol: float | None = None,
) -> dict[str, Any]:
    """Audit a full engine backtest artifact directory (or compact phase3.5 nav)."""
    base = Path(artifact_dir) if artifact_dir else Path(store.settings.artifacts_dir) / "backtests" / run_id
    daily_path = base / "daily.parquet"
    if not daily_path.exists():
        # compact phase3.5 matrix format
        alt = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "nav" / f"{run_id}.parquet"
        if alt.exists():
            daily_path = alt
        else:
            raise QuantlabError(f"daily.parquet not found for run {run_id} under {base} or {alt}")
    daily = pl.read_parquet(daily_path)
    cfg: dict[str, Any] = {}
    cfg_path = base / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cfg = {}
    # compact Phase 3.5 matrix nav: enrich with run JSON metrics for audit evidence
    evidence_source = "daily.parquet"
    if "cash_weight" not in daily.columns:
        run_json = None
        for cand in (
            Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "runs" / f"{run_id}.json",
            Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "nav" / f"{run_id}.parquet",
        ):
            if cand.suffix == ".json" and cand.exists():
                try:
                    run_json = json.loads(cand.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    run_json = None
                break
        if run_json:
            m = run_json.get("metrics") or {}
            cw = m.get("avg_cash_weight")
            ap = m.get("avg_position_count")
            if cw is not None or ap is not None:
                exprs = []
                if cw is not None:
                    exprs.append(pl.lit(float(cw)).alias("cash_weight"))
                if ap is not None:
                    exprs.append(pl.lit(float(ap)).alias("n_positions"))
                daily = daily.with_columns(exprs)
            evidence_source = f"compact nav + run JSON metrics {run_json.get('run_id')}"
            if not cfg:
                cfg = run_json.get("config") or {"strategy": "equal_weight_all" if run_id.startswith("A3") or run_id.startswith("A4") else run_id}
            if expected_fully_invested and ("A3" in run_id or "A4" in run_id or "equal_weight" in str(cfg.get("strategy") or "")):
                role = role if role != "strategy" else "equal_weight_universe_benchmark"
    if market_vol is None and "benchmark_ew_nav" in daily.columns:
        vals = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
        ok = np.isfinite(vals) & (vals > 0)
        if ok.sum() > 5:
            r = np.diff(vals[ok]) / vals[ok][:-1]
            market_vol = float(np.std(r, ddof=1) * math.sqrt(252.0))
    result = audit_benchmark_series(
        name=run_id,
        daily=daily,
        role=role,
        expected_fully_invested=expected_fully_invested,
        market_vol=market_vol,
        benchmark_start=benchmark_start or (daily["date"].min() if daily.height else None),
        benchmark_end=benchmark_end or (daily["date"].max() if daily.height else None),
        benchmark_label=str(cfg.get("strategy") or run_id),
    )
    result["evidence_source"] = evidence_source
    result["config"] = cfg
    result["daily_path"] = str(daily_path)
    return _clean(result)
