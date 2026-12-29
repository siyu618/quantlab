"""Synthetic TEST DATA helpers for Phase 7 paper trading tests (never real data)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.paper.account import AccountService
from quantlab.paper.broker import BrokerConfig
from quantlab.paper.data import MarketData
from quantlab.paper.db import PaperStore
from quantlab.paper.oms import OMS
from quantlab.paper.protocol import freeze_protocol, init_paper_accounts, save_paper_prediction
from quantlab.storage.store import DataStore
from tests.helpers import PortfolioSyntheticProvider, n_business_days


class LongPortfolioSyntheticProvider(PortfolioSyntheticProvider):
    """Extends the synthetic provider to 330 trading days so 250-day listing eligibility holds."""

    def __init__(self, n_days: int = 330):
        super().__init__()
        self.start = dt.date(2024, 1, 2)
        self.dates = n_business_days(self.start, n_days)
        self.end_date = self.dates[-1]
        self.today = self.end_date
        self.closes = {}
        self.opens = {}
        for si, sym in enumerate(self.symbols):
            p = 10.0 + 3.0 * si
            cs: list[float] = []
            os_: list[float] = []
            for i in range(len(self.dates)):
                step = 0.18 * np.sin((i + 7 * si) / 9.0) + 0.015 * ((si % 3) - 1)
                p = round(max(2.0, p * (1.0 + step * 0.05) + step * 0.15), 3)
                cs.append(p)
                os_.append(round(p * (1.0 + 0.002 * np.sin(i + si)), 4))
            self.closes[sym] = cs
            self.opens[sym] = os_
        keep_idx = [i for i, d in enumerate(self.dates) if d <= dt.date(2024, 6, 20)]
        self.dates_for = {s: (keep_idx if s == "000999" else list(range(len(self.dates)))) for s in self.symbols}
        self.ex_000001 = self.dates[60]
        self.pay_000001 = self.dates[64]
        self.cash_000001 = 0.5
        self.transfer_000001 = 0.2
        self.ex_600000 = self.dates[70]
        self.cash_600000 = 0.3
        self.factor_events = {s: [(dt.date(1900, 1, 1), 1.0)] for s in self.symbols}
        for sym in ("000001", "600000"):
            ex = self.ex_000001 if sym == "000001" else self.ex_600000
            idx = self.dates.index(ex)
            prev = self.closes[sym][idx - 1]
            ratio = (prev * (1.0 + self.transfer_000001) / (prev - self.cash_000001)) if sym == "000001" else (prev / (prev - self.cash_600000))
            self.factor_events[sym].append((ex, round(ratio, 10)))
        self.st_start = self.dates[80]
        self.st_end = self.dates[100]
        self.susp_date = self.dates[30]
        self.index_symbol = "000905"
        self.index_symbols = ["000300", "000905", "000852", "932000"]

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date):
        if symbol in self.index_symbols:
            saved = self.index_symbol
            self.index_symbol = symbol
            try:
                return super().get_index_bars(symbol, start_date, end_date)
            finally:
                self.index_symbol = saved
        return super().get_index_bars(symbol, start_date, end_date)


def seed_long_store(tmp_path: Path, n_days: int = 330) -> tuple[DataStore, LongPortfolioSyntheticProvider]:
    store = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    store.init()
    prov = LongPortfolioSyntheticProvider(n_days)
    opts = SyncOptions(
        datasets=["stock_bars", "index_bars", "trade_calendar", "stock_dividends", "adj_factors", "st_status", "suspensions", "delistings", "limit_status", "stock_list"],
        stock_symbols=prov.symbols, index_symbols=prov.index_symbols, start=prov.start, end=prov.end_date,
    )
    run_sync(store, prov, opts, today_fn=lambda: prov.today)
    return store, prov


def make_paper_env(
    store: Any,
    *,
    effective_from: dt.date,
    paper_path: Path | None = None,
    broker_model: str = "THEORETICAL_OPEN",
    initial_capital: float = 1_000_000.0,
    calendar: list[dt.date] | None = None,
) -> tuple[PaperStore, dict[str, Any], DataStore]:
    ps = PaperStore(paper_path or (Path(store.settings.artifacts_dir) / "paper" / "replay" / "test_isolated" / "paper.sqlite"))
    data = MarketData(store)
    cal = calendar or data.calendar()
    open_dt = dt.datetime.combine(effective_from, dt.time(9, 30), tzinfo=dt.timezone(dt.timedelta(hours=8)))
    protocol = freeze_protocol(
        ps, initial_capital=initial_capital, broker_model=broker_model,
        effective_from=effective_from.isoformat(),
        target_open_for_first_signal=open_dt.astimezone(dt.UTC).isoformat().replace("+00:00", "Z"),
        calendar=cal,
    )
    init_paper_accounts(ps, protocol, inception_date=effective_from.isoformat())
    return ps, protocol, store


def freeze_simple_prediction(ps: PaperStore, *, strategy_id: str, signal_date: dt.date, target_date: dt.date, targets: dict[str, float], mode: str = "HISTORICAL_REPLAY", version: str = "1.0.0") -> dict[str, Any]:
    payload = {
        "schema": "quantlab.paper_prediction.v1", "mode": mode, "strategy_id": strategy_id,
        "strategy_version": version, "signal_date": signal_date.isoformat(), "data_cutoff": signal_date.isoformat(),
        "target_execution_date": target_date.isoformat(),
        "target_execution_time": f"{target_date.isoformat()}T09:30:00+08:00",
        "target_symbols": sorted(targets), "target_weights": targets,
        "target_scores": {k: float(i) for i, k in enumerate(sorted(targets))},
        "n_eligible": len(targets), "expected_cost": {"one_way_rate": 0.00106},
    }
    return save_paper_prediction(
        ps, strategy_id=strategy_id, strategy_version=version, signal_date=signal_date.isoformat(),
        target_execution_date=target_date.isoformat(), target_execution_time=payload["target_execution_time"],
        payload=payload, data_version="dv_synthetic_test", mode=mode, source="test_fixture", frozen_at="2024-01-01T00:00:00Z",
    )


def make_services(store: Any, ps: PaperStore, *, broker_model: str = "THEORETICAL_OPEN") -> tuple[AccountService, OMS, MarketData]:
    data = MarketData(store)
    svc = AccountService(ps, data_version="dv_synthetic_test")
    oms = OMS(ps, svc, data, BrokerConfig(model=broker_model))
    return svc, oms, data


class FlexibleLongProvider(LongPortfolioSyntheticProvider):
    """Long synthetic provider with optional per-symbol dropped dates, index drops, suspensions and delistings."""

    def __init__(self, n_days: int = 330, *, drop: dict[str, set[dt.date]] | None = None, index_drop: set[dt.date] | None = None, suspension_rows: list[dict[str, Any]] | None = None, delist_extra: list[dict[str, Any]] | None = None):
        super().__init__(n_days)
        self.drop = drop or {}
        self.index_drop = index_drop or set()
        self.suspension_rows = suspension_rows or []
        self.delist_extra = delist_extra or []

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date):
        import polars as pl

        from quantlab import schemas

        res = super().get_stock_bars(symbol, start_date, end_date)
        if symbol in self.drop and res.standard.height:
            df = res.standard.filter(~pl.col("date").is_in(list(self.drop[symbol])))
            res.standard = schemas.normalize_frame(df, schemas.SPECS["stock_bars"])
        return res

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date):
        import polars as pl

        from quantlab import schemas

        res = super().get_index_bars(symbol, start_date, end_date)
        if res.standard.height and self.index_drop:
            df = res.standard.filter(~pl.col("date").is_in(list(self.index_drop)))
            res.standard = schemas.normalize_frame(df, schemas.SPECS["index_bars"])
        return res

    def get_suspensions(self, symbols=None, dates=None):
        import polars as pl

        from quantlab import schemas

        res = super().get_suspensions(symbols, dates)
        if self.suspension_rows:
            rows = res.standard.to_dicts() + self.suspension_rows
            res.standard = schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["suspensions"])
        return res

    def get_delistings(self):
        import polars as pl

        from quantlab import schemas

        res = super().get_delistings()
        if self.delist_extra:
            rows = res.standard.to_dicts() + self.delist_extra
            res.standard = schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["delistings"])
        return res
