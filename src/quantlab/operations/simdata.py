"""Self-contained synthetic TEST DATA builder for isolated scheduler/automation simulations.

Never touches production data/artifacts; every dataset is labelled
``synthetic_test:simulation``.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import polars as pl

from quantlab import schemas
from quantlab.config import Settings
from quantlab.storage.store import DataStore, partition_key_for, write_parquet_atomic


def business_days(start: dt.date, n: int) -> list[dt.date]:
    out: list[dt.date] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def write_dataset_frame(store: DataStore, dataset: str, frame: pl.DataFrame, *, symbol: str | None = None) -> None:
    spec = schemas.SPECS[dataset]
    norm = schemas.normalize_frame(frame, spec)
    key = partition_key_for(dataset, symbol=symbol)
    path = store.standard_path(dataset, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_parquet_atomic(norm, path)


def make_simulation_store(root: Path, *, n_days: int = 330) -> tuple[DataStore, list[dt.date], list[str], list[str]]:
    store = DataStore(Settings(data_dir=root / "data", artifacts_dir=root / "art"))
    store.init()
    dates = business_days(dt.date(2024, 1, 2), n_days)
    symbols = ["000001", "000002", "300001", "600000", "600001"]
    exchanges = {"000001": "SZ", "000002": "SZ", "300001": "SZ", "600000": "SH", "600001": "SH"}
    boards = {"000001": "main", "000002": "main", "300001": "chinext", "600000": "main", "600001": "main"}
    index_symbols = ["000300", "000905", "000852", "932000"]
    write_dataset_frame(store, "trade_calendar", pl.DataFrame({"trade_date": dates}, schema={"trade_date": pl.Date}))
    write_dataset_frame(store, "stock_list", pl.DataFrame({
        "symbol": symbols, "name": [f"SIM {s}" for s in symbols], "exchange": [exchanges[s] for s in symbols],
        "board": [boards[s] for s in symbols], "list_date": [dates[0]] * len(symbols),
        "as_of_date": [dates[-1]] * len(symbols), "source": ["synthetic_test:simulation"] * len(symbols),
    }))
    write_dataset_frame(store, "delistings", pl.DataFrame(schema=schemas.SPECS["delistings"].schema))
    # bars
    for si, sym in enumerate(symbols):
        p = 10.0 + 3.0 * si
        rows = []
        for i, d in enumerate(dates):
            step = 0.18 * math.sin((i + 7 * si) / 9.0) + 0.015 * ((si % 3) - 1)
            p = round(max(2.0, p * (1.0 + step * 0.05) + step * 0.15), 3)
            op = round(p * (1.0 + 0.002 * math.sin(i + si)), 4)
            rows.append({
                "symbol": sym, "date": d, "open": op, "high": round(max(op, p) * 1.01, 4),
                "low": round(min(op, p) * 0.99, 4), "close": p, "volume": 1_000_000.0,
                "amount": round(p * 1_000_000.0, 2), "pct_chg_pct": None, "turnover_rate_pct": None,
                "source": "synthetic_test:simulation",
            })
        write_dataset_frame(store, "stock_bars", pl.DataFrame(rows, schema=schemas.SPECS["stock_bars"].schema), symbol=sym)
        write_dataset_frame(store, "adj_factors", pl.DataFrame({
            "symbol": [sym], "effective_date": [dt.date(1900, 1, 1)], "hfq_factor": [1.0], "source": ["synthetic_test:simulation"],
        }), symbol=sym)
        write_dataset_frame(store, "stock_dividends", pl.DataFrame({
            "symbol": [sym], "ex_date": [dates[-1]], "cash_dividend_per_share": [0.0], "bonus_shares_per_share": [0.0],
            "transfer_shares_per_share": [0.0], "record_date": [None], "pay_date": [None], "plan_progress": ["synthetic"],
            "source": ["synthetic_test:simulation"],
        }), symbol=sym)
    for ii, sym in enumerate(index_symbols):
        rows = []
        base = 3000.0 + 100.0 * ii
        for i, d in enumerate(dates):
            c = base + 3.0 * i + 5.0 * math.sin(i / 11.0 + ii)
            rows.append({
                "symbol": sym, "date": d, "open": round(c * 0.999, 4), "high": round(c * 1.01, 4),
                "low": round(c * 0.99, 4), "close": round(c, 4), "volume": 10_000_000.0,
                "amount": round(c * 10_000_000.0, 2), "pct_chg_pct": None, "turnover_rate_pct": None,
                "source": "synthetic_test:simulation",
            })
        write_dataset_frame(store, "index_bars", pl.DataFrame(rows, schema=schemas.SPECS["index_bars"].schema), symbol=sym)
    return store, dates, symbols, index_symbols
