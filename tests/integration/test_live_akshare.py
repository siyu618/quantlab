"""Live AKShare integration test (opt-in: set QUANTLAB_RUN_LIVE=1).

Skipped by default so the offline test suite is deterministic. This test hits
Sina endpoints for the trading calendar, ETF 510300 raw bars and ETF dividend
events, runs the full pipeline and asserts the observed data is real (dates in
the requested range, non-empty rows). See docs/VALIDATION_RESULTS.md for the
recorded run.
"""

from __future__ import annotations

import datetime as dt
import os

import pytest

from quantlab.backtest.config import BacktestConfig
from quantlab.backtest.runner import run_backtest_from_store
from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.data.validate import run_validation
from quantlab.providers.akshare_provider import AKShareProvider
from quantlab.providers.call import RateLimiter, RetryConfig
from quantlab.storage.store import DataStore

LIVE = os.environ.get("QUANTLAB_RUN_LIVE") == "1"
pytestmark = pytest.mark.live


@pytest.mark.skipif(not LIVE, reason="set QUANTLAB_RUN_LIVE=1 to run live AKShare tests")
def test_live_akshare_etf_small_pipeline(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")
    store = DataStore(settings)
    store.init()
    provider = AKShareProvider(
        retry=RetryConfig(max_attempts=3, base_delay=1.0, rate_limit_base_delay=20.0),
        limiter=RateLimiter(min_interval_s=1.0),
    )
    opts = SyncOptions(
        datasets=["reference", "etf_bars", "etf_dividends"],
        etf_symbols=["510300"],
        start=dt.date(2023, 12, 1),
        end=dt.date(2024, 1, 31),
    )
    summary = run_sync(store, provider, opts)
    assert summary["status"] == "succeeded", summary
    bars = store.read_dataset("etf_bars", symbols=["510300"])
    assert bars.height >= 35
    assert bars["date"].min() >= dt.date(2023, 12, 1)
    assert bars["date"].max() <= dt.date(2024, 1, 31)
    assert bars["source"].unique().to_list() == ["akshare:fund_etf_hist_sina"]
    dividends = store.read_dataset("etf_dividends", symbols=["510300"])
    assert dividends.height >= 10
    assert (dividends["dividend_per_share"] > 0).all()
    calendar = store.read_dataset("trade_calendar")
    assert calendar.height > 8000
    assert store.read_dataset("stock_list").height > 1000
    assert store.read_dataset("delistings").height > 100

    report = run_validation(store)
    assert report.errors == 0, [c for c in report.checks if c.severity == "error"]

    config = BacktestConfig(
        symbol="510300",
        asset_type="etf",
        start_date=dt.date(2024, 1, 2),
        end_date=dt.date(2024, 1, 31),
        ma_window=5,
        initial_capital=1_000_000.0,
        warmup_calendar_days=40,
    )
    result = run_backtest_from_store(store, config, run_id="bt_live_small")
    assert result.report_path is not None and result.report_path.exists()
    assert result.metrics["n_days"] >= 20
    assert result.data_version == store.current_data_version()
