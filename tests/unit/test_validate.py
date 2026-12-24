"""Validation tests (synthetic TEST DATA, plus deliberate corruptions)."""

from __future__ import annotations

import datetime as dt

import polars as pl

from quantlab.data.validate import run_validation
from quantlab.storage.store import DataStore
from tests.helpers import seed_synthetic_store


def test_valid_synthetic_warehouse_passes_with_gap_warnings(store: DataStore) -> None:
    seed_synthetic_store(store)
    report = run_validation(store)
    assert report.status == "passed_with_warnings", [c for c in report.checks if c.severity == "error"]
    assert report.errors == 0
    assert report.warnings > 0  # known gaps are surfaced as warnings
    gap_checks = [c for c in report.checks if c.check.startswith("gap:")]
    assert gap_checks
    assert {c.dataset for c in gap_checks} >= {"st_status", "suspensions", "limit_status", "adj_factors"}
    assert "etf_bars" in report.datasets_present
    assert "stock_bars" in report.datasets_present
    latest = store.db.latest_validation()
    assert latest is not None
    assert latest["validation_id"] == report.validation_id
    assert latest["status"] == report.status
    saved = store.data_dir / "reports" / f"validation_{report.validation_id}.json"
    assert saved.exists()


def test_empty_warehouse_fails_presence_checks(store: DataStore) -> None:
    report = run_validation(store)
    assert report.status == "failed"
    presence_errors = [c for c in report.checks if c.severity == "error" and c.check == "presence"]
    assert {c.dataset for c in presence_errors} >= {"trade_calendar", "stock_list", "delistings", "bars"}


def test_corrupt_bars_detected_duplicate_and_ohlc(store: DataStore) -> None:
    seed_synthetic_store(store)
    path = store.standard_path("etf_bars", "symbol=510300")
    df = pl.read_parquet(path)
    corrupt_row = df.head(1).with_columns(
        pl.lit(1.0).alias("high"),
        pl.lit(99.0).alias("low"),
        pl.lit(-1.0).alias("close"),
        pl.lit(-5.0).alias("volume"),
    )
    pl.concat([df, df.head(1), corrupt_row]).write_parquet(path)
    report = run_validation(store)
    assert report.status == "failed"
    failed_checks = {c.check for c in report.checks if c.severity == "error"}
    assert "primary_key" in failed_checks
    assert "ohlc_invariant" in failed_checks
    assert "positive_prices" in failed_checks
    assert "non_negative" in failed_checks


def test_adjusted_source_in_bars_flagged(store: DataStore) -> None:
    seed_synthetic_store(store)
    path = store.standard_path("etf_bars", "symbol=510300")
    df = pl.read_parquet(path).with_columns(
        pl.when(pl.col("date") == pl.col("date").min())
        .then(pl.lit("akshare:fund_etf_hist_em:hfq"))
        .otherwise(pl.col("source"))
        .alias("source")
    )
    df.write_parquet(path)
    report = run_validation(store)
    assert any(c.check == "raw_not_adjusted" and c.severity == "error" for c in report.checks)


def test_dividend_larger_than_previous_close_flagged(store: DataStore) -> None:
    seed_synthetic_store(store)
    path = store.standard_path("etf_dividends", "symbol=510300")
    df = pl.read_parquet(path).with_columns(
        pl.lit(100.0).alias("cumulative_dividend_per_share"),
        pl.lit(100.0).alias("dividend_per_share"),
    )
    df.write_parquet(path)
    report = run_validation(store)
    assert any(c.check == "dividend_vs_price" and c.severity == "error" for c in report.checks)


def test_decreasing_factor_and_bad_st_interval_flagged(store: DataStore) -> None:
    seed_synthetic_store(store)
    fpath = store.standard_path("adj_factors", "symbol=600519")
    fdf = pl.read_parquet(fpath).sort("effective_date", descending=True).with_columns(
        pl.Series("hfq_factor", [0.5, 1.0], dtype=pl.Float64)
    )
    fdf.write_parquet(fpath)

    spath = store.standard_path("st_status", "all")
    sdf = pl.read_parquet(spath).with_columns(
        pl.lit(dt.date(2021, 1, 1)).alias("start_date"),
        pl.lit(dt.date(2020, 1, 1)).alias("end_date"),
    )
    sdf.write_parquet(spath)

    report = run_validation(store)
    failed = {c.check for c in report.checks if c.severity == "error"}
    assert "st_interval" in failed
    # A non-monotonic historical hfq factor is a preserved source anomaly (warning),
    # not a structural error: real data contains small historical decreases.
    mono = [c for c in report.checks if c.check == "factor_monotonic"]
    assert mono and mono[0].severity == "warning"


def test_bars_missing_trading_days_warn(store: DataStore) -> None:
    seed_synthetic_store(store)
    path = store.standard_path("etf_bars", "symbol=510300")
    df = pl.read_parquet(path)
    removed = df["date"][10]
    df.filter(pl.col("date") != removed).write_parquet(path)
    report = run_validation(store)
    assert report.errors == 0
    cov = [c for c in report.checks if c.check == "calendar_coverage"]
    assert cov and cov[0].severity == "warning"
    assert cov[0].details["missing_count"] == 1


def test_all_zero_ohlc_rows_are_flagged_warning_not_error(store: DataStore) -> None:
    seed_synthetic_store(store)
    path = store.standard_path("etf_bars", "symbol=510300")
    df = pl.read_parquet(path)
    bad = df.head(1).with_columns(
        pl.lit(0.0).alias("open"),
        pl.lit(0.0).alias("high"),
        pl.lit(0.0).alias("low"),
        pl.lit(0.0).alias("close"),
    )
    pl.concat([df.filter(pl.col("date") != bad["date"][0]), bad]).sort("date").write_parquet(path)
    report = run_validation(store)
    assert report.errors == 0, [c for c in report.checks if c.severity == "error"]
    zero = [c for c in report.checks if c.check == "zero_price_rows"]
    assert zero and zero[0].severity == "warning"
    assert not any(c.check == "positive_prices" and c.severity == "error" for c in report.checks)
