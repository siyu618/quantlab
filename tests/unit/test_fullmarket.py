"""Offline tests for full-market sync orchestration (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from quantlab.data.fullmarket import (
    FullMarketOptions,
    build_universe,
    latest_closed_trading_day,
    run_sync_all,
)
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.storage.store import DataStore
from tests.helpers import SyntheticProvider


def test_latest_closed_trading_day_respects_1500_cst_close() -> None:
    dates = [dt.date(2026, 12, 23), dt.date(2026, 12, 24), dt.date(2026, 12, 25)]
    # 06:00 UTC = 14:00 CST on 2026-12-24: market still open -> previous day.
    before_close = dt.datetime(2026, 12, 24, 6, 0, tzinfo=dt.UTC)
    assert latest_closed_trading_day(dates, before_close) == dt.date(2026, 12, 23)
    # 07:10 UTC = 15:10 CST -> today is closed.
    after_close = dt.datetime(2026, 12, 24, 7, 10, tzinfo=dt.UTC)
    assert latest_closed_trading_day(dates, after_close) == dt.date(2026, 12, 24)
    # Saturday -> Friday.
    weekend = dt.datetime(2026, 12, 26, 10, 0, tzinfo=dt.UTC)
    assert latest_closed_trading_day(dates, weekend) == dt.date(2026, 12, 25)
    # 23:00 UTC on 12-23 is 07:00 CST on 12-24 (before close) -> 12-23.
    evening_utc = dt.datetime(2026, 12, 23, 23, 0, tzinfo=dt.UTC)
    assert latest_closed_trading_day(dates, evening_utc) == dt.date(2026, 12, 23)


def test_build_universe_includes_delisted_and_honours_overrides(store: DataStore) -> None:
    provider = SyntheticProvider()
    run_sync(
        store,
        provider,
        SyncOptions(
            datasets=["reference"],
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 3, 28),
        ),
    )
    universal = build_universe(store, FullMarketOptions())
    # FakeProvider stock_list has 000001, 600519; delistings adds 000999.
    assert universal["stocks"] == ["000001", "000999", "600519"]
    assert universal["selected_delisted_count"] == 1
    assert universal["current_stock_count"] == 2
    assert universal["delisted_count"] == 1
    assert len(universal["etfs"]) == 7
    assert universal["indices"] == ["000001", "000300", "000905", "000852", "932000", "399006"]

    without_delisted = build_universe(
        store, FullMarketOptions(include_delisted=False, stock_limit=1)
    )
    assert without_delisted["stocks"] == ["000001"]

    override = build_universe(
        store, FullMarketOptions(stock_symbols=["600519"], etf_symbols=["510300"], index_symbols=["000300"])
    )
    assert override["stocks"] == ["600519"]
    assert override["etfs"] == ["510300"]
    assert override["indices"] == ["000300"]


def test_run_sync_all_offline_phases_progress_and_report(store: DataStore) -> None:
    provider = SyntheticProvider()
    job_id = "job_offline_test"
    store.db.create_job(
        job_id=job_id,
        command="data sync-all",
        started_at="2026-01-01T00:00:00+00:00",
        params={},
        pid=None,
    )
    options = FullMarketOptions(
        start=dt.date(2024, 1, 2),
        end=dt.date(2024, 3, 28),
        concurrency=2,
        limit_days=2,
    )
    summary = run_sync_all(
        store,
        provider,
        options,
        today_fn=lambda: dt.date(2024, 3, 28),
        job_id=job_id,
    )
    assert summary["status"] == "succeeded", summary
    assert summary["start"] == "2024-01-02"
    assert summary["end"] == "2024-03-28"
    assert [p["phase"] for p in summary["phases"]] == [
        "reference_status",
        "market_data",
        "limit_status",
    ]
    assert summary["universe"]["stocks"] == 3  # 000001, 000999 (delisted), 600519
    assert summary["universe"]["etfs"] == 7
    assert summary["universe"]["indices"] == 6
    assert summary["data_version"].startswith("dv_")
    assert summary["state"]["phase"] == "finished"
    assert summary["state"]["completed"] == summary["state"]["total"]
    assert summary["state"]["total"] > 0
    report_path = summary["report_path"]
    assert report_path.endswith(f"sync_all_{job_id}.json")
    payload = json.loads(Path(report_path).read_text())
    assert payload["job_id"] == job_id

    # Job progress was written during execution.
    job = store.db.get_job(job_id)
    assert job is not None
    assert job["progress"]["phase"] == "finished"
    assert job["progress"]["total"] > 0

    # Data actually present for current, delisted, ETF and index symbols.
    sb = store.read_dataset("stock_bars")
    assert {"000001", "600519", "000999"} <= set(sb["symbol"].to_list())
    assert store.read_dataset("etf_bars")["symbol"].n_unique() == 7
    ib = store.read_dataset("index_bars")
    assert ib["symbol"].n_unique() == 6
    assert store.read_dataset("limit_status").height > 0

    # --failed-only with everything done is a no-op (no provider calls).
    calls_before = len(provider.calls)
    summary2 = run_sync_all(
        store,
        provider,
        FullMarketOptions(
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 3, 28),
            failed_only=True,
            concurrency=2,
        ),
        today_fn=lambda: dt.date(2024, 3, 28),
        job_id=job_id,
    )
    assert summary2["status"] == "succeeded"
    assert len(provider.calls) == calls_before


def test_update_mode_uses_tail_refresh_and_factors(store: DataStore) -> None:
    from tests.helpers import FakeProvider

    provider = FakeProvider()
    base = FullMarketOptions(
        start=dt.date(2024, 1, 2),
        end=dt.date(2024, 1, 31),
        stock_symbols=["600519"],
        etf_symbols=["510300"],
        index_symbols=["000300"],
        limit_days=1,
    )
    s1 = run_sync_all(
        store, provider, base, today_fn=lambda: dt.date(2024, 1, 31), job_id="job_base"
    )
    assert s1["status"] == "succeeded"
    calls_before = len(provider.calls)
    update_opts = FullMarketOptions(
        start=dt.date(2024, 1, 2),
        end=dt.date(2024, 1, 31),
        stock_symbols=["600519"],
        etf_symbols=["510300"],
        index_symbols=["000300"],
        refresh_days=5,
        refresh_factors=True,
        limit_days=1,
        update_mode=True,
        concurrency=2,
    )
    s2 = run_sync_all(
        store, provider, update_opts, today_fn=lambda: dt.date(2024, 1, 31), job_id="job_upd"
    )
    assert s2["status"] == "succeeded"
    assert s2["update_mode"] is True
    new_calls = provider.calls[calls_before:]
    bar_calls = [
        c for c in new_calls if c[0] in ("get_stock_bars", "get_etf_bars", "get_index_bars")
    ]
    assert bar_calls, "expected trailing bar refresh calls"
    for _name, kwargs in bar_calls:
        assert kwargs["start"] >= "2024-01-27", kwargs
    assert any(c[0] == "get_adj_factors" for c in new_calls)
    assert any(c[0] == "get_etf_dividends" for c in new_calls)
    df = store.read_dataset("stock_bars")
    assert df.unique(subset=["symbol", "date"]).height == df.height


def test_run_sync_all_explicit_dataset_tokens(store: DataStore) -> None:
    provider = SyntheticProvider()
    # Only stock_bars requested: factors/dividends/ETF/index must not be fetched.
    s = run_sync_all(
        store,
        provider,
        FullMarketOptions(
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 3, 28),
            stock_symbols=["600519"],
            etf_symbols=["510300"],
            index_symbols=["000300"],
            datasets=["stock_bars"],
        ),
        today_fn=lambda: dt.date(2024, 3, 28),
        job_id="job_bars_only",
    )
    assert s["status"] == "succeeded"
    assert "market_data" in [p["phase"] for p in s["phases"]]
    assert store.read_dataset("stock_bars").height > 0
    assert store.read_dataset("stock_bars")["symbol"].unique().to_list() == ["600519"]
    assert not store.has_rows("etf_bars")
    assert not store.has_rows("index_bars")
    assert not store.has_rows("adj_factors")
    assert not store.has_rows("stock_dividends")
    # Explicit factor tokens only fetch those datasets.
    s2 = run_sync_all(
        store,
        provider,
        FullMarketOptions(
            start=dt.date(2024, 1, 2),
            end=dt.date(2024, 3, 28),
            stock_symbols=["600519"],
            etf_symbols=["510300"],
            index_symbols=["000300"],
            datasets=["adj_factors", "stock_dividends"],
        ),
        today_fn=lambda: dt.date(2024, 3, 28),
        job_id="job_factors_only",
    )
    assert s2["status"] == "succeeded"
    assert [p["phase"] for p in s2["phases"]] == ["market_data"]
    assert store.has_rows("adj_factors")
    assert not store.has_rows("etf_bars")
    assert not store.has_rows("etf_dividends")
