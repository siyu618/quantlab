"""Regression tests for Phase 1 audit fixes (TEST DATA via FakeProvider):

* upstream revision detection/recording for keyed-merge and snapshot datasets,
* version restore / rollback via the content-addressed object archive,
* concurrent sync (one symbol failing does not abort others) and failed-only reruns.
"""

from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from quantlab import schemas
from quantlab.config import Settings
from quantlab.data.sync import SyncOptions, run_sync
from quantlab.errors import QuantlabError
from quantlab.providers.base import FetchResult
from quantlab.storage.store import DataStore
from tests.helpers import FakeProvider


def _opts(**kwargs) -> SyncOptions:
    params = {
        "datasets": ["bars"],
        "stock_symbols": [],
        "etf_symbols": ["510300"],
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


def test_keyed_merge_revision_detected_and_recorded(store: DataStore) -> None:
    provider = FakeProvider()
    res = provider.get_etf_bars("510300", dt.date(2024, 1, 2), dt.date(2024, 1, 10))
    s1 = store.save_fetch_result(
        res, run_id="r1", provider_id="fake==0", partition_key="symbol=510300"
    )
    assert s1["revisions_recorded"] == 0  # first write has no old rows

    # Re-save identical data -> no revision, byte-identical.
    s2 = store.save_fetch_result(
        res, run_id="r2", provider_id="fake==0", partition_key="symbol=510300"
    )
    assert s2["revisions_recorded"] == 0
    assert s2["sha256"] == s1["sha256"]
    assert store.db.list_revisions(dataset="etf_bars") == []

    # Upstream revises one existing row's close and adds a new date.
    updated = res.standard.clone().with_columns(
        pl.when(pl.col("date") == dt.date(2024, 1, 3))
        .then(pl.lit(99.0))
        .otherwise(pl.col("close"))
        .alias("close")
    )
    extra = updated.tail(1).with_columns(pl.lit(dt.date(2024, 1, 11)).alias("date"))
    res2 = FetchResult(dataset="etf_bars", standard=pl.concat([updated, extra]), calls=res.calls)
    s3 = store.save_fetch_result(
        res2, run_id="r3", provider_id="fake==0", partition_key="symbol=510300"
    )
    assert s3["rows_before"] == 7
    assert s3["rows_after"] == 8
    assert s3["rows_changed"] == 1
    assert s3["rows_removed"] == 0
    assert s3["revisions_recorded"] == 1

    revs = store.db.list_revisions(dataset="etf_bars")
    assert len(revs) == 1
    rev = revs[0]
    assert rev["change_type"] == "value_changed"
    assert rev["policy"] == "keyed_merge_newest_wins"
    assert '"2024-01-03"' in rev["primary_key_json"]
    assert "close" in rev["changed_fields_json"]
    assert '"close": 99.0' in rev["new_values_json"]
    assert rev["old_sha256"] == s2["sha256"]
    assert rev["new_sha256"] == s3["sha256"]
    assert rev["run_id"] == "r3"
    # Newest wins, and no duplicate rows.
    df = store.read_dataset("etf_bars")
    assert df.height == 8
    assert df.unique(subset=["symbol", "date"]).height == 8
    assert df.filter(pl.col("date") == dt.date(2024, 1, 3))["close"][0] == 99.0


def test_snapshot_revision_records_change_and_removal(store: DataStore) -> None:
    provider = FakeProvider()
    res = provider.get_stock_list()
    store.save_fetch_result(
        res, run_id="r1", provider_id="fake==0", partition_key="all", provider_name="fake"
    )
    original = res.standard.clone()
    # Rename one symbol and drop the other from the new snapshot.
    changed = original.filter(pl.col("symbol") == "000001").with_columns(
        pl.lit("Synthetic A Renamed").alias("name")
    )
    res2 = FetchResult(dataset="stock_list", standard=changed, calls=res.calls)
    stats = store.save_fetch_result(
        res2, run_id="r2", provider_id="fake==0", partition_key="all", provider_name="fake"
    )
    assert stats["rows_before"] == 2
    assert stats["rows_after"] == 1
    assert stats["rows_changed"] == 1
    assert stats["rows_removed"] == 1
    revs = store.db.list_revisions(dataset="stock_list")
    kinds = {(r["change_type"], r["policy"]) for r in revs}
    assert ("value_changed", "snapshot_replace_newest_wins") in kinds
    assert ("removed", "snapshot_replace_newest_wins") in kinds
    removed = next(r for r in revs if r["change_type"] == "removed")
    assert '"600519"' in removed["primary_key_json"]
    assert removed["new_values_json"] is None
    # Snapshot was replaced atomically.
    current = store.read_dataset("stock_list")
    assert current.height == 1
    assert current["name"][0] == "Synthetic A Renamed"


def test_version_restore_rolls_back_and_forward(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")
    store = DataStore(settings)
    store.init()
    provider = FakeProvider()

    # Version 1: calendar + reference + one ETF.
    s1 = run_sync(store, provider, _opts(datasets=["reference", "etf_bars"]))
    v1 = s1["data_version"]
    assert store.db.get_data_version(v1) is not None
    bars_v1 = store.read_dataset("etf_bars")
    assert bars_v1.height == len(
        [d for d in bars_v1["date"].to_list()]
    )

    # Version 2: add another ETF partition and revise a row in the first.
    res2 = provider.get_etf_bars("510500", dt.date(2024, 1, 2), dt.date(2024, 1, 10))
    store.save_fetch_result(
        res2, run_id="extra", provider_id="fake==0", partition_key="symbol=510500"
    )
    base = provider.get_etf_bars("510300", dt.date(2024, 1, 2), dt.date(2024, 1, 10))
    revised = base.standard.clone().with_columns(pl.lit(42.0).alias("close"))
    store.save_fetch_result(
        FetchResult(dataset="etf_bars", standard=revised, calls=base.calls),
        run_id="revise",
        provider_id="fake==0",
        partition_key="symbol=510300",
    )
    v2 = store.compute_data_version(run_id="v2", note="v2")
    assert v2 != v1
    assert store.read_dataset("etf_bars")["symbol"].n_unique() == 2

    # Roll back to v1: extra partition removed, revised value reverted, bytes match.
    summary = store.restore_version(v1)
    assert summary["version_id"] == v1
    assert summary["data_version"] == v1
    assert summary["removed_partitions"] >= 1
    assert store.current_data_version() == v1
    restored = store.read_dataset("etf_bars")
    assert restored["symbol"].unique().to_list() == ["510300"]
    assert restored.equals(bars_v1)
    assert not store.standard_path("etf_bars", "symbol=510500").exists()
    # DuckDB view sees the restored data.
    q = store.run_sql("SELECT COUNT(*) AS n FROM etf_bars")
    assert q["n"][0] == bars_v1.height

    # Roll forward to v2 (object archive kept both versions).
    summary2 = store.restore_version(v2)
    assert summary2["data_version"] == v2
    current = store.read_dataset("etf_bars")
    assert current["symbol"].n_unique() == 2
    assert current.filter(pl.col("symbol") == "510300")["close"][0] == 42.0

    # Missing archived object is reported before any mutation.
    rec = store.db.get_data_version(v2)
    manifest = rec["manifest"]
    some = next(m for m in manifest if m["dataset"] == "etf_bars")
    obj = store.object_path(some["sha256"])
    data = obj.read_bytes()
    obj.unlink()
    try:
        with pytest.raises(QuantlabError, match="missing|corrupt"):
            store.restore_version(v2)
        # Warehouse untouched by the failed preflight.
        assert store.current_data_version() == v2
    finally:
        obj.write_bytes(data)

    # Unknown version -> clean error.
    with pytest.raises(QuantlabError):
        store.restore_version("dv_does_not_exist")


def test_concurrent_sync_isolates_failures_and_matches_serial(tmp_path) -> None:
    symbols = ["000001", "000002", "000004", "000006", "000011", "600519"]
    provider = FakeProvider(fail_symbols={"600519"})
    s_conc = DataStore(Settings(data_dir=tmp_path / "conc", artifacts_dir=tmp_path / "art_conc"))
    s_conc.init()
    summary = run_sync(
        s_conc,
        provider,
        _opts(datasets=["bars"], stock_symbols=symbols, etf_symbols=[], concurrency=4),
    )
    assert summary["status"] == "partial"
    assert s_conc.read_dataset("stock_bars")["symbol"].unique().sort().to_list() == sorted(
        set(symbols) - {"600519"}
    )
    df = s_conc.read_dataset("stock_bars")
    assert df.unique(subset=["symbol", "date"]).height == df.height
    assert summary["counts"].get("partial", 0) == 1

    # Retry with resume: only the failed symbol is fetched.
    provider.fail_symbols.clear()
    calls_before = sum(1 for c in provider.calls if c[0] == "get_stock_bars")
    summary2 = run_sync(
        s_conc,
        provider,
        _opts(
            datasets=["bars"], stock_symbols=symbols, etf_symbols=[], concurrency=4, resume=True
        ),
    )
    assert summary2["status"] == "succeeded"
    new_calls = [c for c in provider.calls if c[0] == "get_stock_bars"][calls_before:]
    assert [c[1]["symbol"] for c in new_calls] == ["600519"]
    assert s_conc.read_dataset("stock_bars")["symbol"].n_unique() == len(symbols)

    # A fresh serial sync of the same data produces the same data version.
    serial_provider = FakeProvider()
    s_ser = DataStore(Settings(data_dir=tmp_path / "ser", artifacts_dir=tmp_path / "art_ser"))
    s_ser.init()
    run_sync(
        s_ser,
        serial_provider,
        _opts(datasets=["bars"], stock_symbols=symbols, etf_symbols=[], concurrency=1),
    )
    assert s_ser.current_data_version() == s_conc.current_data_version()


def test_failed_only_reruns_only_failed_tasks(store: DataStore) -> None:
    provider = FakeProvider(fail_symbols={"600519"})
    opts = _opts(datasets=["bars"], stock_symbols=["000001", "600519"], etf_symbols=[])
    s1 = run_sync(store, provider, opts)
    assert s1["status"] == "partial"
    assert store.read_dataset("stock_bars")["symbol"].unique().to_list() == ["000001"]

    provider.fail_symbols.clear()
    calls_before = len(provider.calls)
    s2 = run_sync(
        store,
        provider,
        _opts(
            datasets=["bars"],
            stock_symbols=["000001", "600519"],
            etf_symbols=[],
            failed_only=True,
        ),
    )
    assert s2["status"] == "succeeded"
    new_calls = [c for c in provider.calls[calls_before:] if c[0] == "get_stock_bars"]
    assert [c[1]["symbol"] for c in new_calls] == ["600519"]
    assert s2["counts"].get("skipped_failed_only") == 1
    assert store.read_dataset("stock_bars")["symbol"].n_unique() == 2

    # Nothing left to rerun: no provider calls, run still succeeds.
    calls_before = len(provider.calls)
    s3 = run_sync(
        store,
        provider,
        _opts(
            datasets=["bars"],
            stock_symbols=["000001", "600519"],
            etf_symbols=[],
            failed_only=True,
        ),
    )
    assert s3["status"] == "succeeded"
    assert provider.calls[calls_before:] == []
    assert s3["counts"].get("skipped_failed_only") == 2


def test_snapshot_canonical_dataset_available_for_new_stock_dividends(store: DataStore) -> None:
    # Regression guard: base DataProvider.get_stock_dividends returns a canonical empty frame.
    provider = FakeProvider()
    res = provider.get_stock_dividends("600519")
    assert res.complete
    assert list(res.standard.columns) == list(schemas.SPECS["stock_dividends"].column_names)
    assert res.standard.height == 0
