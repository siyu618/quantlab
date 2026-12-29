"""Phase 7.1 dataset readiness, calendar validation and incremental update tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import polars as pl

from quantlab.config import Settings
from quantlab.operations.readiness import (
    assess_corporate_actions,
    assess_index_bars,
    assess_readiness,
    assess_stock_bars,
    assess_trade_calendar,
    run_incremental_update,
    validate_calendar,
)
from quantlab.paper.util import CST
from quantlab.storage.store import DataStore, partition_key_for, write_parquet_atomic
from tests.helpers import n_business_days
from tests.phase7_helpers import FlexibleLongProvider, seed_long_store


def _now_before_cutoff(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(12, 0), tzinfo=CST)


def _now_after_cutoff(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(22, 0), tzinfo=CST)


def test_readiness_per_dataset_not_max_date(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.dates[300]
    rep = assess_readiness(store, day, now=_now_after_cutoff(day))
    assert rep["schema"] == "quantlab.dataset_readiness.v1"
    assert rep["expected_trading_date"] == day.isoformat()
    assert set(rep["datasets"]) == {"stock_bars", "index_bars", "corporate_actions", "trade_calendar"}
    s = rep["datasets"]["stock_bars"]
    assert s["readiness_status"] == "READY"
    assert s["received_symbols"] == s["expected_symbols"] == 5
    assert s["invalid_rows"] == 0 and s["duplicate_rows"] == 0
    idx = rep["datasets"]["index_bars"]
    assert idx["readiness_status"] == "READY"
    assert idx["missing_symbols"] == []
    assert rep["overall_status"] == "READY"
    # removing 3 required indices -> PARTIAL even though MAX(index_bars.date) is current and 000905 is present
    for sym in ("000300", "000852", "932000"):
        ip = store.standard_path("index_bars", partition_key_for("index_bars", symbol=sym))
        write_parquet_atomic(pl.read_parquet(ip).head(0), ip)
    rep_partial = assess_readiness(store, day, now=_now_after_cutoff(day))
    assert rep_partial["datasets"]["index_bars"]["readiness_status"] == "PARTIAL"
    assert set(rep_partial["datasets"]["index_bars"]["missing_symbols"]) == {"000300", "000852", "932000"}
    assert rep_partial["overall_status"] == "PARTIAL"
    for key in ("expected_trading_date", "dataset_name", "latest_date", "expected_symbols", "received_symbols",
                "missing_symbols", "suspended_symbols", "newly_listed_symbols", "delisted_symbols",
                "invalid_rows", "duplicate_rows", "coverage_ratio", "provider", "ingested_at",
                "data_version", "readiness_status"):
        assert key in s
    # only required index present -> READY
    ok = assess_index_bars(store, day, required_symbols=("000905",), now=_now_after_cutoff(day))
    assert ok.readiness_status == "READY"


def test_missing_index_and_partial_publication_and_provider_waiting(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.dates[300]
    # partial: drop some stock symbols from that day -> PARTIAL stock_bars and overall PARTIAL
    flexible = FlexibleLongProvider(drop={"000002": {day}})
    # reuse store contents by reading then rewriting stock_bars partition for 000002 without that day
    path = store.standard_path("stock_bars", partition_key_for("stock_bars", symbol="000002"))
    df = pl.read_parquet(path).filter(pl.col("date") != day)
    write_parquet_atomic(df, path)
    rep = assess_readiness(store, day, now=_now_after_cutoff(day))
    sb = rep["datasets"]["stock_bars"]
    assert sb["readiness_status"] == "PARTIAL"
    assert "000002" in sb["missing_symbols"]
    assert sb["coverage_ratio"] < 1.0
    # ensure flexible provider is constructible (unused variable guard for lint clarity)
    assert flexible is not None
    # waiting for provider before publication cutoff vs STALE after cutoff on a day with no data at all
    future_day = prov.dates[-1] + dt.timedelta(days=1)
    blocker = assess_stock_bars(store, future_day, now=_now_before_cutoff(future_day))
    assert blocker.readiness_status == "BLOCKED"  # not a trading day in calendar
    # simulate expected trading day with no rows yet: use calendar append for a future weekday
    cal_path = store.standard_path("trade_calendar", partition_key_for("trade_calendar"))
    cal_df = pl.read_parquet(cal_path)
    next_td = max(prov.dates) + dt.timedelta(days=1)
    while next_td.weekday() >= 5:
        next_td += dt.timedelta(days=1)
    write_parquet_atomic(pl.concat([cal_df, pl.DataFrame({"trade_date": [next_td]}, schema={"trade_date": pl.Date})]), cal_path)
    waiting = assess_stock_bars(store, next_td, now=_now_before_cutoff(next_td))
    assert waiting.readiness_status == "WAITING_FOR_PROVIDER"
    stale = assess_stock_bars(store, next_td, now=_now_after_cutoff(next_td))
    assert stale.readiness_status == "STALE"
    idx_wait = assess_index_bars(store, next_td, now=_now_before_cutoff(next_td))
    assert idx_wait.readiness_status == "WAITING_FOR_PROVIDER"


def test_invalid_and_duplicate_rows_degraded(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.dates[300]
    path = store.standard_path("stock_bars", partition_key_for("stock_bars", symbol="000001"))
    df = pl.read_parquet(path)
    # inject a duplicate row with an invalid negative price
    import polars as pl2

    bad = df.filter(pl2.col("date") == day).with_columns(pl2.lit(-1.0).alias("close"))
    write_parquet_atomic(pl.concat([df, bad, bad]), path)
    r = assess_stock_bars(store, day, now=_now_after_cutoff(day))
    assert r.readiness_status == "DEGRADED"
    assert r.duplicate_rows == 2
    assert r.invalid_rows == 2


def test_calendar_holiday_duplicate_and_cross_year_validation(tmp_path: Path) -> None:
    ds = DataStore(Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "art"))
    ds.init()
    # 2026 calendar with last trading day 2026-12-31 and first 2027 day 2027-01-04 (Monday)
    d = dt.date(2026, 1, 5)
    dates26 = []
    while d <= dt.date(2026, 12, 31):
        if d.weekday() < 5:
            dates26.append(d)
        d += dt.timedelta(days=1)
    dates27 = [x for x in n_business_days(dt.date(2027, 1, 4), 20) if x.year == 2027]
    all_dates = sorted(set(dates26 + dates27))
    p = ds.standard_path("trade_calendar", partition_key_for("trade_calendar"))
    write_parquet_atomic(pl.DataFrame({"trade_date": all_dates}, schema={"trade_date": pl.Date}).with_columns(pl.col("trade_date").cast(pl.Date)), p)
    rep = validate_calendar(ds, reference_year=2026)
    assert rep["ok"] is True, rep["issues"]
    assert rep["last_trading_day_2026"] == "2026-12-31"
    assert rep["first_trading_day_2027"] == "2027-01-04"
    assert rep["weekend_dates"] == []
    assert rep["cross_year_continuous"] is True
    # duplicates and weekend entry detected
    bad_dates = all_dates + [all_dates[0], dt.date(2026, 12, 26)]
    write_parquet_atomic(pl.DataFrame({"trade_date": bad_dates}, schema={"trade_date": pl.Date}), p)
    rep2 = validate_calendar(ds, reference_year=2026)
    assert rep2["ok"] is False
    assert any("duplicate" in i for i in rep2["issues"])
    assert any("weekend" in i for i in rep2["issues"])
    # trade_calendar readiness: weekend/holiday -> BLOCKED, valid date -> READY
    assert assess_trade_calendar(ds, dt.date(2026, 12, 27)).readiness_status == "BLOCKED"
    assert assess_trade_calendar(ds, dt.date(2026, 12, 31)).readiness_status == "READY"
    # missing 2027 horizon
    p26 = ds.standard_path("trade_calendar", partition_key_for("trade_calendar"))
    write_parquet_atomic(pl.DataFrame({"trade_date": dates26}, schema={"trade_date": pl.Date}), p26)
    rep3 = validate_calendar(ds, reference_year=2026)
    assert rep3["first_trading_day_2027"] is None
    assert rep3["ok"] is False


def test_corporate_action_readiness_ex_date_gap(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.ex_000001
    r = assess_corporate_actions(store, day)
    # synthetic provider supplies adj_factor event on ex-date for 000001 -> READY
    assert r.readiness_status == "READY"
    # remove adj factor ex-date row for 000001 -> PARTIAL
    p = store.standard_path("adj_factors", partition_key_for("adj_factors", symbol="000001"))
    df = pl.read_parquet(p).filter(pl.col("effective_date") != day)
    write_parquet_atomic(df, p)
    r2 = assess_corporate_actions(store, day)
    assert r2.readiness_status == "PARTIAL"
    assert "000001" in r2.missing_symbols


def test_incremental_update_retries_partial_resume_and_audit(tmp_path: Path) -> None:
    store, prov = seed_long_store(tmp_path)
    day = prov.dates[300]
    calls: list[tuple[str, str]] = []
    sleeps: list[float] = []
    fail_once = {"index_bars": True}

    def updater(d, ds):
        calls.append((d.isoformat(), ds))
        if ds == "index_bars" and fail_once["index_bars"]:
            fail_once["index_bars"] = False
            raise TimeoutError("provider timeout")
        return {"updated": ds}

    r1 = run_incremental_update(
        store, day, updater, datasets=("stock_bars", "index_bars"), max_attempts=3,
        base_delay_s=2.0, max_delay_s=10.0, sleep_fn=sleeps.append,
        audit_dir=tmp_path / "audits",
    )
    assert r1["all_ok"] is True
    assert r1["n_attempts"] == 3
    assert calls == [(day.isoformat(), "stock_bars"), (day.isoformat(), "index_bars"), (day.isoformat(), "index_bars")]
    assert sleeps == [2.0]
    assert r1["data_version_before"] == r1["data_version_after"]
    assert Path(r1["audit_path"]).exists()
    audit = json.loads(Path(r1["audit_path"]).read_text())
    assert audit["datasets"]["index_bars"]["attempts"][0]["retryable"] is True
    assert audit["datasets"]["index_bars"]["attempts"][1]["status"] == "ok"

    # partial success: index fails all attempts, stock succeeds -> partial_success preserved
    calls2: list[str] = []
    sleeps2: list[float] = []

    def updater2(d, ds):
        calls2.append(ds)
        if ds == "index_bars":
            raise ConnectionError("still down")
        return {"updated": ds}

    r2 = run_incremental_update(
        store, day, updater2, datasets=("stock_bars", "index_bars"), max_attempts=3,
        base_delay_s=1.0, sleep_fn=sleeps2.append, audit_dir=tmp_path / "audits",
    )
    assert r2["all_ok"] is False
    assert r2["partial_success"] is True
    assert r2["datasets"]["stock_bars"]["ok"] is True
    assert r2["datasets"]["index_bars"]["n_attempts"] == 3
    assert sleeps2 == [1.0, 2.0]  # exponential backoff
    # resume: only remaining failed dataset retried
    calls3: list[str] = []

    def updater3(d, ds):
        calls3.append(ds)
        return {"updated": ds}

    r3 = run_incremental_update(store, day, updater3, datasets=("index_bars",), max_attempts=2, sleep_fn=lambda _: None, audit_dir=tmp_path / "audits")
    assert r3["all_ok"] is True and calls3 == ["index_bars"]
    # non-retryable error stops immediately
    calls4: list[str] = []

    def updater4(d, ds):
        calls4.append(ds)
        raise ValueError("bad config")

    r4 = run_incremental_update(store, day, updater4, datasets=("stock_bars",), max_attempts=3, sleep_fn=lambda _: None, audit_dir=tmp_path / "audits")
    assert r4["n_attempts"] == 1 and calls4 == ["stock_bars"]
    assert r4["datasets"]["stock_bars"]["attempts"][0]["retryable"] is False


def test_readiness_cli(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from quantlab.cli import app

    store, prov = seed_long_store(tmp_path)
    runner = CliRunner()
    day = prov.dates[300]
    r = runner.invoke(app, ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir), "data", "readiness", "--date", day.isoformat(), "--json", "--write"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["expected_trading_date"] == day.isoformat()
    assert out["datasets"]["stock_bars"]["readiness_status"] == "READY"
    assert Path(out["report_path"]).exists()
    rc = runner.invoke(app, ["--data-dir", str(store.settings.data_dir), "--artifacts-dir", str(store.settings.artifacts_dir), "data", "calendar-check", "--year", "2025", "--json"])
    assert rc.exit_code == 0, rc.output
    assert "issues" in json.loads(rc.output)
