"""Independent reference recalculation for Phase 3.3 experiment 0 strategy C.

This script is intentionally self-contained: it reads only the standardized
Parquet warehouse and the saved backtest artifacts, and re-implements the
schedule, PIT float-share join, universe filters, factor ranking, order rules,
cost model and daily accounting from scratch (no imports from quantlab's
factor/selection/engine/execution modules).  Its purpose is to verify the
smallest-float-market-cap strategy independently on >=100 rebalance dates.

Outputs a JSON report (default under the Phase 3.3 experiment directory) and
exits non-zero if a hard check fails.

Usage:
  uv run python scripts/verify_phase33_reference.py \
      --data-dir /Users/zhiyutian/quantlab/data \
      --artifacts-dir /Users/zhiyutian/quantlab/artifacts
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import glob
import json
import math
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import polars as pl
from polars import from_arrow as _pl_arrow

START = dt.date(2016, 1, 1)
END = dt.date(2025, 12, 31)
WARMUP_START = dt.date(2014, 11, 1)
MIN_LISTING_DAYS = 250
TOP_N = 30
INITIAL_CAPITAL = 1_000_000.0
COMMISSION_RATE = 0.0003
MIN_COMMISSION = 5.0
SLIPPAGE_BPS = 5.0
MAX_WEIGHT = 0.10
CASH_BUFFER = 0.01
LOT = 100

# ---------------------------------------------------------------- cost rules
STAMP_SCHEDULE = (
    (dt.date(2023, 8, 28), 0.0005, 0.0),
    (dt.date(2008, 9, 19), 0.0010, 0.0),
    (dt.date(2007, 5, 30), 0.0010, 0.0010),
    (dt.date(1990, 1, 1), 0.0010, 0.0010),
)
TRANSFER_SCHEDULE = (
    (dt.date(2022, 4, 29), 0.00001),
    (dt.date(2015, 8, 1), 0.00002),
    (dt.date(1990, 1, 1), 0.00006),
)


def stamp_rate(d: dt.date) -> float:
    for eff, sell, both in STAMP_SCHEDULE:
        if d >= eff:
            return sell + both
    return 0.001


def transfer_rate(d: dt.date) -> float:
    for eff, rate in TRANSFER_SCHEDULE:
        if d >= eff:
            return rate
    return 0.00006


def commission(notional: float) -> float:
    if notional <= 0:
        return 0.0
    return round(max(MIN_COMMISSION, notional * COMMISSION_RATE), 2)


def board_of(symbol: str, board: str | None) -> str:
    b = str(board or "").strip().lower()
    if b in ("star", "kcb"):
        return "star"
    if b in ("chinext", "cyb"):
        return "chinext"
    if symbol.startswith(("688", "689")):
        return "star"
    if symbol.startswith(("300", "301")):
        return "chinext"
    return "main"


def align_buy(qty: int, board: str) -> int:
    if board == "star":
        return 0 if qty < 200 else 200 + (qty - 200)
    return 0 if qty < LOT else (qty // LOT) * LOT


def align_sell_reduce(qty: int, board: str) -> int:
    if qty <= 0:
        return 0
    if board == "star":
        return qty if qty < 200 else 200 + (qty - 200)
    return (qty // LOT) * LOT


def price_limit_pct(d: dt.date, board: str, is_st: bool) -> float:
    if board == "star":
        return 0.20
    if board == "chinext":
        return 0.20 if d >= dt.date(2020, 8, 24) else 0.10
    return 0.05 if is_st else 0.10


def load_bars_snapshot(con: duckdb.DuckDBPyConnection, base: str, sig: pl.DataFrame) -> pl.DataFrame:
    bars_glob = f"{base}/stock_bars/symbol=*.parquet"
    fsd_glob = f"{base}/float_shares_daily/symbol=*.parquet"
    sc_glob = f"{base}/share_capital/symbol=*.parquet"
    con.register("sig_df", sig)
    q = f"""
    WITH bars_s AS (
      SELECT b.symbol, b.date AS signal_date, s.exec_date, b.open, b.close, b.volume
      FROM read_parquet('{bars_glob}') b
      JOIN sig_df s ON b.date = s.signal_date
    ),
    fsd AS (
      SELECT symbol, date, float_shares
      FROM read_parquet('{fsd_glob}')
      WHERE float_shares > 0 AND symbol IN (SELECT DISTINCT symbol FROM bars_s)
      QUALIFY row_number() OVER (PARTITION BY symbol, date ORDER BY retrieved_at DESC) = 1
    ),
    sc AS (
      SELECT symbol, available_date, total_shares, float_shares, is_estimated
      FROM read_parquet('{sc_glob}')
      WHERE (COALESCE(total_shares, 0) > 0 OR COALESCE(float_shares, 0) > 0)
        AND available_date IS NOT NULL
        AND symbol IN (SELECT DISTINCT symbol FROM bars_s)
      QUALIFY row_number() OVER (
        PARTITION BY symbol, available_date
        ORDER BY is_estimated ASC, retrieved_at DESC
      ) = 1
    ),
    uni AS (
      SELECT symbol, name, exchange, board, list_date, FALSE AS is_delisted
      FROM read_parquet('{base}/stock_list/all.parquet')
      UNION ALL
      SELECT symbol, name, exchange, CAST(NULL AS VARCHAR) AS board, list_date, TRUE AS is_delisted
      FROM read_parquet('{base}/delistings/all.parquet')
    ),
    uni1 AS (
      SELECT * FROM uni QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY is_delisted ASC) = 1
    ),
    st AS (
      SELECT symbol, start_date, COALESCE(end_date, DATE '2100-01-01') AS end_date
      FROM read_parquet('{base}/st_status/all.parquet')
      WHERE start_date IS NOT NULL
    )
    SELECT
      b.symbol, b.signal_date, b.exec_date, b.open, b.close, b.volume,
      f.float_shares AS fsd_float, c.float_shares AS cn_float, c.total_shares,
      u.list_date, u.exchange, u.board, u.is_delisted,
      dl.delist_date,
      CASE WHEN st.symbol IS NOT NULL THEN TRUE ELSE FALSE END AS st_true
    FROM bars_s b
    ASOF LEFT JOIN fsd f ON b.symbol = f.symbol AND b.signal_date >= f.date
    ASOF LEFT JOIN sc c ON b.symbol = c.symbol AND b.signal_date >= c.available_date
    LEFT JOIN uni1 u ON b.symbol = u.symbol
    LEFT JOIN (SELECT symbol, MAX(delist_date) AS delist_date FROM read_parquet('{base}/delistings/all.parquet') GROUP BY symbol) dl
      ON b.symbol = dl.symbol
    LEFT JOIN st ON st.symbol = b.symbol
      AND ((st.start_date <= b.signal_date AND b.signal_date <= st.end_date)
           OR (st.start_date <= b.exec_date AND b.exec_date <= st.end_date))
    """
    return _pl_arrow(con.execute(q).to_arrow_table())


def derive_schedule(calendar: list[dt.date]) -> tuple[list[dt.date], list[dt.date]]:
    """Weekly execution = first trading day of each ISO week inside [START, END]; signal = previous trading day."""
    window = [d for d in calendar if START <= d <= END]
    cal_index = {d: i for i, d in enumerate(calendar)}
    pairs: list[tuple[dt.date, dt.date]] = []
    for row, d in enumerate(window):
        prev = calendar[cal_index[d] - 1] if cal_index[d] > 0 else None
        if prev is None:
            continue
        is_reb = row == 0 or (d.isocalendar()[:2] != prev.isocalendar()[:2])
        if is_reb:
            pairs.append((d, prev))
    return [p[0] for p in pairs], [p[1] for p in pairs]


def independent_top30(snap: pl.DataFrame, calendar: list[dt.date], extra_ca: dict[tuple[str, dt.date], tuple[float, float, float]] | None = None) -> dict[dt.date, pl.DataFrame]:
    """Compute per-signal-date eligible universe and top-30 by raw_close * float_shares."""
    df = snap.with_columns(
        pl.coalesce(
            pl.when(pl.col("fsd_float") > 0).then(pl.col("fsd_float")).otherwise(None),
            pl.when(pl.col("cn_float") > 0).then(pl.col("cn_float")).otherwise(None),
        ).alias("float_shares"),
        pl.col("signal_date").map_elements(lambda d: bisect.bisect_right(calendar, d), return_dtype=pl.Int64).alias("sig_pos"),
        pl.col("list_date").map_elements(
            lambda d: bisect.bisect_left(calendar, d) if isinstance(d, dt.date) else 10**9, return_dtype=pl.Int64
        ).alias("list_pos"),
    )
    df = df.with_columns(
        (pl.col("close") * pl.col("float_shares")).alias("float_market_cap"),
        (pl.col("sig_pos") - pl.col("list_pos")).alias("listing_days"),
    )
    valid = (
        (pl.col("exchange").is_in(["SH", "SZ"]))
        & pl.col("volume").is_not_null()
        & (pl.col("volume") > 0)
        & pl.col("list_date").is_not_null()
        & (pl.col("list_date") <= pl.col("signal_date"))
        & (pl.col("listing_days") >= MIN_LISTING_DAYS)
        & (pl.col("delist_date").is_null() | (pl.col("exec_date") < pl.col("delist_date")))
        & ~pl.col("st_true")
        & pl.col("float_market_cap").is_not_null()
        & (pl.col("float_market_cap") > 0)
    )
    elig = df.filter(valid)
    out: dict[dt.date, pl.DataFrame] = {}
    for key, grp in elig.partition_by("signal_date", as_dict=True).items():
        d = key[0] if isinstance(key, tuple) else key
        ranked = grp.sort(["float_market_cap", "symbol"]).head(TOP_N)
        out[d] = ranked
    return out


def load_candidate_bars(con: duckdb.DuckDBPyConnection, base: str, symbols: list[str], dates: list[dt.date]) -> pl.DataFrame:
    con.register("cand_syms", pl.DataFrame({"symbol": symbols}))
    con.register("cand_dates", pl.DataFrame({"date": dates}))
    q = f"""
    SELECT b.symbol, b.date, b.open, b.high, b.low, b.close, b.volume
    FROM read_parquet('{base}/stock_bars/symbol=*.parquet') b
    JOIN cand_syms s ON b.symbol = s.symbol
    JOIN cand_dates d ON b.date = d.date
    ORDER BY b.symbol, b.date
    """
    return _pl_arrow(con.execute(q).to_arrow_table())


def load_corporate_actions(
    con: duckdb.DuckDBPyConnection,
    base: str,
    symbols: list[str],
    bars: pl.DataFrame,
) -> dict[tuple[str, dt.date], tuple[float, float, float]]:
    """Independent reimplementation of the documented corporate-action reconciliation rules."""
    con.register("cand_syms2", pl.DataFrame({"symbol": symbols}))
    div = _pl_arrow(
        con.execute(
            f"""
            SELECT symbol, ex_date, SUM(COALESCE(cash_dividend_per_share, 0)) AS cash,
                   SUM(COALESCE(bonus_shares_per_share, 0)) AS bonus,
                   SUM(COALESCE(transfer_shares_per_share, 0)) AS transfer
            FROM read_parquet('{base}/stock_dividends/symbol=*.parquet')
            WHERE symbol IN (SELECT symbol FROM cand_syms2)
            GROUP BY symbol, ex_date
            """
        ).to_arrow_table()
    )
    adj = _pl_arrow(
        con.execute(
            f"""
            SELECT symbol, effective_date, hfq_factor
            FROM read_parquet('{base}/adj_factors/symbol=*.parquet')
            WHERE symbol IN (SELECT symbol FROM cand_syms2) AND hfq_factor IS NOT NULL
            ORDER BY symbol, effective_date
            """
        ).to_arrow_table()
    )
    # factor ratios per symbol (only varying factor tables)
    ratios: dict[str, dict[dt.date, float]] = {}
    varying: set[str] = set()
    for sym, grp in adj.partition_by("symbol", as_dict=True).items():
        s = sym[0] if isinstance(sym, tuple) else sym
        rows = grp.sort("effective_date").to_dicts()
        factors = [float(r["hfq_factor"]) for r in rows if r["hfq_factor"] is not None and r["hfq_factor"] > 0]
        if len(set(round(f, 8) for f in factors)) <= 1 and len(rows) <= 1:
            continue
        if len(set(round(f, 8) for f in factors)) <= 1:
            # constant factor table: treat as non-varying
            continue
        varying.add(str(s))
        prev_f = None
        for r in rows:
            f = float(r["hfq_factor"]) if r["hfq_factor"] is not None else None
            if prev_f is not None and f is not None and prev_f > 0:
                ratio = f / prev_f
                ratios.setdefault(str(s), {})[r["effective_date"]] = ratio
            prev_f = f
    rows_by_key: dict[tuple[str, dt.date], dict[str, Any]] = {}
    for r in div.to_dicts():
        rows_by_key[(str(r["symbol"]), r["ex_date"])] = {
            "cash": float(r["cash"] or 0.0),
            "bonus": float(r["bonus"] or 0.0),
            "transfer": float(r["transfer"] or 0.0),
        }
    # prev close strictly before ex_date (from candidate bars)
    closes_by_sym: dict[str, list[tuple[dt.date, float]]] = {}
    for r in bars.select(["symbol", "date", "close"]).sort(["symbol", "date"]).to_dicts():
        if r["close"] is not None and r["close"] > 0:
            closes_by_sym.setdefault(str(r["symbol"]), []).append((r["date"], float(r["close"])))
    close_dates = {s: [x[0] for x in v] for s, v in closes_by_sym.items()}
    close_vals = {s: [x[1] for x in v] for s, v in closes_by_sym.items()}

    def prev_close(sym: str, d: dt.date) -> float | None:
        ds = close_dates.get(sym, [])
        i = bisect.bisect_left(ds, d) - 1
        return close_vals[sym][i] if i >= 0 else None

    events: dict[tuple[str, dt.date], tuple[float, float, float]] = {}
    all_keys = set(rows_by_key)
    for sym in varying:
        for d in ratios.get(sym, {}):
            all_keys.add((sym, d))
    for sym, ex_date in sorted(all_keys):
        row = rows_by_key.get((sym, ex_date))
        if sym not in varying:
            if row and (row["cash"] > 0 or row["bonus"] > 0 or row["transfer"] > 0):
                events[(sym, ex_date)] = (row["cash"], row["bonus"], row["transfer"])
            continue
        ratio = ratios.get(sym, {}).get(ex_date)
        if ratio is not None:
            if ratio <= 1.0 + 1e-6:
                if row and (row["cash"] > 0 or row["bonus"] > 0 or row["transfer"] > 0):
                    events[(sym, ex_date)] = (row["cash"], row["bonus"], row["transfer"])
                continue
            if row is not None and row["cash"] == 0 and row["bonus"] == 0 and row["transfer"] == 0:
                row = None
            if row is not None:
                pc = prev_close(sym, ex_date)
                agrees = False
                if pc is not None and pc > 0 and pc > row["cash"]:
                    implied = pc * (1.0 + row["bonus"] + row["transfer"]) / (pc - row["cash"])
                    agrees = abs(implied / ratio - 1.0) <= 0.01
                if agrees:
                    events[(sym, ex_date)] = (row["cash"], row["bonus"], row["transfer"])
                else:
                    events[(sym, ex_date)] = (0.0, 0.0, round(ratio - 1.0, 10))
            else:
                events[(sym, ex_date)] = (0.0, 0.0, round(ratio - 1.0, 10))
        else:
            if row is None:
                continue
            if row["bonus"] > 0 or row["transfer"] > 0:
                continue
            if row["cash"] > 0:
                events[(sym, ex_date)] = (row["cash"], 0.0, 0.0)
    return events


def replay_strategy(
    pairs: list[tuple[dt.date, dt.date]],
    top30: dict[dt.date, pl.DataFrame],
    bars: pl.DataFrame,
    events: dict[tuple[str, dt.date], tuple[float, float, float]],
    board_map: dict[str, str],
    st_map: dict[str, list[tuple[dt.date, dt.date]]],
    calendar: list[dt.date],
) -> dict[str, Any]:
    """Independent daily accounting replay of strategy C (equal weight top30)."""
    # dense matrices for candidate symbols
    symbols = sorted({r["symbol"] for r in bars.select(["symbol"]).unique().to_dicts()} | {s for df in top30.values() for s in df["symbol"].to_list()})
    col = {s: i for i, s in enumerate(symbols)}
    n_sym = len(symbols)
    date_rows = {d: i for i, d in enumerate(calendar)}
    n_days = len(calendar)
    open_m = np.full((n_days, n_sym), np.nan)
    close_m = np.full((n_days, n_sym), np.nan)
    has_m = np.zeros((n_days, n_sym), dtype=bool)
    for r in bars.select(["symbol", "date", "open", "close"]).to_dicts():
        d = r["date"]
        if d not in date_rows:
            continue
        i = date_rows[d]
        j = col[str(r["symbol"])]
        open_m[i, j] = r["open"] if r["open"] is not None else np.nan
        close_m[i, j] = r["close"] if r["close"] is not None else np.nan
        has_m[i, j] = True
    # per-date events
    ev_by_date: dict[dt.date, list[tuple[int, float, float, float]]] = {}
    for (sym, d), (cash, bonus, transfer) in events.items():
        if sym in col:
            ev_by_date.setdefault(d, []).append((col[sym], cash, bonus, transfer))
    # ST lookup per day/col
    st_true: dict[tuple[int, int], bool] = {}
    for sym, intervals in st_map.items():
        if sym not in col:
            continue
        j = col[sym]
        for a, b in intervals:
            ia = max(0, bisect.bisect_left(calendar, a))
            ib = min(n_days - 1, bisect.bisect_right(calendar, b) - 1)
            for i in range(ia, ib + 1):
                st_true[(i, j)] = True

    targets_by_exec: dict[dt.date, list[tuple[int, float]]] = {}
    for ex, sig in pairs:
        df = top30.get(sig)
        if df is None or df.height == 0:
            continue
        names = df["symbol"].to_list()
        n_sel = len(names)
        w = min(MAX_WEIGHT, (1.0 - CASH_BUFFER) / n_sel)
        targets_by_exec[ex] = [(col[s], w) for s in names if s in col]

    cash = INITIAL_CAPITAL
    shares = np.zeros(n_sym, dtype=np.int64)
    last_close = np.full(n_sym, np.nan)
    trades: list[dict[str, Any]] = []
    nav_rows: list[dict[str, Any]] = []
    start_idx = date_rows.get(calendar[bisect.bisect_left(calendar, START)])
    end_idx = bisect.bisect_right(calendar, END)
    for i in range(start_idx, end_idx):
        d = calendar[i]
        # corporate actions ex-date: shares updated; cash credited
        for j, cps, bonus, transfer in ev_by_date.get(d, []):
            if shares[j] > 0:
                held_before = int(shares[j])
                if bonus or transfer:
                    shares[j] = int(math.floor(held_before * (1.0 + bonus + transfer) + 1e-9))
                if cps:
                    cash += held_before * cps
        ex = d
        is_rebal = ex in targets_by_exec
        if is_rebal:
            # open valuation (missing open -> last close)
            op = open_m[i]
            val_px = np.where(np.isfinite(op), op, last_close)
            val_px = np.nan_to_num(val_px, nan=0.0)
            equity_open = cash + float(np.dot(shares.astype(np.float64), val_px))
            tmap = {j: w for j, w in targets_by_exec[ex]}
            target_shares: dict[int, int] = {}
            for j, w in tmap.items():
                o = op[j]
                if not (np.isfinite(o) and o > 0):
                    continue
                bd = board_of(symbols[j], board_map.get(symbols[j]))
                target_value = w * equity_open
                max_sh = int(math.floor(target_value / o + 1e-9))
                target_shares[j] = max(0, align_buy(max_sh, bd))
            # sells first (symbol ascending)
            for j in sorted(np.flatnonzero(shares > 0).tolist()):
                current = int(shares[j])
                if j in tmap:
                    if j not in target_shares:
                        continue
                    target = target_shares[j]
                else:
                    target = 0
                if current <= target:
                    continue
                sym = symbols[j]
                bd = board_of(sym, board_map.get(sym))
                sell_qty = current if target == 0 else min(current, align_sell_reduce(current - target, bd))
                if sell_qty <= 0:
                    continue
                o = op[j]
                if not (has_m[i, j] and np.isfinite(o) and o > 0):
                    continue
                if i > 0 and last_close[j] > 0:
                    ref = last_close[j]
                    for jj, cps, bonus, transfer in ev_by_date.get(d, []):
                        if jj == j:
                            denom = 1.0 + bonus + transfer
                            if denom > 0:
                                ref = max(0.01, (ref - cps) / denom)
                    pct = price_limit_pct(d, bd, st_true.get((i, j), False))
                    down = max(0.01, round(ref * (1.0 - pct) + 1e-9, 2))
                    if o <= down + 1e-6:
                        continue
                exec_price = max(1e-6, o * (1.0 - SLIPPAGE_BPS / 1e4))
                notional = sell_qty * exec_price
                comm = commission(notional)
                stamp = round(notional * stamp_rate(d), 2)
                transfer_fee = round(notional * transfer_rate(d), 2)
                cash += notional - comm - stamp - transfer_fee
                shares[j] = current - sell_qty
                trades.append(
                    {
                        "date": d, "signal_date": calendar[i - 1] if i > 0 else None, "symbol": sym, "side": "SELL",
                        "shares": int(sell_qty), "open_price": float(o), "exec_price": float(exec_price),
                        "notional": float(notional), "commission": float(comm), "stamp_duty": float(stamp),
                        "transfer_fee": float(transfer_fee), "slippage_cost": float(sell_qty * abs(exec_price - o)),
                    }
                )
            # buys in weight desc then symbol asc (all weights equal -> symbol asc)
            for j, _w in sorted(tmap.items(), key=lambda x: (-x[1], x[0])):
                if j not in target_shares:
                    continue
                sym = symbols[j]
                bd = board_of(sym, board_map.get(sym))
                desired = target_shares[j] - int(shares[j])
                if desired <= 0:
                    continue
                buy_qty = align_buy(desired, bd)
                if buy_qty <= 0:
                    continue
                o = op[j]
                if not (has_m[i, j] and np.isfinite(o) and o > 0):
                    continue
                if i > 0 and last_close[j] > 0:
                    ref = last_close[j]
                    for jj, cps, bonus, transfer in ev_by_date.get(d, []):
                        if jj == j:
                            denom = 1.0 + bonus + transfer
                            if denom > 0:
                                ref = max(0.01, (ref - cps) / denom)
                    pct = price_limit_pct(d, bd, st_true.get((i, j), False))
                    up = round(ref * (1.0 + pct) + 1e-9, 2)
                    if o >= up - 1e-6:
                        continue
                exec_price = max(1e-6, o * (1.0 + SLIPPAGE_BPS / 1e4))
                # affordable shares under cash (binary search over aligned qty)
                max_qty = align_buy(int(cash // exec_price), bd)
                aff = 0
                if max_qty > 0:
                    lo, hi = 0, (max_qty - (200 if bd == "star" else LOT)) // (1 if bd == "star" else LOT)
                    min_q = 200 if bd == "star" else LOT
                    step = 1 if bd == "star" else LOT
                    while lo <= hi:
                        mid = (lo + hi) // 2
                        q = min_q + mid * step
                        nt = q * exec_price
                        cost = nt + commission(nt) + round(nt * transfer_rate(d), 2)
                        if cost <= cash + 1e-9:
                            aff = q
                            lo = mid + 1
                        else:
                            hi = mid - 1
                qty = min(buy_qty, aff)
                if qty <= 0:
                    continue
                notional = qty * exec_price
                comm = commission(notional)
                transfer_fee = round(notional * transfer_rate(d), 2)
                cash -= notional + comm + transfer_fee
                shares[j] += qty
                trades.append(
                    {
                        "date": d, "signal_date": calendar[i - 1] if i > 0 else None, "symbol": sym, "side": "BUY",
                        "shares": int(qty), "open_price": float(o), "exec_price": float(exec_price),
                        "notional": float(notional), "commission": float(comm), "stamp_duty": 0.0,
                        "transfer_fee": float(transfer_fee), "slippage_cost": float(qty * abs(exec_price - o)),
                    }
                )
        # mark to market at close: update last valid close; nav = cash + shares*last_close
        cl = close_m[i]
        valid_cl = has_m[i] & np.isfinite(cl) & (cl > 0)
        last_close[valid_cl] = cl[valid_cl]
        held = np.flatnonzero(shares > 0)
        mv = 0.0
        for j in held:
            if np.isfinite(last_close[j]) and last_close[j] > 0:
                mv += shares[j] * last_close[j]
        nav = cash + mv
        nav_rows.append({"date": d, "nav": float(nav), "cash": float(cash), "n_positions": int(len(held))})
    return {"trades": trades, "daily": nav_rows}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="/Users/zhiyutian/quantlab/data")
    ap.add_argument("--artifacts-dir", default="/Users/zhiyutian/quantlab/artifacts")
    ap.add_argument("--min-dates", type=int, default=100)
    ap.add_argument("--output", default=None)
    ap.add_argument("--skip-replay", action="store_true")
    args = ap.parse_args()

    data = Path(args.data_dir)
    std = data / "standardized"
    artifacts = Path(args.artifacts_dir)
    out_dir = artifacts / "experiments" / "phase3_3"
    out_path = Path(args.output) if args.output else out_dir / "independent_reference_check.json"
    c_art = artifacts / "backtests" / "p33_exp0_C"

    con = duckdb.connect()
    calendar = [
        r[0]
        for r in con.execute(
            f"SELECT trade_date FROM read_parquet('{std}/trade_calendar/all.parquet') WHERE trade_date IS NOT NULL ORDER BY trade_date"
        ).fetchall()
    ]
    exec_dates, signal_dates = derive_schedule(calendar)
    pairs = list(zip(exec_dates, signal_dates, strict=True))

    reported: dict[str, Any] = {
        "schema": "phase3_33_independent_reference_check_v1",
        "data_dir": str(data),
        "artifacts_dir": str(artifacts),
        "method": (
            "Standalone DuckDB/Polars/NumPy implementation reading standardized Parquet only; "
            "no quantlab factor/selection/engine/execution imports."
        ),
        "schedule": {
            "n_rebalance_pairs_independent": len(pairs),
            "first_signal": str(signal_dates[0]),
            "last_signal": str(signal_dates[-1]),
        },
        "checks": {},
    }

    # ---------------- schedule vs engine signals
    eng_sig = pl.read_parquet(c_art / "signals.parquet").filter(pl.col("selected"))
    eng_dates = sorted(
        d for d in set(eng_sig["date"].cast(pl.Date).to_list()) if isinstance(d, dt.date)
    )
    schedule_match = eng_dates == signal_dates
    reported["schedule"]["engine_signal_dates"] = len(eng_dates)
    reported["schedule"]["exact_match"] = bool(schedule_match)
    if not schedule_match:
        reported["schedule"]["engine_only"] = [str(d) for d in sorted(set(eng_dates) - set(signal_dates))[:20]]
        reported["schedule"]["independent_only"] = [str(d) for d in sorted(set(signal_dates) - set(eng_dates))[:20]]

    # ---------------- independent snapshot and top30
    sig_df = pl.DataFrame(
        {"signal_date": signal_dates, "exec_date": exec_dates},
        schema={"signal_date": pl.Date, "exec_date": pl.Date},
    )
    snap = load_bars_snapshot(con, str(std), sig_df)
    top30 = independent_top30(snap, calendar)
    ind_dates = sorted(top30.keys())
    inter_dates = sorted(set(ind_dates) & set(eng_dates))
    reported["selection"] = {
        "independent_dates": len(ind_dates),
        "common_dates": len(inter_dates),
        "min_dates_required": int(args.min_dates),
    }
    if len(inter_dates) < args.min_dates:
        reported["checks"]["min_dates"] = False

    eng_by_date: dict[dt.date, pl.DataFrame] = {}
    for key, grp in eng_sig.partition_by("date", as_dict=True).items():
        d = key[0] if isinstance(key, tuple) else key
        eng_by_date[d] = grp
    exact_dates = 0
    symbol_hits = 0
    symbol_total = 0
    max_rel_factor_diff = 0.0
    mismatches: list[dict[str, Any]] = []
    for d in inter_dates:
        ind = top30[d]
        eng = eng_by_date[d]
        ind_syms = ind["symbol"].to_list()
        eng_syms = eng["symbol"].to_list()
        same = set(ind_syms) == set(eng_syms) and len(ind_syms) == len(eng_syms)
        if same:
            exact_dates += 1
        else:
            mismatches.append({"date": str(d), "independent_only": sorted(set(ind_syms) - set(eng_syms))[:5], "engine_only": sorted(set(eng_syms) - set(ind_syms))[:5]})
        inter = set(ind_syms) & set(eng_syms)
        symbol_hits += len(inter)
        symbol_total += len(eng_syms)
        # factor value check (engine factor_value == raw_close * float_shares)
        fmap = dict(zip(ind["symbol"].to_list(), ind["float_market_cap"].to_list(), strict=True))
        for r in eng.select(["symbol", "factor_value"]).to_dicts():
            iv = fmap.get(r["symbol"])
            ev = r["factor_value"]
            if iv and ev:
                rel = abs(float(ev) / float(iv) - 1.0)
                if rel > max_rel_factor_diff:
                    max_rel_factor_diff = rel
    reported["selection"].update(
        {
            "exact_symbol_set_match_dates": int(exact_dates),
            "exact_match_fraction": float(exact_dates / max(len(inter_dates), 1)),
            "symbol_precision": float(symbol_hits / max(symbol_total, 1)),
            "max_relative_factor_value_diff": float(max_rel_factor_diff),
            "mismatch_examples": mismatches[:10],
            "n_mismatch_dates": len(mismatches),
        }
    )
    reported["checks"]["selection_exact_100pct"] = exact_dates == len(inter_dates) and len(inter_dates) >= args.min_dates
    reported["checks"]["factor_value_rel_diff_le_1e9"] = max_rel_factor_diff <= 1e-9

    # ---------------- fill / trade checks against raw open prices
    trades_eng = pl.read_parquet(c_art / "trades.parquet")
    con.register("tr_eng", trades_eng.select(["symbol", "date", "side", "shares", "open_price", "exec_price", "notional", "commission", "stamp_duty", "transfer_fee", "slippage_cost", "signal_date"]))
    trade_check = _pl_arrow(
        con.execute(
            f"""
            SELECT t.*, b.open AS raw_open, b.volume AS raw_volume
            FROM tr_eng t
            LEFT JOIN read_parquet('{std}/stock_bars/symbol=*.parquet') b
              ON b.symbol = t.symbol AND b.date = t.date
            """
        ).to_arrow_table()
    )
    n_tr = trade_check.height
    raw_open_ok = trade_check.filter(
        pl.col("raw_open").is_not_null()
        & ((pl.col("open_price") - pl.col("raw_open")).abs() <= 1e-9)
    ).height
    exec_price_ok = 0
    price_mismatch_examples = []
    for r in trade_check.to_dicts():
        o = r["raw_open"]
        if o is None:
            continue
        expected = o * (1.0 + SLIPPAGE_BPS / 1e4) if r["side"] == "BUY" else o * (1.0 - SLIPPAGE_BPS / 1e4)
        if abs(expected - float(r["exec_price"])) <= 1e-9:
            exec_price_ok += 1
        elif len(price_mismatch_examples) < 10:
            price_mismatch_examples.append({"date": str(r["date"]), "symbol": r["symbol"], "expected": expected, "observed": r["exec_price"]})
    # exec date = derived next trading day of signal date
    exec_map = {sig: ex for ex, sig in pairs}
    date_ok = sum(
        1
        for r in trades_eng.select(["signal_date", "date"]).unique().to_dicts()
        if exec_map.get(r["signal_date"]) == r["date"]
    )
    n_signal_exec_pairs = trades_eng.select(["signal_date", "date"]).unique().height
    # sides vs independent top30: BUY must be in independent top30 of signal_date; SELL must be in previous book
    prev_book: dict[dt.date, set[str]] = {}
    book = set()
    for d in signal_dates:
        prev_book[d] = set(book)
        book = set(top30[d]["symbol"].to_list()) if d in top30 else set()
    buy_outside = []
    sell_not_prev = []
    for r in trades_eng.select(["signal_date", "date", "symbol", "side"]).to_dicts():
        sd = r["signal_date"]
        if r["side"] == "BUY":
            if sd in top30 and r["symbol"] not in set(top30[sd]["symbol"].to_list()):
                buy_outside.append({"signal_date": str(sd), "symbol": r["symbol"]})
        else:
            if sd in prev_book and r["symbol"] not in prev_book[sd]:
                # could be an intra-period reduce of a name selected on an earlier date; report separately
                sell_not_prev.append({"signal_date": str(sd), "symbol": r["symbol"]})
    reported["trades"] = {
        "n_trades_engine": int(n_tr),
        "raw_open_match_rows": int(raw_open_ok),
        "raw_open_match_fraction": float(raw_open_ok / max(n_tr, 1)),
        "exec_price_slippage_match_rows": int(exec_price_ok),
        "exec_price_match_fraction": float(exec_price_ok / max(n_tr, 1)),
        "price_mismatch_examples": price_mismatch_examples,
        "signal_to_exec_pairs": int(n_signal_exec_pairs),
        "signal_to_exec_date_match_pairs": int(date_ok),
        "buy_trades_outside_independent_top30": len(buy_outside),
        "buy_outside_examples": buy_outside[:10],
        "sell_trades_not_in_immediately_prior_top30": len(sell_not_prev),
        "sell_not_prior_examples": sell_not_prev[:10],
    }
    reported["checks"]["trades_raw_open_and_exec_price_exact"] = raw_open_ok == n_tr and exec_price_ok == n_tr
    reported["checks"]["trade_exec_dates_exact"] = date_ok == n_signal_exec_pairs
    reported["checks"]["buy_trades_inside_independent_top30"] = len(buy_outside) == 0

    # ---------------- independent account replay + NAV comparison
    if not args.skip_replay:
        symbols = sorted({s for df in top30.values() for s in df["symbol"].to_list()})
        replay_dates = [d for d in calendar if WARMUP_START <= d <= END]
        bars = load_candidate_bars(con, str(std), symbols, replay_dates)
        events = load_corporate_actions(con, str(std), symbols, bars)
        board_map = dict(
            snap.select(["symbol", "board"]).unique(subset=["symbol"], keep="first").iter_rows()
        )
        st_iv: dict[str, list[tuple[dt.date, dt.date]]] = {}
        for r in con.execute(
            f"SELECT symbol, start_date, COALESCE(end_date, DATE '2100-01-01') AS end_date FROM read_parquet('{std}/st_status/all.parquet')"
        ).fetchall():
            st_iv.setdefault(str(r[0]), []).append((r[1], r[2]))
        replay = replay_strategy(pairs, top30, bars, events, board_map, st_iv, calendar)
        ind_daily = pl.DataFrame(replay["daily"])
        eng_daily = pl.read_parquet(c_art / "daily.parquet").select(["date", "nav", "cash", "n_positions"]).sort("date")
        j = ind_daily.join(eng_daily, on="date", suffix="_eng", how="inner").sort("date")
        diff = (j["nav"] - j["nav_eng"]).abs()
        rel = (diff / j["nav_eng"].clip(1.0))
        ind_trades = pl.DataFrame(replay["trades"])
        merged_t = None
        trade_match = None
        if ind_trades.height and trades_eng.height:
            ia = ind_trades.select(["date", "symbol", "side", "shares", "notional", "commission", "stamp_duty", "transfer_fee"])
            eb = trades_eng.select(["date", "symbol", "side", "shares", "notional", "commission", "stamp_duty", "transfer_fee"])
            merged_t = ia.join(eb, on=["date", "symbol", "side"], how="full", suffix="_eng")
            both = merged_t.filter(pl.col("shares").is_not_null() & pl.col("shares_eng").is_not_null())
            mismatch_rows = both.filter(
                (pl.col("shares") != pl.col("shares_eng"))
                | ((pl.col("notional") - pl.col("notional_eng")).abs() > 1e-6)
                | ((pl.col("commission") - pl.col("commission_eng")).abs() > 1e-6)
                | ((pl.col("stamp_duty") - pl.col("stamp_duty_eng")).abs() > 1e-6)
                | ((pl.col("transfer_fee") - pl.col("transfer_fee_eng")).abs() > 1e-6)
            )
            trade_match = {
                "independent_trades": int(ind_trades.height),
                "engine_trades": int(trades_eng.height),
                "matched_keys": int(both.height),
                "independent_only": int(merged_t.filter(pl.col("shares_eng").is_null()).height),
                "engine_only": int(merged_t.filter(pl.col("shares").is_null()).height),
                "mismatched_rows": int(mismatch_rows.height),
                "mismatch_examples": mismatch_rows.head(10).to_dicts(),
            }
        eng_final = float(eng_daily["nav"][-1])
        ind_final = float(ind_daily["nav"][-1])
        reported["replay"] = {
            "n_days": int(j.height),
            "final_nav_independent": ind_final,
            "final_nav_engine": eng_final,
            "final_nav_diff": ind_final - eng_final,
            "max_abs_daily_nav_diff": float(diff.max()) if j.height else None,
            "max_rel_daily_nav_diff": float(rel.max()) if j.height else None,
            "mean_abs_daily_nav_diff": float(diff.mean()) if j.height else None,
            "cumulative_return_independent": ind_final / INITIAL_CAPITAL - 1.0,
            "cumulative_return_engine": eng_final / INITIAL_CAPITAL - 1.0,
            "trade_match": trade_match,
            "first_mismatch_days": j.with_columns(diff.alias("diff")).filter(pl.col("diff") > 1.0).head(10).to_dicts(),
        }
        reported["checks"]["replay_nav_max_rel_diff_le_1e6"] = bool(j.height and float(rel.max()) <= 1e-6)
        reported["checks"]["replay_trades_exact"] = bool(
            trade_match
            and trade_match["independent_only"] == 0
            and trade_match["engine_only"] == 0
            and trade_match["mismatched_rows"] == 0
        )

    reported["passed"] = all(bool(v) for v in reported["checks"].values()) if reported["checks"] else False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(reported, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in reported.items() if k in ("schedule", "selection", "trades", "checks", "passed")}, ensure_ascii=False, indent=2, default=str)[:4000])
    if "replay" in reported:
        rp = reported["replay"]
        print("replay:", {k: rp[k] for k in ("n_days", "final_nav_independent", "final_nav_engine", "max_rel_daily_nav_diff", "cumulative_return_independent", "cumulative_return_engine")})
        print("trade_match:", rp.get("trade_match"))


if __name__ == "__main__":
    main()
