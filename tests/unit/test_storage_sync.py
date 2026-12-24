"""Tests for Parquet storage, versioning, incremental sync, dedup and resume.

All provider data comes from FakeProvider (synthetic TEST DATA); no network.
"""

from __future__ import annotations

import datetime as dt
import json

import polars as pl
import pytest

from quantlab import schemas
from quantlab.data.sync import SyncOptions, compute_bar_ranges, run_sync
from quantlab.errors import QuantlabError
from quantlab.providers.base import FetchResult, SourceCall
from quantlab.storage.store import DataStore
from tests.helpers import FakeProvider, business_days


def _opts(**kwargs) -> SyncOptions:
    params = {
        "datasets": ["all"],
        "stock_symbols": [],
        "etf_symbols": [],
        "index_symbols": [],
        "start": dt.date(2024, 1, 2),
        "end": dt.date(2024, 1, 31),
        "full": False,
        "resume": False,
        "refresh_days": 0,
        "suspension_dates": [],
        "limit_days": 10,
    }
    params.update(kwargs)
    return SyncOptions(**params)


# ----------------------------------------------------------- range planning
def test_compute_bar_ranges_cases() -> None:
    d = dt.date
    start, end = d(2024, 1, 1), d(2024, 1, 31)
    assert compute_bar_ranges(start, end, None, None) == [(start, end)]
    assert compute_bar_ranges(start, end, start, end) == []
    assert compute_bar_ranges(start, end, d(2024, 1, 10), end) == [(start, d(2024, 1, 9))]
    assert compute_bar_ranges(start, end, start, d(2024, 1, 20)) == [(d(2024, 1, 21), end)]
    assert compute_bar_ranges(start, end, d(2024, 1, 10), d(2024, 1, 20)) == [
        (start, d(2024, 1, 9)),
        (d(2024, 1, 21), end),
    ]
    # Requested range entirely after existing coverage -> fetch requested range only.
    assert compute_bar_ranges(d(2024, 2, 1), d(2024, 2, 29), start, end) == [
        (d(2024, 2, 1), d(2024, 2, 29))
    ]
    # Requested range entirely before existing coverage -> head fetch.
    assert compute_bar_ranges(start, end, d(2024, 3, 1), d(2024, 3, 31)) == [(start, end)]
    # Refresh overlap on trailing days.
    assert compute_bar_ranges(start, end, start, end, refresh_days=3) == [
        (d(2024, 1, 29), end)
    ]
    assert compute_bar_ranges(start, end, start, d(2024, 1, 25), refresh_days=3) == [
        (d(2024, 1, 23), end)
    ]
    assert compute_bar_ranges(start, end, start, end, full=True) == [(start, end)]
    with pytest.raises(QuantlabError):
        compute_bar_ranges(end, start, None, None)


# --------------------------------------------------- storage idempotency/dedup
def _etf_fetch(provider: FakeProvider, symbol: str, start: dt.date, end: dt.date) -> FetchResult:
    return provider.get_etf_bars(symbol, start, end)


def test_save_fetch_result_is_idempotent_and_dedupes(store: DataStore) -> None:
    provider = FakeProvider()
    res = _etf_fetch(provider, "510300", dt.date(2024, 1, 2), dt.date(2024, 1, 10))
    s1 = store.save_fetch_result(
        res, run_id="r1", provider_id="fake==0", partition_key="symbol=510300"
    )
    v1 = store.compute_data_version(run_id="r1")
    s2 = store.save_fetch_result(
        res, run_id="r2", provider_id="fake==0", partition_key="symbol=510300"
    )
    v2 = store.compute_data_version(run_id="r2")

    assert s1["rows_in"] == s1["rows_after"] == 7
    assert s1["net_new"] == 7
    assert s2["rows_before"] == s2["rows_after"] == 7
    assert s2["net_new"] == 0
    assert s1["sha256"] == s2["sha256"]  # byte-identical rewrite
    assert v1 == v2
    df = store.read_dataset("etf_bars")
    assert df.height == 7
    assert df.unique(subset=["symbol", "date"]).height == 7

    # Overlapping update keeps the newest value for a key and appends new dates.
    updated = res.standard.clone()
    updated = updated.with_columns(
        pl.when(pl.col("date") == dt.date(2024, 1, 3))
        .then(pl.lit(99.0))
        .otherwise(pl.col("close"))
        .alias("close")
    )
    new_row = updated.tail(1).with_columns(pl.lit(dt.date(2024, 1, 11)).alias("date"))
    merged_input = pl.concat([updated, new_row])
    res2 = FetchResult(dataset="etf_bars", standard=merged_input, calls=res.calls)
    s3 = store.save_fetch_result(
        res2, run_id="r3", provider_id="fake==0", partition_key="symbol=510300"
    )
    assert s3["rows_before"] == 7
    assert s3["rows_after"] == 8
    assert s3["net_new"] == 1
    v3 = store.compute_data_version(run_id="r3")
    assert v3 != v2
    df2 = store.read_dataset("etf_bars")
    assert df2.height == 8
    assert df2.unique(subset=["symbol", "date"]).height == 8
    assert df2.filter(pl.col("date") == dt.date(2024, 1, 3))["close"][0] == 99.0


def test_raw_and_standardized_are_kept_separately(store: DataStore) -> None:
    provider = FakeProvider()
    res = _etf_fetch(provider, "510300", dt.date(2024, 1, 2), dt.date(2024, 1, 5))
    store.save_fetch_result(
        res, run_id="r1", provider_id="fake==0", partition_key="symbol=510300", provider_name="fake"
    )
    raw_files = list((store.raw_dir / "fake" / "etf_bars" / "symbol=510300").glob("*.parquet"))
    assert len(raw_files) == 1
    raw = pl.read_parquet(raw_files[0])
    assert raw.columns == ["date", "close"]
    standard = store.read_dataset("etf_bars")
    assert "source" in standard.columns and "volume" in standard.columns
    prov = store.db.list_provenance(dataset="etf_bars")
    assert prov and prov[0]["raw_rel_path"].startswith("raw/fake/etf_bars/symbol=510300/")
    assert (store.data_dir / prov[0]["raw_rel_path"]).exists()
    assert prov[0]["source_function"] == "etf_bars_fetch"


# ------------------------------------------------------------- sync lifecycle
def test_sync_rerun_is_idempotent_no_duplicates(store: DataStore) -> None:
    provider = FakeProvider()
    opts = _opts(datasets=["reference", "bars", "factors"], etf_symbols=["510300"])
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "succeeded", s1
    assert s1["counts"].get("failed", 0) == 0
    rows1 = store.read_dataset("etf_bars").height
    shas1 = {f["dataset"] + "/" + f["partition_key"]: f["sha256"] for f in store.db.list_dataset_files()}
    calls_after_first = len(provider.calls)
    etf_calls_after_first = sum(1 for c in provider.calls if c[0] == "get_etf_bars")

    s2 = run_sync(store, provider, opts)
    assert s2["status"] == "succeeded"
    assert s2["data_version"] == s1["data_version"]
    rows2 = store.read_dataset("etf_bars").height
    shas2 = {f["dataset"] + "/" + f["partition_key"]: f["sha256"] for f in store.db.list_dataset_files()}
    assert rows1 == rows2 == len(business_days(dt.date(2024, 1, 2), dt.date(2024, 1, 31)))
    assert shas1 == shas2
    # Bar and factor partitions were not refetched (up_to_date), reference snapshots were.
    assert sum(1 for c in provider.calls if c[0] == "get_etf_bars") == etf_calls_after_first
    assert any(t["status"] == "up_to_date" for t in s2["tasks"])
    assert len(provider.calls) > calls_after_first  # snapshots refreshed
    df = store.read_dataset("etf_bars")
    assert df.unique(subset=["symbol", "date"]).height == df.height
    # Static gaps were recorded at init and remain present.
    assert len(store.db.list_gaps()) >= 10


def test_incremental_sync_fetches_only_missing_head_and_tail(store: DataStore) -> None:
    provider = FakeProvider()
    mid = _opts(datasets=["bars"], etf_symbols=["510300"], start=dt.date(2024, 1, 10), end=dt.date(2024, 1, 31))
    s1 = run_sync(store, provider, mid)
    assert s1["status"] == "succeeded"
    first_call = [c for c in provider.calls if c[0] == "get_etf_bars"][0][1]
    assert (first_call["start"], first_call["end"]) == ("2024-01-10", "2024-01-31")

    # Extending backwards: only Jan 2-9 should be requested.
    provider.calls.clear()
    head = _opts(datasets=["bars"], etf_symbols=["510300"], start=dt.date(2024, 1, 2), end=dt.date(2024, 1, 31))
    run_sync(store, provider, head)
    bar_calls = [c[1] for c in provider.calls if c[0] == "get_etf_bars"]
    assert len(bar_calls) == 1
    assert (bar_calls[0]["start"], bar_calls[0]["end"]) == ("2024-01-02", "2024-01-09")
    expected_head = len(business_days(dt.date(2024, 1, 2), dt.date(2024, 1, 31)))
    assert store.read_dataset("etf_bars").height == expected_head

    # Extending forwards: only Feb 1-15 should be requested.
    provider.calls.clear()
    tail = _opts(datasets=["bars"], etf_symbols=["510300"], start=dt.date(2024, 1, 2), end=dt.date(2024, 2, 15))
    s3 = run_sync(store, provider, tail)
    assert s3["status"] == "succeeded"
    bar_calls = [c[1] for c in provider.calls if c[0] == "get_etf_bars"]
    assert len(bar_calls) == 1
    assert (bar_calls[0]["start"], bar_calls[0]["end"]) == ("2024-02-01", "2024-02-15")
    expected_all = len(business_days(dt.date(2024, 1, 2), dt.date(2024, 2, 15)))
    df = store.read_dataset("etf_bars")
    assert df.height == expected_all
    assert df.unique(subset=["symbol", "date"]).height == df.height

    # Re-sync the same range: no bar calls, marked up_to_date.
    provider.calls.clear()
    s4 = run_sync(store, provider, tail)
    assert [c for c in provider.calls if c[0] == "get_etf_bars"] == []
    assert all(t["status"] == "up_to_date" for t in s4["tasks"])
    assert s3["data_version"] == s4["data_version"]

    # --full refetches the whole requested range but remains deduplicated.
    provider.calls.clear()
    full = _opts(
        datasets=["bars"], etf_symbols=["510300"], start=dt.date(2024, 1, 2),
        end=dt.date(2024, 2, 15), full=True,
    )
    s5 = run_sync(store, provider, full)
    assert s5["status"] == "succeeded"
    bar_calls = [c[1] for c in provider.calls if c[0] == "get_etf_bars"]
    assert len(bar_calls) == 1
    assert (bar_calls[0]["start"], bar_calls[0]["end"]) == ("2024-01-02", "2024-02-15")
    df_after = store.read_dataset("etf_bars")
    assert df_after.height == expected_all
    assert df_after.unique(subset=["symbol", "date"]).height == df_after.height


def test_resume_skips_done_and_retries_partial_tasks(store: DataStore) -> None:
    provider = FakeProvider(fail_symbols={"600519"})
    opts = _opts(datasets=["stock_bars"], stock_symbols=["000001", "600519"])
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "partial"
    assert [c[1]["symbol"] for c in provider.calls if c[0] == "get_stock_bars"] == ["000001", "600519"]
    assert store.dataset_files("stock_bars") == [
        store.standard_path("stock_bars", "symbol=000001")
    ]
    cps = {(c["partition_key"]): c["status"] for c in store.db.list_checkpoints()}
    assert cps["symbol=000001"] == "done"
    assert cps["symbol=600519"] == "partial"

    # Without resume the failed symbol is retried anyway (no local data for it).
    provider.fail_symbols.clear()
    s2 = run_sync(store, provider, opts)
    assert s2["status"] == "succeeded"
    calls_000001 = [c for c in provider.calls if c[0] == "get_stock_bars" and c[1]["symbol"] == "000001"]
    calls_600519 = [c for c in provider.calls if c[0] == "get_stock_bars" and c[1]["symbol"] == "600519"]
    assert len(calls_000001) == 1  # up-to-date range was not refetched
    assert len(calls_600519) == 2  # failed once, then succeeded
    df = store.read_dataset("stock_bars")
    assert df["symbol"].unique().sort().to_list() == ["000001", "600519"]
    assert df.unique(subset=["symbol", "date"]).height == df.height


def test_resume_skips_completed_snapshot_checkpoint(store: DataStore) -> None:
    provider = FakeProvider()
    opts = _opts(datasets=["st_status"], start=None, end=None)
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "succeeded"
    assert sum(1 for c in provider.calls if c[0] == "get_st_status") == 1
    rows1 = store.read_dataset("st_status").height

    s2 = run_sync(store, provider, _opts(datasets=["st_status"], start=None, end=None, resume=True))
    assert s2["tasks"][0]["status"] == "skipped_resume"
    assert sum(1 for c in provider.calls if c[0] == "get_st_status") == 1
    assert store.read_dataset("st_status").height == rows1

    s3 = run_sync(store, provider, _opts(datasets=["st_status"], start=None, end=None, resume=False))
    assert sum(1 for c in provider.calls if c[0] == "get_st_status") == 2
    assert s3["tasks"][0]["status"] == "done"
    assert store.read_dataset("st_status").height == rows1


def test_partial_snapshot_does_not_overwrite_good_data(store: DataStore) -> None:
    provider = FakeProvider()
    opts = _opts(datasets=["stock_list"], start=None, end=None)
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "succeeded"
    meta_before = store.db.get_dataset_file("stock_list", "all")
    assert meta_before is not None and meta_before["rows"] == 2

    provider.fail_methods.add("get_stock_list")
    s2 = run_sync(store, provider, opts)
    assert s2["status"] == "partial"
    assert s2["tasks"][0]["status"] == "partial"
    assert s2["tasks"][0]["written"] is False
    meta_after = store.db.get_dataset_file("stock_list", "all")
    assert meta_after["sha256"] == meta_before["sha256"]
    assert meta_after["rows"] == 2
    assert store.read_dataset("stock_list").height == 2
    assert any(
        p["status"] == "error" and p["dataset"] == "stock_list"
        for p in store.db.list_provenance(dataset="stock_list")
    )

    provider.fail_methods.clear()
    s3 = run_sync(store, provider, _opts(datasets=["stock_list"], start=None, end=None, resume=True))
    assert s3["status"] == "succeeded"
    assert store.db.get_dataset_file("stock_list", "all")["rows"] == 2


def test_limit_status_outside_window_records_gap_and_recent_window_fetches(store: DataStore) -> None:
    provider = FakeProvider()
    # Seed a recent trading calendar (synthetic dates) directly into the store.
    cal_dates = business_days(dt.date(2026, 12, 1), dt.date(2026, 12, 24))
    cal = pl.DataFrame({"trade_date": cal_dates}, schema={"trade_date": pl.Date})
    cal = schemas.normalize_frame(cal, schemas.SPECS["trade_calendar"])
    res_cal = FetchResult(
        dataset="trade_calendar",
        standard=cal,
        calls=[SourceCall("trade_calendar", "seed_calendar", {}, "t", "ok", cal.height)],
    )
    store.save_fetch_result(res_cal, run_id="seed", provider_id="seed==0", partition_key="all")

    old = _opts(datasets=["limit_status"], start=dt.date(2024, 1, 1), end=dt.date(2024, 12, 31))
    s_old = run_sync(store, provider, old, today_fn=lambda: dt.date(2026, 12, 24))
    assert s_old["status"] == "succeeded"
    assert s_old["limit_status_plan"]["status"] == "skipped"
    assert store.db.list_dataset_files("limit_status") == []
    codes = {(g["dataset"], g["code"]) for g in store.db.list_gaps()}
    assert ("limit_status", "outside_retention_window") in codes
    assert not any(c[0] == "get_limit_status" for c in provider.calls)

    recent = _opts(
        datasets=["limit_status"], stock_symbols=["600519"],
        start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 24), limit_days=3,
    )
    s_recent = run_sync(store, provider, recent, today_fn=lambda: dt.date(2026, 12, 24))
    assert s_recent["status"] == "succeeded"
    limit_calls = [c for c in provider.calls if c[0] == "get_limit_status"]
    assert len(limit_calls) == 3
    assert [c[1]["dates"] for c in limit_calls] == [
        ["2026-12-22"], ["2026-12-23"], ["2026-12-24"]
    ] or sorted(c[1]["dates"][0] for c in limit_calls) == [
        "2026-12-22", "2026-12-23", "2026-12-24"
    ]
    df = store.read_dataset("limit_status")
    assert df.height == 3
    assert sorted(str(d) for d in df["trade_date"].to_list()) == [
        "2026-12-22", "2026-12-23", "2026-12-24"
    ]
    assert len(store.dataset_files("limit_status")) == 3


def test_data_version_manifest_and_recording(store: DataStore) -> None:
    provider = FakeProvider()
    s = run_sync(store, provider, _opts(datasets=["reference", "etf_dividends"], etf_symbols=["510300"]))
    assert s["status"] == "succeeded"
    version = s["data_version"]
    assert version.startswith("dv_")
    rec = store.db.get_data_version(version)
    assert rec is not None
    datasets = {m["dataset"] for m in rec["manifest"]}
    assert {"trade_calendar", "stock_list", "delistings", "etf_dividends"} <= datasets
    manifest_file = store.versions_dir / f"{version}.json"
    assert manifest_file.exists()
    payload = json.loads(manifest_file.read_text())
    assert payload["version_id"] == version
    assert store.current_data_version() == version
    assert store.db.latest_data_version()["version_id"] == version


def test_sync_validation_errors_are_recorded(store: DataStore) -> None:
    provider = FakeProvider()
    with pytest.raises(QuantlabError):
        run_sync(store, provider, _opts(datasets=["etf_bars"], etf_symbols=[]))
    with pytest.raises(QuantlabError):
        run_sync(store, provider, _opts(datasets=["etf_bars"], etf_symbols=["510300"], start=None, end=None))
    with pytest.raises(QuantlabError):
        run_sync(store, provider, _opts(datasets=["not_a_dataset"]))
    runs = store.db.list_runs()
    assert runs and all(r["status"] == "failed" for r in runs)


def test_partition_scoped_failure_gaps_survive_other_success_and_clear_on_retry(
    store: DataStore,
) -> None:
    from quantlab.providers.base import FetchResult, GapRecord
    from tests.helpers import FakeProvider

    class GapProvider(FakeProvider):
        def __init__(self) -> None:
            super().__init__()
            self.fail_gap = True

        def get_stock_bars(self, symbol: str, start_date, end_date) -> FetchResult:
            if symbol == "600519" and self.fail_gap:
                base = super().get_stock_bars(symbol, start_date, end_date)
                return FetchResult(
                    dataset="stock_bars",
                    standard=schemas.empty_frame("stock_bars"),
                    calls=base.calls,
                    gaps=[GapRecord("stock_bars", "all_sources_failed", "simulated failure")],
                    complete=False,
                )
            return super().get_stock_bars(symbol, start_date, end_date)

    provider = GapProvider()
    opts = _opts(datasets=["stock_bars"], stock_symbols=["000001", "600519"], etf_symbols=[])
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "partial"
    codes = {g["code"] for g in store.db.list_gaps(dataset="stock_bars")}
    # The successful 000001 task must not clear 600519's failure gap.
    assert "all_sources_failed@symbol=600519" in codes
    assert "all_sources_failed@symbol=000001" not in codes

    provider.fail_gap = False
    s2 = run_sync(store, provider, _opts(datasets=["stock_bars"], stock_symbols=["000001", "600519"], etf_symbols=[], resume=True))
    assert s2["status"] == "succeeded"
    codes2 = {g["code"] for g in store.db.list_gaps(dataset="stock_bars")}
    assert "all_sources_failed@symbol=600519" not in codes2


def test_bar_planning_clamps_to_trading_days_no_empty_head_tasks(store: DataStore) -> None:
    provider = FakeProvider()
    # Sync reference (calendar 2024 business days) and bars starting on the
    # first trading day 2024-01-02, while requesting from 2023-12-30.
    run_sync(store, provider, _opts(datasets=["reference"], start=None, end=None))
    s1 = run_sync(
        store,
        provider,
        _opts(
            datasets=["bars"],
            etf_symbols=["510300"],
            start=dt.date(2024, 1, 1),
            end=dt.date(2024, 1, 10),
        ),
    )
    assert s1["status"] == "succeeded"
    provider.calls.clear()
    # Re-sync requesting from 2023-12-30 (non-trading days before first bar):
    # clamping to calendar trading days must yield up_to_date, not head fetches.
    s2 = run_sync(
        store,
        provider,
        _opts(
            datasets=["bars"],
            etf_symbols=["510300"],
            start=dt.date(2023, 12, 30),
            end=dt.date(2024, 1, 10),
        ),
    )
    assert s2["status"] == "succeeded"
    assert [c for c in provider.calls if c[0] == "get_etf_bars"] == []
    assert all(t["status"] == "up_to_date" for t in s2["tasks"])
