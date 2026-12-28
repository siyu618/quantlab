"""Synthetic TEST DATA provider for Phase 4.1 generic-engine tests (offline).

60 deterministic symbols (30 SH + 20 SZ main + 10 SZ ChiNext), ~620 business
days, identity adjustment factors, no dividends, no ST/limit/suspension
events, three PIT industry categories (A/B/C), two synthetic indices 000300 /
000905.  All data are synthetic test fixtures — never real market data.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

import polars as pl

from quantlab import schemas
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.providers.base import FetchResult, SourceCall
from tests.helpers import FakeProvider, n_business_days, stock_bars_from_closes


def _call(dataset: str, fn: str, rows: int) -> SourceCall:
    return SourceCall(
        dataset=dataset, function=fn, params={}, fetched_at="2026-01-01T00:00:00+00:00",
        status="ok", rows=rows, latency_s=0.001,
    )


def _empty(dataset: str, fn: str) -> FetchResult:
    return FetchResult(dataset=dataset, standard=schemas.empty_frame(dataset), calls=[_call(dataset, fn, 0)])


class MutationSyntheticProvider(FakeProvider):
    name = "synthetic_test"

    def __init__(self) -> None:
        super().__init__()
        self.dates = n_business_days(dt.date(2022, 1, 3), 620)
        self.today = self.dates[-1]
        self.symbols = [f"6000{i:02d}" for i in range(30)] + [f"0000{i:02d}" for i in range(1, 21)] + [f"3000{i:02d}" for i in range(1, 11)]
        self.exchanges = {s: ("SH" if s.startswith("6") else "SZ") for s in self.symbols}
        self.boards = {s: ("chinext" if s.startswith("300") else "main") for s in self.symbols}
        # last 5 symbols listed mid-history to distinguish min_listing_days 250 vs 500
        self.list_dates = {s: (self.dates[195] if s in self.symbols[-5:] else dt.date(2010, 1, 4)) for s in self.symbols}
        self.closes: dict[str, list[float]] = {}
        self.opens: dict[str, list[float]] = {}
        self.volumes: dict[str, list[float]] = {}
        for j, sym in enumerate(self.symbols):
            base = 10.0 + 0.6 * (j % 30) + 0.2 * (j // 30)
            amp = 0.010 + 0.004 * (j % 5)
            period = 16 + 6 * (j % 7)
            drift = 0.00010 * (j - 30)
            phase = 0.37 * j
            cs: list[float] = []
            os_: list[float] = []
            vols: list[float] = []
            p = base
            for t in range(len(self.dates)):
                ret = drift + amp * math.sin(2.0 * math.pi * t / period + phase)
                ret = max(-0.05, min(0.05, ret))
                if t > 0:
                    p = p * (1.0 + ret)
                p = max(1.0, round(p, 4))
                cs.append(p)
                o = round(p * (1.0 + 0.0015 * math.sin(0.7 * t + j)), 4)
                os_.append(max(0.5, o))
                vols.append(1_000_000.0 + 80_000.0 * (j % 9) + 120_000.0 * (1.0 + math.sin(0.3 * t + 0.5 * j)))
            self.closes[sym] = cs
            self.opens[sym] = os_
            self.volumes[sym] = vols
        self.index_symbols = ["000300", "000905"]
        self.index_closes = {
            "000300": [100.0 * (1.0 + 0.00025 * t) for t in range(len(self.dates))],
            "000905": [200.0 * (1.0 - 0.00012 * t) for t in range(len(self.dates))],
        }

    def get_trade_calendar(self) -> FetchResult:
        df = pl.DataFrame({"trade_date": self.dates})
        return FetchResult(dataset="trade_calendar", standard=schemas.normalize_frame(df, schemas.SPECS["trade_calendar"]), calls=[_call("trade_calendar", "synthetic", len(self.dates))])

    def get_stock_list(self) -> FetchResult:
        rows = [{
            "symbol": s, "name": f"Synthetic {s}", "exchange": self.exchanges[s], "board": self.boards[s],
            "list_date": self.list_dates[s], "as_of_date": self.dates[-1], "source": "synthetic_test:stock_list",
        } for s in self.symbols]
        return FetchResult(dataset="stock_list", standard=schemas.normalize_frame(pl.DataFrame(rows), schemas.SPECS["stock_list"]), calls=[_call("stock_list", "synthetic", len(rows))])

    def get_delistings(self) -> FetchResult:
        rows = [{
            "symbol": "000999", "name": "Synthetic Delisted", "exchange": "SZ",
            "list_date": dt.date(2010, 1, 4), "delist_date": self.dates[-1], "source": "synthetic_test:delistings",
        }]
        df = pl.DataFrame(rows)
        return FetchResult(dataset="delistings", standard=schemas.normalize_frame(df, schemas.SPECS["delistings"]), calls=[_call("delistings", "synthetic", len(rows))])

    def get_stock_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        if symbol not in self.symbols:
            return FetchResult(dataset="stock_bars", standard=schemas.empty_frame("stock_bars"), calls=[_call("stock_bars", "synthetic", 0)])
        idxs = [i for i, d in enumerate(self.dates) if start_date <= d <= end_date]
        dates = [self.dates[i] for i in idxs]
        if not dates:
            return FetchResult(dataset="stock_bars", standard=schemas.empty_frame("stock_bars"), calls=[_call("stock_bars", "synthetic", 0)])
        df = stock_bars_from_closes(
            symbol, dates, [self.closes[symbol][i] for i in idxs],
            opens=[self.opens[symbol][i] for i in idxs], volumes=[self.volumes[symbol][i] for i in idxs],
            source="synthetic_test:stock_bars",
        )
        return FetchResult(dataset="stock_bars", standard=df, calls=[_call("stock_bars", "synthetic", df.height)])

    def get_adj_factors(self, symbol: str) -> FetchResult:
        if symbol not in self.symbols:
            return FetchResult(dataset="adj_factors", standard=schemas.empty_frame("adj_factors"), calls=[_call("adj_factors", "synthetic", 0)])
        df = pl.DataFrame({"symbol": [symbol], "effective_date": [dt.date(2010, 1, 4)], "hfq_factor": [1.0], "source": ["synthetic_test:adj_factors"]})
        return FetchResult(dataset="adj_factors", standard=schemas.normalize_frame(df, schemas.SPECS["adj_factors"]), calls=[_call("adj_factors", "synthetic", 1)])

    def get_stock_dividends(self, symbol: str) -> FetchResult:
        if symbol != "600000":
            return _empty("stock_dividends", "synthetic")
        df = pl.DataFrame([{
            "symbol": symbol, "ex_date": dt.date(2010, 1, 4), "cash_dividend_per_share": 0.0,
            "bonus_shares_per_share": 0.0, "transfer_shares_per_share": 0.0,
            "record_date": dt.date(2009, 12, 31), "pay_date": None, "plan_progress": "synthetic",
            "source": "synthetic_test:stock_dividends",
        }])
        return FetchResult(dataset="stock_dividends", standard=schemas.normalize_frame(df, schemas.SPECS["stock_dividends"]), calls=[_call("stock_dividends", "synthetic", 1)])

    def get_index_bars(self, symbol: str, start_date: dt.date, end_date: dt.date) -> FetchResult:
        if symbol not in self.index_symbols:
            return FetchResult(dataset="index_bars", standard=schemas.empty_frame("index_bars"), calls=[_call("index_bars", "synthetic", 0)])
        idxs = [i for i, d in enumerate(self.dates) if start_date <= d <= end_date]
        dates = [self.dates[i] for i in idxs]
        closes = [self.index_closes[symbol][i] for i in idxs]
        rows = [{
            "symbol": symbol, "date": d, "open": c, "high": c * 1.001, "low": c * 0.999, "close": c,
            "volume": 1e9, "amount": None, "pct_chg_pct": None, "turnover_rate_pct": None, "source": "synthetic_test:index_bars",
        } for d, c in zip(dates, closes, strict=True)]
        df = pl.DataFrame(rows, schema=schemas.SPECS["index_bars"].schema) if rows else schemas.empty_frame("index_bars")
        return FetchResult(dataset="index_bars", standard=schemas.normalize_frame(df, schemas.SPECS["index_bars"]), calls=[_call("index_bars", "synthetic", len(rows))])

    def get_st_status(self, symbols: list[str] | None = None) -> FetchResult:
        df = pl.DataFrame([{
            "symbol": "600000", "start_date": dt.date(2010, 1, 4), "end_date": dt.date(2010, 1, 10),
            "st_name": "*ST Synthetic", "source": "synthetic_test:st_status",
        }])
        return FetchResult(dataset="st_status", standard=schemas.normalize_frame(df, schemas.SPECS["st_status"]), calls=[_call("st_status", "synthetic", 1)])

    def get_suspensions(self, symbols: list[str] | None = None, dates: list[str] | None = None) -> FetchResult:
        return _empty("suspensions", "synthetic")

    def get_limit_status(self, dates: list[dt.date], symbols: list[str] | None = None) -> FetchResult:
        return _empty("limit_status", "synthetic")

    def get_industry_csrc(self, snapshot_date: dt.date) -> FetchResult:
        rows = []
        for j, s in enumerate(self.symbols):
            code = ["A01", "B01", "C01"][j % 3]
            rows.append({
                "symbol": s, "date": snapshot_date, "effective_date": snapshot_date, "industry_code": code,
                "industry_name": code, "standard": "CSRC", "source": "synthetic_test:industry_csrc",
                "retrieved_at": "2026-01-01T00:00:00+00:00",
            })
        df = pl.DataFrame(rows)
        return FetchResult(dataset="industry_csrc", standard=schemas.normalize_frame(df, schemas.SPECS["industry_csrc"]), calls=[_call("industry_csrc", "synthetic", len(rows))])


def seed_mutation_store(store: Any) -> MutationSyntheticProvider:
    provider = MutationSyntheticProvider()
    opts = SyncOptions(
        datasets=["trade_calendar", "stock_list", "delistings", "stock_bars", "adj_factors", "stock_dividends", "index_bars", "st_status", "suspensions", "limit_status", "industry_csrc"],
        stock_symbols=list(provider.symbols),
        index_symbols=list(provider.index_symbols),
        start=provider.dates[0],
        end=provider.dates[-1],
        snapshot_dates=[provider.dates[0].isoformat(), provider.dates[len(provider.dates) // 2].isoformat()],
        limit_days=2,
    )
    run_sync(store, provider, opts, today_fn=lambda: provider.today)
    return provider


def mutation_spec(provider: MutationSyntheticProvider, **overrides: Any) -> dict[str, Any]:
    """Minimal synthetic Research Spec V2 (TEST DATA) for mutation tests."""
    spec = {
        "apiVersion": "quantlab/v2",
        "kind": "Research",
        "metadata": {
            "id": "mutation_synthetic", "name": "Mutation synthetic TEST DATA", "version": 1,
            "description": "synthetic mutation test spec (TEST DATA only)", "tags": ["test"],
            "parent_research": None, "created_at": "2026-12-28",
        },
        "spec": {
            "question": "Synthetic mutation test question?",
            "hypothesis": "H1 synthetic feature has cross-sectional ordering",
            "null_hypothesis": "H0 no ordering",
            "economic_rationale": "Deterministic synthetic test fixture only.",
            "research_stage": "EXPLORATORY",
            "data": {
                "dataset": "stock_bars", "version": "", "start": provider.dates[300].isoformat(),
                "end": provider.dates[-1].isoformat(), "warmup_days": 400, "markets": ["SH", "SZ"],
                "label_horizon": 5, "adjustment": "total_return", "float_shares_overlay": False,
            },
            "universe": {"markets": ["SH", "SZ"], "exclude_st": True, "st_mode": "research", "exclude_suspended": True, "exclude_zero_volume": True, "min_listing_days": 250},
            "features": {"vol_20": {"expr": "rolling_std(daily_return, 20)"}},
            "transformations": [],
            "signals": {"primary": {"feature": "vol_20", "direction": "ascending"}},
            "portfolio": {"method": "top_n", "top_n": 30, "weighting": "equal_weight", "rebalance": "weekly", "max_weight": 0.10, "cash_buffer": 0.01},
            "execution": {"initial_capital": 1000000.0, "price": "next_open", "lot_size": 100, "board_lot_rules": True, "fill_model": "open_full", "max_participation": 0.10, "lag_days": 1, "limit_price_model": "theoretical", "delisted_policy": "settle_last_close", "delisted_haircut": 0.0},
            "costs": {"commission_rate": 0.0003, "min_commission": 5.0, "stamp_duty": "historical", "transfer_fee": "historical", "slippage_bps": 5.0, "cost_multiplier": 1.0},
            "benchmarks": ["theoretical_equal_weight", "csi500"],
            "experiments": {
                "type": "baseline", "baseline": {}, "variations": [],
                "periods": [{"name": "full", "start": provider.dates[300].isoformat(), "end": provider.dates[-1].isoformat()}],
            },
            "validation": {"walk_forward": {"enabled": False, "train_years": 3, "validation_months": 6, "test_months": 6, "step_months": 6, "embargo_days": 5}, "purge": True, "embargo_days": 5, "truncation_test": True},
            "statistics": ["rank_ic", "icir", "hac_t", "quantile_analysis"],
            "attribution": {"enabled": False, "style_controls": [], "industry": False, "rolling_months": 12},
            "robustness": [],
            "quality_gates": ["all"],
            "acceptance_criteria": [], "rejection_criteria": [],
            "resources": {"max_experiments": 10, "max_total_backtests": 20, "threads": 1, "memory_budget_mb": 0, "timeout_seconds": 0, "random_seed": 0, "budget_policy": "error"},
            "reporting": {"formats": ["html", "markdown", "json"], "title": "Mutation synthetic TEST DATA", "note": "synthetic TEST DATA only"},
        },
    }
    for k, v in overrides.items():
        spec["spec"][k] = v
    return spec
